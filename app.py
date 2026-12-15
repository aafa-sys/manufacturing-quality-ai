import streamlit as st
import requests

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
        st.subheader("🔐 Login Akses")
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
        st.success(f"System Online 🟢")
        st.write(f"👨‍💼 **Role:** {st.session_state['role'].capitalize()}")
        if st.button("Logout"):
            del st.session_state["token"]
            del st.session_state["role"]
            st.rerun()

# Judul Utama
st.title("AI Asisten Produksi")
st.write("Tanyakan data produksi atau unggah gambar mesin untuk dianalisis.")

# Cek Login
if "token" not in st.session_state:
    st.warning("⚠️ Silakan login terlebih dahulu di sidebar kiri.")
else:
    # BUAT 2 TAB
    tab1, tab2, tab3 = st.tabs(["💬 Chat AI (Database)", "📸 Vision AI (Gambar)", "anomaly detection"])
    
    # ==========================================
    # TAB 1: CHAT AI (Kode Lama Lu)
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
        
        # File Uploader
        uploaded_file = st.file_uploader("Pilih Gambar", type=["jpg", "jpeg", "png"])
        
        if uploaded_file is not None:
            # Tampilkan preview gambar
            st.image(uploaded_file, caption="Gambar yang di-upload", use_container_width=True)
            
            # ==========================================
            # TOMBOL 1 (Gemini)
            # ==========================================
            if st.button("Analisis Gambar Ini"):
                with st.spinner("Mengirim gambar ke Gemini..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        
                        res = requests.post(
                            "http://api:8000/analyze-image", 
                            files=files, 
                            headers=headers
                        )
                        
                        if res.status_code == 200:
                            hasil = res.json()["hasil_ai"]
                            st.success("Analisis Selesai!")
                            st.info(hasil)
                        else:
                            st.error(f"Gagal: {res.text}")
                            
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

            # ==========================================
            # TOMBOL 2 (OpenCV) 
            # ==========================================
            if st.button("Deteksi Objek (OpenCV)"):
                with st.spinner("Memproses gambar dengan OpenCV..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        
                        res = requests.post(
                            "http://api:8000/detect-objects", 
                            files=files, 
                            headers=headers
                        )
                        
                        if res.status_code == 200:
                            data = res.json()
                            st.success(f"Berhasil! Menemukan {data['jumlah_objek']} objek.")
                            
                            # Tampilkan gambar hasil deteksi
                            st.image(data['gambar_hasil'], caption="Kotak Hijau = Objek", use_container_width=True)
                        else:
                            st.error(f"Gagal: {res.text}")
                            
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")

                        # --- TOMBOL 3: DETEKSI CACAT YOLO CUSTOM ---
            if st.button("Deteksi Cacat (YOLO Custom)"):
                with st.spinner("Menjalankan model YOLO kustom..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}
                        
                        # Tembak API YOLO Custom
                        res = requests.post(
                            "http://api:8000/detect-defect", 
                            files=files, 
                            headers=headers
                        )
                        
                        if res.status_code == 200:
                            data = res.json()
                            st.warning(data['kesimpulan']) # Pake st.warning biar ada warna kuning
                            st.write(f"Jumlah Objek Terdeteksi: **{data['jumlah_terdeteksi']}**")
                            
                            # Tampilkan gambar hasil YOLO
                            st.image(data['gambar_hasil'], caption="Hasil Deteksi YOLO (Simulasi)", use_container_width=True)
                        else:
                            st.error(f"Gagal: {res.text}")
                            
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")
                        
            st.markdown("---")
            st.subheader(" Hybrid Detection (YOLO + Autoencoder)")
            st.write("Gabungan dua model — **kesimpulan lebih cerdas**.")

            if st.button(" Hybrid Detection (YOLO + Autoencoder)"):
                with st.spinner("Menjalankan YOLO + Autoencoder..."):
                    try:
                        headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                        files = {"file": (uploaded_file.name, uploaded_file.getvalue(), uploaded_file.type)}

                        res = requests.post("http://api:8000/detect-hybrid", files=files, headers=headers)

                        if res.status_code == 200:
                            data = res.json()

                            # Warna berdasarkan status
                            status = data["status"]
                            if status == "CACAT_CONFIRMED":
                                st.error(f" **{data['kesimpulan']}**")
                            elif status == "BAGUS_CONFIRMED":
                                st.success(f"**{data['kesimpulan']}**")
                            else:
                                st.warning(f"**{data['kesimpulan']}**")

                            # Metric
                            col1, col2, col3 = st.columns(3)
                            col1.metric("YOLO", f"{data['yolo']['jumlah_terdeteksi']} cacat")
                            col2.metric("Autoencoder", f"error {data['autoencoder']['error']:.5f}")
                            col3.metric("Confidence", data['confidence'].upper())

                            # Detail
                            with st.expander("Detail"):
                                st.json(data)
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")
    with tab3:  # ← sesuaikan nomor — kalau sudah 3 tab, pakai tab4
        st.subheader(" Anomaly Detection (Autoencoder)")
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

                        res = requests.post(
                            "http://api:8000/detect-anomaly",
                            files=files,
                            headers=headers
                        )

                        if res.status_code == 200:
                            data = res.json()

                            if data["is_anomaly"]:
                                st.error(f" **{data['label']}** — {data['kesimpulan']}")
                            else:
                                st.success(f" **{data['label']}** — {data['kesimpulan']}")

                            col1, col2, col3 = st.columns(3)
                            col1.metric("Error", f"{data['error']:.5f}")
                            col2.metric("Threshold", f"{data['threshold']:.5f}")
                            col3.metric("Status", data['label'])
                        else:
                            st.error(f"Gagal: {res.text}")
                    except Exception as e:
                        st.error(f"Error koneksi: {e}")