"""
title: Sincronizza archivio
description: Indicizza subito i documenti nuovi, modificati o cancellati dell'archivio.
version: 1.0.0
"""
import httpx
from pydantic import BaseModel


def summary(report):
    parts = [
        f"{len(report['indexed'])} nuovi o aggiornati",
        f"{len(report['removed'])} rimossi",
    ]
    if report["no_text"]:
        parts.append("senza testo (scansioni?): " + ", ".join(report["no_text"]))
    if report["failed"]:
        parts.append("non riusciti: " + ", ".join(report["failed"]))
    return "Archivio sincronizzato: " + "; ".join(parts) + "."


class Action:
    class Valves(BaseModel):
        embedder_url: str = "http://embedder:8001"

    def __init__(self):
        self.valves = self.Valves()

    async def action(self, body: dict, __event_emitter__=None, **kwargs):
        async def status(description, done):
            if __event_emitter__:
                await __event_emitter__(
                    {"type": "status", "data": {"description": description, "done": done}}
                )

        await status("Sincronizzazione dell'archivio in corso…", False)
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                response = await client.post(f"{self.valves.embedder_url}/sync")
            data = response.json()
        except (httpx.HTTPError, ValueError):
            await status("Sincronizzazione non riuscita: embedder non raggiungibile.", True)
            return
        if response.status_code != 200:
            await status(f"Sincronizzazione non riuscita: {data.get('error')}.", True)
            return
        await status(summary(data), True)
