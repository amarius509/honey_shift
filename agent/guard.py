"""Evită alertele false: agentul își ignoră propriile citiri (ex. calcul SHA-256)."""
import threading
import time
from contextlib import contextmanager

_lock = threading.Lock()
_quiet_until = {}  # cale -> moment (time.time()) până când evenimentele sunt ignorate
GRACE = 0.7  # inotify livrează evenimentele cu mică întârziere


@contextmanager
def quiet(path):
    with _lock:
        _quiet_until[path] = float("inf")
    try:
        yield
    finally:
        with _lock:
            _quiet_until[path] = time.time() + GRACE


def is_quiet(path):
    with _lock:
        return time.time() < _quiet_until.get(path, 0)
