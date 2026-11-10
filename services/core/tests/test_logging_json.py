import io
import json
import logging

import pytest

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
    if "SECRET-ARG" in line:
        pytest.fail("contenuto sensibile presente nel log")
    if "SECRET-EXTRA" in line:
        pytest.fail("contenuto sensibile presente nel log")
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
    if "SECRET-MESSAGE" in line:
        pytest.fail("contenuto sensibile presente nel log")
    if "Traceback" in line:
        pytest.fail("contenuto sensibile presente nel log")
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
        if secret in line:
            pytest.fail("contenuto sensibile presente nel log")


def test_chat_fields_are_whitelisted() -> None:
    stream = io.StringIO()
    fields = {
        "model": "studio-locale",
        "stream": True,
        "prompt_chars": 3,
        "completion_chars": 4,
        "prompt_tokens": 5,
        "completion_tokens": 6,
        "ttft_ms": 1.5,
    }
    _logger(stream).info("chat_completion", extra=fields)
    data = json.loads(stream.getvalue())
    for name, value in fields.items():
        assert data[name] == value
