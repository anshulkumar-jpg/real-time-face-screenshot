"""Close MediaPipe task objects before interpreter shutdown.

MediaPipe's ``__del__`` can deadlock while Python is tearing down, which makes a process hang on exit
if a landmarker/detector was never closed (e.g. after a failed request or test).  Every task object we
create is registered here and closed from an ``atexit`` hook, which runs while the interpreter is intact.
"""
from __future__ import annotations

import atexit
import threading
import weakref

_lock = threading.Lock()
_live: "weakref.WeakSet" = weakref.WeakSet()


def register(obj) -> None:
    with _lock:
        _live.add(obj)


def close_all() -> None:
    with _lock:
        objs = list(_live)
    for o in objs:
        try:
            o.close()
        except Exception:
            pass


atexit.register(close_all)
