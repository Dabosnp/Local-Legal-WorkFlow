"""Deterministic generator of the synthetic corpus and of ``gold_entities.json``."""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any

from llw_eval_anon.edge_cases import build_edge_cases
from llw_eval_anon.gold import SCHEMA_VERSION
from llw_eval_anon.review_cases import build_review_cases
from llw_eval_anon.templates import BUILDERS, Writer

SEED = 20261110
GENERATOR_NAME = "llw_eval_anon.generator"
DOCS_PER_KIND = 30
KINDS = ("atti", "contratti", "email", "verbali", "varianti")
GOLD_NAME = "gold_entities.json"


def _build_document(doc_id: str, kind: str, index: int) -> tuple[str, Writer]:
    rng = random.Random(f"{SEED}:{doc_id}")
    writer = Writer(rng)
    if kind == "edge":
        build_edge_cases(writer, index)
    elif kind == "review1":
        build_review_cases(writer)
    else:
        BUILDERS[kind](writer, index)
    return writer.text(), writer


def _entity_line(item: dict[str, Any]) -> str:
    return json.dumps(item, ensure_ascii=False)


def _gold_json(documents: list[dict[str, Any]]) -> str:
    lines = [
        "{",
        f' "schema_version": {SCHEMA_VERSION},',
        f' "generator": {json.dumps(GENERATOR_NAME)},',
        f' "seed": {SEED},',
        ' "synthetic": true,',
        ' "documents": [',
    ]
    doc_blocks: list[str] = []
    for doc in documents:
        block = [
            "  {",
            f'   "doc_id": {json.dumps(doc["doc_id"])},',
            f'   "kind": {json.dumps(doc["kind"])},',
            f'   "file": {json.dumps(doc["file"])},',
            f'   "sha256": {json.dumps(doc["sha256"])},',
        ]
        for key in ("entities", "decoys"):
            items = [f"    {_entity_line(i)}" for i in doc[key]]
            tail = "," if key == "entities" else ""
            if items:
                block.append(f'   "{key}": [')
                block.append(",\n".join(items))
                block.append(f"   ]{tail}")
            else:
                block.append(f'   "{key}": []{tail}')
        block.append("  }")
        doc_blocks.append("\n".join(block))
    lines.append(",\n".join(doc_blocks))
    lines.append(" ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def build_all() -> dict[str, bytes]:
    """Return every generated file as ``relative path -> bytes`` (LF line endings)."""
    files: dict[str, bytes] = {}
    documents: list[dict[str, Any]] = []
    plan: list[tuple[str, str, int]] = []
    for kind in KINDS:
        for i in range(1, DOCS_PER_KIND + 1):
            plan.append((f"{kind}-{i:03d}", kind, i))
    plan.append(("edge-cases", "edge", 0))
    plan.append(("edge-cases-review1", "review1", 0))
    plan.append(("bench-2000", "bench", 0))
    for doc_id, kind, index in plan:
        text, writer = _build_document(doc_id, kind, index)
        data = text.encode("utf-8")
        rel = f"corpus/{doc_id}.txt"
        files[rel] = data
        documents.append(
            {
                "doc_id": doc_id,
                "kind": kind,
                "file": rel,
                "sha256": hashlib.sha256(data).hexdigest(),
                "entities": sorted(writer.entities, key=lambda e: int(e["start"])),
                "decoys": sorted(writer.decoys, key=lambda d: int(d["start"])),
            }
        )
    files[GOLD_NAME] = _gold_json(documents).encode("utf-8")
    return files


def write_all(out_dir: Path) -> list[str]:
    files = build_all()
    (out_dir / "corpus").mkdir(parents=True, exist_ok=True)
    stale = {p.name for p in (out_dir / "corpus").glob("*.txt")} - {
        Path(rel).name for rel in files if rel.startswith("corpus/")
    }
    for name in stale:
        (out_dir / "corpus" / name).unlink()
    for rel, data in files.items():
        (out_dir / rel).write_bytes(data)
    return sorted(files)


def diff_against(out_dir: Path) -> list[str]:
    """Names of files that differ from the generator output (never contents)."""
    files = build_all()
    different: list[str] = []
    for rel, data in files.items():
        path = out_dir / rel
        if not path.is_file() or path.read_bytes() != data:
            different.append(rel)
    corpus = out_dir / "corpus"
    if corpus.is_dir():
        expected = {Path(rel).name for rel in files if rel.startswith("corpus/")}
        different.extend(f"corpus/{p.name}" for p in corpus.glob("*.txt") if p.name not in expected)
    return sorted(different)
