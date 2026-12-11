"""Relevance independent of the size of the archive (plan 010, step 6; D8, D10, T-38).

A passage answers a question when enough of the question's content terms are in it. The
coverage is a fraction between 0 and 1 computed from the terms and one passage only, so it is
the same with 10 or 10,000 passages in the index (the absolute BM25 score it replaces was not).
File names are matched with the same rules as folder names (``rag/practice.py``).

Terms and names are client data: nothing here logs and no term is in a ``repr`` (INV-5).
"""

from collections.abc import Collection
from typing import Final

from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.practice import FuzzyVocabulary, normalize, words

MAX_FILE_MATCHES: Final = 200
_STEM_MIN_CHARS: Final = 5
_STEM_SLACK: Final = 3
_COMMON_RATIO: Final = 0.2
_COMMON_MIN_FILES: Final = 3
_COMMON_MIN_CATALOG: Final = 10
_COMMON_WEIGHT: Final = 0.2
_MIN_SCORE: Final = 0.5


# Request and overview words ("parlami", "riassumi", "resoconto", "complessivo", "contenuti"...):
# they ask for something but never say what, so they are no content terms (plan 010, step 14).
# Kept apart from GENERIC_WORDS: those are also dropped when matching folder names, these are
# not. Typos are tolerated with the folder-name rules (5+ letters, edit distance 1 or 2, one end
# of the word intact), so "conmtenuti" is "contenuti" but "contenzioso" is not.
REQUEST_WORDS: Final = frozenset(
    "parlami parlarmi dimmi dirmi raccontami descrivi descrivimi illustrami spiegami spiega "
    "riassumi riassumimi riassunto riassuntivo riepilogo riepilogami sintesi sintetizza "
    "sintetico resoconto panoramica quadro generale generali complessivo complessiva "
    "complessivi complessive insieme contenuto contenuti fammi dammi mostrami elenca elencami "
    "elenco informazioni informazione info stato punto situazione tutto sapere sai sa vorrei "
    "voglio puoi potresti favore grazie dettagli breve brevemente cosa cose "
    "sulla sul sullo sui sugli sulle".split()
)
_REQUEST_VOCAB: Final = FuzzyVocabulary(REQUEST_WORDS)


def is_request_word(word: str) -> bool:
    return bool(_REQUEST_VOCAB.lookup(word))


def content_terms(question: str, practice_terms: Collection[str] = frozenset()) -> tuple[str, ...]:
    """Identifying words of the question, without those that named the practice or only ask."""
    skip = set(practice_terms)
    return tuple(
        dict.fromkeys(w for w in words(question) if w not in skip and not is_request_word(w))
    )


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n


def _same_stem(term: str, word: str) -> bool:
    if term == word:
        return True
    if term.isdigit() or word.isdigit():
        return False
    shortest = min(len(term), len(word))
    if shortest < _STEM_MIN_CHARS:
        return False
    return _common_prefix(term, word) >= max(_STEM_MIN_CHARS, shortest - _STEM_SLACK)


def coverage(terms: tuple[str, ...], text: str) -> float:
    """Fraction of ``terms`` found in ``text`` (exact word, or shared stem for long words)."""
    if not terms:
        return 0.0
    present = set(normalize(text).split())
    long_words = [w for w in present if len(w) >= _STEM_MIN_CHARS and not w.isdigit()]
    found = sum(
        1
        for term in terms
        if term in present
        or (len(term) >= _STEM_MIN_CHARS and any(_same_stem(term, w) for w in long_words))
    )
    return found / len(terms)


class FileNameMatcher:
    """Index over the file names of one catalog (D8); build once, match many questions."""

    def __init__(self, catalog: FolderCatalog) -> None:
        self._files = catalog.files
        self._words: list[frozenset[str]] = []
        self._owners: dict[str, list[int]] = {}
        for i, entry in enumerate(self._files):
            stem = entry.name.rsplit(".", 1)[0]
            own = frozenset(words(stem))
            self._words.append(own)
            for word in own:
                self._owners.setdefault(word, []).append(i)
        total = len(self._files)
        self._weight = {
            w: (
                _COMMON_WEIGHT
                if total >= _COMMON_MIN_CATALOG
                and len(owned) >= _COMMON_MIN_FILES
                and len(owned) > _COMMON_RATIO * total
                else 1.0
            )
            for w, owned in self._owners.items()
        }
        self._vocab = FuzzyVocabulary(self._owners)

    def match(
        self,
        terms: tuple[str, ...],
        rel_prefix: str | None = None,
        rel_prefixes_any: tuple[str, ...] | None = None,
    ) -> tuple[int, ...]:
        """Document ids whose name matches the terms, best first, at most 200."""
        keywords: set[str] = set()
        for term in terms:
            keywords.update(self._vocab.lookup(term))
        if not keywords:
            return ()
        one = None if rel_prefix is None else rel_prefix.strip("/") + "/"
        many = (
            None
            if rel_prefixes_any is None
            else tuple(p.strip("/") + "/" for p in rel_prefixes_any)
        )
        scored: list[tuple[float, int]] = []
        candidates = {i for k in keywords for i in self._owners[k]}
        for i in candidates:
            entry = self._files[i]
            if one is not None and not entry.rel_path.startswith(one):
                continue
            if many is not None and not entry.rel_path.startswith(many):
                continue
            score = sum(self._weight[k] for k in self._words[i] if k in keywords)
            if score >= _MIN_SCORE:
                scored.append((score, entry.doc_id))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return tuple(doc_id for _, doc_id in scored[:MAX_FILE_MATCHES])
