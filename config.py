import os
from pathlib import Path
from dotenv import load_dotenv

# Cari file .env di folder yang sama dengan config.py
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=ENV_PATH)

# SECRET: baca dari /run/secrets, fallback ke env (.env)
# ============================================================
_SECRET_FILES = {
    "DB_PASSWORD": "db_password",
    "AGENT_DB_PASSWORD": "agent_db_password",
    "AGENT_WRITER_PASSWORD": "agent_writer_password",
    "JWT_SECRET": "jwt_secret",
    "GEMINI_API_KEY": "gemini_api_key",
    "API_KEY": "api_key",
}


def get_secret(env_name: str, default: str = "") -> str:
    """Baca secret dari /run/secrets/<nama>; fallback ke env (untuk dev lokal)."""
    nama_file = _SECRET_FILES.get(env_name, env_name.lower())
    path = f"/run/secrets/{nama_file}"
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return f.read().strip()
    except OSError:
        pass
    return os.getenv(env_name, default)


DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
    "database": os.getenv("DB_NAME", "masystem"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": get_secret("DB_PASSWORD"),              
}

AGENT_DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
    "database": os.getenv("DB_NAME", "masystem"),
    "user": os.getenv("AGENT_DB_USER", "agent_reader"),
    "password": get_secret("AGENT_DB_PASSWORD"),       
}

AGENT_WRITER_DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
    "database": os.getenv("DB_NAME", "masystem"),
    "user": os.getenv("AGENT_WRITER_USER", "agent_writer"),
    "password": get_secret("AGENT_WRITER_PASSWORD"),    
}

GEMINI_API_KEY = get_secret("GEMINI_API_KEY")          