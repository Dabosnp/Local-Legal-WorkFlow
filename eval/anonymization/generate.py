"""Regenerate the synthetic corpus and the gold set (or check that they are up to date)."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _path in (HERE, HERE.parents[1] / "services" / "anonymizer"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from llw_eval_anon.generator import build_all, diff_against, write_all  # noqa: E402


def main(argv: list[str]) -> int:
    if "--check" in argv:
        # The comparison is made in memory against the committed files: only names are printed.
        different = diff_against(HERE)
        if different:
            print("File diversi dal generatore:")
            for name in different:
                print(f"  {name}")
            return 1
        print(f"Corpus coerente con il generatore ({len(build_all())} file).")
        return 0
    names = write_all(HERE)
    print(f"Generati {len(names)} file in {HERE.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
