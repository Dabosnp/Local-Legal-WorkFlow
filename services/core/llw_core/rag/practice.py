"""Practice recognition from the folder names of the archive (plan 010, step 3; D2-D4, D6).

The question is compared with the names of the folders at every level. Matching rules (D3):
lowercase, no accents, punctuation as separators; generic words are ignored; a word found in the
name of many folders weighs less (so "decreti" or "2024" alone never select a practice); typos
are tolerated by an edit distance of 1 (words from 5 characters) or 2 (from 9), numbers are
exact. The best score wins; the deepest folder beats its ancestor when they match the same words;
two branches with the same score are an ambiguity (at most ``MAX_AMBIGUOUS`` candidates).

Folder names are client names: nothing here logs and no name is in a ``repr`` (INV-5).
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final, Literal

from llw_core.rag.catalog import FolderCatalog, FolderNode
from llw_core.rag.query_filters import RESET_PHRASE

MAX_AMBIGUOUS: Final = 8
MAX_QUESTION_WORDS: Final = 60
_MAX_TEXT_CHARS: Final = 4_000
_FUZZY_MIN_CHARS: Final = 5
_FUZZY_LONG_CHARS: Final = 9
_COMMON_RATIO: Final = 0.2
_COMMON_MIN_NODES: Final = 3
_COMMON_MIN_CATALOG: Final = 10  # in a tiny catalog every word is shared
_COMMON_WEIGHT: Final = 0.2
_MIN_SCORE: Final = 0.5

WARNING_CATALOG_TOO_BIG: Final = (
    "L'archivio ha troppe cartelle per riconoscere la pratica dal nome: "
    "la ricerca avviene su tutto l'archivio."
)

# Words that never identify a practice: document-type words used in folder names, company forms,
# titles, articles and prepositions, and the question words. A constant of the module: change it
# here (and in the tests) when the clients' naming conventions ask for it (DEBT).
GENERIC_WORDS: Final = frozenset(
    "pratica pratiche fascicolo fascicoli cliente clienti causa cause contro vs srl spa snc sas "
    "avv avvocato dott dottor dottoressa prof ing geom sig sigra studio "
    "il lo la i gli le un uno una di a da in con su per tra fra "
    "del dello della dei degli delle dell al allo alla ai agli alle all "
    "dal dallo dalla dai dagli dalle dall nel nello nella nei negli nelle nell "
    "sul sullo sulla sui sugli sulle sull e ed o ma che chi cui non ha ho hanno "
    "qual quale quali come cosa cose quando dove quanto quanta quanti quante perche "
    "sono era ci c mi si se mio mia suo sua loro questo questa quello quella "
    "archivio documento documenti anche dopo prima tutti tutte ogni altro altra altri altre "
    "essere stato stata stati fare fatto puo possono deve devono dice dicono parla riguarda".split()
)

_NOT_WORD = re.compile(r"[^0-9a-z]+")
_CHOICE = re.compile(r"^\s*(?:(?:la|il|n|nr|numero)\.?\s*)?(\d{1,2})\s*[.)]?\s*$", re.IGNORECASE)


def normalize(text: str) -> str:
    """Lowercase, accents removed, anything that is not a letter or digit is one space."""
    folded = unicodedata.normalize("NFKD", text).lower()
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return _NOT_WORD.sub(" ", plain).strip()


def words(text: str) -> list[str]:
    """Identifying words: normalized, not generic, single letters dropped (digits kept)."""
    return [
        w for w in normalize(text).split() if w not in GENERIC_WORDS and (len(w) > 1 or w.isdigit())
    ]


def edit_distance(a: str, b: str, limit: int) -> int:
    """Damerau-Levenshtein (adjacent transposition as one edit); ``limit + 1`` when over it."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous2: list[int] = []
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                value = min(value, previous2[j - 2] + 1)
            current[j] = value
        if min(current) > limit:
            return limit + 1
        previous2, previous = previous, current
    return previous[-1]


def allowed_distance(a: str, b: str) -> int:
    if a.isdigit() or b.isdigit():
        return 0
    shortest = min(len(a), len(b))
    if shortest >= _FUZZY_LONG_CHARS:
        return 2
    return 1 if shortest >= _FUZZY_MIN_CHARS else 0


class FuzzyVocabulary:
    """Keywords with exact and typo-tolerant lookup (same rules for folders and file names)."""

    def __init__(self, keywords: Iterable[str]) -> None:
        self._exact = frozenset(keywords)
        self._by_length: dict[int, list[str]] = {}
        for keyword in self._exact:
            if not keyword.isdigit() and len(keyword) >= _FUZZY_MIN_CHARS:
                self._by_length.setdefault(len(keyword), []).append(keyword)

    def __contains__(self, word: str) -> bool:
        return word in self._exact

    def lookup(self, word: str) -> list[str]:
        found = [word] if word in self._exact else []
        if word.isdigit() or len(word) < _FUZZY_MIN_CHARS:
            return found
        for length in range(len(word) - 2, len(word) + 3):
            for keyword in self._by_length.get(length, ()):
                if keyword == word:
                    continue
                limit = allowed_distance(word, keyword)
                if limit == 1 and word[:2] != keyword[:2] and word[-2:] != keyword[-2:]:
                    continue  # one edit leaves one end of a 5+ letter word intact
                if limit and edit_distance(word, keyword, limit) <= limit:
                    found.append(keyword)
        return found


def is_reset(text: str) -> bool:
    return RESET_PHRASE.search(text) is not None


def parse_choice(text: str) -> int | None:
    """``3``, ``la 3``, ``n. 3``: a number alone chooses an item of the last list (D4)."""
    found = _CHOICE.match(text)
    return int(found.group(1)) if found else None


def select_candidate(number: int, candidates: tuple[FolderNode, ...]) -> FolderNode | None:
    return candidates[number - 1] if 1 <= number <= len(candidates) else None


@dataclass(frozen=True)
class PracticeMatch:
    kind: Literal["none", "match", "ambiguous", "too_many"]
    node: FolderNode | None = field(default=None, repr=False)
    candidates: tuple[FolderNode, ...] = field(default=(), repr=False)
    terms: frozenset[str] = field(default=frozenset(), repr=False)
    warning: str | None = None


_NONE = PracticeMatch("none")


class PracticeMatcher:
    """Index over one catalog; build once, match many questions."""

    def __init__(self, catalog: FolderCatalog, max_nodes: int = 20_000) -> None:
        self.catalog = catalog
        self._too_big = len(catalog.nodes) > max_nodes
        self._nodes = catalog.nodes
        if self._too_big:
            return
        index = {n.path: i for i, n in enumerate(self._nodes)}
        self._own: list[frozenset[str]] = [frozenset(words(n.name)) for n in self._nodes]
        self._chain: list[tuple[int, ...]] = []
        for node in self._nodes:
            parts = node.path.split("/")
            self._chain.append(tuple(index["/".join(parts[:k])] for k in range(1, len(parts) + 1)))
        self._owners: dict[str, list[int]] = {}
        for i, own in enumerate(self._own):
            for keyword in own:
                self._owners.setdefault(keyword, []).append(i)
        total = len(self._nodes)
        self._weight: dict[str, float] = {
            k: (
                _COMMON_WEIGHT
                if total >= _COMMON_MIN_CATALOG
                and len(owned) >= _COMMON_MIN_NODES
                and len(owned) > _COMMON_RATIO * total
                else 1.0
            )
            for k, owned in self._owners.items()
        }
        self._vocab = FuzzyVocabulary(self._owners)

    def match(self, text: str) -> PracticeMatch:
        if self._too_big:
            return PracticeMatch("none", warning=WARNING_CATALOG_TOO_BIG)
        distinct = list(dict.fromkeys(words(text[:_MAX_TEXT_CHARS])))[:MAX_QUESTION_WORDS]
        matched_by: dict[str, set[str]] = {}
        for word in distinct:
            for keyword in self._vocab.lookup(word):
                matched_by.setdefault(keyword, set()).add(word)
        if not matched_by:
            return _NONE
        scored: dict[int, tuple[float, frozenset[str]]] = {}
        starts = {i for k in matched_by for i in self._owners[k]}
        for i in starts:
            if not any(k in matched_by for k in self._own[i]):
                continue  # a practice must be named by its own folder, not only by an ancestor
            keywords = {k for j in self._chain[i] for k in self._own[j] if k in matched_by}
            score = sum(self._weight[k] for k in keywords)
            if score >= _MIN_SCORE:
                terms = frozenset(w for k in keywords for w in matched_by[k])
                scored[i] = (score, terms)
        if not scored:
            return _NONE
        best = max(score for score, _ in scored.values())
        tied = [i for i, (score, _) in scored.items() if abs(score - best) < 1e-9]
        paths = {self._nodes[i].path for i in tied}
        keep = [i for i in tied if not any(p.startswith(self._nodes[i].path + "/") for p in paths)]
        keep.sort(key=lambda i: self._nodes[i].path)
        terms = frozenset().union(*(scored[i][1] for i in keep))
        candidates = tuple(self._nodes[i] for i in keep)
        if len(candidates) == 1:
            return PracticeMatch("match", candidates[0], (), terms)
        if len(candidates) > MAX_AMBIGUOUS:
            return PracticeMatch("too_many", None, (), terms)
        return PracticeMatch("ambiguous", None, candidates, terms)
