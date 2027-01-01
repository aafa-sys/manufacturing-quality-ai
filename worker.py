import os
import time
import json
import logging
import requests
import cv2
import numpy as np
import torch
import torch.nn as nn
import redis
import psycopg2
from ultralytics import YOLO
from threading import Thread, Event
from config import get_secret

# Logger
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(name)s - %(message)s'
)
logger = logging.getLogger("worker")

# Redis
REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=False)

# Constants
ANOMALY_IMG_SIZE = 128
ANOMALY_THRESHOLD_NORMAL = 0.01768
ANOMALY_THRESHOLD_CACAT = 0.02968

# Models — loaded at startup
ANOMALY_MODEL = None
YOLO_MODEL = None

# Alert config
_alert_config = {
    "enabled": False,
    "cooldown_seconds": 60,
}
_alert_last_sent = {}

# Worker registry — per kamera
_workers = {}  # {camera_id: {"thread": Thread, "stop_event": Event}}


class Autoencoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv2d(1, 16, 3, stride=2, padding=1), nn.ReLU(),
            nn.Conv2d(16, 32, 3, stride=2, padding=1), nn.ReLU(),
            nn.Conv2d(32, 64, 3, stride=2, padding=1), nn.ReLU(),
            nn.Conv2d(64, 128, 3, stride=2, padding=1), nn.ReLU(),
            nn.Flatten(),
            nn.Linear(128 * 8 * 8, 64),
        )
        self.decoder = nn.Sequential(
            nn.Linear(64, 128 * 8 * 8),
            nn.Unflatten(1, (128, 8, 8)),
            nn.ConvTranspose2d(128, 64, 3, stride=2, padding=1, output_padding=1), nn.ReLU(),
            nn.ConvTranspose2d(64, 32, 3, stride=2, padding=1, output_padding=1), nn.ReLU(),
            nn.ConvTranspose2d(32, 16, 3, stride=2, padding=1, output_padding=1), nn.ReLU(),
            nn.ConvTranspose2d(16, 1, 3, stride=2, padding=1, output_padding=1), nn.Sigmoid(),
        )

    def forward(self, x):
        return self.decoder(self.encoder(x))


def load_models():
    
    global ANOMALY_MODEL, YOLO_MODEL

    try:
        checkpoint = torch.load('models/autoencoder_anomaly.pth', map_location='cpu', weights_only=False)
        ANOMALY_MODEL = Autoencoder()
        ANOMALY_MODEL.load_state_dict(checkpoint['model_state_dict'])
        ANOMALY_MODEL.eval()
        logger.info(f"[WORKER] Autoencoder loaded — threshold={checkpoint['threshold']:.5f}")
    except Exception as e:
        logger.error(f"[WORKER] Gagal load Autoencoder: {e}")
        raise

    try:
        YOLO_MODEL = YOLO('models/model_pabrik.pt')
        logger.info("[WORKER] YOLO loaded")
    except Exception as e:
        logger.error(f"[WORKER] Gagal load YOLO: {e}")
        raise


def load_alert_config():

    try:
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST", "db"),
            port=os.getenv("DB_PORT", "5432"),
            dbname=os.getenv("DB_NAME", "manufacturing_ai_system"),
            user=os.getenv("DB_USER", "postgres"),
            password=get_secret("db_password"),
        )
        try:
            cur = conn.cursor()
            cur.execute("SELECT enabled, cooldown_seconds FROM alert_config WHERE id = 1")
            row = cur.fetchone()
            if row:
                _alert_config["enabled"] = bool(row[0])
                _alert_config["cooldown_seconds"] = int(row[1])
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[WORKER] Gagal load alert config: {e}")


def kirim_alert_telegram(camera_id, detections, anomaly):
    
    load_alert_config()

    if not _alert_config["enabled"]:
        return

    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        logger.warning("[ALERT] Telegram config tidak ada — skip")
        return

    now = time.time()
    last = _alert_last_sent.get(camera_id, 0)
    if now - last < _alert_config["cooldown_seconds"]:
        return

    _alert_last_sent[camera_id] = now

    n_detect = len(detections)
    ae_label = anomaly.get("label", "-")
    ae_error = anomaly.get("error", 0)

    pesan = (
        f"⚠️ <b>CACAT TERDETEKSI</b>\n"
        f"📹 Camera: <code>{camera_id}</code>\n"
        f"📊 Detections: {n_detect}\n"
        f"🧠 AE: {ae_label} (error {ae_error:.5f})\n"
        f"🕒 {time.strftime('%Y-%m-%d %H:%M:%S')}"
    )

    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        res = requests.post(url, json={
            "chat_id": chat_id,
            "text": pesan,
            "parse_mode": "HTML",
        }, timeout=10)
        if res.status_code == 200:
            logger.info(f"[ALERT] Sent to Telegram — {camera_id}")
        else:
            logger.error(f"[ALERT] Telegram error: {res.text}")
    except Exception as e:
        logger.error(f"[ALERT] Error kirim: {e}")


def _stream_worker(video_path, camera_id, stop_event):
    
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        logger.error(f"[WORKER] Gagal buka video: {video_path} (cam={camera_id})")
        redis_client.set(f"cam:{camera_id}:running", 0)
        return

    logger.info(f"[WORKER] Started — {video_path} (cam={camera_id})")

    redis_client.set(f"cam:{camera_id}:running", 1)
    redis_client.set(f"cam:{camera_id}:t_start", time.time())
    redis_client.set(f"cam:{camera_id}:frame_count", 0)
    frame_count = 0

    while not stop_event.is_set():
        ret, frame = cap.read()
        if not ret:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            continue

        # YOLO
        yolo_results = YOLO_MODEL.track(frame, persist=True, verbose=False)
        boxes = yolo_results[0].boxes
        ids = boxes.id.tolist() if boxes.id is not None else []
        confs = boxes.conf.tolist() if boxes.id is not None else []

        # Autoencoder
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (ANOMALY_IMG_SIZE, ANOMALY_IMG_SIZE))
        img_array = gray.astype(np.float32) / 255.0
        tensor = torch.tensor(img_array).unsqueeze(0).unsqueeze(0)
        with torch.no_grad():
            reconstructed = ANOMALY_MODEL(tensor)
        anomaly_error = ((reconstructed - tensor) ** 2).mean().item()

        if anomaly_error < ANOMALY_THRESHOLD_NORMAL:
            ae_label = "NORMAL"
        elif anomaly_error < ANOMALY_THRESHOLD_CACAT:
            ae_label = "REVIEW"
        else:
            ae_label = "CACAT"

        # Annotate
        annotated = frame.copy()
        detections = []
        if boxes.id is not None:
            for box, tid, conf in zip(boxes.xyxy.tolist(), ids, confs):
                x1, y1, x2, y2 = map(int, box[:4])
                cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
                label = f"ID #{int(tid)} conf {conf:.2f}"
                cv2.putText(annotated, label, (x1, max(y1 - 8, 10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
                detections.append({
                    "track_id": int(tid),
                    "confidence": round(float(conf), 3),
                    "bbox": [x1, y1, x2, y2],
                })

        frame_count += 1

        # Write Redis
        _, _buf = cv2.imencode('.jpg', annotated)
        pipe = redis_client.pipeline()
        pipe.set(f"cam:{camera_id}:frame", _buf.tobytes())
        pipe.set(f"cam:{camera_id}:detections", json.dumps(detections))
        pipe.set(f"cam:{camera_id}:anomaly", json.dumps({
            "error": round(anomaly_error, 5),
            "label": ae_label
        }))
        pipe.set(f"cam:{camera_id}:frame_count", frame_count)
        pipe.set(f"cam:{camera_id}:running", 1)
        pipe.execute()

        # Alert
        if ae_label == "CACAT" and detections:
            kirim_alert_telegram(camera_id, detections, {
                "error": round(anomaly_error, 5),
                "label": ae_label
            })

        time.sleep(0.3)

    cap.release()
    redis_client.set(f"cam:{camera_id}:running", 0)
    logger.info(f"[WORKER] Stopped (cam={camera_id})")


def on_command(message):
    
    try:
        data = json.loads(message["data"])
    except Exception as e:
        logger.error(f"[WORKER] Bad message: {e}")
        return

    action = data.get("action")
    camera_id = data.get("camera_id")

    if not camera_id:
        logger.error(f"[WORKER] No camera_id: {data}")
        return

    if action == "start":
        video_path = data.get("video_path")
        if not video_path:
            logger.error(f"[WORKER] No video_path: {data}")
            return

        if camera_id in _workers and not _workers[camera_id]["stop_event"].is_set():
            logger.warning(f"[WORKER] {camera_id} already running")
            return

        stop_event = Event()
        thread = Thread(
            target=_stream_worker,
            args=(video_path, camera_id, stop_event),
            daemon=True,
        )
        _workers[camera_id] = {"thread": thread, "stop_event": stop_event}
        thread.start()
        logger.info(f"[WORKER] Command start — {camera_id}")

    elif action == "stop":
        if camera_id in _workers:
            _workers[camera_id]["stop_event"].set()
            logger.info(f"[WORKER] Command stop — {camera_id}")
        else:
            logger.warning(f"[WORKER] {camera_id} not found")


def main():
    logger.info("[WORKER] Starting...")
    load_models()
    load_alert_config()

    pubsub = redis_client.pubsub()
    pubsub.subscribe("worker:commands")
    logger.info("[WORKER] Subscribed to worker:commands — waiting")

    for message in pubsub.listen():
        if message["type"] == "message":
            on_command(message)


if __name__ == "__main__":
    main()

