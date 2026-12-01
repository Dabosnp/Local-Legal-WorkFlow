"""The committed corpus matches the generator and respects the planned quotas."""

import ast
import collections
import re
import subprocess
import sys
from pathlib import Path

import pytest
from llw_eval_anon import synth_codes, vocab
from llw_eval_anon.gold import GoldSet, load_gold

EVAL_DIR = Path(__file__).resolve().parents[1]
GOLD_PATH = EVAL_DIR / "gold_entities.json"

PUBLIC_MAIL_MARKERS = ("gmail.", "libero.it", "pec.it", "legalmail.it", "yahoo.", "hotmail.")
RESERVED_SUFFIXES = (".example", ".test", "example.com", "example.org", "example.net")


@pytest.fixture(scope="module")
def gold() -> GoldSet:
    return load_gold(GOLD_PATH)


def test_generate_check_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(EVAL_DIR / "generate.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, "corpus non coerente con il generatore"


def test_document_counts(gold: GoldSet) -> None:
    kinds = collections.Counter(d.kind for d in gold.documents)
    for kind in ("atti", "contratti", "email", "verbali", "varianti"):
        assert kinds[kind] == 30
    assert kinds["edge"] == 1 and kinds["bench"] == 1
    assert gold.seed == 20261110 and gold.synthetic


def test_quotas(gold: GoldSet) -> None:
    counts = collections.Counter(e.type for d in gold.documents for e in d.entities)
    for type_ in ("CF", "PIVA", "IBAN"):
        assert counts[type_] >= 150, "quota minima non raggiunta"
    for type_ in ("RG", "TARGA", "TELEFONO", "EMAIL", "DATA_NASCITA"):
        assert counts[type_] >= 80, "quota minima non raggiunta"
    for type_ in ("PERSONA", "SOCIETA", "INDIRIZZO"):
        assert counts[type_] >= 80, "quota minima non raggiunta"
    assert sum(len(d.decoys) for d in gold.documents) >= 150


def test_variant_share(gold: GoldSet) -> None:
    by_type: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for d in gold.documents:
        for e in d.entities:
            by_type[e.type][e.variant] += 1
    for type_ in ("CF", "IBAN", "TELEFONO", "EMAIL", "RG"):
        total = sum(by_type[type_].values())
        plain = by_type[type_]["plain"] + by_type[type_]["dotted"]
        assert (total - plain) / total >= 0.15, "troppe poche varianti"
    assert by_type["CF"]["omocodia"] >= 8 and by_type["CF"]["lowercase"] >= 8
    assert by_type["IBAN"]["spaced"] >= 8
    assert by_type["TELEFONO"]["intl_prefix"] >= 8
    assert by_type["EMAIL"]["pec"] >= 8
    assert by_type["RG"]["undotted"] >= 8


def test_repeated_values_in_at_least_30_documents(gold: GoldSet) -> None:
    def norm(type_: str, value: str) -> str:
        return value.upper().replace(" ", "") if type_ in ("CF", "IBAN") else value

    repeated = 0
    for d in gold.documents:
        seen = collections.Counter(
            (e.type, norm(e.type, e.value)) for e in d.entities if e.type in ("CF", "IBAN")
        )
        if any(n >= 2 for n in seen.values()):
            repeated += 1
    assert repeated >= 30


def test_every_email_uses_a_reserved_domain(gold: GoldSet) -> None:
    for d in gold.documents:
        for e in d.entities:
            if e.type == "EMAIL":
                domain = e.value.rsplit("@", 1)[1]
                if not domain.endswith(RESERVED_SUFFIXES):
                    pytest.fail(f"dominio non riservato in {d.doc_id}")


def test_no_public_mail_domain_nor_key_prefix(gold: GoldSet) -> None:
    for d in gold.documents:
        lowered = d.text.lower()
        if any(marker in lowered for marker in PUBLIC_MAIL_MARKERS):
            pytest.fail(f"dominio pubblico in {d.doc_id}")
        if "sk-" in lowered:
            pytest.fail(f"prefisso di chiave in {d.doc_id}")


def test_entities_do_not_overlap_decoys(gold: GoldSet) -> None:
    for d in gold.documents:
        for e in d.entities:
            for x in d.decoys:
                if e.start < x.end and x.start < e.end:
                    pytest.fail(f"entita sovrapposta a un decoy in {d.doc_id}")


def test_checksums_of_gold_codes(gold: GoldSet) -> None:
    for d in gold.documents:
        for e in d.entities:
            invalid = e.variant == "checksum_invalid"
            if e.type == "CF":
                cf = e.value.upper()
                ok = synth_codes.cf_check_char(cf[:15]) == cf[15]
            elif e.type == "PIVA":
                ok = synth_codes.piva_check_digit(e.value[:10]) == e.value[10]
            elif e.type == "IBAN" and e.value.upper().startswith("IT"):
                iban = "".join(e.value.split())
                ok = int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1
            else:
                continue
            if ok == invalid:
                pytest.fail(f"checksum incoerente con la variante in {d.doc_id}")


def test_edge_cases_cover_start_and_end(gold: GoldSet) -> None:
    edge = next(d for d in gold.documents if d.kind == "edge")
    assert any(e.start == 0 for e in edge.entities)
    assert any(e.end == len(edge.text) for e in edge.entities)


def test_bench_document_is_about_2000_words(gold: GoldSet) -> None:
    bench = next(d for d in gold.documents if d.doc_id == "bench-2000")
    assert 1900 <= len(bench.text.split()) <= 2300


def test_corpus_files_use_lf_only() -> None:
    for path in (EVAL_DIR / "corpus").glob("*.txt"):
        if b"\r" in path.read_bytes():
            pytest.fail(f"CR nel corpus: {path.name}")


def test_eval_package_never_imports_the_rules() -> None:
    for path in (EVAL_DIR / "llw_eval_anon").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                if name.startswith("llw_anonymizer"):
                    pytest.fail(f"import vietato in {path.name}")


_INITIAL = re.compile(r"(?:^|\s)[A-ZÀ-Ý]\.(?:\s|$)")
_ALL_SURNAMES = frozenset(vocab.SURNAMES + vocab.PARTICLE_SURNAMES + vocab.ACCENTED_SURNAMES)


def test_reduced_person_forms_share(gold: GoldSet) -> None:
    """Plan 006, step 4: at least 10% abbreviated forms and 10% surname alone among PERSONA."""
    persons = [e.value for d in gold.documents for e in d.entities if e.type == "PERSONA"]
    abbreviated = sum(1 for v in persons if _INITIAL.search(v))
    surname_only = sum(1 for v in persons if v in _ALL_SURNAMES)
    assert abbreviated / len(persons) >= 0.10, "poche forme abbreviate"
    assert surname_only / len(persons) >= 0.10, "pochi cognomi da soli"


def test_particles_titles_and_firms_are_present(gold: GoldSet) -> None:
    persons = [e.value for d in gold.documents for e in d.entities if e.type == "PERSONA"]
    assert any(v.split()[-1] in vocab.ACCENTED_SURNAMES for v in persons)
    assert any("'" in v for v in persons), "nessun cognome con apostrofo"
    companies = [e.value for d in gold.documents for e in d.entities if e.type == "SOCIETA"]
    assert any(v.startswith("Ditta individuale") for v in companies)
    assert any(v.startswith("Studio ") for v in companies)
    texts = "\n".join(d.text for d in gold.documents)
    for title in ("Dott.ssa ", "Sig.ra ", "Avv. Prof."):
        assert title in texts, "titolo mancante"
    variants = collections.Counter(
        e.variant for d in gold.documents for e in d.entities if e.type == "INDIRIZZO"
    )
    assert variants["abbreviated"] >= 10 and variants["rural"] >= 10
    addresses = [e.value for d in gold.documents for e in d.entities if e.type == "INDIRIZZO"]
    assert any(" snc" in v for v in addresses), "nessun civico snc"


def test_institution_and_place_decoys(gold: GoldSet) -> None:
    kinds = collections.Counter(x.kind for d in gold.documents for x in d.decoys)
    assert kinds["institution"] >= 40 and kinds["place"] >= 40
