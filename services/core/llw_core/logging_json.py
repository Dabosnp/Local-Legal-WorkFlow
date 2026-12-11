"""JSON log formatter with a field whitelist (INV-5).

Only identifiers, counts, durations and outcomes can be logged. ``record.msg`` must be a
constant event name: ``args`` are never interpolated and unknown ``extra`` fields are dropped.
Exceptions are logged as ``error_type`` only, without message or traceback.
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

SERVICE = "core"
ALLOWED_FIELDS = (
    "request_id",
    "user_id",
    "status_code",
    "duration_ms",
    "count",
    "outcome",
    "check",
    "error_type",
    "model",
    "stream",
    "prompt_chars",
    "completion_chars",
    "prompt_tokens",
    "completion_tokens",
    "ttft_ms",
    "draft_id",
    "audit_seq",
    "cost_usd",
    # plan 008 (RAG ingestion): identifiers and counts only, never paths or names.
    "doc_id",
    "pages",
    "chunks",
    "queued",
    "indexed",
    "failed",
    "deleted",
    "renamed",
    "skipped",
    "unchanged",
    # plan 009 (retrieval and citations): counts and durations only, never the question.
    "retrieval_ms",
    "citations_valid",
    "citations_removed",
    "citations_removed_numeric",
    "citations_removed_unknown",
    "citations_bare",
    "filters",
    # plan 010 (practice and relevance): enumerated outcomes and counts, never a name or a path.
    "practice",
    "practice_candidates",
    "relevance_path",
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
            if record.__dict__.get(name) is not None:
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
