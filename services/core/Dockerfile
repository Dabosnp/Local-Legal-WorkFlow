FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.19@sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN useradd -u 10001 -r app \
    && mkdir -p /data/core /data/rag-index \
    && chown 10001:10001 /data/core /data/rag-index
COPY --from=builder /app/.venv /app/.venv
COPY llw_core/ ./llw_core/
COPY storage/ ./storage/
USER 10001:10001
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn","llw_core.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
