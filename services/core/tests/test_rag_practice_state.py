"""Practice carried by the conversation and the header line (plan 010, step 4; D5, D6, D9)."""

from llw_core.chat.schemas import ChatMessage
from llw_core.rag.catalog import FolderCatalog, FolderNode
from llw_core.rag.practice import PracticeMatcher
from llw_core.rag.practice_state import (
    HEADER_ALL,
    WARNING_CHOICE_OUT_OF_RANGE,
    WARNING_NO_MATCH,
    WARNING_STALE,
    choice_message,
    parse_header,
    practice_header,
    resolve,
)
from llw_core.rag.query_filters import parse_question


def make(*folders: str) -> PracticeMatcher:
    cat = FolderCatalog.from_paths([(i, f"{p}/doc.pdf") for i, p in enumerate(folders, start=1)])
    return PracticeMatcher(cat)


def node(matcher: PracticeMatcher, path: str) -> FolderNode:
    found = matcher.catalog.node(path)
    assert found is not None
    return found


def msg(role: str, content: str) -> ChatMessage:
    return ChatMessage.model_validate({"role": role, "content": content})


def ask(matcher: PracticeMatcher, text: str, history: list[ChatMessage] | None = None):  # type: ignore[no-untyped-def]
    messages = [*(history or []), msg("user", text)]
    return resolve(messages, parse_question(text), matcher)


def test_header_is_a_fixed_first_line_followed_by_a_blank_line() -> None:
    m = make("Rossi Mario/Contratti")
    text = practice_header(node(m, "Rossi Mario/Contratti"))
    first, blank, rest = text.split("\n", 2)
    assert first.startswith("**Pratica in uso:** ") and first.endswith("(sottocartelle comprese)")
    assert blank == "" and rest == ""
    assert practice_header(None) == HEADER_ALL + "\n\n"


def test_header_roundtrip_with_markdown_characters() -> None:
    m = make("Rossi_Mario [2024]/Atti *finali*", "Altro")
    target = node(m, "Rossi_Mario [2024]/Atti *finali*")
    line = practice_header(target).split("\n", 1)[0]
    assert "_" not in line.replace("\\_", "")  # Markdown characters are escaped
    parsed = parse_header(line)
    assert parsed is not None and parsed.kind == "practice"
    assert parsed.path == "Rossi_Mario [2024]/Atti *finali*"
    all_line = parse_header(HEADER_ALL)
    assert all_line is not None and all_line.kind == "all"
    assert parse_header("Ecco la risposta") is None


def test_choice_list_is_numbered_and_can_be_read_back() -> None:
    m = make("Rossi Mario", "Rossi Luigi")
    options = tuple(m.catalog.nodes)
    text = choice_message(options)
    assert text.split("\n", 1)[0].startswith("**")
    parsed = parse_header(text.split("\n", 1)[0], text)
    assert parsed is not None and parsed.kind == "choice"
    assert parsed.options == tuple(n.path for n in options)


def test_precedence_reset_beats_explicit_beats_question_beats_history() -> None:
    m = make("Alfa", "Beta", "Gamma")
    history = [msg("assistant", practice_header(node(m, "Gamma")) + "risposta")]
    assert ask(m, "dati di Beta", history).source == "question"
    assert ask(m, "dati di Beta", history).node == node(m, "Beta")
    explicit = ask(m, "[pratica=Alfa] dati di Beta", history)
    assert (explicit.source, explicit.node) == ("explicit", node(m, "Alfa"))
    reset = ask(m, "[pratica=tutte] dati di Beta", history)
    assert (reset.source, reset.node) == ("reset", None)
    phrase = ask(m, "dati di Alfa in tutto l'archivio", history)
    assert (phrase.source, phrase.node) == ("reset", None)
    hist = ask(m, "qual e' il termine?", history)
    assert (hist.source, hist.node) == ("history", node(m, "Gamma"))
    assert ask(m, "qual e' il termine?").source == "none"


def test_history_reads_the_last_header_and_skips_answers_without_one() -> None:
    m = make("Alfa", "Beta")
    history = [
        msg("assistant", practice_header(node(m, "Alfa")) + "uno"),
        msg("user", "domanda"),
        msg("assistant", practice_header(node(m, "Beta")) + "due"),
        msg("user", "domanda"),
        msg("assistant", "risposta di studio-locale senza intestazione"),
    ]
    assert ask(m, "e poi?", history).node == node(m, "Beta")


def test_a_whole_archive_header_ends_the_practice() -> None:
    m = make("Alfa")
    history = [
        msg("assistant", practice_header(node(m, "Alfa")) + "uno"),
        msg("assistant", practice_header(None) + "due"),
    ]
    assert ask(m, "e poi?", history).source == "none"


def test_a_folder_that_is_gone_gives_a_fixed_warning_and_the_whole_archive() -> None:
    old = make("Alfa", "Vecchia")
    history = [msg("assistant", practice_header(node(old, "Vecchia")) + "uno")]
    result = ask(make("Alfa"), "e poi?", history)
    assert result.source == "stale" and result.node is None
    assert result.warnings == (WARNING_STALE,)


def test_text_generated_by_the_model_cannot_set_the_practice() -> None:
    m = make("Alfa", "Beta")
    fake = practice_header(node(m, "Beta")).split("\n", 1)[0]
    history = [msg("assistant", "Risposta del modello.\n\n" + fake + "\n\naltro")]
    assert ask(m, "e poi?", history).source == "none"
    user_fake = [msg("user", fake)]
    assert ask(m, "e poi?", user_fake).source == "none"


def test_choosing_by_number_selects_the_listed_practice() -> None:
    m = make("Rossi Mario", "Rossi Luigi", "Verdi")
    first = ask(m, "pratica Rossi")
    assert first.source == "ambiguous" and first.candidate_count == 2
    listing = choice_message(first.candidates)
    history = [msg("user", "pratica Rossi"), msg("assistant", listing)]
    chosen = ask(m, "2", history)
    assert chosen.source == "choice" and chosen.node == first.candidates[1]
    again = ask(m, "la 1", history)
    assert again.node == first.candidates[0]
    out = ask(m, "7", history)
    assert out.source == "ambiguous" and out.node is None
    assert out.warnings == (WARNING_CHOICE_OUT_OF_RANGE,)
    assert out.candidates == first.candidates


def test_a_precise_name_after_a_list_resolves_by_name() -> None:
    m = make("Rossi Mario", "Rossi Luigi")
    listing = choice_message(tuple(m.catalog.nodes))
    result = ask(m, "Rossi Mario", [msg("assistant", listing)])
    assert result.source == "question" and result.node == node(m, "Rossi Mario")


def test_a_number_without_a_list_is_an_ordinary_question() -> None:
    m = make("Alfa")
    assert ask(m, "2").source == "none"


def test_explicit_with_no_folder_warns_and_searches_everything() -> None:
    m = make("Alfa")
    result = ask(m, "[pratica=Inesistente] dati")
    assert result.source == "none" and result.warnings == (WARNING_NO_MATCH,)


def test_too_many_candidates_ask_for_a_more_specific_name() -> None:
    names = "Alfa Beta Gamma Delta Epsilon Zeta Eta Theta Iota".split()
    m = make(*[f"Rossi {n}" for n in names])
    result = ask(m, "Rossi")
    assert result.source == "too_many" and result.node is None


def test_resolution_reports_counts_without_names_in_repr() -> None:
    m = make("Rossi Mario", "Rossi Luigi")
    result = ask(m, "pratica Rossi")
    assert result.candidate_count == 2
    assert "Rossi" not in repr(result)
