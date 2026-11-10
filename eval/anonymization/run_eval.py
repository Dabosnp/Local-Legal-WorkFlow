"""Run the anonymizer rules on the synthetic gold set (in-process, no network)."""

import sys
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _path in (HERE, HERE.parents[1] / "services" / "anonymizer"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from llw_anonymizer.rules import detect  # noqa: E402
from llw_eval_anon.cli import run  # noqa: E402
from llw_eval_anon.metrics import Prediction  # noqa: E402


def predict(text: str) -> Sequence[Prediction]:
    return [Prediction(str(s.type), s.start, s.end) for s in detect(text)]


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:], predict, HERE))
