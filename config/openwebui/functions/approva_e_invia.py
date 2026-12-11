"""
title: Approva e invia
author: Local Legal WorkFlow
version: 1.2.0
description: Approva la bozza cloud della chat corrente e mostra la risposta (ADR 005, 011, 014).
"""

# Pure glue code (ADR 005): NO security logic lives here. The core decides who may approve,
# whether the draft is pending, not expired and hash-coherent, and what is sent. The text of
# the message the browser passes in `body` is NOT used (prototype, plan 007 step 1): the draft
# is identified by the core from the user and the chat.
# Version 1.1.0 (plan 010, D12): when the core returns `display_markdown` the message is REPLACED
# with it (answer first, approved preview in one collapsible block); with an older core the
# answer is appended as before. The text is built by the core: nothing is decided here.
# Version 1.2.0 (plan 010 step 14, T-51): the same text is also written as the `output` of the
# message (Open WebUI renders `output` before `content`), in the database and live.

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid

CORE = "http://core:8000/drafts"
KEY_FILE = "/run/secrets/core_internal_key"
TIMEOUT_S = 150


def _headers(user, chat_id):
    with open(KEY_FILE) as handle:
        token = handle.read().strip()
    return {
        "Authorization": "Bearer " + token,
        "X-OpenWebUI-User-Id": str(user.get("id", "")),
        "X-OpenWebUI-User-Role": str(user.get("role", "")),
        "X-OpenWebUI-User-Name": urllib.parse.quote(str(user.get("name", ""))),
        "X-OpenWebUI-Chat-Id": str(chat_id or ""),
        "Content-Type": "application/json",
    }


def _call(method, url, headers, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            body = {}
        return exc.code, body
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}


UNKNOWN_OUTCOME = (
    "Esito dell'invio non noto: il testo potrebbe essere stato inviato. "
    "Controllare il registro prima di riprovare."
)


def _error_text(body, fallback="Il servizio non risponde. Nessun dato è stato inviato."):
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error["message"]
    return fallback


class Action:
    async def _status(self, emitter, text, done=False):
        if emitter:
            await emitter({"type": "status", "data": {"description": text, "done": done}})

    async def _show_in_output(self, emitter, body, display):
        # Open WebUI v0.13.3 renders `output` (structured items) before `content`, and the
        # `replace` event persists only `content`: the old preview kept winning (T-51). So the
        # same text is also written as the single `output` item of the message, in the database
        # (in-process models API; `replace` does not touch `output`) and in the live UI
        # (`chat:completion` with `output`, without `done`).
        output = [
            {
                "type": "message",
                "id": "msg_" + uuid.uuid4().hex,
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": display}],
            }
        ]
        chat_id = (body or {}).get("chat_id")
        message_id = (body or {}).get("id")
        if chat_id and message_id:
            try:
                from open_webui.models.chats import Chats

                await Chats.upsert_message_to_chat_by_id_and_message_id(
                    chat_id, message_id, {"content": display, "output": output}
                )
            except Exception:
                pass
        await emitter({"type": "chat:completion", "data": {"content": display, "output": output}})

    async def action(self, body, __user__=None, __event_emitter__=None, __event_call__=None):
        user = __user__ or {}
        chat_id = (body or {}).get("chat_id")
        headers = _headers(user, chat_id)
        status, current = await asyncio.to_thread(_call, "GET", CORE + "/current", headers)
        if status != 200:
            await self._status(__event_emitter__, _error_text(current), True)
            return None
        draft_id = str(current.get("draft_id", ""))
        sha = str(current.get("payload_sha256", ""))
        confirmed = await __event_call__(
            {
                "type": "confirmation",
                "data": {
                    "title": "Approva e invia",
                    "message": (
                        "Stai per inviare al cloud il testo mostrato nell'anteprima più recente. "
                        "Bozza " + draft_id[:8] + ", impronta " + sha[:12] + " "
                        "(controlla che coincidano con l'ultima riga dell'anteprima). "
                        "Dopo l'invio non si torna indietro."
                    ),
                },
            }
        )
        if not confirmed:
            await self._status(__event_emitter__, "Invio annullato: nessun dato inviato.", True)
            return None
        await self._status(__event_emitter__, "Invio in corso...")
        status, result = await asyncio.to_thread(
            _call,
            "POST",
            CORE + "/" + urllib.parse.quote(draft_id) + "/approve",
            headers,
            {"draft_sha256": sha},
        )
        if status != 200:
            # After the POST the text may already have left: never claim "nothing sent"
            # when the core gave no answer of its own.
            await self._status(__event_emitter__, _error_text(result, UNKNOWN_OUTCOME), True)
            return None
        display = result.get("display_markdown")
        if isinstance(display, str) and display:
            await __event_emitter__({"type": "replace", "data": {"content": display}})
            await self._show_in_output(__event_emitter__, body, display)
        else:
            text = "\n\n---\n\n**Risposta del cloud (nomi ripristinati su questo computer)**\n\n"
            text += str(result.get("content", ""))
            for warning in result.get("warnings", []):
                text += "\n\n> **Attenzione:** " + str(warning)
            await __event_emitter__({"type": "message", "data": {"content": text}})
        await self._status(__event_emitter__, "Inviato.", True)
        return None
