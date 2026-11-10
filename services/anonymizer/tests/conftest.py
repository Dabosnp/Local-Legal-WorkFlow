"""Make the evaluation package (llw_eval_anon) importable from the anonymizer tests."""

import sys
from pathlib import Path

_EVAL = str(Path(__file__).resolve().parents[3] / "eval" / "anonymization")
if _EVAL not in sys.path:
    sys.path.insert(0, _EVAL)
