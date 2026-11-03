import hashlib
import json
import logging
import os
import threading
import time
import uuid
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import docx
import httpx
from pypdf import PdfReader

ARCHIVE_DIR = Path("/archive")
OLLAMA_URL = os.environ["OLLAMA_URL"]
QDRANT_URL = os.environ["QDRANT_URL"]
EMBEDDING_MODEL = os.environ["EMBEDDING_MODEL"]
COLLECTION = f"{QDRANT_URL}/collections/archivio"
SCAN_INTERVAL_SECONDS = 30
SYNC_PORT = 8001  # POST /sync: scan now (used by the Open WebUI button)
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 150
EXTENSIONS = {".txt", ".pdf", ".docx", ".eml"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("embedder")
client = httpx.Client(timeout=300.0)


class HtmlText(HTMLParser):
    """Collect the visible text of an HTML email body."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in ("br", "p", "div", "tr", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def read_email(path):
    message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    headers = [
        f"{label}: {message[name]}"
        for label, name in (("Oggetto", "subject"), ("Da", "from"), ("A", "to"), ("Cc", "cc"), ("Data", "date"))
        if message[name]
    ]
    body = message.get_body(preferencelist=("plain", "html"))
    text = body.get_content() if body else ""
    if body and body.get_content_subtype() == "html":
        parser = HtmlText()
        parser.feed(text)
        text = "".join(parser.parts)
    return "\n".join(headers) + "\n\n" + text


def read_pages(path):
    """Return the file text as (page number or None, text) pairs."""
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return [(None, path.read_text(encoding="utf-8-sig", errors="replace"))]
    if suffix == ".pdf":
        pages = PdfReader(path).pages
        return [(number, page.extract_text() or "") for number, page in enumerate(pages, 1)]
    if suffix == ".eml":
        return [(None, read_email(path))]
    paragraphs = docx.Document(path).paragraphs
    return [(None, "\n".join(paragraph.text for paragraph in paragraphs))]


def split_chunks(pages):
    chunks = []
    for page, text in pages:
        text = text.strip()
        for start in range(0, len(text), CHUNK_SIZE - CHUNK_OVERLAP):
            chunk = text[start : start + CHUNK_SIZE].strip()
            if chunk:
                chunks.append({"page": page, "text": chunk})
    return chunks


def embed(texts):
    vectors = []
    for start in range(0, len(texts), 16):
        response = client.post(
            f"{OLLAMA_URL}/api/embed",
            json={"model": EMBEDDING_MODEL, "input": texts[start : start + 16]},
        )
        response.raise_for_status()
        vectors.extend(response.json()["embeddings"])
    return vectors


def indexed_files():
    """Return {path: file hash} for everything already in Qdrant."""
    files = {}
    offset = None
    while True:
        response = client.post(
            f"{COLLECTION}/points/scroll",
            json={
                "limit": 1000,
                "offset": offset,
                "with_payload": ["path", "file_hash", "folder"],
                "with_vector": False,
            },
        )
        if response.status_code == 404:
            return files
        response.raise_for_status()
        result = response.json()["result"]
        for point in result["points"]:
            payload = point["payload"]
            # Chunks indexed before the case folder existed get indexed again.
            files[payload["path"]] = payload["file_hash"] if "folder" in payload else None
        offset = result["next_page_offset"]
        if offset is None:
            return files


def delete_file(path):
    response = client.post(
        f"{COLLECTION}/points/delete",
        params={"wait": "true"},
        json={"filter": {"must": [{"key": "path", "match": {"value": path}}]}},
    )
    response.raise_for_status()


def ensure_folder_index():
    """Index the case folder field, so core can list the folders and filter on them."""
    response = client.put(
        f"{COLLECTION}/index", json={"field_name": "folder", "field_schema": "keyword"}
    )
    if response.status_code != 404:  # 404: no collection yet, nothing to index.
        response.raise_for_status()


def index_file(path, file_hash, chunks, replace):
    # Embed first: if it fails, the previous version stays searchable.
    vectors = embed([chunk["text"] for chunk in chunks])
    response = client.put(COLLECTION, json={"vectors": {"size": len(vectors[0]), "distance": "Cosine"}})
    if response.status_code != 409:
        response.raise_for_status()
    ensure_folder_index()
    if replace:
        delete_file(path)
    points = [
        {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{path}#{index}")),
            "vector": vector,
            "payload": {
                "path": path,
                # Case folder: first-level subfolder, None for files in the archive root.
                "folder": path.split("/")[0] if "/" in path else None,
                "file_hash": file_hash,
                "chunk_index": index,
                "page": chunk["page"],
                "text": chunk["text"],
            },
        }
        for index, (chunk, vector) in enumerate(zip(chunks, vectors))
    ]
    response = client.put(f"{COLLECTION}/points", params={"wait": "true"}, json={"points": points})
    response.raise_for_status()


def scan(skipped):
    """Bring the index in line with the archive and return what changed."""
    report = {"indexed": [], "removed": [], "no_text": [], "failed": []}
    ensure_folder_index()
    indexed = indexed_files()
    seen = set()
    for file in sorted(ARCHIVE_DIR.rglob("*")):
        if not file.is_file() or file.suffix.lower() not in EXTENSIONS or file.name.startswith(("~$", ".")):
            continue
        path = file.relative_to(ARCHIVE_DIR).as_posix()
        seen.add(path)
        try:
            file_hash = hashlib.sha256(file.read_bytes()).hexdigest()
            if indexed.get(path) == file_hash or (path, file_hash) in skipped:
                continue
            chunks = split_chunks(read_pages(file))
            if not chunks:
                log.warning("no text found, skipped: %s", path)
                skipped.add((path, file_hash))
                report["no_text"].append(path)
                continue
            index_file(path, file_hash, chunks, replace=path in indexed)
            log.info("indexed: %s (%d chunks)", path, len(chunks))
            report["indexed"].append(path)
        except Exception as error:  # One bad file must not stop the others.
            log.error("failed: %s (%s)", path, type(error).__name__)
            report["failed"].append(path)
    for path in indexed.keys() - seen:
        delete_file(path)
        log.info("removed: %s", path)
        report["removed"].append(path)
    return report


scan_lock = threading.Lock()  # The timed scan and the button never run at the same time.
skipped_files = set()


def locked_scan():
    with scan_lock:
        return scan(skipped_files)


class SyncHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/sync":
            self.send_error(404)
            return
        log.info("sync requested")
        try:
            status, body = 200, locked_scan()
        except Exception as error:  # Qdrant or the archive may be temporarily unavailable.
            log.error("sync failed (%s)", type(error).__name__)
            status, body = 503, {"error": "Indice o archivio non raggiungibili"}
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # Requests are already logged above.
        pass


def main():
    log.info("watching %s every %ds, sync on port %d", ARCHIVE_DIR, SCAN_INTERVAL_SECONDS, SYNC_PORT)
    server = ThreadingHTTPServer(("0.0.0.0", SYNC_PORT), SyncHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        try:
            locked_scan()
        except Exception as error:  # Qdrant or the archive may be temporarily unavailable.
            log.error("scan failed (%s)", type(error).__name__)
        time.sleep(SCAN_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
