"""Content of the synthetic legal documents (Italian), as neutral blocks.

A document is a title plus sections; every section has a heading and paragraphs. Two paragraphs
of each document carry a unique "fact" sentence (amount and deadline): the gold set asks about
those sentences, so the expected snippet is known exactly.
"""

from __future__ import annotations

import random
import unicodedata
from dataclasses import dataclass, field

from llw_eval_rag import vocab

KINDS = ("citazione", "decreto", "contratto", "diffida", "sentenza")

KIND_TITLES = {
    "citazione": "ATTO DI CITAZIONE",
    "decreto": "RICORSO PER DECRETO INGIUNTIVO",
    "contratto": "CONTRATTO DI FORNITURA DI SERVIZI",
    "diffida": "DIFFIDA E MESSA IN MORA",
    "sentenza": "SENTENZA",
}
KIND_NAMES = {
    "citazione": "atto di citazione",
    "decreto": "ricorso per decreto ingiuntivo",
    "contratto": "contratto di fornitura",
    "diffida": "diffida",
    "sentenza": "sentenza",
}
KIND_SECTIONS = {
    "citazione": (
        "Premesse in fatto",
        "Motivi in diritto",
        "Conclusioni",
        "Istanza istruttoria",
    ),
    "decreto": ("Ricorso", "Fatto", "Documenti prodotti", "Ingiunzione"),
    "contratto": (
        "Art. 1 - Oggetto",
        "Art. 2 - Durata",
        "Art. 3 - Corrispettivo",
        "Art. 4 - Recesso",
        "Art. 5 - Foro competente",
    ),
    "diffida": ("Fatti", "Diffida ad adempiere", "Avvertenze", "Riserva di azione"),
    "sentenza": ("Svolgimento del processo", "Motivi della decisione", "P.Q.M."),
}

_SENTENCES = (
    "Le parti hanno regolato i propri rapporti secondo quanto risulta dai documenti allegati.",
    "La prestazione è stata eseguita con la diligenza richiesta dalla natura dell'incarico.",
    "La controparte non ha contestato nei termini la ricezione della comunicazione.",
    "Il rapporto ha avuto inizio con la sottoscrizione dell'accordo preliminare tra le parti.",
    "Si richiamano integralmente le deduzioni già svolte nei precedenti scritti difensivi.",
    "L'inadempimento ha determinato un pregiudizio economico quantificabile in via documentale.",
    "Il giudice ha rilevato che la domanda risulta sufficientemente provata per tabulas.",
    "La parte istante ha prodotto la corrispondenza intercorsa nel periodo di riferimento.",
    "Le somme dovute devono essere corrisposte mediante bonifico sul conto indicato in atti.",
    "L'eccezione di prescrizione sollevata dalla convenuta non può trovare accoglimento.",
    "Il contratto prevede espressamente che ogni modifica debba risultare da atto scritto.",
    "Il perito nominato ha depositato la propria relazione nel termine assegnato dal giudice.",
    "La clausola penale è stata applicata nei limiti della ragionevolezza e della proporzione.",
    "Le comunicazioni tra le parti avvengono a mezzo posta elettronica certificata.",
    "Resta salva ogni altra azione a tutela dei diritti della parte, anche in sede cautelare.",
    "Il termine di preavviso decorre dalla data di ricezione della comunicazione di recesso.",
    "Non sono emersi elementi idonei a superare la presunzione di legge invocata dalla parte.",
    "Il pagamento parziale non ha estinto l'obbligazione residua, come risulta dall'estratto.",
    "La verifica contabile ha confermato la corrispondenza tra fatture e prestazioni rese.",
    "Le spese di lite seguono la soccombenza e sono liquidate come da dispositivo.",
    "La parte ha eletto domicilio presso il proprio difensore ai fini della presente procedura.",
    "L'immobile è stato consegnato libero da persone e cose alla data convenuta tra le parti.",
    "Il ritardo nella consegna ha comportato l'applicazione degli interessi di mora previsti.",
    "La documentazione fotografica allegata mostra lo stato dei luoghi al momento del sopralluogo.",
)


@dataclass(frozen=True)
class Block:
    kind: str  # "heading" | "para" | "table"
    text: str = ""
    rows: tuple[tuple[str, ...], ...] = ()
    fact: str = ""  # fact id when the paragraph carries a gold sentence


@dataclass(frozen=True)
class Fact:
    fact_id: str
    sentence: str
    question: str


@dataclass
class DocContent:
    kind: str
    title: str
    party: str  # surname used in the questions
    city: str
    rg: str
    blocks: list[Block] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)


def euro(value: int, cents: int) -> str:
    whole = f"{value:,}".replace(",", ".")
    return f"{whole},{cents:02d}"


def person(rng: random.Random) -> tuple[str, str, str]:
    """Return (name, surname, full name) of an invented person."""
    names = vocab.MALE_NAMES + vocab.FEMALE_NAMES
    name = rng.choice(names)
    surname = rng.choice(vocab.SURNAMES + vocab.ACCENTED_SURNAMES)
    return name, surname, f"{name} {surname}"


def company(rng: random.Random) -> str:
    return (
        f"{rng.choice(vocab.COMPANY_PREFIXES)} {rng.choice(vocab.COMPANY_SECTORS)} "
        f"{rng.choice(vocab.COMPANY_FORMS)}"
    )


def _paragraph(rng: random.Random) -> str:
    return " ".join(rng.sample(_SENTENCES, rng.randint(3, 5)))


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def _fiscal_line(rng: random.Random) -> str:
    name, surname, full = person(rng)
    city = rng.choice(vocab.CITIES)
    cf = vocab.synth_codes.codice_fiscale(
        _fold(surname), _fold(name), rng.randint(1950, 1995), rng.randint(1, 12), rng.randint(1, 28),
        name in vocab.FEMALE_NAMES, city[1],
    )  # fmt: skip
    piva = vocab.synth_codes.partita_iva(rng.randint(1_000_000, 9_999_999), 1)
    abi = rng.choice(vocab.FICTITIOUS_ABI)
    iban = vocab.synth_codes.iban_it(abi, "01600", f"{rng.randint(10**11, 10**12 - 1)}")
    return (
        f"{full} (codice fiscale {cf}), in rapporto con la società titolare della partita IVA "
        f"{piva}, conto di appoggio {iban}."
    )


def build_content(
    kind: str, index: int, rng: random.Random, with_table: bool
) -> DocContent:
    """Build the blocks of one synthetic document (deterministic given ``rng``)."""
    _, surname, full = person(rng)
    city = rng.choice(vocab.CITIES)
    rg = f"{rng.randint(100, 9999)}/{rng.randint(2019, 2026)}"
    doc = DocContent(
        kind=kind, title=KIND_TITLES[kind], party=surname, city=city[0], rg=rg
    )
    counterparty = company(rng)
    sections = KIND_SECTIONS[kind]
    amount = euro(rng.randint(1_200, 98_000), rng.randint(0, 99))
    invoice = f"{rng.randint(10, 999)}/{rng.randint(2022, 2026)}"
    day, month, year = (
        rng.randint(1, 28),
        rng.choice(vocab.MONTHS),
        rng.randint(2026, 2028),
    )
    street = rng.choice(vocab.STREETS)
    number = rng.randint(1, 180)
    amount_fact = Fact(
        f"d{index:03d}-importo",
        f"Con il presente atto si richiede il pagamento della somma di euro {amount}, oltre "
        f"interessi, relativa alla fattura n. {invoice}.",
        f"Quale somma è richiesta per la fattura n. {invoice} nel {KIND_NAMES[kind]} "
        f"riguardante {surname}?",
    )
    deadline_fact = Fact(
        f"d{index:03d}-termine",
        f"Il termine per l'adempimento è fissato al {day} {month} {year}, presso la sede in "
        f"{street} n. {number}, {city[0]}.",
        f"Entro quale data deve avvenire l'adempimento fissato nel {KIND_NAMES[kind]} "
        f"del procedimento n. {rg} ({surname})?",
    )
    doc.facts = [amount_fact, deadline_fact]
    lead = (
        f"Procedimento n. {rg} dinanzi al Tribunale di {city[0]}. Parte: {full}. Controparte: "
        f"{counterparty}. " + _fiscal_line(rng)
    )
    doc.blocks.append(Block("para", lead))
    fact_sections = (
        rng.sample(range(len(sections)), 2) if len(sections) >= 2 else [0, 0]
    )
    table_section = rng.randrange(len(sections))
    for s_index, heading in enumerate(sections):
        doc.blocks.append(Block("heading", heading))
        for p_index in range(rng.randint(5, 9)):
            doc.blocks.append(Block("para", _paragraph(rng)))
            if p_index == 2 and s_index == fact_sections[0]:
                doc.blocks.append(
                    Block("para", amount_fact.sentence, fact=amount_fact.fact_id)
                )
            if p_index == 3 and s_index == fact_sections[1]:
                doc.blocks.append(
                    Block("para", deadline_fact.sentence, fact=deadline_fact.fact_id)
                )
        if with_table and s_index == table_section:
            rows = [("Voce", "Importo (euro)")]
            for label in ("Capitale", "Interessi", "Spese"):
                rows.append((label, euro(rng.randint(100, 9000), rng.randint(0, 99))))
            doc.blocks.append(Block("table", rows=tuple(rows)))
    return doc
