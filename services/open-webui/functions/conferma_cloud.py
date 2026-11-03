"""
title: Conferma invio al cloud
description: Con il modello cloud mostra il testo anonimizzato e lo invia solo dopo la conferma.
version: 1.0.0
"""
import httpx
from pydantic import BaseModel

CLOUD_MODEL = "cloud-anonimizzato"


class Filter:
    class Valves(BaseModel):
        # Run after the other filters, e.g. "Tutto l'archivio", so the preview sees their changes.
        priority: int = 100
        core_url: str = "http://core:8000"

    def __init__(self):
        self.valves = self.Valves()

    async def inlet(self, body: dict, __event_call__=None) -> dict:
        if body.get("model") != CLOUD_MODEL:
            return body
        request = {key: body[key] for key in ("model", "messages", "archive_scope") if key in body}
        async with httpx.AsyncClient(timeout=None) as client:
            response = await client.post(f"{self.valves.core_url}/v1/cloud/preview", json=request)
        data = response.json()
        if response.status_code != 200:
            raise Exception(data["error"]["message"])
        if not data["cloud"]:  # Background jobs that core keeps local.
            return body
        approved = __event_call__ and await __event_call__(
            {
                "type": "confirmation",
                "data": {
                    "title": "Inviare al cloud questo testo?",
                    "message": "Questo è tutto ciò che uscirà dallo studio, già anonimizzato. "
                    "Controlla che non restino dati personali.\n\n" + data["preview"],
                },
            }
        )
        # Timeouts and disconnections return error objects, never True.
        if approved is not True:
            raise Exception("Invio al cloud annullato: nulla è stato inviato.")
        body["cloud_confirmation"] = data["confirmation"]
        return body
