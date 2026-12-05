"""Generator of the synthetic corpus (plan 008, step 2): determinism and composition."""

import hashlib
import re
import subprocess
from pathlib import Path

from llw_eval_rag import generator

ROOT = Path(__file__).resolve().parents[3]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_same_seed_same_bytes() -> None:
    first = generator.build_corpus(limit=12)
    second = generator.build_corpus(limit=12)
    assert {k: sha(v) for k, v in first.files.items()} == {
        k: sha(v) for k, v in second.files.items()
    }
    assert first.manifest == second.manifest


def test_different_seed_changes_files() -> None:
    first = generator.build_corpus(limit=4)
    other = generator.build_corpus(seed=1, limit=4)
    assert {sha(v) for v in first.files.values()} != {
        sha(v) for v in other.files.values()
    }


def test_manifest_lists_every_file_with_sha(corpus: generator.Corpus) -> None:
    entries = {e["path"]: e for e in corpus.manifest["files"]}
    assert set(entries) == set(corpus.files)
    for rel, data in corpus.files.items():
        assert entries[rel]["sha256"] == sha(data)
        assert {"type", "pages", "split", "in_schema", "low_text"} <= set(entries[rel])


def test_composition(corpus: generator.Corpus) -> None:
    entries = corpus.manifest["files"]
    docs = [e for e in entries if e["type"] in ("pdf-text", "pdf-scan", "docx")]
    assert len(docs) == 200
    assert sum(e["type"] == "pdf-scan" for e in docs) / len(docs) >= 0.25
    assert sum(e["type"] == "docx" for e in docs) / len(docs) >= 0.20
    assert {e["act"] for e in docs} == {
        "citazione",
        "decreto",
        "contratto",
        "diffida",
        "sentenza",
    }
    assert sum(not e["in_schema"] for e in entries) >= 10
    types = {e["type"] for e in entries}
    assert {"pdf-encrypted", "pdf-corrupt", "unsupported", "temp"} <= types
    paths = [e["path"] for e in entries]
    assert any(p.endswith(".doc") for p in paths)
    assert any("/~$" in p for p in paths)
    assert any(" " in p and re.search(r"[^\x00-\x7f]", p) for p in paths)
    assert sum(e["low_text"] for e in entries) >= 3


def test_scans_have_images_and_no_text_layer(corpus: generator.Corpus) -> None:
    scans = [e["path"] for e in corpus.manifest["files"] if e["type"] == "pdf-scan"]
    import pypdfium2 as pdfium

    data = corpus.files[scans[0]]
    assert b"/Image" in data
    pdf = pdfium.PdfDocument(data)
    assert "".join(p.get_textpage().get_text_range() for p in pdf).strip() == ""


def test_tables_and_page_crossing(corpus: generator.Corpus) -> None:
    pdf_text = [e for e in corpus.manifest["files"] if e["type"] == "pdf-text"]
    assert all(e["pages"] >= 2 for e in pdf_text)
    docx_with_table = 0
    import io
    import zipfile

    for e in corpus.manifest["files"]:
        if e["type"] == "docx":
            xml = zipfile.ZipFile(io.BytesIO(corpus.files[e["path"]])).read(
                "word/document.xml"
            )
            docx_with_table += b"<w:tbl>" in xml
    assert docx_with_table >= 2


def test_encrypted_and_corrupted(corpus: generator.Corpus) -> None:
    by_type = {
        e["type"]: e["path"] for e in corpus.manifest["files"] if "pdf-" in e["type"]
    }
    assert b"/Encrypt" in corpus.files[by_type["pdf-encrypted"]]
    assert corpus.files[by_type["pdf-corrupt"]][:5] == b"%PDF-"
    assert b"%%EOF" not in corpus.files[by_type["pdf-corrupt"]][-20:]


def test_codes_are_synthetic(corpus: generator.Corpus) -> None:
    # Every CF in the text PDFs must be the one built by llw_eval_anon (valid check character).
    import pypdfium2 as pdfium
    from llw_eval_anon import synth_codes

    path = next(e["path"] for e in corpus.manifest["files"] if e["type"] == "pdf-text")
    text = "".join(
        p.get_textpage().get_text_range()
        for p in pdfium.PdfDocument(corpus.files[path])
    )
    cfs = re.findall(r"codice fiscale ([A-Z0-9]{16})", text)
    assert cfs
    for cf in cfs:
        assert synth_codes.cf_from_body(cf[:15]) == cf


def test_committed_files_match_generator(corpus: generator.Corpus) -> None:
    base = Path(__file__).resolve().parents[1]
    assert (base / "corpus.manifest.json").read_bytes() == generator.dump_json(
        corpus.manifest
    )
    assert (base / "gold_questions.json").read_bytes() == generator.dump_json(
        corpus.gold["dev"]
    )
    assert (base / "holdout_questions.json").read_bytes() == generator.dump_json(
        corpus.gold["holdout"]
    )


def test_generated_folder_is_not_versioned() -> None:
    out = subprocess.run(
        ["git", "check-ignore", ".cache/llw-rag-eval/corpus/x.pdf"],
        cwd=ROOT, capture_output=True, check=False,
    )  # fmt: skip
    assert out.returncode == 0
