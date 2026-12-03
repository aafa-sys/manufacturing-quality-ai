import psycopg2
from psycopg2 import pool
import os
from dotenv import load_dotenv

load_dotenv()

# Bikin kolam koneksi (minimal 1, maksimal 10 koneksi nganggur)
try:
    connection_pool = pool.ThreadedConnectionPool(
        minconn=1,
        maxconn=10,
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD")
    )
    print("[POOL] Database Connection Pool siap!")
except Exception as e:
    print(f"[POOL] Gagal bikin pool: {e}")

def get_db_connection():
    """Minjam koneksi dari kolam"""
    return connection_pool.getconn()

def return_db_connection(conn):
    """Balikin koneksi ke kolam (jangan ditutup!)"""
    connection_pool.putconn(conn)