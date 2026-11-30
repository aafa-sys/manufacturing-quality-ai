import streamlit as st
import requests

# Setup halaman web
st.set_page_config(page_title="Manufacturing AI", page_icon="🏭", layout="wide")

# --- CUSTOM CSS BUAT TAMPILAN PROFESIONAL (DARK MODE) ---
st.markdown("""
<style>
    /* Background gelap elegan */
    .stApp { background-color: #0E1117; color: #FAFAFA; }
    /* Kotak chat */
    .stChatMessage { background-color: #1E2530; border-radius: 10px; padding: 15px; margin-bottom: 10px; border: 1px solid #30363D;}
    /* Judul */
    h1 { color: #4CAF50; font-family: 'Segoe UI', sans-serif; font-weight: 700; }
    /* Sidebar */
    [data-testid="stSidebar"] { background-color: #161B22; border-right: 1px solid #30363D; }
</style>
""", unsafe_allow_html=True)
# --------------------------------------------------------

# Sidebar Kiri
with st.sidebar:
    st.title("🏭 Manufacturing AI")
    st.write("---")
    
    # FITUR LOGIN JWT
    if "token" not in st.session_state:
        st.subheader("🔐 Login Akses")
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        
        if st.button("Login"):
            # Tembak API FastAPI untuk dapet Token (api:8000 adalah nama service di docker-compose)
            res = requests.post(
                "http://api:8000/login", 
                json={"username": username, "password": password}
            )
            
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
        st.write("📊 **Database:** PostgreSQL (Docker)")
        if st.button("Logout"):
            del st.session_state["token"]
            del st.session_state["role"]
            st.rerun()

# Judul Utama
st.title("AI Asisten Produksi")
st.write("Tanyakan apa saja seputar data batch, QC, atau produksi pabrik.")

# Tempat Riwayat Chat
if "messages" not in st.session_state:
    st.session_state.messages = []

# Cek apakah user udah login
if "token" not in st.session_state:
    st.warning("⚠️ Silakan login terlebih dahulu di sidebar kiri untuk mulai menggunakan AI.")
else:
    # Tampilkan Riwayat Chat
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    # Kotak Input Chat di Bawah
    if prompt := st.chat_input("Contoh: cek batch BT26G001 dong"):
        # 1. Tampilkan pesan user
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        # 2. Tembak API FastAPI bawa Token JWT
        with st.chat_message("assistant"):
            with st.spinner("Menganalisis database..."):
                try:
                    headers = {"Authorization": f"Bearer {st.session_state['token']}"}
                    
                    # Perhatikan: Kita nembak ke api:8000, bukan panggil jalankan_agent langsung
                    res = requests.post(
                        "http://api:8000/agent/chat",
                        json={"pertanyaan": prompt},
                        headers=headers
                    )
                    
                    if res.status_code == 200:
                        jawaban = res.json()["hasil"]
                        st.markdown(jawaban)
                    elif res.status_code == 401:
                        st.error("Sesi login habis. Silakan login ulang.")
                    else:
                        st.error(f"API Error: {res.text}")
                        jawaban = "Terjadi kesalahan sistem."
                        
                except Exception as e:
                    st.error(f"Gagal terhubung ke API: {e}")
                    jawaban = "Koneksi ke backend terputus."
        
        # 3. Simpan jawaban agent ke riwayat
        st.session_state.messages.append({"role": "assistant", "content": jawaban})