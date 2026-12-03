import logging
import os
import threading
import time
from logging.handlers import RotatingFileHandler

import db
from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import ServerError, ClientError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from agent.tools import TOOLS, set_current_role
from agent.prompts import SYSTEM_PROMPT
from logger_config import JSONFormatter

load_dotenv()

logger = logging.getLogger(__name__)

# ============================================================
# [DAY 343] AUDIT LOGGER KHUSUS
# Sebelumnya: logging.basicConfig(...) di sini TIDAK berefek, karena
# main.py sudah memanggil setup_logger() lebih dulu saat api.py import.
# Akibatnya agent_audit.log tidak pernah ditulis (stale sejak 22 Nov)
# sehingga audit trail kosong. Sekarang: logger terpisah + JSON + rotasi.
# ============================================================
audit = logging.getLogger("agent_audit")


def _setup_audit_logger():
    if audit.handlers:
        return audit
    os.makedirs("logs", exist_ok=True)
    handler = RotatingFileHandler(
        "logs/agent_audit.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(JSONFormatter())
    audit.addHandler(handler)
    audit.setLevel(logging.INFO)
    audit.propagate = False  # jangan dobel ke root/console
    return audit


_setup_audit_logger()


# ============================================================
# TAKSONOMI ERROR
# ============================================================
class ApiError(Exception):
    """Base class untuk semua API error yang sudah ditangani."""


class QuotaExceededError(ApiError):
    """Kuota API habis (429)."""


class ApiAuthError(ApiError):
    """API key salah atau permission ditolak (401/403)."""


class ApiNotFoundError(ApiError):
    """Model atau endpoint tidak ditemukan (404)."""


class ApiUnexpectedError(ApiError):
    """Error API lain yang tidak terklasifikasi."""


# ============================================================
# KONFIGURASI
# ============================================================
# [DAY 343] model dari env GEMINI_MODEL, bukan hardcoded (dulu 3.7 vs 3.6 tidak konsisten)
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.7-flash")

ALLOWED_TOOLS = [
    "tool_get_batch",
    "tool_get_problematic",
    "tool_get_kpi",
    "tool_analyze_rejects",
    "tool_generate_report",
    "tool_send_notification",
    "tool_get_avg_reject",
    "tool_kirim_notifikasi",
    "tool_cek_semua_mesin",
    "tool_cek_suhu_tertinggi",
]

# [DAY 343] FAIL-CLOSED: role tidak dikenal = tidak dapat tool apa pun.
# Sebelumnya role tak dikenal otomatis dapat akses penuh level manager
# (dan __main__ memakai "operator " dengan spasi -> ikut fail-open).
_TOOLS_OPERATOR = {"tool_input_material", "tool_send_notification"}
_TOOLS_MANAGER = set(ALLOWED_TOOLS)
_TOOLS_ADMIN = set(ALLOWED_TOOLS) | {"tool_hapus_batch"}


def _izin_untuk_role(role: str) -> set:
    role = (role or "").strip().lower()
    if role == "operator":
        return set(_TOOLS_OPERATOR)
    if role == "manager":
        return set(_TOOLS_MANAGER)
    if role == "admin":
        return set(_TOOLS_ADMIN)
    return set()


def _buat_client():
    """Buat client Gemini dengan aman. Kalau key kosong, jangan crash saat import."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        logger.error("GEMINI_API_KEY tidak ditemukan di environment")
        return None
    try:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=30_000),
        )
    except Exception as e:
        logger.error(f"Gagal membuat Gemini client: {type(e).__name__}: {e}")
        return None


client = _buat_client()


# ============================================================
# STATE PER-USER
# Sebelumnya chat_history & pending_action global -> konteks antar user
# bocor dan request bersamaan saling menimpa.
# ============================================================
_MAX_SESSIONS = 200
_MAX_HISTORY_ITEMS = 20
PENDING_EXPIRY_SECONDS = 300

_sessions = {}
_session_lock = threading.Lock()
# set_current_role() di tools.py masih global -> serialisasi eksekusi agent
_agent_lock = threading.Lock()


def _get_session(username: str) -> dict:
    with _session_lock:
        session = _sessions.get(username)
        if session is None:
            session = {"history": [], "pending": None}
            _sessions[username] = session
            if len(_sessions) > _MAX_SESSIONS:
                _sessions.pop(next(iter(_sessions)))
        return session


def _pangkas_history(history: list) -> None:
    """Batasi history supaya biaya & latency tidak tumbuh tanpa batas."""
    if len(history) <= _MAX_HISTORY_ITEMS:
        return
    del history[: len(history) - _MAX_HISTORY_ITEMS]
    while history and getattr(history[0], "role", None) != "user":
        history.pop(0)


# ============================================================
# PANGGILAN GEMINI
# ============================================================
@retry(
    retry=retry_if_exception_type(ServerError),
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,  # [DAY 343] WAJIB: tanpa ini tenacity melempar RetryError,
    #               bukan ServerError, sehingga pesan error jadi menyesatkan.
)
def _panggil_gemini_internal(model, contents, config):
    """Hanya handle transient error (ServerError/503) dengan retry."""
    if client is None:
        raise ApiAuthError("API key Gemini belum dikonfigurasi. Hubungi admin.")
    return client.models.generate_content(
        model=model,
        contents=contents,
        config=config,
    )


def panggil_gemini_aman(model, contents, config):
    """Wrapper: bedakan jenis error, jangan sampai crash."""
    try:
        return _panggil_gemini_internal(model, contents, config)

    except ServerError as e:
        # [DAY 343] 503 dari Gemini setelah retry habis -> pesan jujur
        logger.error(f"API Error ServerError (503) setelah retry: {e}")
        audit.error("api_error jenis=server_error_503")
        raise ApiUnexpectedError(
            "Layanan AI sedang sibuk (503). Silakan coba lagi beberapa saat lagi."
        ) from e

    except ClientError as e:
        # ClientError = 4xx. Bisa 429, 401, 403, 404, dll.
        status_code = getattr(e, "code", None) or getattr(e, "status_code", None)

        if status_code == 429:
            logger.warning("API Error 429: kuota/rate limit habis")
            audit.error("api_error status=429 jenis=kuota_habis")
            raise QuotaExceededError(
                "Kuota API habis. Layanan akan pulih dalam beberapa jam. "
                "Silakan coba lagi nanti atau hubungi admin."
            ) from e

        elif status_code in (401, 403):
            logger.error(f"API Error {status_code}: auth/permission")
            audit.error(f"api_error status={status_code} jenis=auth")
            raise ApiAuthError(
                "Konfigurasi API bermasalah. Hubungi admin untuk memperbaiki API key atau permission."
            ) from e

        elif status_code == 404:
            logger.error("API Error 404: model/endpoint tidak ditemukan")
            audit.error("api_error status=404 jenis=model_tidak_ada")
            raise ApiNotFoundError(
                "Model AI tidak tersedia. Hubungi admin untuk mengecek konfigurasi model."
            ) from e

        else:
            logger.error(f"API Error {status_code}: client error tidak terduga")
            audit.error(f"api_error status={status_code} jenis=client_lain")
            raise ApiUnexpectedError(
                f"Terjadi kesalahan pada layanan AI (kode {status_code}). Coba lagi nanti."
            ) from e

    except ApiError:
        raise

    except Exception as e:
        logger.error(f"API Error unexpected: {type(e).__name__}: {e}")
        audit.error(f"api_error jenis=network error={type(e).__name__}")
        raise ApiUnexpectedError(
            "Layanan AI tidak dapat dihubungi. Periksa koneksi internet dan coba lagi."
        ) from e


# ============================================================
# HELPER BATCH
# ============================================================
def cari_id_dari_batch_no(batch_no):
    """cari B000001 dari BT26G001"""
    conn = db.get_agent_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT batch_id FROM public.batch_production WHERE batch_no = %s",
                (batch_no,),
            )
            hasil = cur.fetchone()
            return hasil[0] if hasil else None
    finally:
        conn.close()


def normalisasi_batch_id(batch_id):
    """B1/B01/B001/BOOOOO1 > B000001. Format tak dikenal dikembalikan apa adanya."""
    if not batch_id:
        return batch_id
    batch_id = str(batch_id).strip().upper()

    if batch_id.startswith("BT"):
        hasil_db = cari_id_dari_batch_no(batch_id)
        return hasil_db if hasil_db else batch_id

    if batch_id.startswith("B") and batch_id[1:].isdigit():
        angka = batch_id[1:].lstrip("0") or "0"
        return f"B{angka.zfill(6)}"

    return batch_id


# ============================================================
# HITL — EKSEKUSI AKSI YANG SUDAH DISETUJUI
# ============================================================
def _setujui_pending(session: dict, username: str, role: str) -> str:
    pending = session["pending"]
    session["pending"] = None

    if not pending:
        return "Tidak ada tindakan yang menunggu konfirmasi."

    # [DAY 343] konfirmasi kedaluwarsa -> tidak boleh tereksekusi belakangan
    if time.time() - pending["ts"] > PENDING_EXPIRY_SECONDS:
        audit.warning(f"user={username} role={role} action=hitl_expired tool={pending['tool']}")
        return "Konfirmasi sudah kedaluwarsa. Silakan ulangi permintaan dari awal."

    # [DAY 343] PAGAR BAJA KEDUA: cek ulang izin role SAAT EKSEKUSI.
    # Sebelumnya operator bisa membalas "YA" untuk menghapus data yang
    # diantrikan admin (privilege escalation).
    if pending["tool"] not in _izin_untuk_role(role):
        audit.warning(f"user={username} role={role} action=hitl_denied tool={pending['tool']}")
        return "AKSES DITOLAK: role kamu tidak diizinkan menjalankan tindakan ini."

    fungsi_python = next((t["function"] for t in TOOLS if t["name"] == pending["tool"]), None)
    if not fungsi_python:
        return "Tool tidak ditemukan."

    try:
        hasil = fungsi_python(**pending["params"])
        audit.info(
            f"user={username} role={role} action=hitl_execute "
            f"tool={pending['tool']} status=ok params={pending['params']}"
        )
    except Exception as e:
        logger.error(f"HITL gagal eksekusi {pending['tool']}: {e}")
        audit.error(
            f"user={username} role={role} action=hitl_execute "
            f"tool={pending['tool']} status=error error={type(e).__name__}"
        )
        hasil = f"Gagal mengeksekusi {pending['tool']}. Hubungi admin."

    history = session["history"]
    history.append(types.Content(role="model", parts=[types.Part.from_text(text=str(hasil))]))
    _pangkas_history(history)
    return str(hasil)


# ============================================================
# AGENT UTAMA
# ============================================================
def jalankan_agent(pertanyaan_user: str, role: str = "operator", username: str = "unknown"):
    role = (role or "").strip().lower()
    username = (username or "unknown").strip() or "unknown"

    # set_current_role() masih global -> serialisasi supaya antar user tidak balapan
    with _agent_lock:
        return _jalankan_agent_internal(pertanyaan_user, role, username)


def _jalankan_agent_internal(pertanyaan_user: str, role: str, username: str):
    set_current_role(role)
    session = _get_session(username)
    history = session["history"]
    izin_role = _izin_untuk_role(role)

    audit.info(f"user={username} role={role} action=chat pertanyaan={pertanyaan_user[:200]!r}")

    try:
        function_declarations = [
            types.FunctionDeclaration(
                name=tool["name"],
                description=tool["description"],
                parameters_json_schema={
                    "type": "object",
                    "properties": tool["parameters"],
                    "required": tool["required"],
                },
            )
            for tool in TOOLS
        ]
        tools = [types.Tool(function_declarations=function_declarations)]

        history.append(
            types.Content(role="user", parts=[types.Part.from_text(text=pertanyaan_user)])
        )
        _pangkas_history(history)

        # ---------------- HITL: konfirmasi ----------------
        jawab = pertanyaan_user.strip().upper()

        if session["pending"] and jawab in {"YA", "YES", "YAKIN"}:
            return _setujui_pending(session, username, role)

        if session["pending"] and jawab in {"TIDAK", "BATAL", "NO"}:
            session["pending"] = None
            audit.info(f"user={username} role={role} action=hitl_cancel")
            pesan_batal = "Baik, tindakan penghapusan dibatalkan."
            history.append(
                types.Content(role="model", parts=[types.Part.from_text(text=pesan_batal)])
            )
            _pangkas_history(history)
            return pesan_batal

        if session["pending"]:
            # user bicara hal lain -> buang konfirmasi lama supaya tidak nyangkut
            session["pending"] = None
            audit.info(f"user={username} role={role} action=hitl_dropped")

        # ---------------- panggilan pertama ----------------
        logger.info(f"[{role.upper()}] {username} bertanya: {pertanyaan_user}")

        response = panggil_gemini_aman(
            model=MODEL,
            contents=history,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT
                + f"""

                   ATURAN AKSES USER (ROLE: {role.upper()}):
                       1. OPERATOR: Kamu HANYA bertugas membantu operator memasukkan data material ke sistem menggunakan 'tool_input_material'. DILARANG menjawab pertanyaan cek data, analisis, KPI, atau hapus data.
                       2. MANAGER: Kamu boleh mengakses semua. TAPI DILARANG MENGHAPUS DATA.
                       3. ADMIN: Memiliki akses penuh (kecuali hapus data tetap harus pakai konfirmasi).""",
                tools=tools,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )

        jumlah_loop = 0
        tool_call_tracker = {}

        # ---------------- loop tool calling ----------------
        while response.function_calls and jumlah_loop < 6:
            list_hasil = []

            for function_call in response.function_calls:
                nama_tool = function_call.name
                parameter = dict(function_call.args)

                if "batch_id" in parameter:
                    parameter["batch_id"] = normalisasi_batch_id(parameter["batch_id"])

                logger.info(f"agent memanggil tool={nama_tool} params={parameter}")

                # PAGAR BAJA 1: cek izin sebelum eksekusi
                if nama_tool not in izin_role:
                    logger.warning(
                        f"[SECURITY] Akses ditolak user={username} role={role} tool={nama_tool}"
                    )
                    audit.warning(
                        f"user={username} role={role} action=tool_denied "
                        f"tool={nama_tool} params={parameter}"
                    )
                    hasil_tool = (
                        f"AKSES DITOLAK: Sistem tidak mengizinkan penggunaan tool "
                        f"'{nama_tool}' untuk saat ini. Sampaikan ke user bahwa tindakan ini dilarang."
                    )
                    list_hasil.append(
                        types.Part.from_function_response(
                            name=nama_tool, response={"result": hasil_tool}
                        )
                    )
                    continue

                if nama_tool == "tool_hapus_batch":
                    session["pending"] = {
                        "tool": nama_tool,
                        "params": parameter,
                        "ts": time.time(),
                        "username": username,
                        "role": role,
                    }
                    audit.info(
                        f"user={username} role={role} action=hitl_request "
                        f"tool={nama_tool} params={parameter}"
                    )
                    pesan_konfirmasi = (
                        f"apakah anda yakin ingin menghapus batch "
                        f"{parameter.get('batch_id')}? tindakan ini tidak bisa di batalkan."
                        f"silakan balas ya jika setuju"
                    )
                    history.append(
                        types.Content(
                            role="model", parts=[types.Part.from_text(text=pesan_konfirmasi)]
                        )
                    )
                    _pangkas_history(history)
                    return pesan_konfirmasi

                fungsi_python = next(
                    (t["function"] for t in TOOLS if t["name"] == nama_tool), None
                )

                if fungsi_python:
                    try:
                        tool_key = (nama_tool, frozenset(parameter.items()))
                    except TypeError:
                        tool_key = None  # parameter tidak hashable -> tanpa cache

                    if tool_key is not None and tool_key in tool_call_tracker:
                        hasil_tool = tool_call_tracker[tool_key]
                        logger.info(f"[TOOL CACHED] {nama_tool} — pakai hasil sebelumnya")
                    else:
                        try:
                            hasil_tool = fungsi_python(**parameter)
                            logger.info(f"[TOOL] Hasil didapat dari {nama_tool}")
                            audit.info(
                                f"user={username} role={role} action=tool_call "
                                f"tool={nama_tool} status=ok params={parameter}"
                            )
                            if tool_key is not None:
                                tool_call_tracker[tool_key] = hasil_tool
                        except Exception as e:
                            logger.error(f"[TOOL ERROR] {nama_tool}: {type(e).__name__}: {e}")
                            audit.error(
                                f"user={username} role={role} action=tool_call "
                                f"tool={nama_tool} status=error error={type(e).__name__}"
                            )
                            hasil_tool = (
                                f"Tool '{nama_tool}' gagal: sistem sedang gangguan. "
                                f"JANGAN panggil tool ini lagi di percobaan berikutnya. "
                                f"Sampaikan ke user bahwa fitur ini tidak tersedia, "
                                f"lalu tawarkan alternatif lain jika ada."
                            )
                            if tool_key is not None:
                                tool_call_tracker[tool_key] = hasil_tool
                else:
                    hasil_tool = f"Tool '{nama_tool}' tidak tersedia."
                    logger.warning(f"[TOOL] Tool '{nama_tool}' tidak dikenal.")

                list_hasil.append(
                    types.Part.from_function_response(
                        name=nama_tool, response={"result": hasil_tool}
                    )
                )

            jumlah_loop += 1

            # [DAY 343] SIMPAN model turn + function response PERMANEN ke history.
            # Versi lama hanya mengirim list_hasil sebagai list sementara,
            # sehingga di loop ke-2 Gemini melihat function_call tanpa response.
            if response.candidates and response.candidates[0].content:
                history.append(response.candidates[0].content)
            history.append(types.Content(role="user", parts=list_hasil))
            _pangkas_history(history)

            response = panggil_gemini_aman(
                model=MODEL,
                contents=history,
                config=types.GenerateContentConfig(
                    tools=tools,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                ),
            )

        if jumlah_loop >= 6 and response.function_calls:
            logger.error("Agent berhenti karena mencapai batas maksimal loop (6).")
            audit.error(f"user={username} role={role} action=agent_loop_limit")
            pesan_gagal = (
                "maaf, sistem mengalami kendala teknis saat memproses permintaan anda. "
                "coba beberapa saat lagi. jika masalah berlanjut, hubungi pihak terkait"
            )
            history.append(
                types.Content(role="model", parts=[types.Part.from_text(text=pesan_gagal)])
            )
            _pangkas_history(history)
            return pesan_gagal

        logger.info("[AGENT] Selesai menganalisis, tidak butuh tool lagi.")

        # [DAY 343] response.text bisa None (mis. diblokir safety filter)
        teks = response.text or "Maaf, saya belum bisa menjawab itu. Coba ubah pertanyaannya."

        if response.candidates and response.candidates[0].content:
            history.append(response.candidates[0].content)
        else:
            history.append(types.Content(role="model", parts=[types.Part.from_text(text=teks)]))
        _pangkas_history(history)

        return teks

    except QuotaExceededError as e:
        return f" {e}"
    except ApiAuthError as e:
        return f" {e}"
    except ApiNotFoundError as e:
        return f"{e}"
    except ApiUnexpectedError as e:
        return f" {e}"
    except ApiError as e:
        return f" {e}"
    except Exception as e:
        logger.error(f"[FATAL] user={username} role={role}: {type(e).__name__}: {e}")
        audit.error(
            f"user={username} role={role} action=chat status=fatal error={type(e).__name__}"
        )
        return " Terjadi kesalahan internal. Hubungi admin."


def jalankan_agent_json(pertanyaan_user: str, role: str = "operator", username: str = "unknown"):
    jawaban_teks = jalankan_agent(pertanyaan_user, role=role, username=username)

    if "maaf" in jawaban_teks.lower() or "error" in jawaban_teks.lower():
        return jawaban_teks

    try:
        response = panggil_gemini_aman(
            model=MODEL,
            contents=f"ubah teks berikut menjadi json murni: {jawaban_teks}",
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        return response.text
    except Exception as e:
        return f'{{"error": "gagal format json: {e}"}}'


if __name__ == "__main__":
    pertanyaan = "brapa rata-rata reject"
    print("=" * 50)
    print("MENJALANKAN AI AGENT...")
    print("=" * 50)
    jawaban_akhir = jalankan_agent(pertanyaan, role="operator", username="local")
    print("\n" + "=" * 50)
    print("--- JAWABAN AKHIR DARI AGENT ---")
    print(jawaban_akhir)
    print("=" * 50)
