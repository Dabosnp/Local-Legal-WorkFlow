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
    ANON_BLOCKED = "anon_blocked"
    ANON_TEXT_TOO_LARGE = "anon_text_too_large"
    CHAT_ID_MISSING = "chat_id_missing"
    CONVERSATION_FORBIDDEN = "conversation_forbidden"
    DRAFT_NOT_FOUND = "draft_not_found"
    DRAFT_FORBIDDEN = "draft_forbidden"
    DRAFT_EXPIRED = "draft_expired"
    DRAFT_ALREADY_USED = "draft_already_used"
    DRAFT_CHANGED = "draft_changed"
    AUDIT_UNAVAILABLE = "audit_unavailable"
    CLOUD_UNAVAILABLE = "cloud_unavailable"
    CLOUD_TIMEOUT = "cloud_timeout"
    CLOUD_ERROR = "cloud_error"
    CLOUD_UNCERTAIN = "cloud_uncertain"
    RAG_REINDEX_PENDING = "rag_reindex_pending"
    RAG_UNAVAILABLE = "rag_unavailable"
    RAG_NOTHING_TO_CONFIRM = "rag_nothing_to_confirm"
    RAG_DELETIONS_CHANGED = "rag_deletions_changed"
    RAG_CONFIRM_PENDING = "rag_confirm_pending"
    RAG_INDEX_MISSING = "rag_index_missing"
    RAG_INDEX_BUSY = "rag_index_busy"
    RAG_EMBED_NOT_READY = "rag_embed_not_ready"
    RAG_SEARCH_FAILED = "rag_search_failed"
    CLOUD_ALLOWLIST_UNREADABLE = "cloud_allowlist_unreadable"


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
        "studio-cloud-anonimizzato, archivio-cloud-anonimizzato.",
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
    ErrorCode.ANON_BLOCKED: ErrorSpec(
        503,
        "api_error",
        "Nessun invio: l'anonimizzazione non è riuscita. Nessun dato è uscito dallo studio. "
        "Riprovare; se il problema persiste usare «studio-locale».",
    ),
    ErrorCode.ANON_TEXT_TOO_LARGE: ErrorSpec(
        413,
        "invalid_request_error",
        "Nessun invio: il testo è troppo lungo per l'anonimizzazione. Ridurlo o dividerlo.",
    ),
    ErrorCode.CHAT_ID_MISSING: ErrorSpec(
        400,
        "invalid_request_error",
        "Nessun invio: conversazione non identificata. Aprire una nuova chat e riprovare.",
    ),
    ErrorCode.CONVERSATION_FORBIDDEN: ErrorSpec(
        403, "permission_error", "Questa conversazione appartiene a un altro utente."
    ),
    ErrorCode.DRAFT_NOT_FOUND: ErrorSpec(404, "not_found_error", "Bozza non trovata."),
    ErrorCode.DRAFT_FORBIDDEN: ErrorSpec(
        403, "permission_error", "Solo l'autore della bozza può approvarla o modificarla."
    ),
    ErrorCode.DRAFT_EXPIRED: ErrorSpec(
        410,
        "invalid_request_error",
        "La bozza è scaduta: nessun dato è stato inviato. Inviare di nuovo il messaggio.",
    ),
    ErrorCode.DRAFT_ALREADY_USED: ErrorSpec(
        409,
        "invalid_request_error",
        "Questa bozza è già stata approvata: nessun nuovo invio.",
    ),
    ErrorCode.DRAFT_CHANGED: ErrorSpec(
        409,
        "invalid_request_error",
        "L'anteprima non corrisponde più alla bozza: nessun dato è stato inviato. "
        "Usare l'anteprima più recente.",
    ),
    ErrorCode.AUDIT_UNAVAILABLE: ErrorSpec(
        503, "api_error", "Nessun invio: il registro degli invii non è scrivibile."
    ),
    ErrorCode.CLOUD_UNAVAILABLE: ErrorSpec(
        503,
        "api_error",
        "Il servizio cloud non è raggiungibile: nessun dato è stato inviato.",
    ),
    ErrorCode.CLOUD_TIMEOUT: ErrorSpec(
        504,
        "api_error",
        "Il servizio cloud non ha risposto in tempo. Il testo approvato potrebbe essere stato "
        "ricevuto: l'invio è annotato nel registro.",
    ),
    ErrorCode.CLOUD_ERROR: ErrorSpec(
        502, "api_error", "Errore del servizio cloud. L'invio è annotato nel registro."
    ),
    ErrorCode.CLOUD_UNCERTAIN: ErrorSpec(
        502,
        "api_error",
        "Esito dell'invio non noto: il testo approvato potrebbe essere stato inviato. "
        "L'evento è annotato nel registro: controllarlo prima di riprovare.",
    ),
    ErrorCode.RAG_REINDEX_PENDING: ErrorSpec(
        409,
        "invalid_request_error",
        "Una richiesta di reindicizzazione per questo ambito è già in attesa: "
        "attendere che il lavoro parta.",
    ),
    ErrorCode.RAG_UNAVAILABLE: ErrorSpec(
        503,
        "api_error",
        "Lo stato dell'indicizzazione non è leggibile. Verificare il volume dell'indice "
        "e i log del servizio core.",
    ),
    ErrorCode.RAG_NOTHING_TO_CONFIRM: ErrorSpec(
        409,
        "invalid_request_error",
        "Nessuna cancellazione in attesa di conferma: l'indice è già allineato all'archivio "
        "oppure l'archivio non è raggiungibile (in quel caso non c'è nulla da confermare).",
    ),
    ErrorCode.RAG_DELETIONS_CHANGED: ErrorSpec(
        409,
        "invalid_request_error",
        "Il numero di cancellazioni in attesa è cambiato rispetto a quello indicato: "
        "nessun documento è stato rimosso. Rileggere lo stato e riprovare.",
    ),
    ErrorCode.RAG_CONFIRM_PENDING: ErrorSpec(
        409,
        "invalid_request_error",
        "Una conferma delle cancellazioni è già in attesa: attendere che il lavoro parta.",
    ),
    ErrorCode.CLOUD_ALLOWLIST_UNREADABLE: ErrorSpec(
        503,
        "api_error",
        "Nessun invio: l'elenco delle pratiche abilitate al cloud non è leggibile. "
        "Nessun dato è stato preparato. Chiedere all'amministratore di controllarlo.",
    ),
    ErrorCode.RAG_INDEX_MISSING: ErrorSpec(
        503,
        "api_error",
        "L'archivio non è ancora stato indicizzato. Attendere l'indicizzazione o chiedere "
        "all'amministratore di controllare lo stato.",
    ),
    ErrorCode.RAG_INDEX_BUSY: ErrorSpec(
        503,
        "api_error",
        "L'archivio è in corso di aggiornamento: riprovare tra qualche minuto.",
    ),
    ErrorCode.RAG_EMBED_NOT_READY: ErrorSpec(
        503,
        "api_error",
        "Il modello di ricerca non è pronto. "
        "L'amministratore deve eseguire .\\run.ps1 models-pull.",
    ),
    ErrorCode.RAG_SEARCH_FAILED: ErrorSpec(
        503, "api_error", "La ricerca nell'archivio non è riuscita. Riprovare."
    ),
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
