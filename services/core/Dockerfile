FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.19@sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

# Docling layout model and bge-m3 tokenizer (plan 008, ADR 012): downloaded only at build time,
# from docling.lock.json, with the revision and the SHA-256 of every file checked (INV-6).
FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS weights
WORKDIR /build
COPY docling.lock.json ./
COPY scripts/fetch_docling_models.py ./scripts/
RUN python scripts/fetch_docling_models.py --dest /models

FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    HF_HOME=/tmp/hf \
    TOKENIZERS_PARALLELISM=false \
    DOCLING_ARTIFACTS_PATH=/app/models \
    TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata
WORKDIR /app
# OCR engine (ADR 012, D1): Tesseract CLI with the Italian data, exact Debian versions.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr=5.3.0-2 tesseract-ocr-ita=1:4.1.0-2 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -u 10001 -r app \
    && mkdir -p /data/core /data/rag-index \
    && chown 10001:10001 /data/core /data/rag-index
COPY --from=builder /app/.venv /app/.venv
# Owned by root (files 0644, directories 0755): read-only for the service user 10001.
COPY --from=weights /models/ /app/models/
COPY llw_core/ ./llw_core/
COPY storage/ ./storage/
USER 10001:10001
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn","llw_core.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
