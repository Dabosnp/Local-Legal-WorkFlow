"""Placeholder answers for the models not implemented yet. No network call, ever."""

import time
from collections.abc import AsyncIterator

from fastapi.responses import JSONResponse, Response, StreamingResponse

from llw_core.chat import sse
from llw_core.models_catalog import VirtualModel

TEXTS = {
    VirtualModel.ARCHIVIO_LOCALE: (
        "La modalità «Archivio locale» non è ancora disponibile. Usare «studio-locale»."
    ),
    VirtualModel.STUDIO_CLOUD_ANONIMIZZATO: (
        "La modalità «Cloud anonimizzato» non è ancora disponibile: nessun dato è stato "
        "inviato. Usare «studio-locale»."
    ),
}


async def _events(model: VirtualModel, text: str) -> AsyncIterator[bytes]:
    cid, created = sse.new_id(), int(time.time())
    yield sse.format_event(
        sse.chunk(cid, created, model.value, {"role": "assistant", "content": ""})
    )
    yield sse.format_event(sse.chunk(cid, created, model.value, {"content": text}))
    yield sse.format_event(sse.chunk(cid, created, model.value, {}, "stop"))
    yield sse.DONE


def respond(model: VirtualModel, stream: bool) -> Response:
    text = TEXTS[model]
    if stream:
        return StreamingResponse(
            _events(model, text), media_type="text/event-stream", headers=sse.SSE_HEADERS
        )
    return JSONResponse(sse.completion(model.value, text, "stop", 0, 0))
