"""Minimal copy of the JSON log formatter of the core service (INV-5 whitelist).

Only identifiers, counts, durations and outcomes can be logged. ``record.msg`` must be a
constant event name: ``args`` are never interpolated and unknown ``extra`` fields are dropped.
Exceptions are logged as ``error_type`` only, without message or traceback.
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

SERVICE = "anonymizer"
ALLOWED_FIELDS = (
    "request_id",
    "status_code",
    "duration_ms",
    "count",
    "outcome",
    "check",
    "error_type",
    # Plan 006: entity counts per type and model time of /analyze (numbers only).
    "counts",
    "model_ms",
)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str = SERVICE) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self._service,
            "event": str(record.msg),
        }
        for name in ALLOWED_FIELDS:
            if name in record.__dict__:
                payload[name] = record.__dict__[name]
        if record.exc_info and record.exc_info[0] is not None:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=True, default=str)


def configure_logging(service: str = SERVICE) -> None:
    """Route the root logger and uvicorn loggers to the JSON formatter on stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True
    # No access log (it would repeat raw paths); HTTP client libraries log URLs at INFO.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
