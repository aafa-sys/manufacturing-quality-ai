import streamlit as st
import requests
import io
import base64
import plotly.graph_objects as go

# css untuk pulshing live badge
PULSING_CSS = """
<style>
@keyframes pulse {
    0%   { opacity: 1; }
    50%  { opacity: 0.3; }
    100% { opacity: 1; }
}
.live-badge {
    display: inline-block;
    color: #EF553B;
    font-weight: bold;
    padding: 4px 12px;
    border-radius: 6px;
    background: rgba(239, 85, 59, 0.15);
    border: 1px solid #EF553B;
    animation: pulse 1.2s ease-in-out infinite;
}
</style>
"""


def fetch_image(image_id: str):
    """
     Fetch gambar dari API via image_id — dengan JWT.
    Return bytes gambar kalau sukses, None kalau gagal.
    """
    try:
        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
        res = requests.get(
            f"http://api:8000/images/{image_id}",
            headers=headers,
            timeout=30,
        )
        if res.status_code == 200:
            return res.content
        st.error(f"Gagal ambil gambar: {res.status_code} — {res.text}")
        return None
    except Exception as e:
        st.error(f"Error koneksi fetch gambar: {e}")
        return None
# Setup halaman web
st.set_page_config(page_title="Manufacturing AI", page_icon="🏭", layout="wide")

# --- CUSTOM CSS ---
st.markdown("""
<style>
    .stApp { background-color: #0E1117; color: #FAFAFA; }
    .stChatMessage { background-color: #1E2530; border-radius: 10px; padding: 15px; margin-bottom: 10px; border: 1px solid #30363D;}
    h1 { color: #4CAF50; font-family: 'Segoe UI', sans-serif; font-weight: 700; }
    [data-testid="stSidebar"] { background-color: #161B22; border-right: 1px solid #30363D; }
</style>
""", unsafe_allow_html=True)

# Sidebar Kiri
with st.sidebar:
    st.title("🏭 Manufacturing AI")
    st.write("---")
    
    if "token" not in st.session_state:
        st.subheader("Login Akses")
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        
        if st.button("Login"):
            res = requests.post("http://api:8000/login", json={"username": username, "password": password})
            if res.status_code == 200:
                data = res.json()
                st.session_state["token"] = data["access_token"]
                st.session_state["role"] = data["role"]
                st.success(f"Login Berhasil sebagai {data['role'].upper()}")
                st.rerun()
            else:
                st.error("Username atau password salah!")
    else:
        st.success(f"System Online ")
        st.write(f" **Role:** {st.session_state['role'].capitalize()}")
        if st.button("Logout"):
            del st.session_state["token"]
            del st.session_state["role"]
            st.rerun()

# Judul Utama
st.title("AI Asisten Produksi")
st.write("Tanyakan data produksi atau unggah gambar mesin untuk dianalisis.")

# Cek Login
if "token" not in st.session_state:
    st.warning("Silakan login terlebih dahulu di sidebar kiri.")
else:
    # 4 TAB
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "💬 Chat AI (Database)",
        "📸 Vision AI (Gambar)",
        "🔍 Anomaly Detection",
        "📹 Video Detection",
        "Live Stream"
    ])

    # ==========================================
    # TAB 1: CHAT AI
    # ==========================================
    with tab1:
        if "messages" not in st.session_state:
            st.session_state.messages = []

        for message in st.session_state.messages:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

        if prompt := st.chat_input("Contoh: cek batch BT26G001 dong"):
            st.session_state.messages.append({"role": "user", "content": prompt})
            with st.chat_message("user"):
                st.markdown(prompt)

            with st.chat_message("assistant"):
                with st.spinner("Menganalisis database..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        res = requests.post("http://api:8000/agent/chat", json={"pertanyaan": prompt}, headers=headers)

                        if res.status_code == 200:
                            jawaban = res.json()["hasil"]
                            st.markdown(jawaban)
                        else:
                            st.error(f"API Error: {res.text}")
                            jawaban = "Error."
                    except Exception as e:
                        st.error(f"Error: {e}")
                        jawaban = "Error."
            st.session_state.messages.append({"role": "assistant", "content": jawaban})

    # ==========================================
    # TAB 2: VISION AI
    # ==========================================
    with tab2:
        st.subheader("Analisis Cacat Mesin / Produk")
        st.write("Upload gambar (JPG/PNG) dan biarkan AI menganalisisnya.")

        uploaded_file = st.file_uploader("Pilih Gambar", type=["jpg", "jpeg", "png"])

        if uploaded_file is not None:
            st.image(uploaded_file, caption="Gambar yang di-upload", use_container_width=True)

            # TOMBOL 1: Gemini
            if st.button("Analisis Gambar Ini"):
                with st.spinner("Mengirim gambar ke Gemini..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        res = requests.post("http://api:8000/analyze-image", files=files, headers=headers)

                        if res.status_code == 200:
                            hasil = res.json()["hasil_ai"]
                            st.success("Analisis Selesai!")
                            st.info(hasil)
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

            # TOMBOL 2: OpenCV
            if st.button("Deteksi Objek (OpenCV)"):
                with st.spinner("Memproses gambar dengan OpenCV..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        res = requests.post("http://api:8000/detect-objects", files=files, headers=headers)

                        if res.status_code == 200:
                            data = res.json()
                            st.success(f"Berhasil! Menemukan {data['jumlah_objek']} objek.")
                            img_bytes = fetch_image(data['image_id'])
                            if img_bytes:
                                st.image(img_bytes, caption="Kotak Hijau = Objek", use_container_width=True)
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

            # TOMBOL 3: YOLO Custom
            if st.button("Deteksi Cacat (YOLO Custom)"):
                with st.spinner("Menjalankan model YOLO kustom..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        res = requests.post("http://api:8000/detect-defect", files=files, headers=headers)

                        if res.status_code == 200:
                            data = res.json()
                            st.warning(data['kesimpulan'])
                            st.write(f"Jumlah Objek Terdeteksi: **{data['jumlah_terdeteksi']}**")
                            img_bytes = fetch_image(data['image_id'])
                            if img_bytes:
                                st.image(img_bytes, caption="Hasil Deteksi YOLO", use_container_width=True)
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

            # ==========================================
            # TOMBOL 4: HYBRID DETECTION — [DAY 364] 3-TIER
            # ==========================================
            st.markdown("---")
            st.subheader("🔀 Hybrid Detection (YOLO + Autoencoder)")
            st.write("Gabungan dua model — **kesimpulan lebih cerdas**.")

            if st.button("🔀 Hybrid Detection (YOLO + Autoencoder)"):
                with st.spinner("Menjalankan YOLO + Autoencoder..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        res = requests.post("http://api:8000/detect-hybrid", files=files, headers=headers)

                        if res.status_code == 200:
                            data = res.json()
                            status = data["status"]

                            # Warna berdasarkan status
                            if status == "CACAT_CONFIRMED":
                                st.error(f"⚠️ **{data['kesimpulan']}**")
                            elif status == "BAGUS_CONFIRMED":
                                st.success(f"✅ **{data['kesimpulan']}**")
                            else:
                                st.warning(f"⚠️ **{data['kesimpulan']}**")

                            # 4 kolom — YOLO, AE Error, AE Label, Confidence
                            col1, col2, col3, col4 = st.columns(4)
                            col1.metric("YOLO", f"{data['yolo']['jumlah_terdeteksi']} cacat")
                            col2.metric("AE Error", f"{data['autoencoder']['error']:.5f}")
                            col3.metric("AE Label", data['autoencoder']['label'])
                            col4.metric("Confidence", data['confidence'].upper())

                            with st.expander("Detail"):
                                st.json(data)
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

    
    # TAB 3: ANOMALY DETECTION 
    
    with tab3:
        st.subheader("🔍 Anomaly Detection (Autoencoder)")
        st.write("Deteksi **apapun yang aneh** — tanpa perlu contoh cacat. Belajar dari foto normal.")

        uploaded_anom = st.file_uploader(
            "Upload foto untuk anomaly detection",
            type=["jpg", "jpeg", "png"],
            key="anom_upload"
        )

        if uploaded_anom is not None:
            st.image(uploaded_anom, caption="Foto yang di-upload", use_container_width=True)

            if st.button("Deteksi Anomali (Autoencoder)"):
                with st.spinner("Menganalisis..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_anom.name, uploaded_anom.getvalue(), uploaded_anom.type)}
                        res = requests.post("http://api:8000/detect-anomaly", files=files, headers=headers)

                        if res.status_code == 200:
                            data = res.json()
                            label = data["label"]

                            # Warna 3-tier
                            if label == "CACAT":
                                st.error(f"⚠️ **CACAT** — {data['kesimpulan']}")
                            elif label == "REVIEW":
                                st.warning(f"⚠️ **REVIEW** — {data['kesimpulan']}")
                            else:
                                st.success(f"✅ **NORMAL** — {data['kesimpulan']}")

                            col1, col2, col3 = st.columns(3)
                            col1.metric("Error", f"{data['error']:.5f}")
                            col2.metric("Threshold NORMAL", f"{data['threshold_normal']:.5f}")
                            col3.metric("Threshold CACAT", f"{data['threshold_cacat']:.5f}")
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

    # ==========================================
    # TAB 4: VIDEO DETECTION — [DAY 364] 3-TIER
    # ==========================================
    with tab4:
        st.subheader("📹 Video Detection (Hybrid)")
        st.write("Upload video pendek (MP4, ≤10 detik) — sistem analisis setiap 1 detik frame.")

        uploaded_video = st.file_uploader(
            "Upload video (MP4)",
            type=["mp4", "avi", "mov"],
            key="video_upload"
        )

        if uploaded_video is not None:
            st.video(uploaded_video)

            if st.button("📹 Analisis Video", key="btn_video"):
                with st.spinner("Memproses video — ekstrak frame + hybrid detection..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_video.name, uploaded_video.getvalue(), uploaded_video.type)}
                        res = requests.post("http://api:8000/detect-video", files=files, headers=headers, timeout=300)

                        if res.status_code == 200:
                            data = res.json()
                            st.success(f"**{data['kesimpulan']}**")

                            col1, col2, col3, col4, col5 = st.columns(5)
                            col1.metric("Durasi", f"{data['video_info']['duration_sec']}s")
                            col2.metric("Frame", data['video_info']['sampled_frames'])
                            col3.metric("CACAT", data['summary']['cacat_confirmed'])
                            col4.metric("REVIEW", data['summary']['need_review'])
                            col5.metric("% Cacat", f"{data['summary']['defect_percentage']}%")

                            #  Tracking — objek unik
                            st.markdown("**Tracking (objek unik):**")
                            col_u1, col_u2 = st.columns(2)
                            col_u1.metric("Objek Unik", data['summary'].get('unique_objects', 0))
                            col_u2.metric("Objek Cacat Unik", data['summary'].get('unique_defect_objects', 0))
                            if data.get('track_summary'):
                                st.subheader("Detail Objek Unik (Tracking)")
                                st.dataframe(data['track_summary'])
                            if data.get('image_id'):
                                st.subheader("Best Frame (Tracking)")
                                img_bytes = fetch_image(data['image_id'])
                                if img_bytes:
                                    st.image(io.BytesIO(img_bytes), use_container_width=True)
                            st.subheader("Detail per Frame")
                            frames_display = []
                            for f in data['frames']:
                                f_copy = dict(f)
                                if 'track_ids' in f_copy:
                                    f_copy['track_ids'] = ', '.join(map(str, f_copy['track_ids'])) or '-'
                                frames_display.append(f_copy)
                            st.dataframe(frames_display)
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

    
        # ==========================================
    # TAB 5: LIVE STREAM
    # ==========================================
    with tab5:
        st.subheader("Live Stream (Real-Time)")
        st.write("Stream video secara real-time — YOLO + Autoencoder.")

        if "stream_running" not in st.session_state:
            st.session_state["stream_running"] = False

        headers = {"Authorization": f"Bearer {st.session_state['token']}"}

                #  Input RTSP URL — untuk pitching
        video_source = st.text_input(
            "Video Source (RTSP URL atau file)",
            value="rtsp://mediamtx:8554/stream",
            key="video_source_input",
            help="File: test_defect.mp4 | RTSP: rtsp://user:pass@ip:554/stream"
        )

        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Start Stream", disabled=st.session_state["stream_running"]):
                try:
                    body = {"video_path": video_source}
                    res = requests.post(
                        "http://api:8000/stream/start",
                        json=body,
                        headers=headers,
                        timeout=30,
                    )
                    if res.status_code == 200:
                        st.session_state["stream_running"] = True
                        st.session_state["stream_history"] = {
                            "fps": [],
                            "detections": [],
                            "timestamps": [],
                            "anomaly_labels": [],
    }
                        st.rerun()
                    else:
                        st.error(f"Gagal start: {res.text}")
                except Exception as e:
                    st.error(f"Error start stream: {e}")
        with col_b:
            if st.button("Stop Stream", disabled=not st.session_state["stream_running"]):
                try:
                    res = requests.post(
                        "http://api:8000/stream/stop",
                        headers=headers,
                        timeout=30,
                    )
                    st.session_state["stream_running"] = False
                    st.rerun()
                except Exception as e:
                    st.error(f"Error stop stream: {e}")

                # Badge LIVE + timestamp
        if st.session_state["stream_running"]:
            from datetime import datetime
            st.markdown("---")
            col_live, col_time = st.columns([1, 3])
            st.markdown(PULSING_CSS, unsafe_allow_html=True)
            st.markdown(
                '<span class="live-badge">● LIVE — streaming</span>',
                unsafe_allow_html=True
)
        if st.session_state["stream_running"]:
            @st.fragment(run_every="1s")
            def live_view():
                from datetime import datetime
                try:
                    res = requests.get(
                        "http://api:8000/stream/frame",
                        headers={"Authorization": f"Bearer {st.session_state['token']}"},
                        timeout=10,
                    )
                    if res.status_code != 200:
                        st.warning(f"Stream error: {res.status_code}")
                        return
                    data = res.json()

                    #  Auto-reset kalau API tidak running
                    if data.get("running") is False:
                        st.session_state["stream_running"] = False
                        
                        st.rerun(scope="app")
                        return

                    if data.get("status") != "ok":
                        st.info("Menunggu frame dari worker...")
                        return

                    #  Append history — max 60 titik
                    hist = st.session_state.setdefault("stream_history", {
                           "fps": [], "detections": [], "timestamps": [], "anomaly_labels": []
                              })
                    MAX_POINTS = 60

                    hist["fps"].append(data.get("fps", 0))
                    hist["detections"].append(len(data.get("detections", [])))
                    hist["timestamps"].append(data.get("timestamp", 0))
                    anomaly_label = (data.get("anomaly") or {}).get("label", "-")
                    hist["anomaly_labels"].append(anomaly_label)

                    #  Mapping tier → warna
                    TIER_COLORS = {
                    "NORMAL": "#00CC96",
                    "REVIEW": "#FFA15A",
                    "CACAT":  "#EF553B",
                    "-":      "#888888",
                     }

                    for k in hist:
                        if len(hist[k]) > MAX_POINTS:
                           hist[k] = hist[k][-MAX_POINTS:]

                    st.session_state["stream_history"] = hist

                    frame_bytes = base64.b64decode(data["frame_b64"])
                    st.image(io.BytesIO(frame_bytes), use_container_width=True)

                    col1, col2, col3 = st.columns(3)
                    col1.metric("Frame ke-", data["frame_count"])
                    col2.metric("Objek Terdeteksi", len(data["detections"]))
                    anomaly = data.get("anomaly", {})
                    col3.metric("AE", anomaly.get("label", "-"))


                                        #  Summary card — total & distribusi
                    if len(hist["fps"]) >= 2:
                        st.markdown("---")
                        st.markdown("**📊 Ringkasan Sesi**")

                        total_frames = len(hist["fps"])
                        total_cacat = sum(hist["detections"])
                        avg_cacat = total_cacat / total_frames if total_frames > 0 else 0

                        # Hitung distribusi tier
                        tier_counts = {"NORMAL": 0, "REVIEW": 0, "CACAT": 0, "-": 0}
                        for lbl in hist["anomaly_labels"]:
                            tier_counts[lbl] = tier_counts.get(lbl, 0) + 1

                        c1, c2, c3 = st.columns(3)
                        c1.metric("Total Frame Diproses", total_frames)
                        c2.metric("Total Area Cacat", total_cacat)
                        c3.metric("Rata-rata Cacat/Frame", f"{avg_cacat:.2f}")

                        # Distribusi tier
                        t1, t2, t3 = st.columns(3)
                        t1.metric("🟢 NORMAL", tier_counts["NORMAL"])
                        t2.metric("🟡 REVIEW", tier_counts["REVIEW"])
                        t3.metric("🔴 CACAT", tier_counts["CACAT"])


                    #  Chart FPS — Plotly
                    if len(hist["fps"]) >= 2:
                        
                        x_labels = [datetime.fromtimestamp(t).strftime("%H:%M:%S") for t in hist["timestamps"]]
    
                        fig_fps = go.Figure()
                        fig_fps.add_trace(go.Scatter(
                            x=x_labels,
                            y=hist["fps"],
                            mode="lines+markers",
                            name="FPS",
                            line=dict(color="#00CC96", width=2),
                            marker=dict(size=6),
                            hovertemplate="<b>%{x}</b><br>FPS: %{y:.2f}<extra></extra>",
                            ))
                        fig_fps.update_layout(
                        title="FPS Live (2–3 detik terakhir)",
                        xaxis_title="Waktu",
                        yaxis_title="FPS",
                        height=250,
                        margin=dict(l=20, r=20, t=40, b=40),
                        hovermode="x unified",
                         )
                        st.plotly_chart(fig_fps, use_container_width=True)
                    else:
                        st.caption("Menunggu data FPS (min 2 titik)...")


                    #  Chart Detections — Plotly
                    if len(hist["detections"]) >= 2:
                        
                        x_labels = [datetime.fromtimestamp(t).strftime("%H:%M:%S") for t in hist["timestamps"]]

                        fig_det = go.Figure()
                        point_colors = [TIER_COLORS.get(lbl, "#888888") for lbl in hist["anomaly_labels"]]
                        fig_det = go.Figure()
                        fig_det.add_trace(go.Scatter(
                            x=x_labels,
                            y=hist["detections"],
                            mode="lines+markers",
                            name="Detections",
                            line=dict(color="#EF553B", width=2, dash="dot"),
                            marker=dict(
                                size=10,
                                color=point_colors,
                                line=dict(width=1, color="white"),
                                ),
                            customdata=hist["anomaly_labels"],
                            hovertemplate="<b>%{x}</b><br>Cacat: %{y}<br>Tier: %{customdata}<extra></extra>",
                            ))
                        fig_det.update_layout(
                            title="Detections Live",
                            xaxis_title="Waktu",
                            yaxis_title="Jumlah Objek",
                            height=250,
                            margin=dict(l=20, r=20, t=40, b=40),
                            hovermode="x unified",
                        )
                        st.plotly_chart(fig_det, use_container_width=True)
                    else:
                        st.caption("Menunggu data detections (min 2 titik)...")

                    if data["detections"]:
                        st.dataframe(data["detections"])
                except Exception as e:
                    st.error(f"Error live view: {e}")

            live_view()