"""Make llw_eval_anon and llw_anonymizer importable."""

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
for _path in (ROOT / "eval" / "anonymization", ROOT / "services" / "anonymizer"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))


def write_toy_gold(
    directory: Path,
    text: str,
    entities: list[dict[str, Any]],
    decoys: list[dict[str, Any]] | None = None,
    synthetic: bool = True,
    sha_override: str | None = None,
) -> Path:
    """Write a one-document gold set in ``directory`` and return the gold path."""
    corpus = directory / "corpus"
    corpus.mkdir(exist_ok=True)
    (corpus / "toy.txt").write_bytes(text.encode("utf-8"))
    sha = sha_override or hashlib.sha256(text.encode("utf-8")).hexdigest()
    gold = {
        "schema_version": 1,
        "generator": "toy",
        "seed": 1,
        "synthetic": synthetic,
        "documents": [
            {
                "doc_id": "toy",
                "kind": "toy",
                "file": "corpus/toy.txt",
                "sha256": sha,
                "entities": entities,
                "decoys": decoys or [],
            }
        ],
    }
    path = directory / "gold_entities.json"
    path.write_text(json.dumps(gold), encoding="utf-8")
    return path
