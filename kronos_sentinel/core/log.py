from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock

REDACTED_VALUE = "***REDACTED***"
SENSITIVE_WORDS = ("api_key", "apikey", "secret", "token", "password", "authorization", "cookie", "credential")
LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

_RESERVED_ATTRIBUTES = frozenset({
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "module",
    "msecs",
    "message",
    "msg",
    "name",
    "pathname",
    "funcName",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "taskName",
    "thread",
    "threadName",
})

_CONFIGURE_LOCK = Lock()


def _is_sensitive(key) -> bool:
    lowered = str(key).lower()
    return any(word in lowered for word in SENSITIVE_WORDS)


def redact(value):
    if isinstance(value, dict):
        return {
            key: REDACTED_VALUE if _is_sensitive(key) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "module": record.name,
            "event": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key in _RESERVED_ATTRIBUTES or key.startswith("_"):
                continue
            payload[key] = REDACTED_VALUE if _is_sensitive(key) else redact(value)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(log_dir: Path, level: str = "INFO", stream=None) -> None:
    normalized = level.upper()
    if normalized not in LEVELS:
        raise ValueError(f"unsupported log level: {level!r}")
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    with _CONFIGURE_LOCK:
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)
            handler.close()
        formatter = JsonFormatter()
        file_handler = RotatingFileHandler(
            log_dir / "sentinel.log",
            maxBytes=10_000_000,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        stream_handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
        stream_handler.setFormatter(formatter)
        root.addHandler(file_handler)
        root.addHandler(stream_handler)
        root.setLevel(getattr(logging, normalized))


def get_logger(module: str) -> logging.Logger:
    return logging.getLogger(f"sentinel.{module}")


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields) -> None:
    logger.log(level, event, extra=fields)
