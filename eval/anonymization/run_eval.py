"""Run the anonymizer pipeline (rules + NER model) on the synthetic sets (in-process, offline).

The weights are read from ``ANON_MODEL_DIR`` (default ``.cache/llw-models/current``) and checked
against ``model.lock.json``; if they are missing or altered the run stops with exit 1 and the
instruction to run ``fetch_model.py`` (plan 006, step 14).
"""

import importlib
import os
import re
import sys
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
for _path in (HERE, HERE.parents[1] / "services" / "anonymizer"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from llw_anonymizer.ner import NerBackend, NerError  # noqa: E402
from llw_anonymizer.pipeline import AnalysisResult, analyze  # noqa: E402
from llw_eval_anon.cli import run  # noqa: E402
from llw_eval_anon.gold import GoldSet  # noqa: E402
from llw_eval_anon.metrics import Prediction  # noqa: E402

_STABILITY_TYPES = (
    "CF",
    "PIVA",
    "IBAN",
    "EMAIL",
    "TARGA",
    "TELEFONO",
    "RG",
    "DATA_NASCITA",
    "PERSONA",
    "SOCIETA",
    "INDIRIZZO",
)
_TITLES = re.compile(
    r"\b(avv|dott|dott\.ssa|dr|sig|sig\.ra|prof|ing|geom|rag|arch|notaio)\b\.?",
    re.IGNORECASE,
)
_LEGAL_FORMS = re.compile(
    r"\b(s\.?\s?r\.?\s?l\.?s?|s\.?\s?p\.?\s?a|s\.?\s?a\.?\s?s|s\.?\s?n\.?\s?c)\b\.?",
    re.IGNORECASE,
)
_MONTHS = "gen feb mar apr mag giu lug ago set ott nov dic".split()


DEFAULT_MODEL_DIR = HERE.parents[1] / ".cache" / "llw-models" / "current"
FETCH_HINT = (
    "ERRORE: pesi del modello assenti o alterati. Eseguire: uv run --directory "
    "services/anonymizer python scripts/fetch_model.py --dest ../../.cache/llw-models/current"
)


class WeightsMissing(Exception):
    pass


@cache
def _backend() -> NerBackend:
    module: Any = importlib.import_module("llw_anonymizer.ner.hf_backend")
    model_dir = Path(os.environ.get("ANON_MODEL_DIR") or DEFAULT_MODEL_DIR)
    threads = int(os.environ.get("ANON_NUM_THREADS") or "4")
    try:
        backend: NerBackend = module.load(model_dir, threads)
    except NerError:
        raise WeightsMissing() from None
    return backend


_RESULTS: dict[str, AnalysisResult] = {}


def _analysis(text: str) -> AnalysisResult:
    """One pipeline run per text: predict and stability share it."""
    if text not in _RESULTS:
        _RESULTS[text] = analyze(text, [], _backend())
    return _RESULTS[text]


def predict(text: str) -> Sequence[Prediction]:
    return [Prediction(str(s.type), s.start, s.end) for s in _analysis(text).spans]


def _date_key(value: str) -> str:
    """Independent date parser: ``yyyy-mm-dd`` from the forms used in the corpus."""
    numeric = re.fullmatch(r"([0-9]{1,2})[/.-]([0-9]{1,2})[/.-]([0-9]{2,4})", value)
    if numeric:
        day, month, year = (int(g) for g in numeric.groups())
    else:
        textual = re.fullmatch(r"([0-9]{1,2})\D*\s+([a-z]+)\.?\s+([0-9]{4})", value.lower())
        if textual is None:
            return value.lower()
        day, year = int(textual.group(1)), int(textual.group(3))
        month = _MONTHS.index(textual.group(2)[:3]) + 1
    if year < 100:
        year += 2000 if year < 70 else 1900
    return f"{year:04d}-{month:02d}-{day:02d}"


def _gold_key(type_: str, value: str) -> str:
    """Independent normalization (does not use the one of the pseudonymizer)."""
    if type_ in ("CF", "IBAN", "TARGA"):
        return re.sub(r"[\s-]", "", value).upper()
    if type_ == "PIVA":
        return re.sub(r"[^0-9]", "", value)
    if type_ == "TELEFONO":
        digits = re.sub(r"[^0-9]", "", value)
        if digits.startswith("0039"):
            return digits[4:]
        return digits[2:] if value.lstrip().startswith(("+39", "(+39)")) else digits
    if type_ == "RG":
        number, year = value.split("/")
        full_year = int(year) + (2000 if int(year) < 70 else 1900) if len(year) == 2 else int(year)
        return f"{int(number)}/{full_year}"
    if type_ == "DATA_NASCITA":
        return _date_key(value)
    if type_ == "PERSONA":
        words = re.sub(r"[^\w\s]", " ", _TITLES.sub(" ", value).casefold()).split()
        return " ".join(sorted(words))
    if type_ == "SOCIETA":
        name = _LEGAL_FORMS.sub(lambda m: re.sub(r"\W", "", m.group(0)).lower() + " ", value)
        return " ".join(re.sub(r"[^\w\s]", " ", name.casefold()).split())
    if type_ == "INDIRIZZO":
        # Abbreviated toponyms are the same street ("C.da" = "Contrada", D8).
        text = value.casefold()
        for short, full in _TOPONYMS.items():
            text = re.sub(r"(?<!\w)" + re.escape(short) + r"(?!\w)", full, text)
        return " ".join(re.sub(r"[^\w\s/]", " ", text).split())
    return value.lower()


_TOPONYMS = {
    "v.le": "viale",
    "p.zza": "piazza",
    "p.za": "piazza",
    "p.le": "piazzale",
    "c.so": "corso",
    "str.": "strada",
    "loc.": "localita",
    "località": "localita",
    "fraz.": "frazione",
    "c.da": "contrada",
}
_INITIAL_TOKEN = re.compile(r"^[^\W\d_]\.?$")


def _reduced_person(value: str) -> bool:
    """Surname alone or with an initial: excluded from the stability check (plan 006, step 3)."""
    words = _TITLES.sub(" ", value).split()
    # A particle belongs to the surname: "Lo Iacono" and "Di Bartolo" are a surname alone.
    words = [w for w in words if w.casefold() not in _PARTICLES] or words
    return len(words) <= 1 or any(_INITIAL_TOKEN.match(w) for w in words)


_PARTICLES = frozenset(
    {"de", "di", "del", "della", "dello", "dal", "dalla", "lo", "la", "van", "von"}
)


def _same_company(keys: set[tuple[str, str]]) -> bool:
    """A company named in full and by its bare name legitimately share a pseudonym (D8).

    Only the bare form (no legal form) of the longest name qualifies: "Rossi srl" and "Rossi".
    """
    if any(type_ != "SOCIETA" for type_, _ in keys):
        return False
    names = sorted((name for _, name in keys), key=len, reverse=True)
    full, bare = names[0].split(), names[1:]
    return all(b.split() == full[: len(b.split())] and not _LEGAL_KEY.search(b) for b in bare)


_LEGAL_KEY = re.compile(r"\b(srls?|spa|sas|snc)\b")


def stability(gold: GoldSet) -> list[str]:
    """Documents where equal values do not share a pseudonym, or different values do."""
    unstable: list[str] = []
    for doc in gold.documents:
        result = _analysis(doc.text)
        tokens_by_key: dict[tuple[str, str], set[str]] = {}
        keys_by_token: dict[str, set[tuple[str, str]]] = {}
        for entity in doc.entities:
            if entity.type not in _STABILITY_TYPES:
                continue
            if entity.type == "PERSONA" and _reduced_person(entity.value):
                continue  # depends on linking (D8), measured by the anonymizer unit tests
            token = next(
                (
                    t
                    for s, t in zip(result.spans, result.pseudonyms, strict=True)
                    if s.start <= entity.start
                    and s.end >= entity.end
                    and str(s.type) == entity.type
                ),
                None,
            )
            if token is None:
                continue  # a miss is a recall problem, measured elsewhere
            key = (entity.type, _gold_key(entity.type, entity.value))
            tokens_by_key.setdefault(key, set()).add(token)
            keys_by_token.setdefault(token, set()).add(key)
        if any(len(v) > 1 for v in tokens_by_key.values()) or any(
            len(v) > 1 and not _same_company(v) for v in keys_by_token.values()
        ):
            unstable.append(doc.doc_id)
    return unstable


def main(argv: list[str]) -> int:
    try:
        _backend()
    except WeightsMissing:
        print(FETCH_HINT)
        return 1
    return run(argv, predict, HERE, stability=stability)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
