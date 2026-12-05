"""
title: Modifica mascherature
author: Local Legal WorkFlow
version: 1.0.0
description: Aggiunge o toglie una mascheratura nella bozza cloud della chat corrente (F-12).
"""

# Pure glue code (ADR 005): the core validates every change (author, state, hash, values).
# The draft is identified by the core from the user and the chat, not from the message text.

import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request

CORE = "http://core:8000/drafts"
KEY_FILE = "/run/secrets/core_internal_key"
TIMEOUT_S = 60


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


def _error_text(body):
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error["message"]
    return "Il servizio non risponde. Nessun dato è stato inviato."


class Action:
    async def _status(self, emitter, text, done=False):
        if emitter:
            await emitter({"type": "status", "data": {"description": text, "done": done}})

    async def _ask(self, call, title, message, placeholder=""):
        value = await call(
            {
                "type": "input",
                "data": {"title": title, "message": message, "placeholder": placeholder},
            }
        )
        return str(value).strip() if value is not None else ""

    async def action(self, body, __user__=None, __event_emitter__=None, __event_call__=None):
        user = __user__ or {}
        headers = _headers(user, (body or {}).get("chat_id"))
        status, current = await asyncio.to_thread(_call, "GET", CORE + "/current", headers)
        if status != 200:
            await self._status(__event_emitter__, _error_text(current), True)
            return None
        choice = await self._ask(
            __event_call__,
            "Modifica mascherature",
            "1 = mascherare un testo non coperto, 2 = togliere una mascheratura",
            "1 oppure 2",
        )
        change = {"expected_sha256": current["payload_sha256"], "add": [], "remove": []}
        if choice == "1":
            text = await self._ask(
                __event_call__, "Testo da mascherare", "Testo esatto, come compare nel messaggio."
            )
            kind = await self._ask(
                __event_call__,
                "Tipo",
                "PERSONA, SOCIETA, INDIRIZZO, CF, PIVA, IBAN, RG, TARGA, TELEFONO, EMAIL, "
                "DATA_NASCITA",
                "PERSONA",
            )
            if not text or not kind:
                await self._status(__event_emitter__, "Nessuna modifica.", True)
                return None
            change["add"].append({"text": text, "type": kind.upper()})
        elif choice == "2":
            token = await self._ask(
                __event_call__, "Segnaposto da togliere", "Per esempio [PERSONA_1]", "[PERSONA_1]"
            )
            ok = await __event_call__(
                {
                    "type": "confirmation",
                    "data": {
                        "title": "Attenzione",
                        "message": (
                            "Il valore verrà inviato in chiaro al cloud al posto del segnaposto. "
                            "Confermi?"
                        ),
                    },
                }
            )
            if not token or not ok:
                await self._status(__event_emitter__, "Nessuna modifica.", True)
                return None
            change["remove"].append(token)
        else:
            await self._status(__event_emitter__, "Scelta non valida.", True)
            return None
        status, result = await asyncio.to_thread(
            _call,
            "PATCH",
            CORE + "/" + urllib.parse.quote(str(current["draft_id"])),
            headers,
            change,
        )
        if status != 200:
            await self._status(__event_emitter__, _error_text(result), True)
            return None
        await __event_emitter__(
            {"type": "replace", "data": {"content": str(result.get("preview_markdown", ""))}}
        )
        await self._status(__event_emitter__, "Anteprima aggiornata.", True)
        return None
