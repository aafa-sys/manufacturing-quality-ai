MANUFACTURING QUALITY AI

Sistem analisis kualitas produksi otomatis untuk industri manufaktur. Menggabungkan AI Agent (Gemini), PostgreSQL, Decision Layer, dan Computer Vision (YOLO + Autoencoder) untuk deteksi cacat real-time. Dilengkapi arsitektur 10 container Docker, FastAPI REST API, MQTT/OPC UA integration, dan dashboard live dengan Plotly.


DESKRIPSI

Sistem ini membantu tim Quality Control (QC) menganalisis data produksi secara otomatis. Dapat diakses melalui UI interaktif (Streamlit) di mana AI Agent akan:

- Membaca data batch produksi dari PostgreSQL
- Memproses bahasa natural dari user (Natural Language Processing)
- Memanggil tools (fungsi Python) untuk mengambil data spesifik (Batch, KPI, Reject)
- Memvalidasi parameter dan memfilter akses berdasarkan Role (Operator/Manager/Admin)
- Meminta konfirmasi (HITL) sebelum mengeksekusi tindakan berbahaya
- Menghasilkan laporan dan analisis


FITUR UTAMA

- Agentic AI (Tool Calling), AI tidak hanya menjawab tapi bisa mengeksekusi query ke database secara mandiri via tool
- Dockerized Architecture, seluruh sistem berjalan dalam container menggunakan Docker Compose (10 container)
- Human-in-the-Loop (HITL), pengaman ganda untuk mencegah AI menghapus data tanpa izin
- Dynamic Tool Allowlist, pembatasan akses level kode (RBAC) berdasarkan role user
- Data Persistence, Docker Volumes agar data PostgreSQL aman saat container restart
- Analisis 100 batch produksi secara otomatis
- Decision layer deterministik, CRITICAL / WARNING / GOOD
- 29 unit test, lulus semua
- Cost tracking, estimasi biaya per panggilan AI
- Structured logging (JSON) dengan rotasi file


- Telegram Notification — real-time alert saat CACAT terdeteksi
- Cooldown 60 detik — anti spam, per kamera
- Configurable — enable/disable via /alert/config
- HTML formatting — bold, code — readable di HP
- Verified — notif masuk Telegram HP


- Multi-Stream API — /stream/start dengan camera_id
- State per kamera — _stream_states dict — isolasi penuh
- Streamlit Tabs — tab per kamera — chart + summary per kamera
- /stream/cameras — list semua kamera + status + FPS


FITUR COMPUTER VISION

- YOLO v2 Defect Detection, mAP 0.79, mendeteksi area cacat
- Autoencoder Anomaly Detection, belajar dari data good only, deteksi anomali halus
- Hybrid Detection, konsensus YOLO + Autoencoder (lebih akurat)
- 3-Tier Classification, NORMAL / REVIEW / CACAT (threshold 0.01768 / 0.02968)
- Object Tracking, track ID lintas frame, confidence scoring
- Real-Time RTSP Streaming, MediaMTX + FFmpeg + OpenCV, processing 2 sampai 3 FPS
- Live Dashboard (Plotly), chart FPS + detections, color coding per tier, summary card, pulsing LIVE badge


FITUR INDUSTRIAL INTEGRATION

- MQTT, Mosquitto broker + gateway worker
- OPC UA, asyncua worker
- Modbus, pymodbus worker
- RTSP, MediaMTX server + FFmpeg stream publisher


FITUR SECURITY

- JWT Authentication, token-based auth (expiry, refresh)
- RBAC, role-based access (admin / manager / operator)
- HTTPS/TLS, Nginx reverse proxy
- Rate Limiting, sliding window, 6 endpoint
- Structured JSON Logging, dengan rotasi file
- Least Privilege DB, user DB terbatas
- Docker Secrets, kredensial tidak di-hardcode


TEKNOLOGI

Backend dan AI:
- Python 3.11
- FastAPI + Uvicorn
- Google Gemini API (SDK google-genai)
- YOLO (Ultralytics), PyTorch, OpenCV
- Autoencoder (PyTorch)
- Plotly (charts), Streamlit (UI)

Data:
- PostgreSQL
- Pydantic, psycopg2
- Docker Volumes (persistence)

Industrial:
- MQTT (Mosquitto, paho-mqtt)
- OPC UA (asyncua)
- Modbus (pymodbus)
- RTSP (MediaMTX, FFmpeg)

Security:
- JWT (PyJWT), bcrypt
- Nginx (HTTPS/TLS)
- Docker Secrets

Infrastructure:
- Docker dan Docker Compose (10 container)
- Structured JSON logging
- Rate limiting (sliding window)


CARA MENJALANKAN

Prasyarat: Docker Desktop harus terinstal dan berjalan.

1. Clone repositori
git clone https://github.com/aafa-sys/manufacturing-quality-ai.git
cd manufacturing-quality-ai

2. Buat file .env di root folder (pastikan di .gitignore)

env
# Database
DB_HOST=db
DB_PORT=5432
DB_NAME=manufacturing_ai_system
DB_USER=postgres
DB_PASSWORD=your_password

# Database agents (least privilege)
AGENT_DB_USER=agent_reader
AGENT_DB_PASSWORD=your_agent_password
AGENT_WRITER_USER=agent_writer
AGENT_WRITER_PASSWORD=your_writer_password

# AI
GEMINI_API_KEY=your_gemini_key

# Security
JWT_SECRET=your_random_secret_48_bytes
JWT_EXPIRE_HOURS=24
API_KEY=your_internal_api_key

# Alert 
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id

3. Nyalakan sistem dengan Docker
docker compose up -d

4. Akses Web UI
https://localhost           # via Nginx HTTPS (self-signed cert — klik Advanced → Proceed)
https://localhost/api/docs  # Swagger API docs

# Optional — direct access (bypass Nginx):
# http://127.0.0.1:8501     # Streamlit
# http://127.0.0.1:8000     # FastAPI

5. Opsional, script Python murni di lokal (legacy)
python pipeline.py


STRUKTUR FOLDER

agent/
  agent.py (orkestrator utama LLM dan Tool Calling)
  tools.py (daftar fungsi yang bisa dipanggil AI)
  prompts.py (system prompt dan guardrails)

app.py (Web UI Streamlit)
api.py (FastAPI REST API)
Dockerfile (konfigurasi container)
docker-compose.yml (orkestrasi 10 container)

db.py (konfigurasi database)
config.py (konfigurasi aplikasi)
models.py (model database)

main.py (entry point)
pipeline.py (script analisis legacy)
analisis.py (script analisis legacy)

test_*.py (kumpulan unit test, 29 test)


ROADMAP

Sudah selesai:

Data dan AI Agent:
- Integrasi PostgreSQL + Gemini AI
- AI Agent (Tool Calling, Memory, Guardrails)
- Decision layer (CRITICAL/WARNING/GOOD)
- PDF report QC dan Structured logging
- 29 unit test lulus semua
- Cost tracking

Computer Vision:
- YOLO v2 defect detection (mAP 0.79)
- Autoencoder anomaly detection (3-tier)
- Hybrid detection (YOLO + AE consensus)
- Object tracking dan statistics
- Real-time RTSP streaming

Backend dan Deployment:
- FastAPI REST API
- Streamlit Web UI (5 tab)
- Docker Compose, 10 container
- Nginx HTTPS/TLS
- Rate limiting + JWT + RBAC

Industrial Integration:
- MQTT (Mosquitto)
- OPC UA (asyncua)
- Modbus (pymodbus)
- RTSP (MediaMTX + FFmpeg)

Dashboard:
- Plotly live charts (FPS dan detections)
- Color coding per tier (hijau, kuning, merah)
- Summary card (total frame, total cacat, distribusi tier)
- Pulsing LIVE badge

- Multi-camera streaming (/stream/cameras, tabs per kamera
- Alert Telegram ( notif CACAT + cooldown 60 detik

next:
- Enterprise ERP/MES integration
- GPU acceleration (real-time 15-30 FPS)
- Model deployment pipeline (CI/CD)
- Persist alert config ke databas


AUTHOR

Ahmad Mustofa
GitHub: https://github.com/aafa-sys
Email: admust08@gmail.com
