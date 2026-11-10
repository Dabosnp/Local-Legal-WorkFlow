"""Error catalogue in Italian, OpenAI-compatible body (NF-09).

All messages are constants: no input is ever interpolated into them (INV-5).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

from fastapi.responses import JSONResponse


class ErrorCode(StrEnum):
    AUTH_INVALID = "auth_invalid"
    USER_IDENTITY_MISSING = "user_identity_missing"
    FORBIDDEN_ADMIN = "forbidden_admin"
    MODEL_NOT_FOUND = "model_not_found"
    INVALID_REQUEST = "invalid_request"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    LOCAL_MODEL_UNAVAILABLE = "local_model_unavailable"
    LOCAL_MODEL_MISSING = "local_model_missing"
    LOCAL_MODEL_TIMEOUT = "local_model_timeout"
    LOCAL_MODEL_ERROR = "local_model_error"
    INTERNAL_ERROR = "internal_error"


@dataclass(frozen=True)
class ErrorSpec:
    status: int
    type: str
    message: str


CATALOG: Final[Mapping[ErrorCode, ErrorSpec]] = {
    ErrorCode.AUTH_INVALID: ErrorSpec(
        401,
        "authentication_error",
        "Accesso non autorizzato: chiave interna mancante o non valida.",
    ),
    ErrorCode.USER_IDENTITY_MISSING: ErrorSpec(
        400,
        "invalid_request_error",
        "Richiesta rifiutata: Open WebUI non ha inviato l'identità dell'utente. "
        "Contattare l'amministratore.",
    ),
    ErrorCode.FORBIDDEN_ADMIN: ErrorSpec(
        403, "permission_error", "Operazione riservata agli amministratori."
    ),
    ErrorCode.MODEL_NOT_FOUND: ErrorSpec(
        404,
        "not_found_error",
        "Modello non disponibile. Modelli disponibili: studio-locale, archivio-locale, "
        "studio-cloud-anonimizzato.",
    ),
    ErrorCode.INVALID_REQUEST: ErrorSpec(422, "invalid_request_error", "Richiesta non valida."),
    ErrorCode.NOT_FOUND: ErrorSpec(404, "not_found_error", "Risorsa non trovata."),
    ErrorCode.METHOD_NOT_ALLOWED: ErrorSpec(405, "invalid_request_error", "Metodo non consentito."),
    ErrorCode.LOCAL_MODEL_UNAVAILABLE: ErrorSpec(
        503,
        "api_error",
        "Il modello locale non è raggiungibile. Riprovare tra qualche istante; "
        "se il problema persiste, verificare che il servizio ollama sia attivo.",
    ),
    ErrorCode.LOCAL_MODEL_MISSING: ErrorSpec(
        503,
        "api_error",
        "Il modello locale non è installato. "
        "L'amministratore deve eseguire .\\run.ps1 models-pull.",
    ),
    ErrorCode.LOCAL_MODEL_TIMEOUT: ErrorSpec(
        504,
        "api_error",
        "Il modello locale non ha risposto in tempo. Riprovare con una richiesta più breve.",
    ),
    ErrorCode.LOCAL_MODEL_ERROR: ErrorSpec(
        502, "api_error", "Errore del modello locale. Riprovare."
    ),
    ErrorCode.INTERNAL_ERROR: ErrorSpec(500, "api_error", "Errore interno del servizio."),
}


class CoreError(Exception):
    """Raised anywhere in the core; rendered through the catalogue."""

    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code.value)
        self.code = code

    def __str__(self) -> str:
        return self.code.value


def error_body(code: ErrorCode) -> dict[str, Any]:
    spec = CATALOG[code]
    return {"error": {"message": spec.message, "type": spec.type, "code": code.value}}


def error_response(code: ErrorCode, status_code: int | None = None) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if code is ErrorCode.AUTH_INVALID else None
    return JSONResponse(
        status_code=status_code if status_code is not None else CATALOG[code].status,
        content=error_body(code),
        headers=headers,
    )
