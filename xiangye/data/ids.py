"""ID 生成：时间可排序 + 随机后缀，无第三方依赖。"""

import os
import threading
import time

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
_counter = 0
_lock = threading.Lock()


def _base36(value: int) -> str:
    if value == 0:
        return "0"
    out = []
    while value > 0:
        value, rem = divmod(value, 36)
        out.append(_ALPHABET[rem])
    return "".join(reversed(out))


def new_id(prefix: str, now_ms: int) -> str:
    global _counter
    with _lock:
        _counter = (_counter + 1) % 36**3
        seq = _counter
    return f"{prefix}_{_base36(int(now_ms))}{seq:03}{os.urandom(4).hex()}"


def now_ms() -> int:
    return int(time.time() * 1000)
