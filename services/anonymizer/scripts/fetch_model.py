"""Download or verify the NER weights listed in ``model.lock.json`` (stdlib only, plan 006).

Usage:
    python scripts/fetch_model.py --dest <dir> [--verify-only] [--lock <file>] [--base-url <url>]

Used by the ``weights`` stage of the Dockerfile, by ``eval-anon`` on the host and by CI. Files
whose size and SHA-256 already match are not downloaded again. Exit code 0 on success, 1 on any
error; on error the partial files are removed. Output: file names and counts only.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from llw_anonymizer.weights import (  # noqa: E402
    DEFAULT_BASE_URL,
    DEFAULT_LOCK,
    WeightsError,
    fetch,
    load_lock,
    verify_dir,
)


def _option(argv: list[str], name: str) -> str | None:
    if name not in argv:
        return None
    index = argv.index(name)
    if index + 1 >= len(argv):
        raise WeightsError("valore mancante per " + name)
    return argv[index + 1]


def main(argv: list[str]) -> int:
    try:
        dest_value = _option(argv, "--dest")
        if dest_value is None:
            print("ERRORE: --dest e obbligatorio")
            return 1
        dest = Path(dest_value)
        lock = load_lock(Path(_option(argv, "--lock") or DEFAULT_LOCK))
        if "--verify-only" in argv:
            bad = verify_dir(dest, lock)
            for name in bad:
                print(f"File mancante o alterato: {name}")
            if bad:
                return 1
            print(f"Pesi verificati ({len(lock.files)} file).")
            return 0
        fetched = fetch(dest, lock, _option(argv, "--base-url") or DEFAULT_BASE_URL)
        bad = verify_dir(dest, lock)
        if bad:
            for name in bad:
                print(f"File mancante o alterato: {name}")
            return 1
        print(f"Pesi pronti ({len(lock.files)} file, scaricati {len(fetched)}).")
        return 0
    except WeightsError as exc:
        print(f"ERRORE: {exc}")
        return 1
    except (OSError, ValueError, KeyError) as exc:
        # Network or file errors: class name only, never URLs with tokens nor contents.
        print(f"ERRORE: download o lettura non riusciti ({type(exc).__name__})")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
