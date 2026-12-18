"""
Rate limiter — sliding window, thread-safe, in-memory.

Pengganti cek_rate_limit() inline di api.py (Day 343).

Kelebihan vs versi lama:
- Thread-safe (Lock) — aman untuk FastAPI thread pool
- time.monotonic() — tidak bisa mundur walau jam sistem di-sync NTP
- deque — popleft() O(1), bukan O(n) seperti list
- return (allowed, retry_after) — bisa kirim header Retry-After
- get_status() — untuk debugging

CATATAN:
- In-memory → hanya berlaku 1 proses. Kalau nanti uvicorn --workers 4,
  tiap worker punya store sendiri → efektif limit jadi 4x.
  Solusi produksi: Redis (backlog).
"""

from collections import defaultdict, deque
from threading import Lock
import time


class RateLimiter:
    """Sliding window rate limiter — thread-safe."""

    def __init__(self):
        # key -> deque of monotonic timestamps
        self._store = defaultdict(deque)
        self._lock = Lock()

    def is_allowed(self, key, limit, window):
        """
        Cek apakah request untuk `key` boleh lewat.

        Args:
            key: identifier — misal "ip:127.0.0.1" atau "user:admin"
            limit: maksimal request dalam window
            window: ukuran window (detik)

        Returns:
            (allowed: bool, retry_after: int)
            - allowed=True  → retry_after=0
            - allowed=False → retry_after = detik sampai boleh lagi (>= 1)
        """
        now = time.monotonic()
        cutoff = now - window

        with self._lock:
            dq = self._store[key]

            # 1. Buang timestamp yang sudah keluar window
            while dq and dq[0] < cutoff:
                dq.popleft()

            # 2. Masih ada slot?
            if len(dq) < limit:
                dq.append(now)
                return True, 0

            # 3. Penuh → hitung waktu tunggu dari timestamp tertua
            oldest = dq[0]
            retry_after = int((oldest + window) - now) + 1
            return False, max(1, retry_after)

    def get_status(self, key, window):
        """Debug — lihat isi store untuk key tertentu (tanpa memodifikasi)."""
        now = time.monotonic()
        cutoff = now - window

        with self._lock:
            dq = self._store.get(key)
            if dq is None:
                return {"key": key, "count": 0, "entries": []}

            active = [t for t in dq if t >= cutoff]
            return {
                "key": key,
                "count": len(active),
                "entries": [round(now - t, 2) for t in active],  # umur (detik)
            }

    def reset(self, key):
        """Hapus satu key — untuk testing / admin."""
        with self._lock:
            self._store.pop(key, None)


# Singleton — dipakai semua endpoint
rate_limiter = RateLimiter()