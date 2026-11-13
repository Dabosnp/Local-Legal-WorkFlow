"""Run the anonymizer rules on the synthetic gold set (in-process, no network)."""

import re
import sys
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _path in (HERE, HERE.parents[1] / "services" / "anonymizer"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from llw_anonymizer.pseudonymize import pseudonymize  # noqa: E402
from llw_anonymizer.rules import detect  # noqa: E402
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


def predict(text: str) -> Sequence[Prediction]:
    return [Prediction(str(s.type), s.start, s.end) for s in detect(text)]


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
    return len(words) <= 1 or any(_INITIAL_TOKEN.match(w) for w in words)


def stability(gold: GoldSet) -> list[str]:
    """Documents where equal values do not share a pseudonym, or different values do."""
    unstable: list[str] = []
    for doc in gold.documents:
        result = pseudonymize(doc.text, detect(doc.text))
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
            len(v) > 1 for v in keys_by_token.values()
        ):
            unstable.append(doc.doc_id)
    return unstable


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:], predict, HERE, stability=stability))
