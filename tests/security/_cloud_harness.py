"""Builders for the core-side cloud security tests (plan 007, step 13). No real network."""

import base64
import secrets
import uuid
from pathlib import Path
from typing import Any

from fakes import FakeAnonymizer, FakeLiteLLM, HostRouter
from fastapi.testclient import TestClient
from helpers_cloud import headers, make_app
from llw_core.cloud.context import Passage
from llw_core.settings import Settings


def marker() -> str:
    return f"MARKER-PII-{uuid.uuid4()}"


def new_value(prefix: str = "Zq") -> str:
    """A unique, synthetic, single-word value usable as a 'real' name."""
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def settings_in(tmp_path: Path, **extra: Any) -> Settings:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "litellm_master_key").write_text(
        secrets.token_hex(24), encoding="utf-8"
    )
    (tmp_path / "core_internal_key").write_text(secrets.token_hex(32), encoding="utf-8")
    (tmp_path / "audit_db_key").write_text(
        base64.b64encode(secrets.token_bytes(32)).decode(), encoding="utf-8"
    )
    return Settings(  # type: ignore[call-arg]
        _secrets_dir=tmp_path,
        audit_db_key_file=tmp_path / "audit_db_key",
        core_db_path=tmp_path / "llw.db",
        local_model="test-model:1b",
        **extra,
    )


def auth_for(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.core_internal_key.get_secret_value()}"}


class Env:
    """An app with fake anonymizer and gateway plus the helpers to drive it."""

    def __init__(
        self,
        tmp_path: Path,
        values: dict[str, str],
        *,
        lite: FakeLiteLLM | None = None,
        anon_status: int = 200,
        context: Any = None,
        **settings_extra: Any,
    ) -> None:
        self.settings = settings_in(tmp_path, **settings_extra)
        self.auth = auth_for(self.settings)
        self.anon = FakeAnonymizer(values, status=anon_status)
        self.lite = lite or FakeLiteLLM()
        self.client, self.router = make_app(
            self.settings, self.anon, self.lite, context
        )
        self.db_path = self.settings.core_db_path

    def h(self, **kw: Any) -> dict[str, str]:
        return headers(self.auth, **kw)

    def chat(self, text: str, stream: bool = False, **kw: Any) -> Any:
        body = {
            "model": "studio-cloud-anonimizzato",
            "stream": stream,
            "messages": [{"role": "user", "content": text}],
        }
        return self.client.post("/v1/chat/completions", json=body, headers=self.h(**kw))

    def current(self, **kw: Any) -> dict[str, Any]:
        r = self.client.get("/drafts/current", headers=self.h(**kw))
        assert r.status_code == 200
        data: dict[str, Any] = r.json()
        return data

    def approve(self, draft: dict[str, Any], sha: str | None = None, **kw: Any) -> Any:
        return self.client.post(
            f"/drafts/{draft['draft_id']}/approve",
            json={"draft_sha256": sha or draft["payload_sha256"]},
            headers=self.h(**kw),
        )

    @property
    def conn(self) -> Any:
        return self.client.app.state.store.db.connection  # type: ignore[attr-defined]

    def audit_rows(self, event: str | None = None) -> int:
        if event is None:
            return int(
                self.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
            )
        return int(
            self.conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE event=?", (event,)
            ).fetchone()[0]
        )


__all__ = ["Env", "HostRouter", "Passage", "TestClient", "marker", "new_value"]
