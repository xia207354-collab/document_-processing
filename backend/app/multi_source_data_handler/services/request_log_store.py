from __future__ import annotations

import logging
import threading
from collections import deque
from contextvars import ContextVar, Token
from datetime import datetime
from itertools import count


_current_request_id: ContextVar[str | None] = ContextVar("current_request_id", default=None)
_logs_by_request: dict[str, deque[dict[str, object]]] = {}
_sequence_by_request: dict[str, count] = {}
_lock = threading.Lock()
_installed = False


class RequestLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        request_id = _current_request_id.get()
        if not request_id:
            return

        entry = {
            "index": self._next_index(request_id),
            "timestamp": datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }

        with _lock:
            _logs_by_request.setdefault(request_id, deque(maxlen=400)).append(entry)

    @staticmethod
    def _next_index(request_id: str) -> int:
        with _lock:
            return next(_sequence_by_request.setdefault(request_id, count(1)))


def install_request_log_handler() -> None:
    global _installed
    if _installed:
        return

    root_logger = logging.getLogger()
    for handler in root_logger.handlers:
        if isinstance(handler, RequestLogHandler):
            _installed = True
            return

    root_logger.addHandler(RequestLogHandler())
    _installed = True


def bind_request_logs(request_id: str | None) -> Token[str | None] | None:
    if not request_id:
        return None

    with _lock:
        _logs_by_request.setdefault(request_id, deque(maxlen=400))
        _sequence_by_request.setdefault(request_id, count(1))
    return _current_request_id.set(request_id)


def unbind_request_logs(token: Token[str | None] | None) -> None:
    if token is not None:
        _current_request_id.reset(token)


def append_manual_log(request_id: str | None, message: str, level: str = "info") -> None:
    if not request_id:
        return

    entry = {
        "index": RequestLogHandler._next_index(request_id),
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "level": level,
        "logger": "request.bridge",
        "message": message,
    }
    with _lock:
        _logs_by_request.setdefault(request_id, deque(maxlen=400)).append(entry)


def get_request_logs(request_id: str, after: int = 0) -> dict[str, object]:
    with _lock:
        logs = list(_logs_by_request.get(request_id, []))

    filtered = [item for item in logs if int(item["index"]) > after]
    latest_index = int(logs[-1]["index"]) if logs else after
    return {
        "request_id": request_id,
        "logs": filtered,
        "latest_index": latest_index,
        "has_logs": bool(logs),
    }
