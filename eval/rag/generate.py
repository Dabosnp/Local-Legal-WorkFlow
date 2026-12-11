"""Generate the synthetic RAG corpus under ``.cache/llw-rag-eval/corpus`` or check it.

Without options: writes the corpus (never versioned) and refreshes ``corpus.manifest.json``,
``gold_questions.json`` and ``holdout_questions.json``. With ``--check``: regenerates in memory
and compares with the committed files (and with the corpus on disk, if present). Only relative
paths and counts are printed.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CORPUS_DIR = ROOT / ".cache" / "llw-rag-eval" / "corpus"
sys.path.insert(0, str(HERE))

from llw_eval_rag import generator

COMMITTED = {
    "corpus.manifest.json": lambda c: c.manifest,
    "gold_questions.json": lambda c: c.gold["dev"],
    "holdout_questions.json": lambda c: c.gold["holdout"],
    "gold_questions_v2.json": lambda c: c.gold_v2["dev"],
    "holdout_questions_v2.json": lambda c: c.gold_v2["holdout"],
    "gold_questions_v3.json": lambda c: c.gold_v3["dev"],
    "holdout_questions_v3.json": lambda c: c.gold_v3["holdout"],
}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dest", type=Path, default=CORPUS_DIR)
    args = parser.parse_args(argv)
    corpus = generator.build_corpus()
    if args.check:
        different = []
        for name, pick in COMMITTED.items():
            path = HERE / name
            if not path.is_file() or path.read_bytes() != generator.dump_json(pick(corpus)):
                different.append(name)
        if args.dest.is_dir():
            for rel, data in corpus.files.items():
                disk = args.dest / rel
                if not disk.is_file() or hashlib.sha256(disk.read_bytes()).digest() != (
                    hashlib.sha256(data).digest()
                ):
                    different.append(rel)
        if different:
            print(f"File diversi dal generatore: {len(different)}")
            for name in different[:20]:
                print(f"  {name}")
            return 1
        print(f"Corpus coerente con il generatore ({len(corpus.files)} file).")
        return 0
    for rel, data in corpus.files.items():
        target = args.dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for name, pick in COMMITTED.items():
        (HERE / name).write_bytes(generator.dump_json(pick(corpus)))
    print(f"Generati {len(corpus.files)} file.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
