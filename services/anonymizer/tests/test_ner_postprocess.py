"""Post-processing of the NER predictions (pure, no torch)."""

from llw_anonymizer.entities import EntityType
from llw_anonymizer.ner.labels import LabelMap, split_label
from llw_anonymizer.ner.postprocess import TokenPrediction, to_spans

LABELS = LabelMap.from_lock(
    {
        "FULLNAME": "PERSONA",
        "ORG": "SOCIETA",
        "STREET": "INDIRIZZO",
        "BUILDINGNUM": "INDIRIZZO",
        "CITY": None,
        "ZIPCODE": None,
        "PROVINCE": None,
        "DATE": None,
    },
    ("CITY", "ZIPCODE", "PROVINCE"),
)


def _tokens(text: str, parts: list[tuple[str, str]], score: float = 0.99) -> list[TokenPrediction]:
    """Tokens from ``(piece, label)`` pairs found left to right; pieces may keep a leading space
    like the real tokenizer."""
    tokens: list[TokenPrediction] = []
    cursor = 0
    for piece, label in parts:
        start = text.index(piece, cursor)
        tokens.append(TokenPrediction(start, start + len(piece), label, score))
        cursor = start + len(piece)
    return tokens


def _found(text: str, tokens: list[TokenPrediction]) -> list[tuple[str, str]]:
    return [(s.type.value, text[s.start : s.end]) for s in to_spans(text, tokens, LABELS)]


def test_split_label() -> None:
    assert split_label("B-FULLNAME") == ("B", "FULLNAME")
    assert split_label("I-ORG") == ("I", "ORG")
    assert split_label("O") == ("O", "")


def test_bio_aggregation_and_leading_space() -> None:
    text = "Il sig. Mario Rossi ha firmato."
    tokens = _tokens(
        text,
        [
            ("Il", "O"),
            (" sig", "O"),
            (".", "O"),
            (" Mario", "B-FULLNAME"),
            (" Rossi", "I-FULLNAME"),
        ],
    )
    assert _found(text, tokens) == [("PERSONA", "Mario Rossi")]


def test_titles_are_cut_from_persons() -> None:
    text = "Avv. Prof. Giulia Verdi e Dott.ssa Anna Neri"
    tokens = _tokens(
        text,
        [
            ("Avv", "B-FULLNAME"),
            (".", "I-FULLNAME"),
            (" Prof", "I-FULLNAME"),
            (".", "I-FULLNAME"),
            (" Giulia", "I-FULLNAME"),
            (" Verdi", "I-FULLNAME"),
            (" e", "O"),
            (" Dott.ssa", "B-FULLNAME"),
            (" Anna", "I-FULLNAME"),
            (" Neri", "I-FULLNAME"),
        ],
    )
    assert _found(text, tokens) == [("PERSONA", "Giulia Verdi"), ("PERSONA", "Anna Neri")]


def test_half_labeled_word_is_extended_and_abbreviation_period_kept() -> None:
    text = "contro Brambilla M. e Alfa Costruzioni S.r.l. oggi"
    tokens = _tokens(
        text,
        [
            (" Bram", "B-FULLNAME"),
            ("illa", "O"),
            (" M", "B-FULLNAME"),
            (" Alfa", "B-ORG"),
            (" Costruzioni", "I-ORG"),
            (" S", "I-ORG"),
            (".r.l", "I-ORG"),
        ],
    )
    assert _found(text, tokens) == [
        ("PERSONA", "Brambilla M."),
        ("SOCIETA", "Alfa Costruzioni S.r.l."),
    ]


def test_sentence_period_after_a_long_word_is_not_taken() -> None:
    text = "Ha parlato Mario Rossi."
    tokens = _tokens(text, [(" Mario", "B-FULLNAME"), (" Rossi", "I-FULLNAME")])
    assert _found(text, tokens) == [("PERSONA", "Mario Rossi")]


def test_address_glued_to_postcode_city_and_province() -> None:
    text = "residente in Via Garibaldi 12, 00100 Roma (RM). Fine"
    tokens = _tokens(
        text,
        [
            (" Via", "B-STREET"),
            (" Garibaldi", "I-STREET"),
            (" 12", "B-BUILDINGNUM"),
            (" 00100", "B-ZIPCODE"),
            (" Roma", "B-CITY"),
            ("RM", "B-PROVINCE"),
        ],
    )
    assert _found(text, tokens) == [("INDIRIZZO", "Via Garibaldi 12, 00100 Roma (RM)")]


def test_city_alone_is_dropped() -> None:
    text = "nato a Roma, residente a Milano (MI)"
    tokens = _tokens(text, [(" Roma", "B-CITY"), (" Milano", "B-CITY"), ("MI", "B-PROVINCE")])
    assert _found(text, tokens) == []


def test_public_bodies_are_not_companies() -> None:
    text = "il Tribunale di Milano, l'INPS e la Beta Servizi S.p.A."
    tokens = _tokens(
        text,
        [
            (" Tribunale", "B-ORG"),
            (" di", "I-ORG"),
            (" Milano", "I-ORG"),
            ("INPS", "B-ORG"),
            (" Beta", "B-ORG"),
            (" Servizi", "I-ORG"),
            (" S.p.A", "I-ORG"),
        ],
    )
    assert _found(text, tokens) == [("SOCIETA", "Beta Servizi S.p.A.")]


def test_threshold_per_type() -> None:
    text = "Mario Rossi"
    low = _tokens(text, [("Mario", "B-FULLNAME"), (" Rossi", "I-FULLNAME")], score=0.3)
    assert _found(text, low) == []
    assert to_spans(text, low, LABELS, {EntityType.PERSONA: 0.2})[0].score == 0.3


def test_unmapped_labels_are_ignored() -> None:
    text = "il 12/03/1980 a Roma"
    tokens = _tokens(text, [(" 12/03/1980", "B-DATE")])
    assert _found(text, tokens) == []


def test_adjacent_pieces_of_the_same_type_are_joined() -> None:
    text = "ROSSI\nMARIO e altri"
    tokens = _tokens(text, [("ROSSI", "B-FULLNAME"), ("\nMARIO", "B-FULLNAME")])
    assert _found(text, tokens) == [("PERSONA", "ROSSI\nMARIO")]


def test_offsets_are_code_points_outside_the_bmp() -> None:
    text = "😀😀 ciao Mario Rossi 🎉"
    tokens = _tokens(text, [(" Mario", "B-FULLNAME"), (" Rossi", "I-FULLNAME")])
    spans = to_spans(text, tokens, LABELS)
    assert text[spans[0].start : spans[0].end] == "Mario Rossi"
    assert spans[0].start == 8


def test_empty_and_special_tokens() -> None:
    assert to_spans("", [], LABELS) == []
    text = "Mario"
    tokens = [TokenPrediction(0, 0, "B-FULLNAME", 1.0), TokenPrediction(0, 5, "B-FULLNAME", 1.0)]
    assert _found(text, tokens) == [("PERSONA", "Mario")]


def test_house_number_alone_is_not_an_address() -> None:
    text = "fattura n. 331/A del 2026"
    assert _found(text, _tokens(text, [(" 331/A", "B-BUILDINGNUM")])) == []


def test_company_piece_inside_a_public_body_is_dropped() -> None:
    text = "presso: Agenzia delle Entrate. Fine"
    assert _found(text, _tokens(text, [(" Entrate", "B-ORG")])) == []
    text = "Cass. civ., sez. II"
    assert _found(text, _tokens(text, [(" civ", "B-ORG")])) == []


def test_lowercase_abbreviation_period_is_kept() -> None:
    text = "Vivai Tagliamento soc. agr. vende"
    tokens = _tokens(
        text, [("Vivai", "B-ORG"), (" Tagliamento", "I-ORG"), (" soc", "I-ORG"), (". agr", "I-ORG")]
    )
    assert _found(text, tokens) == [("SOCIETA", "Vivai Tagliamento soc. agr.")]
