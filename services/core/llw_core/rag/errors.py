"""Error codes of the documents (plan 008, step 4). Only constants, never free messages (INV-5)."""

from enum import StrEnum


class DocError(StrEnum):
    UNSUPPORTED = "unsupported"
    TOO_LARGE = "too_large"
    TOO_MANY_PAGES = "too_many_pages"
    ENCRYPTED = "encrypted"
    CORRUPTED = "corrupted"
    TIMEOUT = "timeout"
    OCR_FAILED = "ocr_failed"
    CONVERSION_FAILED = "conversion_failed"
    EMBED_FAILED = "embed_failed"
    INDEX_FAILED = "index_failed"


# Worker / archive status codes shown by /rag/status (message_code).
MESSAGE_CODES = frozenset(
    {
        "already_running",
        "archive_unavailable",
        "mass_deletion_paused",
        "ollama_unavailable",
        "embed_model_missing",
        "embed_model_mismatch",
        "index_rebuild",
        "stopping",
    }
)


class DocProcessingError(Exception):
    """A document failed with a catalogued code. The message is never used (INV-5)."""

    def __init__(self, code: DocError) -> None:
        super().__init__(code.value)
        self.code = code


# Retrieval errors (plan 009). Typed and message-free: neither the question nor any value of the
# query may end up in an exception text, a log or a response (INV-5).


class RetrievalError(Exception):
    """Base of the retrieval failures; ``str()`` is always empty."""

    def __init__(self) -> None:
        super().__init__()


class IndexUnavailableError(RetrievalError):
    """The index does not exist (yet): nothing was indexed."""


class IndexNotReadyError(RetrievalError):
    """The index was built with another model, digest, dimension or chunker (rebuild needed)."""


class SearchFailedError(RetrievalError):
    """The index query failed for an internal reason."""


class EmbedModelNotReadyError(RetrievalError):
    """The embedding model is missing or is not the pinned one."""


class RetrievalUnavailableError(RetrievalError):
    """The embedding service is unreachable or too slow."""
