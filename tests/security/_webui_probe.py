"""Run a request against the core from inside the `webui` container (runtime tests).

The script is sent through stdin (pure ASCII, no shell quoting) and reads the internal key
from `/run/secrets/core_internal_key` inside the container, so the key never leaves it. The
script prints ONE JSON line with metadata only; this module never prints or embeds the raw
output (it may contain model text).
"""

import json
import subprocess
import uuid
from typing import Any

import pytest
from _compose import containers

ALLOWED = ("status", "content_type", "chunks", "chars", "done", "error_code", "models")

SCRIPT = """\
import json, urllib.request, urllib.error
cfg = json.loads(CFG)
headers = dict(cfg["headers"])
if cfg["key"] == "real":
    with open("/run/secrets/core_internal_key") as fh:
        headers["Authorization"] = "Bearer " + fh.read().strip()
elif cfg["key"] is not None:
    headers["Authorization"] = "Bearer " + cfg["key"]
data = None
if cfg["body"] is not None:
    data = json.dumps(cfg["body"]).encode("ascii")
    headers["Content-Type"] = "application/json"
req = urllib.request.Request(cfg["url"], data=data, headers=headers, method=cfg["method"])
out = {"status": 0, "content_type": "", "chunks": 0, "chars": 0, "done": False,
       "error_code": None, "models": []}
try:
    try:
        resp = urllib.request.urlopen(req, timeout=cfg["timeout"])
    except urllib.error.HTTPError as exc:
        resp = exc
    out["status"] = resp.status if hasattr(resp, "status") else resp.code
    out["content_type"] = resp.headers.get("Content-Type", "")
    text = resp.read().decode("utf-8", "replace")
    if out["content_type"].startswith("text/event-stream"):
        for line in text.split("\\n"):
            if not line.startswith("data: "):
                continue
            payload = line[6:]
            if payload == "[DONE]":
                out["done"] = True
                continue
            obj = json.loads(payload)
            if "error" in obj:
                out["error_code"] = obj["error"].get("code")
                continue
            for choice in obj.get("choices", []):
                piece = choice.get("delta", {}).get("content") or ""
                if piece:
                    out["chunks"] += 1
                    out["chars"] += len(piece)
    else:
        obj = json.loads(text)
        if "error" in obj:
            out["error_code"] = obj["error"].get("code")
        elif "data" in obj:
            out["models"] = [m.get("id") for m in obj["data"]]
        else:
            msg = obj["choices"][0]["message"]["content"] or ""
            out["chars"] = len(msg)
except Exception as exc:
    out["error_code"] = "probe_" + type(exc).__name__
print(json.dumps(out))
"""


def new_user_id() -> str:
    return f"smoke-{uuid.uuid4()}"


def run_in_webui(
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    key: str | None = "real",
    timeout: int = 300,
) -> dict[str, Any]:
    """Call http://core:8000<path> from the webui container; return metadata only.

    `key`: "real" uses the container's secret; None sends no Authorization; any other value
    is sent as the bearer token (used for wrong-key tests with synthetic values).
    """
    cid = containers().get("webui")
    if cid is None:
        pytest.fail("container webui non in esecuzione")
    cfg = {
        "method": method,
        "url": f"http://core:8000{path}",
        "headers": headers or {},
        "key": key,
        "body": body,
        "timeout": timeout,
    }
    script = "CFG = " + repr(json.dumps(cfg)) + "\n" + SCRIPT
    try:
        result = subprocess.run(
            ["docker", "exec", "-i", cid, "python", "-"],
            input=script.encode("ascii"),
            capture_output=True,
            timeout=timeout + 30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeEncodeError):
        pytest.fail("sonda non eseguita")
    lines = result.stdout.decode("utf-8", errors="replace").strip().splitlines()
    try:
        data = json.loads(lines[-1])
    except (IndexError, ValueError):
        pytest.fail("sonda: output non valido")
    if not isinstance(data, dict):
        pytest.fail("sonda: output non valido")
    return {k: data.get(k) for k in ALLOWED}
