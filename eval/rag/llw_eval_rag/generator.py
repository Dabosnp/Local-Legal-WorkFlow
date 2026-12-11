"""Deterministic generator of the synthetic archive, its manifest and the gold set (INV-7).

``build_corpus`` returns everything in memory; nothing is written by this module except through
``write_corpus``. Generated files live under ``.cache/`` and are never versioned; the manifest
and the gold files (they contain no real data) are.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass, field
from typing import Any

from llw_eval_rag import render, templates, vocab

SEED = 8008
N_DOCS = 200
N_PDF_TEXT, N_PDF_SCAN, N_DOCX = 104, 52, 44
N_LOW_TEXT = 4
N_CLIENTS = 20
SCHEMA_VERSION = 1

# Gold set sizes (answerable questions per split and format).
DEV_PICKS = {"pdf-text": 16, "pdf-scan": 10, "docx": 10}
HOLDOUT_PICKS = {"pdf-text": 7, "pdf-scan": 4, "docx": 5}
N_UNANSWERABLE = {"dev": 8, "holdout": 4}
# Gold set v2 (plan 009, D18): added next to v1, which stays byte for byte as it was.
V2_PICKS = {
    "dev": {"parafrasi": 6, "numero": 3, "filtro": 4, "quasi_pertinente": 5},
    "holdout": {"parafrasi": 3, "numero": 2, "filtro": 2, "quasi_pertinente": 3},
}
CATEGORIES = ("parafrasi", "filtro", "numero", "quasi_pertinente")


@dataclass
class Corpus:
    files: dict[str, bytes] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)
    gold: dict[str, dict[str, Any]] = field(default_factory=dict)
    gold_v2: dict[str, dict[str, Any]] = field(default_factory=dict)
    gold_v3: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Source text per document (never versioned): PDF -> list of page texts; DOCX -> list of
    # (section, paragraph, text). Used by the gold-set tests, not by the pipeline.
    sources: dict[str, Any] = field(default_factory=dict)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def split_of(rel_path: str) -> str:
    return "dev" if int(_sha(rel_path.encode("utf-8"))[:8], 16) % 10 < 7 else "holdout"


def _clients(rng: random.Random) -> list[str]:
    names = vocab.MALE_NAMES + vocab.FEMALE_NAMES
    surnames = list(vocab.SURNAMES + vocab.ACCENTED_SURNAMES)
    rng.shuffle(surnames)
    clients = []
    for index in range(N_CLIENTS):
        clients.append(f"{surnames[index % len(surnames)]} {rng.choice(names)} {index + 1:02d}")
    return clients


def _formats(rng: random.Random) -> list[str]:
    formats = ["pdf-text"] * N_PDF_TEXT + ["pdf-scan"] * N_PDF_SCAN + ["docx"] * N_DOCX
    rng.shuffle(formats)
    return formats


def _paths(i: int, kind: str, fmt: str, clients: list[str]) -> str:
    ext = "docx" if fmt == "docx" else "pdf"
    stem = f"{templates.KIND_NAMES[kind].capitalize()} {i:03d}"
    if i == 5:
        stem += " - copia (Pirrò) n. 2"
    if i % 17 == 0:
        folder = "" if (i // 17) % 2 == 0 else "Modelli/"
        return f"{folder}{stem}.{ext}"
    client = clients[i % N_CLIENTS]
    fascicolo = f"Fascicolo {2023 + (i // N_CLIENTS) % 3}-{(i // 7) % 40 + 1:03d}"
    return f"{client}/{fascicolo}/{stem}.{ext}"


def build_corpus(seed: int = SEED, limit: int | None = None) -> Corpus:
    rng = random.Random(f"llw-rag-{seed}")
    clients = _clients(rng)
    formats = _formats(rng)
    corpus = Corpus()
    entries: dict[str, dict[str, Any]] = {}
    gold_pool: dict[str, dict[str, list[dict[str, Any]]]] = {"dev": {}, "holdout": {}}
    v2_pool: dict[str, list[dict[str, Any]]] = {"dev": [], "holdout": []}
    scan_seen = 0
    for i in range(N_DOCS if limit is None else limit):
        kind = templates.KINDS[i % len(templates.KINDS)]
        fmt = formats[i]
        doc_rng = random.Random(f"{seed}:{i}")
        content = templates.build_content(kind, i, doc_rng, with_table=(i % 8 == 0))
        rel = _paths(i, kind, fmt, clients)
        low_text = False
        positions: dict[str, Any] = {}
        pages: int | None
        if fmt == "docx":
            docx = render.render_docx(content)
            data, pages, positions = docx.data, None, dict(docx.fact_positions)
            corpus.sources[rel] = docx.paragraphs
        elif fmt == "pdf-scan":
            scan_seen += 1
            low_text = scan_seen > N_PDF_SCAN - N_LOW_TEXT and limit is None
            scan = render.render_scan(content, f"{seed}:scan:{i}", low_text=low_text)
            data, pages, positions = scan.data, scan.pages, dict(scan.fact_pages)
            corpus.sources[rel] = scan.page_texts
        else:
            text = render.render_pdf(content)
            data, pages, positions = text.data, text.pages, dict(text.fact_pages)
            corpus.sources[rel] = text.page_texts
        corpus.files[rel] = data
        entries[rel] = {
            "path": rel,
            "type": fmt,
            "act": kind,
            "pages": pages,
            "sha256": _sha(data),
            "low_text": low_text,
            "in_schema": rel.count("/") >= 2,
            "split": split_of(rel),
        }
        if low_text:
            continue
        for fact in content.facts:
            expected: dict[str, Any] = {"path": rel, "snippet": fact.sentence}
            if fmt == "docx":
                section, paragraph = positions[fact.fact_id]
                expected.update({"page": None, "section": section, "paragraph": paragraph})
            else:
                expected.update({"page": positions[fact.fact_id], "section": None,
                                 "paragraph": None})  # fmt: skip
            gold_pool[split_of(rel)].setdefault(fmt, []).append(
                {"question": fact.question, "expected": expected, "fact": fact.fact_id}
            )
            if fmt != "pdf-scan":
                v2_pool[split_of(rel)].append(
                    {
                        "path": rel, "expected": expected, "fact": fact.fact_id,
                        "sentence": fact.sentence, "surname": content.party, "rg": content.rg,
                        "kind": templates.KIND_NAMES[kind],
                    }
                )  # fmt: skip
    _add_specials(corpus, entries, clients, seed)
    corpus.manifest = {
        "schema_version": SCHEMA_VERSION,
        "seed": seed,
        "synthetic": True,
        "files": [entries[key] for key in sorted(entries)],
    }
    corpus.gold = _build_gold(gold_pool, seed)
    corpus.gold_v2 = _build_gold_v2(v2_pool, seed)
    corpus.gold_v3 = _build_gold_v3(v2_pool, sorted(entries), seed)
    return corpus


def _add_specials(
    corpus: Corpus, entries: dict[str, dict[str, Any]], clients: list[str], seed: int
) -> None:
    base = f"{clients[0]}/Fascicolo 2023-001/"
    content = templates.build_content("diffida", 900, random.Random(f"{seed}:special"), False)
    encrypted = render.render_pdf(content, encrypt=True).data
    valid = render.render_pdf(content).data
    corrupt = valid[: len(valid) * 6 // 10] + b"\x00garbage-synthetic\x00"
    specials = {
        "Atto cifrato.pdf": (encrypted, "pdf-encrypted"),
        "Atto corrotto.pdf": (corrupt, "pdf-corrupt"),
        "Vecchio formato.doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"synthetic" * 20, "unsupported"),
        "~$Atto temporaneo.docx": (b"temporary lock file", "temp"),
    }  # fmt: skip
    for name, (data, kind) in specials.items():
        rel = base + name
        corpus.files[rel] = data
        entries[rel] = {
            "path": rel, "type": kind, "act": None, "pages": None, "sha256": _sha(data),
            "low_text": False, "in_schema": True, "split": "none",
        }  # fmt: skip


def _build_gold(
    pool: dict[str, dict[str, list[dict[str, Any]]]], seed: int
) -> dict[str, dict[str, Any]]:
    rng = random.Random(f"{seed}:gold")
    out: dict[str, dict[str, Any]] = {}
    for split, picks in (("dev", DEV_PICKS), ("holdout", HOLDOUT_PICKS)):
        questions: list[dict[str, Any]] = []
        for fmt, count in picks.items():
            candidates = pool[split].get(fmt, [])
            by_doc: dict[str, dict[str, Any]] = {}
            for candidate in candidates:  # one question per document
                by_doc.setdefault(candidate["expected"]["path"], candidate)
            chosen = sorted(by_doc)
            rng.shuffle(chosen)
            for path in chosen[:count]:
                questions.append(by_doc[path])
        for n in range(N_UNANSWERABLE[split]):
            code = 90000 + rng.randint(0, 9999) + n * 10000
            questions.append(
                {
                    "question": f"Qual è la targa dell'autovettura indicata nella perizia del "
                    f"procedimento n. {code}/2031?",
                    "expected": None,
                }
            )
        rng.shuffle(questions)
        entries = []
        for number, q in enumerate(questions, start=1):
            expected = q["expected"]
            entries.append(
                {
                    "id": f"{split}-{number:03d}",
                    "question": q["question"],
                    "kind": "answerable" if expected else "unanswerable",
                    "expected": [expected] if expected else [],
                }
            )
        out[split] = {
            "schema_version": SCHEMA_VERSION,
            "synthetic": True,
            "questions": entries,
        }
    return out


_INVOICE = re.compile(r"fattura n\. (\S+)\.")


def _build_gold_v2(pool: dict[str, list[dict[str, Any]]], seed: int) -> dict[str, dict[str, Any]]:
    """Gold set v2: paraphrases, filters, bare numbers and near-miss unanswerable questions."""
    rng = random.Random(f"{seed}:gold-v2")
    out: dict[str, dict[str, Any]] = {}
    for split, picks in V2_PICKS.items():
        by_doc: dict[str, dict[str, dict[str, Any]]] = {}
        for item in pool[split]:
            by_doc.setdefault(item["path"], {})[item["fact"].rsplit("-", 1)[1]] = item
        docs = sorted(by_doc)
        rng.shuffle(docs)
        filterable = [d for d in docs if d.count("/") >= 2]
        questions: list[dict[str, Any]] = []
        used: set[str] = set()

        def take(candidates: list[str]) -> str | None:
            path = next((d for d in candidates if d not in used), None)
            if path is not None:
                used.add(path)
            return path

        for n in range(picks["parafrasi"]):
            doc = take(docs)
            if doc is None:
                break  # a small corpus (tests): fewer questions
            facts = by_doc[doc]
            if n % 2 == 0:
                item = facts["importo"]
                invoice = _INVOICE.search(item["sentence"])
                assert invoice
                text = (
                    "Qual è l'importo di cui si chiede il pagamento con riferimento alla fattura "
                    f"numero {invoice.group(1)}, nell'atto intestato a {item['surname']}?"
                )
            else:
                item = facts["termine"]
                text = (
                    f"Qual è la scadenza fissata per l'adempimento nel procedimento "
                    f"{item['rg']} della parte {item['surname']}?"
                )
            questions.append({"category": "parafrasi", "question": text,
                              "expected": [item["expected"]]})  # fmt: skip
        for _ in range(picks["numero"]):
            doc = take(docs)
            if doc is None:
                break
            item = by_doc[doc]["importo"]
            invoice = _INVOICE.search(item["sentence"])
            assert invoice
            questions.append({"category": "numero",
                              "question": f"Cosa risulta dovuto per la fattura n. {invoice.group(1)}?",
                              "expected": [item["expected"]]})  # fmt: skip
        for n in range(picks["filtro"]):
            path = take(filterable)
            if path is None:
                break
            item = by_doc[path]["importo"]
            invoice = _INVOICE.search(item["sentence"])
            assert invoice
            client, fascicolo = path.split("/")[0], path.split("/")[1]
            if n % 2 == 0:
                filters = {"cliente": client.split(" ")[0]}
            else:
                filters = {"fascicolo": fascicolo.removeprefix("Fascicolo ")}
            questions.append(
                {
                    "category": "filtro", "filters": filters,
                    "question": f"Quale somma è richiesta per la fattura n. {invoice.group(1)}?",
                    "expected": [item["expected"]],
                }
            )  # fmt: skip
        for n in range(picks["quasi_pertinente"]):
            doc = take(docs)
            if doc is None:
                break
            item = by_doc[doc]["importo"]
            questions.append(
                {
                    "category": "quasi_pertinente", "expected": [],
                    "question": f"Quale somma è richiesta per la fattura n. {1000 + n * 7}/2027 "
                    f"nel {item['kind']} riguardante {item['surname']}?",
                }
            )  # fmt: skip
        rng.shuffle(questions)
        entries = []
        for number, q in enumerate(questions, start=1):
            entry: dict[str, Any] = {
                "id": f"{split}-v2-{number:03d}",
                "question": q["question"],
                "kind": "answerable" if q["expected"] else "unanswerable",
                "expected": q["expected"],
                "category": q["category"],
            }
            if "filters" in q:
                entry["filters"] = q["filters"]
            entries.append(entry)
        out[split] = {"schema_version": 2, "synthetic": True, "questions": entries}
    return out



# Gold set v3 (plan 010, step 11): practice recognition, added next to v1 and v2 (unchanged).
V3_PICKS = {
    "dev": {"intera": 3, "refuso": 3, "ambigua": 2, "inesistente": 2},
    "holdout": {"intera": 2, "refuso": 2, "ambigua": 1, "inesistente": 1},
}


def _typo(client: str) -> str | None:
    """The client folder name with one doubled letter in its longest word (distance 1)."""
    parts = client.split(" ")
    words = [w for w in parts[:-1] if len(w) >= 5]
    if not words:
        return None
    word = max(words, key=len)
    return client.replace(word, word + word[-1], 1)


def _build_gold_v3(
    pool: dict[str, list[dict[str, Any]]], all_paths: list[str], seed: int
) -> dict[str, dict[str, Any]]:
    """Gold set v3: the practice is named in full, with a typo, ambiguously or not at all."""
    rng = random.Random(f"{seed}:gold-v3")
    by_code: dict[str, set[str]] = {}
    for path in all_paths:
        parts = path.split("/")
        if len(parts) >= 3:
            by_code.setdefault(parts[1], set()).add(parts[0])
    shared = sorted(code for code, owners in by_code.items() if 2 <= len(owners) <= 6)
    out: dict[str, dict[str, Any]] = {}
    for split, picks in V3_PICKS.items():
        by_doc: dict[str, dict[str, Any]] = {}
        for item in pool[split]:
            if item["fact"].endswith("-importo") and item["path"].count("/") >= 2:
                by_doc[item["path"]] = item
        docs = sorted(by_doc)
        rng.shuffle(docs)
        questions: list[dict[str, Any]] = []

        def question(item: dict[str, Any], client: str) -> str:
            invoice = _INVOICE.search(item["sentence"])
            assert invoice
            return f"Quale somma è richiesta per la fattura n. {invoice.group(1)} nella pratica {client}?"

        for n in range(picks["intera"] + picks["refuso"]):
            if not docs:
                break
            path = docs.pop()
            item = by_doc[path]
            client = path.split("/")[0]
            typo = _typo(client) if n >= picks["intera"] else None
            named = typo or client
            questions.append(
                {
                    "category": "pratica", "expected_practice": client,
                    "question": question(item, named), "expected": [item["expected"]],
                }
            )  # fmt: skip
        for n in range(picks["ambigua"]):
            if not shared:
                break
            code = shared[(n + (3 if split == "holdout" else 0)) % len(shared)]
            questions.append(
                {
                    "category": "pratica", "expected_practice": "ambiguous", "expected": [],
                    "question": f"Quale somma è richiesta nella pratica {code}?",
                }
            )  # fmt: skip
        for n in range(picks["inesistente"]):
            questions.append(
                {
                    "category": "pratica", "expected_practice": None, "expected": [],
                    "question": f"Quale somma è richiesta per la fattura n. {2000 + n * 11}/2027 "
                    f"nella pratica Zanzibar Ugo {90 + n}?",
                }
            )  # fmt: skip
        rng.shuffle(questions)
        entries = [
            {
                "id": f"{split}-v3-{number:03d}",
                "question": q["question"],
                "kind": "answerable" if q["expected"] else "unanswerable",
                "expected": q["expected"],
                "category": q["category"],
                "expected_practice": q["expected_practice"],
            }
            for number, q in enumerate(questions, start=1)
        ]
        out[split] = {"schema_version": 3, "synthetic": True, "questions": entries}
    return out


def dump_json(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
