"""Make llw_eval_rag importable and build the synthetic corpus once per session."""

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
for _path in (HERE, ROOT / "eval" / "anonymization"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from llw_eval_rag import generator


@pytest.fixture(scope="session")
def corpus() -> generator.Corpus:
    return generator.build_corpus()
