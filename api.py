from fastapi import FastAPI, HTTPException, Request, Header, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse,FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Literal
from datetime import datetime, timedelta, timezone
import requests
import os
import time
import redis
import uuid
import logging
import cv2
import numpy as np
import jwt
import bcrypt
import io
import PIL.Image
from fastapi import UploadFile, File
from google import genai
from config import get_secret
from ultralytics import YOLO
import torch
import torch.nn as nn
from threading import Thread, Lock
import base64
import json

import db
import analisis
import main
from agent.agent import jalankan_agent
from logger_config import setup_logger
from rate_limiter import rate_limiter
setup_logger()
logger = logging.getLogger(__name__)



ANOMALY_MODEL = None
ANOMALY_THRESHOLD = None
ANOMALY_IMG_SIZE = 128
# 3-tier threshold — kalibrasi split grup (dari valid)
ANOMALY_THRESHOLD_NORMAL = 0.01768    #  = NORMAL
ANOMALY_THRESHOLD_CACAT = 0.02968     # = CACAT

#  multi stream - dict of dict, key = camera_id

_stream_states: dict = {}

# Redis client — shared state
REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=False)

#  Alert state — per kamera
_alert_config = {
    "enabled": False,           
    "cooldown_seconds": 60,   
    "telegram_bot_token": None,
    "telegram_chat_id": None,  
}
_alert_last_sent = {} 

def load_alert_config_from_db():

    try:
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT enabled, cooldown_seconds FROM alert_config WHERE id = 1")
            row = cur.fetchone()
            if row:
                _alert_config["enabled"] = bool(row[0])
                _alert_config["cooldown_seconds"] = int(row[1])
                logger.info(f"[ALERT] Config loaded from DB — enabled={_alert_config['enabled']}, cooldown={_alert_config['cooldown_seconds']}s")
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[ALERT] Gagal load config from DB: {e}")


# Kirim alert ke Telegram
def kirim_alert_telegram(camera_id: str, detections: list, anomaly: dict):
    
    if not _alert_config["enabled"]:
        return
    
    token = _alert_config["telegram_bot_token"] or os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = _alert_config["telegram_chat_id"] or os.getenv("TELEGRAM_CHAT_ID")
    
    if not token or not chat_id:
        logger.warning("[ALERT] Telegram config tidak ada — skip")
        return
    
    import time as _time
    now = _time.time()
    last = _alert_last_sent.get(camera_id, 0)
    if now - last < _alert_config["cooldown_seconds"]:
        logger.info(f"[ALERT] Cooldown aktif — skip {camera_id}")
        return
    
    #  Mark timestamp SEBELUM kirim — cegah spam walau error
    _alert_last_sent[camera_id] = now
    
    n_detect = len(detections)
    ae_label = anomaly.get("label", "-")
    ae_error = anomaly.get("error", 0)
    
    #  Pakai HTML parse_mode — lebih forgiving dari Markdown
    pesan = (
        f"⚠️ <b>CACAT TERDETEKSI</b>\n"
        f"📹 Camera: <code>{camera_id}</code>\n"
        f"📊 Detections: {n_detect}\n"
        f"🧠 AE: {ae_label} (error {ae_error:.5f})\n"
        f"🕒 {_time.strftime('%Y-%m-%d %H:%M:%S')}"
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

def _get_camera_state(camera_id: str) -> dict:
    if camera_id not in _stream_states:


        _stream_states[camera_id] = {
            "frame": None,           # numpy array — frame terkini (sudah di-annotate)
            "detections": [],# list — detections di frame terkini
            "anomaly": None,
            "running": False,        # bool — thread jalan atau tidak
            "t_start": None,
            "thread": None,          # Thread — handle background thread
            "lock": Lock(),          # Lock — thread safety
            "video_path": None,      # str — path video yang di-stream
            "frame_count": 0,        # int — berapa frame diproses
        }
    return _stream_states[camera_id]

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

try:
    checkpoint = torch.load('models/autoencoder_anomaly.pth', map_location='cpu', weights_only=False)
    ANOMALY_MODEL = Autoencoder()
    ANOMALY_MODEL.load_state_dict(checkpoint['model_state_dict'])
    ANOMALY_MODEL.eval()
    ANOMALY_THRESHOLD = checkpoint['threshold']
    ANOMALY_IMG_SIZE = checkpoint.get('img_size', 128)
    logger.info(f"[ANOMALY] Model loaded — threshold={ANOMALY_THRESHOLD:.5f}")
except Exception as e:
    logger.error(f"[ANOMALY] Gagal load model: {e}")

app = FastAPI(title="Manufacturing AI API",root_path="/api")
security = HTTPBearer()


@app.on_event("startup")
async def startup_load_alert_config():
    """[DAY 379] Load alert config dari DB saat API start."""
    load_alert_config_from_db()


origins = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Error di {request.url}: {exc}")
    return JSONResponse(
        status_code=500,
        content={
            "error": True,
            "message": "terjadi kesalahan server",
            "status_code": 500,
        },
    )


def verify_api_key(x_api_key: str = Header(...)):
    expected = os.getenv("API_KEY")
    if x_api_key != expected:
        raise HTTPException(401, "API key tidak valid")
    return x_api_key


def create_token(username: str, role: str) -> str:
    payload = {
        "username": username,
        "role": role,
        # [DAY 343] timezone-aware; datetime.utcnow() deprecated di Python 3.12+
        "exp": datetime.now(timezone.utc)
        + timedelta(hours=int(os.getenv("JWT_EXPIRE_HOURS", "24"))),
    }
    return jwt.encode(payload, os.getenv("JWT_SECRET"), algorithm="HS256")


def verify_jwt(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    try:
        token = credentials.credentials  # Ambil token langsung dari gembok
        payload = jwt.decode(token, os.getenv("JWT_SECRET"), algorithms=["HS256"])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Token invalid")

def require_roles(*roles):
    def _checker(payload: dict = Depends(verify_jwt)):
        role = (payload.get("role") or "").strip().lower()
        if role not in roles:
            raise HTTPException(403, "Akses ditolak untuk role ini")
        return payload
    return _checker

def check_rate_limit(key: str, limit: int, window: int = 60):

    ok, retry_after = rate_limiter.is_allowed(key, limit=limit, window=window)
    if not ok:
        logger.warning(
            f"Rate limit kena: {key} (limit={limit}/{window}s, retry={retry_after}s)"
        )
        raise HTTPException(
            status_code=429,
            detail=f"Terlalu banyak request. Coba lagi {retry_after} detik.",
            headers={"Retry-After": str(retry_after)},
        )
def save_image_secure(image_bytes: bytes, ext: str, endpoint: str, username: str, original_filename: str = "") -> str:
    
    image_id = str(uuid.uuid4())
    disk_name = f"{image_id}{ext}"
    path = f"images/{disk_name}"

    os.makedirs("images", exist_ok=True)

    with open(path, "wb") as f:
        f.write(image_bytes)

    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO image_store (image_id, filename, path, endpoint, username) "
            "VALUES (%s, %s, %s, %s, %s)",
            (image_id, original_filename or disk_name, path, endpoint, username),
        )
        conn.commit()
        cur.close()
    finally:
        conn.close()

    logger.info(f"[IMAGE] saved {image_id} ({endpoint}, user={username})")
    return image_id


def _stream_worker(video_path: str, yolo_model, username: str, camera_id: str):
    #baca video, proses yolo, + ae, update state
    state = _stream_states[camera_id]
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        logger.error(f"[STREAM] Gagal buka video: {video_path} (cam={camera_id})")
        state["running"] = False
        return

    logger.info(f"[STREAM] Worker mulai — {video_path} (cam={camera_id}, user={username})")

    while state["running"]:
        ret, frame = cap.read()
        if not ret:
            # Video habis — loop kembali ke awal
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            continue

        # YOLO track
        yolo_results = yolo_model.track(frame, persist=True, verbose=False)
        boxes = yolo_results[0].boxes
        yolo_count = len(boxes)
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

        # Annotate frame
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

        # Update state (dengan lock)
        with state["lock"]:
            state["frame"] = annotated
            state["detections"] = detections
            state["anomaly"] = {
                "error": round(anomaly_error,5),
                "label": ae_label
            }
            state["frame_count"] += 1
            frame_count_now = state["frame_count"]

        # Write to Redis — shared state untuk API
        _, _buf = cv2.imencode('.jpg', annotated)
        pipe = redis_client.pipeline()
        pipe.set(f"cam:{camera_id}:frame", _buf.tobytes())
        pipe.set(f"cam:{camera_id}:detections", json.dumps(detections))
        pipe.set(f"cam:{camera_id}:anomaly", json.dumps({
            "error": round(anomaly_error, 5),
            "label": ae_label
        }))
        pipe.set(f"cam:{camera_id}:frame_count", frame_count_now)
        pipe.set(f"cam:{camera_id}:running", 1) 
        pipe.execute()
        # Cek alert — kalau CACAT
        if ae_label == "CACAT" and detections:
            kirim_alert_telegram(camera_id, detections, state["anomaly"])
            

        time.sleep(0.3)  # simulasi ~3 FPS (YOLO + AE lambat)

    cap.release()
    logger.info(f"[STREAM] Worker berhenti (cam={camera_id}, user={username})")
class StreamStartRequest(BaseModel):
    video_path: str = "test_defect.mp4"
    camera_id: str = "cam_1"

@app.post("/stream/start")
async def stream_start(data: StreamStartRequest, payload: dict = Depends(verify_jwt)):
    
    camera_id = data.camera_id

    # Cek sudah jalan atau belum — dari Redis
    running_raw = redis_client.get(f"cam:{camera_id}:running")
    if running_raw and int(running_raw) == 1:
        raise HTTPException(400, f"Stream {camera_id} sudah jalan — stop dulu")

    # Validasi video path
    is_rtsp = data.video_path.startswith("rtsp://")
    if not is_rtsp and not os.path.exists(data.video_path):
        raise HTTPException(404, f"Video tidak ditemukan: {data.video_path}")

    # Publish command ke worker — worker yang start thread
    command = {
        "action": "start",
        "camera_id": camera_id,
        "video_path": data.video_path,
    }
    redis_client.publish("worker:commands", json.dumps(command))

    logger.info(f"[STREAM] Start command published by {payload['username']} — {data.video_path} (cam={camera_id})")
    return {"status": "started", "video_path": data.video_path, "camera_id": camera_id}


@app.get("/stream/frame")
async def stream_frame(camera_id: str = "cam_1", payload: dict = Depends(verify_jwt)):
    
    # Baca frame dari Redis
    frame_bytes = redis_client.get(f"cam:{camera_id}:frame")

    if frame_bytes is None:
        running_raw = redis_client.get(f"cam:{camera_id}:running")
        running = bool(int(running_raw)) if running_raw else False
        return {
            "status": "waiting",
            "message": f"Frame {camera_id} belum tersedia — tunggu worker",
            "camera_id": camera_id,
            "running": running,
            "fps": 0.0,
            "timestamp": time.time(),
        }

    # Baca field lain dari Redis
    detections_raw = redis_client.get(f"cam:{camera_id}:detections")
    detections = json.loads(detections_raw) if detections_raw else []

    anomaly_raw = redis_client.get(f"cam:{camera_id}:anomaly")
    anomaly = json.loads(anomaly_raw) if anomaly_raw else None

    frame_count_raw = redis_client.get(f"cam:{camera_id}:frame_count")
    frame_count = int(frame_count_raw) if frame_count_raw else 0

    running_raw = redis_client.get(f"cam:{camera_id}:running")
    running = bool(int(running_raw)) if running_raw else False

    # Frame sudah bytes JPEG — tidak perlu imencode lagi
    frame_b64 = base64.b64encode(frame_bytes).decode('utf-8')

        # FPS — t_start dari Redis
    t_start_raw = redis_client.get(f"cam:{camera_id}:t_start")
    t_start = float(t_start_raw) if t_start_raw else time.time()
    elapsed = time.time() - t_start
    fps = round(frame_count / elapsed, 2) if elapsed > 0 else 0.0

    return {
        "status": "ok",
        "camera_id": camera_id,
        "frame_b64": frame_b64,
        "detections": detections,
        "anomaly": anomaly,
        "frame_count": frame_count,
        "fps": fps,
        "timestamp": time.time(),
        "running": running,
    }
@app.post("/stream/stop")
async def stream_stop(camera_id: str = "cam_1", payload: dict = Depends(verify_jwt)):
    
    running_raw = redis_client.get(f"cam:{camera_id}:running")
    if not running_raw or int(running_raw) != 1:
        raise HTTPException(400, f"Stream {camera_id} tidak jalan")

    command = {
        "action": "stop",
        "camera_id": camera_id,
    }
    redis_client.publish("worker:commands", json.dumps(command))

    logger.info(f"[STREAM] Stop command published by {payload['username']} (cam={camera_id})")
    return {"status": "stopped", "camera_id": camera_id}

@app.get("/stream/cameras")
async def stream_cameras(payload: dict = Depends(verify_jwt)):
    
    cameras = []

    # Scan semua key running — ekstrak camera_id
    keys = redis_client.keys("cam:*:running")
    camera_ids = set()
    for key in keys:
        key_str = key.decode() if isinstance(key, bytes) else key
        parts = key_str.split(":")
        if len(parts) == 3:
            camera_ids.add(parts[1])

    for cam_id in camera_ids:
        running_raw = redis_client.get(f"cam:{cam_id}:running")
        running = bool(int(running_raw)) if running_raw else False

        frame_count_raw = redis_client.get(f"cam:{cam_id}:frame_count")
        frame_count = int(frame_count_raw) if frame_count_raw else 0

        t_start_raw = redis_client.get(f"cam:{cam_id}:t_start")
        t_start = float(t_start_raw) if t_start_raw else None

        if t_start and running:
            elapsed = time.time() - t_start
            fps = round(frame_count / elapsed, 2) if elapsed > 0 else 0.0
        else:
            fps = 0.0

        cameras.append({
            "camera_id": cam_id,
            "running": running,
            "frame_count": frame_count,
            "fps": fps,
        })

    return {
        "cameras": cameras,
        "total": len(cameras),
        "running_count": sum(1 for c in cameras if c["running"]),
    }
                

@app.get("/images/{image_id}")
async def get_image(image_id: str, payload: dict = Depends(verify_jwt)):
    
    # 1. Validasi format UUID — sebelum query DB
    try:
        uuid.UUID(image_id)
    except ValueError:
        raise HTTPException(400, "Format image_id tidak valid")

    # 2. Lookup ke image_store
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT path, username, filename FROM image_store WHERE image_id = %s",
            (image_id,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Gambar tidak ditemukan")
        path, owner, filename = row
    finally:
        conn.close()

    # 3. RBAC — operator hanya boleh lihat gambar sendiri
    role = (payload.get("role") or "").lower()
    if role == "operator" and payload["username"] != owner:
        logger.warning(
            f"[IMAGE] Operator {payload['username']} coba akses {image_id} milik {owner}"
        )
        raise HTTPException(403, "Akses ditolak — bukan gambar Anda")

    # 4. Cek file masih ada di disk
    if not os.path.exists(path):
        logger.error(f"[IMAGE] File hilang di disk: {image_id} → {path}")
        raise HTTPException(404, "File gambar hilang di disk")

    # 5. Return file
    logger.info(f"[IMAGE] {payload['username']} ({role}) akses {image_id}")
    return FileResponse(path, media_type="image/jpeg", filename=filename)
# MODEL — didefinisikan di sini, SEBELUM dipakai di endpoint

class LoginRequest(BaseModel):
    username: str
    password: str


class BatchInput(BaseModel):
    batch_no: str
    product_code: str
    product_name: str
    shift: str
    manufacturing_line: str
    plan_qty: int


class BatchResponse(BaseModel):
    batch_id: str
    batch_no: str
    message: str


class BatchUpdate(BaseModel):
    actual_qty: int
    reject_qty: int
    qc_status: Literal["PASS", "FAIL", "REWORK", "HOLD"]


class AgentRequest(BaseModel):
    pertanyaan: str
    role: str = "operator"  # deprecated — role sekarang diambil dari JWT



# ENDPOINT


@app.get("/")
async def root():
    return {"message": "Hello World"}


#readiness probe yang dipakai healthcheck docker-compose.
# Tanpa auth (probe internal container).
@app.get("/health")
def health():
    try:
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
            cur.close()
        finally:
            conn.close()
        return {"status": "ok", "database": "ok"}
    except Exception as e:
        logger.error(f"Healthcheck gagal: {e}")
        raise HTTPException(status_code=503, detail="database belum siap")


@app.post("/login")
async def login(data: LoginRequest, request: Request):
    #  sliding window: 5/menit per IP
    client_ip = request.client.host
    check_rate_limit(f"ip:{client_ip}", limit=5, window=60)

    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT password_hash, role FROM users WHERE username = %s", (data.username,)
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(401, "Username/password salah")
        hash_db, role = row
        if not bcrypt.checkpw(data.password.encode(), hash_db.encode()):
            raise HTTPException(401, "Username/password salah")
        token = create_token(data.username, role)
        logger.info(f"Login sukses: {data.username} ({role}) dari {client_ip}")
        return {"access_token": token, "token_type": "bearer", "role": role}
    finally:
        conn.close()


@app.get("/batch/{batch_id}")
async def ambil_batch(batch_id: str, payload: dict = Depends(require_roles("operator", "manager", "admin"))):
    conn = db.get_connection()
    try:
        data = db.fetch_batch(conn, batch_id)
        if not data:
            raise HTTPException(404, "batch tidak di temukan")
        return {
            "batch_id": data[0],
            "batch_no": data[1],
            "product_code": data[2],
            "product_name": data[3],
            "shift": data[4],
            "manufacturing_line": data[5],
            "plan_qty": data[6],
            "actual_qty": data[7],
            "reject_qty": data[8],
            "qc_status": data[9],
        }
    finally:
        conn.close()


@app.get("/batches")
def get_batches(shift: str = None, line: int = None, payload: dict = Depends(require_roles("manager", "admin"))):
    return {"shift": shift, "line": line}


@app.get("/batches/db")
async def get_batch_from_db(page: int = Query(1, ge=1), limit: int = Query(10, ge=1, le=100), payload: dict = Depends(require_roles("manager", "admin"))):
    conn = db.get_connection()
    try:
        offset = (page - 1) * limit
        data = db.fetch_all_batches(conn, limit, offset)
        total = db.count_batch(conn)
        return {"total": total, "page": page, "limit": limit, "batches": data}
    finally:
        conn.close()


@app.get("/rejects/db")
async def get_reject_from_db(payload: dict = Depends(require_roles("manager", "admin"))):
    conn = db.get_connection()
    try:
        data = db.fetch_reject_details(conn)
        return {"total": len(data), "reject": data}
    finally:
        conn.close()


@app.get("/problematic/db")
async def get_problematic_from_db(threshold: int = 19, payload: dict = Depends(require_roles("manager", "admin"))):
    conn = db.get_connection()
    try:
        data = db.fetch_problematic_batches(conn, threshold)
        return {"total": len(data), "problematic": data}
    finally:
        conn.close()


@app.get("/kpi")
async def get_kpi_from_analisis(payload: dict = Depends(require_roles("manager", "admin"))):
    conn = db.get_connection()
    try:
        data = db.fetch_all_batches(conn)
        kpi, _ = analisis.hitung_kpi(data)
        return kpi
    finally:
        conn.close()


@app.post("/analyze")
async def get_analyze_from_analisis(request: Request, api_key: str = Depends(verify_api_key)):
    # [DAY 343] deklarasi di LUAR try -> aman dipakai di blok except
    client_ip = request.client.host
    waktu_mulai = time.time()

        # sliding window: 5/menit per IP
    check_rate_limit(f"ip:{client_ip}", limit=5, window=60)

    conn = db.get_connection()
    try:
        logger.info(f"Request dari {client_ip} - mulai")

        analisis_result, decision, kpi = main.jalankan_analisis(conn)
        id_baru = db.insert_analysis_log(
            conn, analisis_result.kesimpulan, decision.status.value, kpi
        )
        durasi = time.time() - waktu_mulai
        logger.info(f"Request dari {client_ip} selesai dalam {durasi:.2f} detik")

        return {
            "id": id_baru,
            "kesimpulan": analisis_result.kesimpulan,
            "status": decision.status.value,
            "kpi": kpi,
        }
    except HTTPException:
        raise
    except Exception as e:
        durasi = time.time() - waktu_mulai
        logger.error(f"Request dari {client_ip} - error setelah {durasi:.2f} detik: {e}")
        return {"status": "error", "message": str(e)}
    finally:
        conn.close()


@app.get("/analyze")
async def get_all_analysis_from_db(payload: dict = Depends(require_roles("manager", "admin"))):
    conn = db.get_connection()
    try:
        data = db.fetch_all_analysis(conn)
        if not data:
            return {"total": 0, "analyses": []}

        analyses = []
        for row in data:
            analyses.append({
                "id": row[0],
                "kesimpulan": row[1],
                "status": row[2],
                "kpi": row[3],
                "created_at": row[4],
            })

        return {"total": len(analyses), "analyses": analyses}
    finally:
        conn.close()


@app.get("/analyze/{analysis_id}")
async def get_fetch_analyze_from_db(analysis_id: int, payload: dict = Depends(require_roles("manager", "admin"))):
    conn = db.get_connection()
    try:
        data = db.fetch_analysis(conn, analysis_id)
        if not data:
            raise HTTPException(404, "data harus ada")
        return {
            "id": data[0],
            "kesimpulan": data[1],
            "status": data[2],
            "kpi": data[3],
            "created_at": data[4],
        }
    finally:
        conn.close()


@app.post("/input-batch", response_model=BatchResponse)
async def input_batch(data: BatchInput, api_key: str = Depends(verify_api_key)):
    if not data.batch_no.strip():
        raise HTTPException(status_code=400, detail="batch_no tidak boleh kosong")

    conn = db.get_connection()
    try:
        id_baru = db.insert_batch(
            conn,
            data.batch_no,
            data.product_code,
            data.product_name,
            data.shift,
            data.manufacturing_line,
            data.plan_qty,
        )

        if not id_baru:
            raise HTTPException(500, "Gagal menyimpan data ke database")

        return BatchResponse(
            batch_id=id_baru,
            batch_no=data.batch_no,
            message=f"Data tersimpan dengan ID {id_baru}",
        )
    finally:
        conn.close()


@app.get("/products/db")
async def get_produk_from_db(payload: dict = Depends(require_roles("operator", "manager", "admin"))):

    conn = db.get_connection()
    try:
        data = db.fetch_all_products(conn)

        if not data:
            return {"total": 0, "products": []}

        products = []
        for row in data:
            products.append({
                "produk_code": row[0],
                "produk_name": row[1],
                "category": row[2],
                "form": row[3],
                "strength": row[4],
                "unit": row[5],
                "manufacturing_line": row[6],
            })

        return {"total": len(products), "products": products}
    finally:
        conn.close()


@app.put("/batch/{batch_id}")
async def update_batch_endpoint(batch_id: str, data: BatchUpdate, api_key: str = Depends(verify_api_key)):
    conn = db.get_connection()
    try:
        hasil = db.update_batch(conn, batch_id, data.actual_qty, data.reject_qty, data.qc_status)

        if not hasil:
            raise HTTPException(404, "batch tidak di temukan")

        batch = db.fetch_batch(conn, batch_id)

        return {
            "batch_id": batch[0],
            "batch_no": batch[1],
            "product_code": batch[2],
            "product_name": batch[3],
            "shift": batch[4],
            "manufacturing_line": batch[5],
            "plan_qty": batch[6],
            "actual_qty": batch[7],
            "reject_qty": batch[8],
            "qc_status": batch[9],
        }
    finally:
        conn.close()


@app.delete("/batch/{batch_id}")
async def soft_delete_batch_from_db(batch_id: str, api_key: str = Depends(verify_api_key)):
    conn = db.get_connection()
    try:
        hasil = db.soft_delete_batch(conn, batch_id)
        if not hasil:
            raise HTTPException(404, "batch delete tidak di temukan")

        return {"message": f"batch {hasil} berhasil di hapus"}
    finally:
        conn.close()


@app.post("/agent/chat")
def chat_dengan_agent(data: AgentRequest, payload: dict = Depends(verify_jwt)):
    # 10/menit per user — LLM mahal
    check_rate_limit(f"user:{payload['username']}", limit=10, window=60)

    logger.info(f"User {payload['username']} bertanya: {data.pertanyaan}")
    try:
        
        hasil = jalankan_agent(
            data.pertanyaan,
            role=payload.get("role", "operator"),
            username=payload.get("username", "unknown"),
        )
        return {"hasil": hasil}
    except Exception as e:
        logger.error(f"Gagal memanggil agent: {str(e)}")
        raise HTTPException(500, f"Agent error: {e}")

@app.post("/analyze-image")
async def analyze_image(file: UploadFile = File(...), payload: dict = Depends(verify_jwt)):
    # 1. Cek Keamanan (RBAC): Hanya admin/manager yang boleh upload gambar
    if payload["role"] not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Akses ditolak. Hanya Admin/Manager yang bisa menganalisis gambar.")
    
    try:
        # 2. Baca File Gambar dari Request
        contents = await file.read()
        img = PIL.Image.open(io.BytesIO(contents))
        
        # 3. Siapkan Client Gemini & Kirim Gambar
        
        client = genai.Client(api_key=get_secret("GEMINI_API_KEY"))
        
        response = client.models.generate_content(
            model="gemini-3.5-flash", 
            contents=["Tolong analisis gambar mesin ini. Apakah ada cacat atau anomali? Jelaskan secara detail.", img]
        )
        hasil_ai = response.text
        
        # 4. Simpan Hasil ke Database
        conn = db.get_writer_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO vision_logs (nama_file, hasil_analisis) VALUES (%s, %s)",
                (file.filename, hasil_ai)
            )
            conn.commit()
            cur.close()
        except Exception as e:
            conn.rollback()
            logger.error(f"Gagal simpan log vision ke DB: {e}")
            
        finally:
            conn.close()

        # 5. Return Hasil ke Streamlit
        logger.info(f"Berhasil analisis gambar: {file.filename} oleh {payload['username']}")
        return {
            "status": "sukses",
            "pesan": f"Gambar {file.filename} berhasil dianalisis.",
            "hasil_ai": hasil_ai
        }

    except Exception as e:
        logger.error(f"Error di analyze_image: {e}")
        raise HTTPException(status_code=500, detail=f"Gagal memproses gambar: {e}")


@app.post("/detect-objects")
async def detect_objects(file: UploadFile = File(...), payload: dict = Depends(verify_jwt)):
    try:
        # 1. Baca file yang dikirim Streamlit (bentuknya bytes)
        contents = await file.read()
        
        # 2. Ubah bytes jadi Numpy Array
        nparr = np.frombuffer(contents, np.uint8)
        
        # 3. OpenCV baca gambar dari Numpy Array
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        
        if img is None:
            raise HTTPException(400, "Format gambar tidak valid")

        # 4. LOGIKA OPENCV 
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(blur, 50, 150)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        jumlah_objek = 0
        for contour in contours:
            if cv2.contourArea(contour) > 100:
                x, y, w, h = cv2.boundingRect(contour)
                cv2.rectangle(img, (x, y), (x+w, y+h), (0, 255, 0), 2)
                jumlah_objek += 1

                #  Simpan gambar dengan UUID — anti race condition + privacy leak
        _, buf = cv2.imencode('.jpg', img)
        image_id = save_image_secure(
            buf.tobytes(), '.jpg', 'detect-objects',
            payload['username'], file.filename
        )

        # 6. Return hasil ke Streamlit
        logger.info(f"Deteksi objek selesai: {jumlah_objek} objek oleh {payload['username']}")
        return {
            "status": "sukses",
            "jumlah_objek": jumlah_objek,
            "image_id": image_id
        }

    except Exception as e:
        logger.error(f"Error detect_objects: {e}")
        raise HTTPException(500, f"Gagal deteksi: {e}")


@app.post("/detect-defect")
async def detect_defect(file: UploadFile = File(...), payload: dict = Depends(verify_jwt)):
    # 20/menit per user
    check_rate_limit(f"user:{payload['username']}", limit=20, window=60)

    try:
        # 1. Baca file gambar
        contents = await file.read()
        
        # 2. Ubah Bytes jadi Numpy Array & Baca pakai OpenCV
        nparr = np.frombuffer(contents, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

        if img is None:
            raise HTTPException(400, "Format gambar tidak valid")

        # 3. LOAD MODEL KUSTOM (Bukan yolov8n.pt lagi, tapi model_pabrik.pt)
        model = YOLO('models/model_pabrik.pt')
        
        # 4. JALANKAN DETEKSI
        results = model(img)

        # 5. LOGIKA SOP PABRIK (BUSINESS LOGIC)
        # Hitung berapa objek yang terdeteksi YOLO
        jumlah_terdeteksi = len(results[0].boxes)
        
        if jumlah_terdeteksi > 0:
            kesimpulan = f" CACAT TERDETEKSI! Ada {jumlah_terdeteksi} anomali."
        else:
            kesimpulan = " PRODUK BAGUS. Tidak ada anomali."

        
                #  Simpan gambar dengan UUID — anti race condition + privacy leak
        annotated_img = results[0].plot()          # numpy array (BGR)
        _, buf = cv2.imencode('.jpg', annotated_img)
        image_id = save_image_secure(
            buf.tobytes(), '.jpg', 'detect-defect',
            payload['username'], file.filename
        )

        # 7. Return ke Streamlit
        return {
            "status": "sukses",
            "kesimpulan": kesimpulan,
            "jumlah_terdeteksi": jumlah_terdeteksi,
            "image_id": image_id
        }

    except Exception as e:
        logger.error(f"Error detect defect: {e}")
        raise HTTPException(500, f"Gagal deteksi cacat: {e}")


@app.post("/detect-anomaly")
async def detect_anomaly(file: UploadFile = File(...), payload: dict = Depends(verify_jwt)):
    # 20/menit per user
    check_rate_limit(f"user:{payload['username']}", limit=20, window=60)

    try:
        if ANOMALY_MODEL is None:
            raise HTTPException(500, "Model anomaly tidak tersedia")

        # 1. Baca file gambar
        contents = await file.read()

        # 2. Convert ke grayscale 128x128 — sama seperti training
        img = PIL.Image.open(io.BytesIO(contents)).convert('L').resize((ANOMALY_IMG_SIZE, ANOMALY_IMG_SIZE))
        img_array = np.array(img, dtype=np.float32) / 255.0

        # 3. Tensor shape (1, 1, 128, 128)
        tensor = torch.tensor(img_array).unsqueeze(0).unsqueeze(0)

        # 4. Forward pass
        with torch.no_grad():
            reconstructed = ANOMALY_MODEL(tensor)

        # 5. Hitung error rekonstruksi
        error = ((reconstructed - tensor) ** 2).mean().item()
               #  3-tier classification
        if error < ANOMALY_THRESHOLD_NORMAL:
            label = "NORMAL"
            confidence = "tinggi"
            kesimpulan = f"✅ NORMAL (error={error:.5f} < {ANOMALY_THRESHOLD_NORMAL:.5f})"
        elif error < ANOMALY_THRESHOLD_CACAT:
            label = "REVIEW"
            confidence = "sedang"
            kesimpulan = f"⚠️ REVIEW — perlu cek manual (error={error:.5f} di zona {ANOMALY_THRESHOLD_NORMAL:.5f}–{ANOMALY_THRESHOLD_CACAT:.5f})"
        else:
            label = "CACAT"
            confidence = "tinggi"
            kesimpulan = f"⚠️ CACAT terdeteksi (error={error:.5f} > {ANOMALY_THRESHOLD_CACAT:.5f})"

        logger.info(f"[ANOMALY] User {payload['username']} — error={error:.5f}, label={label}")

        return {
            "status": "sukses",
            "kesimpulan": kesimpulan,
            "error": round(error, 5),
            "threshold_normal": round(ANOMALY_THRESHOLD_NORMAL, 5),
            "threshold_cacat": round(ANOMALY_THRESHOLD_CACAT, 5),
            "label": label,
            "confidence": confidence,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error detect_anomaly: {e}")
        raise HTTPException(500, f"Gagal deteksi anomali: {e}")
@app.post("/detect-hybrid")
async def detect_hybrid(file: UploadFile = File(...), payload: dict = Depends(verify_jwt)):
    #  20/menit per user
    check_rate_limit(f"user:{payload['username']}", limit=20, window=60)

    try:
        if ANOMALY_MODEL is None:
            raise HTTPException(500, "Model anomaly tidak tersedia")

        # 1. Baca file
        contents = await file.read()

        # 2. YOLO detection
        nparr = np.frombuffer(contents, np.uint8)
        img_cv2 = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img_cv2 is None:
            raise HTTPException(400, "Format gambar tidak valid")

        yolo_model = YOLO('models/model_pabrik.pt')
        yolo_results = yolo_model(img_cv2)
        yolo_count = len(yolo_results[0].boxes)

        # 3. Autoencoder detection
        img_pil = PIL.Image.open(io.BytesIO(contents)).convert('L').resize((ANOMALY_IMG_SIZE, ANOMALY_IMG_SIZE))
        img_array = np.array(img_pil, dtype=np.float32) / 255.0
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
 
        yolo_says_defect = yolo_count > 0

        # Konsensus 3-tier
        if yolo_says_defect and ae_label == "CACAT":
            status = "CACAT_CONFIRMED"
            confidence = "tinggi"
            kesimpulan = f" CACAT TERKONFIRMASI — YOLO: {yolo_count} cacat, Autoencoder: CACAT (error {anomaly_error:.5f})"
        elif not yolo_says_defect and ae_label == "NORMAL":
            status = "BAGUS_CONFIRMED"
            confidence = "tinggi"
            kesimpulan = "PRODUK BAGUS — YOLO & Autoencoder sepakat normal"
        elif yolo_says_defect and ae_label == "NORMAL":
            status = "NEED_REVIEW_YOLO_ONLY"
            confidence = "sedang"
            kesimpulan = f" PERLU REVIEW — YOLO: {yolo_count} cacat, tapi Autoencoder: NORMAL"
        elif not yolo_says_defect and ae_label == "CACAT":
            status = "NEED_REVIEW_ANOMALY_ONLY"
            confidence = "sedang"
            kesimpulan = f"PERLU REVIEW — Autoencoder: CACAT (error {anomaly_error:.5f}), tapi YOLO: normal"
        else:
            status = "NEED_REVIEW"
            confidence = "sedang"
            kesimpulan = f" PERLU REVIEW — YOLO: {yolo_count} cacat, Autoencoder: {ae_label} (error {anomaly_error:.5f})"

        logger.info(f"[HYBRID] User {payload['username']} — yolo={yolo_count}, anomaly_error={anomaly_error:.5f}, status={status}")

               #  Simpan gambar bounding box sendiri — fix bug hardcoded
        image_id = None
        if yolo_says_defect:
            annotated_img = yolo_results[0].plot()   # numpy array (BGR)
            _, buf = cv2.imencode('.jpg', annotated_img)
            image_id = save_image_secure(
                buf.tobytes(), '.jpg', 'detect-hybrid',
                payload['username'], file.filename
            )
        return {
            "status": status,
            "kesimpulan": kesimpulan,
            "confidence": confidence,
            "yolo": {
                "jumlah_terdeteksi": yolo_count,
                "says_defect": yolo_says_defect,
            },
            "autoencoder": {
            "error": round(anomaly_error, 5),
            "threshold_normal": round(ANOMALY_THRESHOLD_NORMAL, 5),
            "threshold_cacat": round(ANOMALY_THRESHOLD_CACAT, 5),
            "label": ae_label,
            },
            "image_id": image_id,
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error detect_hybrid: {e}")
        raise HTTPException(500, f"Gagal hybrid detection: {e}")

@app.post("/detect-video")
async def detect_video(file: UploadFile = File(...), payload: dict = Depends(verify_jwt)):

    #  3/menit per user — video paling mahal
    check_rate_limit(f"user:{payload['username']}", limit=3, window=60)

    temp_path = None
    try:
        if ANOMALY_MODEL is None:
            raise HTTPException(500, "Model anomaly tidak tersedia")

        contents = await file.read()
        temp_path = f"temp_video_{int(time.time())}.mp4"
        with open(temp_path, 'wb') as f:
            f.write(contents)

        cap = cv2.VideoCapture(temp_path)
        if not cap.isOpened():
            raise HTTPException(400, "Format video tidak valid")

        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration_sec = total_frames / fps if fps > 0 else 0

        sample_interval = max(1, int(fps))
        yolo_model = YOLO('models/model_pabrik.pt')
        #tracking: track_id -> info objek unik
        tracks = {}

        best_frame = None
        best_count = 0
        best_frame_idx = -1
        results = []
        frame_idx = 0
        sampled = 0

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            if frame_idx % sample_interval == 0:
                # YOLO
                #YOLO tracking — persist=True biar ID konsisten antar frame
                yolo_results = yolo_model.track(frame, persist=True, verbose=False)
                boxes = yolo_results[0].boxes
                track_ids = [int(tid) for tid in boxes.id.tolist()] if boxes.id is not None else []
                confidences = boxes.conf.tolist() if boxes.id is not None else[]
                yolo_count = len(boxes)

                  # Simpan frame terbaik — objek terbanyak
                if yolo_count > best_count:
                    best_count = yolo_count
                    best_frame = frame.copy()
                    best_frame_idx = frame_idx
                            # Autoencoder
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                gray = cv2.resize(gray, (ANOMALY_IMG_SIZE, ANOMALY_IMG_SIZE))
                img_array = gray.astype(np.float32) / 255.0
                tensor = torch.tensor(img_array).unsqueeze(0).unsqueeze(0)

                with torch.no_grad():
                    reconstructed = ANOMALY_MODEL(tensor)
                anomaly_error = ((reconstructed - tensor) ** 2).mean().item()

                # 3-tier classification
                if anomaly_error < ANOMALY_THRESHOLD_NORMAL:
                    ae_label = "NORMAL"
                elif anomaly_error < ANOMALY_THRESHOLD_CACAT:
                    ae_label = "REVIEW"
                else:
                    ae_label = "CACAT"

                yolo_says = yolo_count > 0

                                # Konsensus 3-tier
                if yolo_says and ae_label == "CACAT":
                    status = "CACAT_CONFIRMED"
                elif not yolo_says and ae_label == "NORMAL":
                    status = "BAGUS_CONFIRMED"
                else:
                    status = "NEED_REVIEW"

                #  Record track status untuk objek unik
                for i, tid in enumerate(track_ids):
                    if tid not in tracks:
                        tracks[tid] = {"frames": [], "ever_defect": False, "confidences": []}
                    tracks[tid]["frames"].append(frame_idx)
                    tracks[tid]["confidences"].append(round(float(confidences[i]), 3))
                    if status == "CACAT_CONFIRMED":
                        tracks[tid]["ever_defect"] = True

                results.append({
                    "frame": frame_idx,
                    "timestamp_sec": round(frame_idx / fps, 2),
                    "yolo_count": yolo_count,
                    "track_ids": track_ids,
                    "confidences": [round(c, 3) for c in confidences],
                    "anomaly_error": round(anomaly_error, 5),
                    "ae_label": ae_label,
                    "status": status,
                })
                sampled += 1

            frame_idx += 1
        cap.release()

        # Gambar bounding box + track_id + confidence di best frame
        best_image_id = None
        if best_frame is not None and best_count > 0:
            annotated = best_frame.copy()
            r = yolo_model.track(best_frame, persist=False, verbose=False)
            boxes = r[0].boxes
            if boxes.id is not None:
                ids = boxes.id.tolist()
                confs = boxes.conf.tolist()
                for box, tid, conf in zip(boxes.xyxy.tolist(), ids, confs):
                    x1, y1, x2, y2 = map(int, box[:4])
                    cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)
                    label = f"ID #{int(tid)} conf {conf:.2f}"
                    cv2.putText(annotated, label, (x1, max(y1 - 8, 10)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
            _, buf = cv2.imencode('.jpg', annotated)
            best_image_id = save_image_secure(
                buf.tobytes(), '.jpg', 'detect-video',
                payload['username'], file.filename
            )

        defect_frames = sum(1 for r in results if r["status"] == "CACAT_CONFIRMED")

        bagus_frames = sum(1 for r in results if r["status"] == "BAGUS_CONFIRMED")
        review_frames = sampled - defect_frames - bagus_frames

        unique_objects = len(tracks)
        unique_defect_objects = sum(1 for t in tracks.values() if t["ever_defect"])

       #  Track summary — statistik per objek unik
        track_summary = []
        for tid, info in sorted(tracks.items()):
            frames = info["frames"]
            confs = info.get("confidences", [])
            if not frames:
                continue
            track_summary.append({
                "track_id": tid,
                "frames_seen": len(frames),
                "first_frame": frames[0],
                "last_frame": frames[-1],
                "duration_sec": round((frames[-1] - frames[0]) / fps, 2) if fps > 0 else 0,
                "avg_confidence": round(sum(confs) / len(confs), 3) if confs else 0,
                "min_confidence": round(min(confs), 3) if confs else 0,
                "ever_defect": info["ever_defect"],
            })

        kesimpulan = (
            f"📹 {duration_sec:.1f}s video, {sampled} frame dianalisis — "
            f"CACAT: {defect_frames} frame ({unique_defect_objects} objek unik), "
            f"BAGUS: {bagus_frames}, REVIEW: {review_frames}"
        )

        logger.info(f"[VIDEO] User {payload['username']} — {sampled} frame, defect={defect_frames}")

        return {
            "status": "sukses",
            "kesimpulan": kesimpulan,
            "video_info": {
                "duration_sec": round(duration_sec, 1),
                "total_frames": total_frames,
                "fps": round(fps, 1),
                "sampled_frames": sampled,
            },
            "summary": {
                "cacat_confirmed": defect_frames,
                "bagus_confirmed": bagus_frames,
                "need_review": review_frames,
                "defect_percentage": round(defect_frames / sampled * 100, 1) if sampled > 0 else 0,
                "unique_objects": unique_objects,
                "unique_defect_objects": unique_defect_objects,
                },
                "track_summary": track_summary,
                "image_id": best_image_id,
                "thresholds": {
                "normal": round(ANOMALY_THRESHOLD_NORMAL, 5),
                "cacat": round(ANOMALY_THRESHOLD_CACAT, 5),
                },
            "frames": results[:50],
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error detect_video: {e}")
        raise HTTPException(500, f"Gagal deteksi video: {e}")
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass





#  ALERT CONFIG ENDPOINTS
class AlertConfig(BaseModel):
    enabled: bool = False
    cooldown_seconds: int = 60


@app.post("/alert/config")
async def set_alert_config(data: AlertConfig, payload: dict = Depends(require_roles("admin", "manager"))):
    
    _alert_config["enabled"] = data.enabled
    _alert_config["cooldown_seconds"] = data.cooldown_seconds

    # Persist ke DB
    try:
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO alert_config (id, enabled, cooldown_seconds, updated_at)
                VALUES (1, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (id) DO UPDATE
                SET enabled = EXCLUDED.enabled,
                    cooldown_seconds = EXCLUDED.cooldown_seconds,
                    updated_at = CURRENT_TIMESTAMP
            """, (data.enabled, data.cooldown_seconds))
            conn.commit()
            logger.info(f"[ALERT] Config persisted to DB — enabled={data.enabled}, cooldown={data.cooldown_seconds}s")
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"[ALERT] Gagal persist config to DB: {e}")

    return {
        "status": "ok",
        "config": {
            "enabled": data.enabled,
            "cooldown_seconds": data.cooldown_seconds,
        },
    }




@app.get("/alert/config")
async def get_alert_config(payload: dict = Depends(verify_jwt)):

    enabled = _alert_config["enabled"]
    cooldown = _alert_config["cooldown_seconds"]

    try:
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT enabled, cooldown_seconds FROM alert_config WHERE id = 1")
            row = cur.fetchone()
            if row:
                enabled = bool(row[0])
                cooldown = int(row[1])
                _alert_config["enabled"] = enabled
                _alert_config["cooldown_seconds"] = cooldown
        finally:
            conn.close()
    except Exception as e:
        logger.warning(f"[ALERT] Gagal read config from DB: {e}")

    telegram_configured = bool(
        _alert_config["telegram_bot_token"] or os.getenv("TELEGRAM_BOT_TOKEN")
    )
    return {
        "enabled": enabled,
        "cooldown_seconds": cooldown,
        "telegram_configured": telegram_configured,
    }