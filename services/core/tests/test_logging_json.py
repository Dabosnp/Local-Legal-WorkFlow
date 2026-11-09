import io
import json
import logging

from llw_core.logging_json import JsonFormatter


def _logger(stream: io.StringIO) -> logging.Logger:
    lg = logging.getLogger("test_logging_json")
    lg.handlers = []
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    lg.addHandler(handler)
    lg.setLevel(logging.INFO)
    lg.propagate = False
    return lg


def test_whitelist_and_args_not_interpolated() -> None:
    stream = io.StringIO()
    _logger(stream).info(
        "event_name %s", "SECRET-ARG", extra={"count": 3, "text": "SECRET-EXTRA", "check": "x"}
    )
    line = stream.getvalue()
    assert "SECRET-ARG" not in line
    assert "SECRET-EXTRA" not in line
    data = json.loads(line)
    assert data["event"] == "event_name %s"
    assert data["count"] == 3
    assert data["service"] == "core"
    assert set(data) <= {"ts", "level", "service", "event", "count", "check"}


def test_exception_logged_as_type_only() -> None:
    stream = io.StringIO()
    lg = _logger(stream)
    try:
        raise ValueError("SECRET-MESSAGE")
    except ValueError:
        lg.exception("failed")
    line = stream.getvalue()
    assert "SECRET-MESSAGE" not in line
    assert "Traceback" not in line
    assert json.loads(line)["error_type"] == "ValueError"


def test_user_id_is_whitelisted_but_name_email_role_are_not() -> None:
    stream = io.StringIO()
    _logger(stream).info(
        "e",
        extra={"user_id": "u-1", "user_name": "N-SECRET", "email": "E-SECRET", "role": "R-SECRET"},
    )
    line = stream.getvalue()
    assert json.loads(line)["user_id"] == "u-1"
    for secret in ("N-SECRET", "E-SECRET", "R-SECRET"):
        assert secret not in line
