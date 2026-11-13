"""Text templates of the synthetic corpus.

Texts are built by concatenating pieces; entity and decoy offsets are recorded while building,
never searched for afterwards.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from llw_eval_anon import synth_codes, vocab

_BIRTH_CONTEXT = re.compile(r"\bnat[oai]\b|data di nascita|d\.n\.", re.IGNORECASE)
_GAP_SENTENCE = (
    "Si precisa che tutti i fatti descritti sono documentati agli atti e verranno "
    "illustrati nelle pagine seguenti. "
)


@dataclass
class Person:
    first: str
    last: str
    female: bool
    birth: tuple[int, int, int]
    city: tuple[str, str, str, str]
    cf: str
    cf_variant: str
    email_local: str


@dataclass
class Company:
    name: str
    piva: str
    piva_variant: str
    city: tuple[str, str, str, str]
    iban: str
    iban_variant: str
    email_local: str


def make_person(r: random.Random) -> Person:
    female = r.random() < 0.45
    first = r.choice(vocab.FEMALE_NAMES if female else vocab.MALE_NAMES)
    last = r.choice(vocab.SURNAMES)
    birth = (r.randint(1950, 2002), r.randint(1, 12), r.randint(1, 28))
    city = r.choice(vocab.CITIES)
    roll = r.random()
    level = 0 if roll >= 0.12 else r.randint(1, 2)
    cf = synth_codes.codice_fiscale(
        last, first, birth[0], birth[1], birth[2], female, city[1], homocode_level=level
    )
    variant = "omocodia" if level else "plain"
    if 0.12 <= roll < 0.17:
        cf, variant = synth_codes.corrupt_cf(cf), "checksum_invalid"
    local = f"{first}.{last}".lower().replace(" ", "")
    return Person(first, last, female, birth, city, cf, variant, local)


def make_iban(r: random.Random) -> tuple[str, str]:
    abi = r.choice(vocab.FICTITIOUS_ABI)
    cab = f"{r.randint(1, 99999):05d}"
    account = f"{r.randint(0, 10**12 - 1):012d}"
    value = synth_codes.iban_it(abi, cab, account)
    if r.random() < 0.05:
        return synth_codes.corrupt_iban(value), "checksum_invalid"
    return value, "plain"


def make_company(r: random.Random) -> Company:
    name = (
        f"{r.choice(vocab.COMPANY_PREFIXES)} {r.choice(vocab.COMPANY_SECTORS)} "
        f"{r.choice(vocab.COMPANY_FORMS)}"
    )
    piva = synth_codes.partita_iva(r.randint(1, 9999999), r.choice(synth_codes.PIVA_OFFICES))
    variant = "plain"
    if r.random() < 0.04:
        piva, variant = synth_codes.corrupt_piva(piva), "checksum_invalid"
    iban, iban_variant = make_iban(r)
    local = name.split()[0].lower() + "." + name.split()[1].lower()
    return Company(name, piva, variant, r.choice(vocab.CITIES), iban, iban_variant, local)


class Writer:
    """Accumulates text and the offsets of entities and decoys."""

    def __init__(self, rng: random.Random) -> None:
        self.r = rng
        self._parts: list[str] = []
        self._length = 0
        self.entities: list[dict[str, Any]] = []
        self.decoys: list[dict[str, Any]] = []
        self._iban_spaced: dict[str, bool] = {}

    # -- primitives ---------------------------------------------------------------------------
    def t(self, text: str) -> None:
        self._parts.append(text)
        self._length += len(text)

    def ent(self, type_: str, value: str, variant: str = "plain") -> None:
        self.entities.append(
            {
                "type": type_,
                "start": self._length,
                "end": self._length + len(value),
                "value": value,
                "variant": variant,
            }
        )
        self.t(value)

    def decoy(self, kind: str, value: str) -> None:
        self.decoys.append({"kind": kind, "start": self._length, "end": self._length + len(value)})
        self.t(value)

    def text(self) -> str:
        return "".join(self._parts)

    def _tail(self, size: int) -> str:
        return "".join(self._parts)[-size:]

    def words(self) -> int:
        return len(self.text().split())

    # -- people and companies -----------------------------------------------------------------
    def person(self, p: Person, title: str | None = None) -> None:
        r = self.r
        if title is not None:
            self.t(title + " ")
            self.ent("PERSONA", f"{p.first} {p.last}", "title")
            return
        roll = r.random()
        if roll < 0.6:
            self.ent("PERSONA", f"{p.first} {p.last}")
        elif roll < 0.8:
            self.ent("PERSONA", f"{p.last} {p.first}", "inverted")
        else:
            self.ent("PERSONA", f"{p.first} {p.last}".upper(), "uppercase")

    def law_firm(self, p: Person) -> None:
        """ "Studio Legale <name>": a SOCIETA for LABELING.md (D7), whole name in the span.

        Same random draws and text as ``person`` (plan 005 corpus unchanged), new label only.
        """
        roll = self.r.random()
        if roll < 0.6:
            name = f"{p.first} {p.last}"
        elif roll < 0.8:
            name = f"{p.last} {p.first}"
        else:
            name = f"{p.first} {p.last}".upper()
        self.ent("SOCIETA", f"Studio Legale {name}")

    def cf(self, p: Person, again: bool = False) -> None:
        if again and self.r.random() < 0.5:
            variant = "checksum_invalid" if p.cf_variant == "checksum_invalid" else "lowercase"
            self.ent("CF", p.cf.lower(), variant)
        elif not again and self.r.random() < 0.08 and p.cf_variant == "plain":
            self.ent("CF", p.cf.lower(), "lowercase")
        else:
            self.ent("CF", p.cf, p.cf_variant)

    def company(self, c: Company) -> None:
        self.ent("SOCIETA", c.name)

    def piva(self, c: Company) -> None:
        self.ent("PIVA", c.piva, c.piva_variant)

    def piva_label(self, c: Company) -> None:
        label = self.r.choice(
            ["P.IVA ", "P. IVA ", "partita IVA ", "C.F./P.IVA ", "codice fiscale "]
        )
        self.t(label)
        self.piva(c)

    def iban(self, value: str, variant: str, again: bool = False) -> None:
        spaced = self._iban_spaced.setdefault(value, self.r.random() < 0.4)
        if again:
            spaced = not spaced
        if spaced:
            self.ent("IBAN", synth_codes.group4(value), variant if variant != "plain" else "spaced")
        else:
            self.ent("IBAN", value, variant)

    def address(self, city: tuple[str, str, str, str] | None = None) -> None:
        city = city or self.r.choice(vocab.CITIES)
        street = self.r.choice(vocab.STREETS)
        self.ent("INDIRIZZO", f"{street} {self.r.randint(1, 200)}, {city[2]} {city[0]}")

    # -- contacts -----------------------------------------------------------------------------
    def email(self, local: str, pec: bool = False) -> None:
        domain = self.r.choice(vocab.PEC_DOMAINS if pec else vocab.EMAIL_DOMAINS)
        roll = self.r.random()
        if roll < 0.15:
            local = local.replace(".", "-")
        elif roll < 0.25:
            local += "+pratiche"
        self.ent("EMAIL", f"{local}@{domain}", "pec" if pec else "plain")

    def phone(self, keyword: str | None = None) -> None:
        r = self.r
        if keyword:
            self.t(keyword + " ")
        mobile = r.random() < 0.6
        if mobile:
            prefix = r.choice(vocab.MOBILE_PREFIXES)
            digits = f"{r.randint(0, 9999999):07d}"
            sep = r.choice([" ", "-", " ", "."])
            body = f"{prefix}{sep}{digits}"
            if sep == ".":
                body = f"{prefix}.{digits[:3]}.{digits[3:]}"
        else:
            prefix = r.choice(vocab.LANDLINE_PREFIXES)
            digits = f"{r.randint(1000000, 9999999)}"
            body = f"{prefix} {digits}"
        roll = r.random()
        if roll < 0.2:
            self.ent("TELEFONO", f"+39 {body}", "intl_prefix")
        elif roll < 0.3:
            self.ent("TELEFONO", f"0039 {body}", "intl_prefix")
        else:
            self.ent("TELEFONO", body)

    def plate(self) -> None:
        r = self.r
        letters = vocab.PLATE_LETTERS
        a = r.choice(letters) + r.choice(letters)
        b = r.choice(letters) + r.choice(letters)
        digits = f"{r.randint(0, 999):03d}"
        roll = r.random()
        if roll < 0.2:
            self.ent("TARGA", f"{a} {digits} {b}", "spaced")
        elif roll < 0.28:
            self.ent("TARGA", f"{a}{digits}{b}".lower(), "lowercase")
        else:
            self.ent("TARGA", f"{a}{digits}{b}")

    # -- proceedings --------------------------------------------------------------------------
    def rg(self, register: str = "RG") -> None:
        r = self.r
        number = f"{r.randint(1, 9999)}/{r.randint(2019, 2025)}"
        dotted = {
            "RG": "R.G.",
            "RGNR": "R.G.N.R.",
            "RGE": "R.G.E.",
            "RGL": "R.G.L.",
            "DI": "D.I.",
            "PROC": "proc.",
        }[register]
        plain = {
            "RG": "RG",
            "RGNR": "RGNR",
            "RGE": "RGE",
            "RGL": "RGL",
            "DI": "D.I.",
            "PROC": "proc.",
        }[register]
        roll = r.random()
        if roll < 0.15 and register in ("RG", "RGE", "RGL"):
            self.t("n. ")
            self.ent("RG", number, "trailing")
            self.t(f" {dotted}")
        elif roll < 0.4 and register not in ("DI", "PROC"):
            self.t(f"{plain} ")
            self.ent("RG", number, "undotted")
        else:
            self.t(f"{dotted} n. ")
            self.ent("RG", number, "dotted")

    # -- decoys and dates ---------------------------------------------------------------------
    def _gap(self) -> None:
        if _BIRTH_CONTEXT.search(self._tail(70)):
            self.t("\n\n" + _GAP_SENTENCE)

    def birth_date(self, p: Person) -> None:
        r = self.r
        year, month, day = p.birth
        roll = r.random()
        if roll < 0.4:
            self.ent("DATA_NASCITA", f"{day:02d}/{month:02d}/{year}", "numeric")
        elif roll < 0.55:
            sep = r.choice([".", "-"])
            self.ent("DATA_NASCITA", f"{day:02d}{sep}{month:02d}{sep}{year}", "numeric")
        elif roll < 0.8:
            self.ent("DATA_NASCITA", f"{day} {vocab.MONTHS[month - 1]} {year}", "textual")
        else:
            self.ent("DATA_NASCITA", f"1° {vocab.MONTHS[month - 1]} {year}", "ordinal")

    def born(self, p: Person) -> None:
        r = self.r
        if r.random() < 0.7:
            self.t(f"{'nata' if p.female else 'nato'} a {p.city[0]} il ")
        elif r.random() < 0.5:
            self.t("data di nascita: ")
        else:
            self.t(f"{'nata' if p.female else 'nato'} il ")
        self.birth_date(p)

    def non_birth_date(self, lead: str | None = None) -> None:
        r = self.r
        self._gap()
        self.t(lead or r.choice(["udienza del ", "in data ", "entro il ", "con decorrenza dal "]))
        day, month, year = r.randint(1, 28), r.randint(1, 12), r.randint(2023, 2026)
        form = r.random()
        if form < 0.5:
            value = f"{day:02d}/{month:02d}/{year}"
        elif form < 0.75:
            value = f"{day:02d}.{month:02d}.{year}"
        else:
            value = f"{day} {vocab.MONTHS[month - 1]} {year}"
        self.decoy("date_non_birth", value)

    def amount(self) -> None:
        n = self.r.randint(100, 999999)
        euro = f"{n:,}".replace(",", ".")
        cents = self.r.randint(0, 99)
        self.decoy("amount", f"€ {euro},{cents:02d}")

    def decoy_sentence(self) -> None:
        r = self.r
        pick = r.randint(0, 9)
        if pick == 0:
            self.t("Il comportamento tenuto integra una violazione ai sensi della ")
            self.decoy("norm", f"L. {r.randint(1, 999)}/{r.randint(1970, 2020)}")
            self.t(", come chiarito dalla giurisprudenza. ")
        elif pick == 1:
            self.t("Si richiama il ")
            self.decoy("norm", f"D.Lgs. n. {r.randint(1, 300)}/{r.randint(1990, 2023)}")
            self.t(" in materia di tutela. ")
        elif pick == 2:
            self.t("Il trattamento dei dati e disciplinato dal ")
            self.decoy("norm", f"Reg. (UE) {r.randint(2010, 2022)}/{r.randint(100, 999)}")
            self.t(". ")
        elif pick == 3:
            self.t("Come previsto dall'")
            self.decoy("norm", f"art. {r.randint(1000, 2900)} c.c.")
            self.t(", la parte puo chiedere la risoluzione. ")
        elif pick == 4:
            self.t("In tal senso si veda ")
            self.decoy(
                "case_law",
                f"Cass. civ., sez. {r.choice(['I', 'II', 'III'])}, n. "
                f"{r.randint(1000, 39999)}/{r.randint(2015, 2024)}",
            )
            self.t(". ")
        elif pick == 5:
            self.t("Conforme ")
            self.decoy("case_law", f"Cons. Stato n. {r.randint(100, 9999)}/{r.randint(2015, 2024)}")
            self.t(". ")
        elif pick == 6:
            self.t("Il corrispettivo pattuito e pari a ")
            self.amount()
            self.t(" oltre IVA. ")
        elif pick == 7:
            self.t("La pratica e stata registrata con ")
            number = f"{r.randint(1, 9)}{r.randint(0, 10**9 - 1):09d}"
            first10 = number[:10]
            bad = first10 + str((int(synth_codes.piva_check_digit(first10)) + 1) % 10)
            self.t("prot. n. ")
            self.decoy("protocol_number", bad)
            self.t(". ")
        elif pick == 8:
            self.t("Il pezzo di ricambio ha codice articolo ")
            letters = "UOQI"
            code = (
                r.choice(letters) + r.choice(letters) + f"{r.randint(0, 999):03d}"
                + r.choice(letters) + r.choice(letters)
            )  # fmt: skip
            self.decoy("product_code", code)
            self.t(". ")
        else:
            self.t("Il pagamento va eseguito ")
            self.non_birth_date("entro il ")
            self.t(". ")

    def filler(self) -> None:
        self.t(self.r.choice(_FILLERS) + " ")


_FILLERS = (
    "La parte attrice ha sempre adempiuto con puntualita alle obbligazioni assunte.",
    "Le circostanze di fatto risultano pacifiche e non contestate.",
    "Il documento prodotto sub 3 conferma quanto sopra esposto.",
    "Si chiede l'ammissione dei mezzi istruttori articolati in atti.",
    "La domanda e fondata e merita accoglimento per i motivi che seguono.",
    "Parte convenuta non ha fornito alcuna prova contraria.",
    "Il termine pattuito e stato ampiamente superato senza giustificazione.",
    "La controparte ha ignorato tutti i solleciti inviati.",
    "Il contratto prevede espressamente la facolta di recesso con preavviso scritto.",
    "Il danno lamentato e direttamente collegato alla condotta omissiva.",
    "Si dispone la comunicazione alle parti nei termini di legge.",
    "Le spese seguono la soccombenza e vengono liquidate come da dispositivo.",
)


def _parties_block(w: Writer, p: Person, company: Company | None) -> None:
    w.t("Il sig. " if not p.female else "La sig.ra ")
    w.person(p)
    w.t(" (C.F. ")
    w.cf(p)
    w.t("), ")
    w.born(p)
    w.t(", residente in ")
    w.address(p.city)
    w.t(". ")
    if company is not None:
        w.t("Contro la societa ")
        w.company(company)
        w.t(", con sede in ")
        w.address(company.city)
        w.t(", ")
        w.piva_label(company)
        w.t(". ")


def _lawyer_block(w: Writer, lawyer: Person) -> None:
    w.t("Rappresentato e difeso dall'avv. ")
    w.person(lawyer)
    w.t(" (C.F. ")
    w.cf(lawyer)
    w.t("), PEC ")
    w.email(lawyer.email_local, pec=True)
    w.t(", tel. ")
    w.phone()
    w.t(". ")


def _body(w: Writer, p: Person, company: Company | None, paragraphs: int) -> None:
    for _ in range(paragraphs):
        w.filler()
        w.decoy_sentence()
        w.filler()
        if w.r.random() < 0.4:
            w.t("Il sig. " if not p.female else "La sig.ra ")
            w.person(p, title=None)
            w.t(" (C.F. ")
            w.cf(p, again=True)
            w.t(") ")
            w.filler()
        if company is not None and w.r.random() < 0.3:
            w.t("La societa ")
            w.company(company)
            w.t(" ")
            w.t("(")
            w.piva_label(company)
            w.t(") ")
            w.filler()
        w.t("\n\n")


def build_atto(w: Writer, idx: int) -> None:
    r = w.r
    p, lawyer = make_person(r), make_person(r)
    company = make_company(r)
    city = r.choice(vocab.CITIES)
    w.t(f"TRIBUNALE DI {city[0].upper()}\n")
    sub = idx % 4
    titles = (
        "ATTO DI CITAZIONE",
        "COMPARSA DI COSTITUZIONE E RISPOSTA",
        "RICORSO PER DECRETO INGIUNTIVO",
        "RICORSO",
    )
    w.t(titles[sub] + "\n")
    if sub == 3:
        w.t("Sezione Lavoro, ")
        w.rg("RGL")
    elif sub == 2:
        w.t("Procedimento ")
        w.rg("RG")
    else:
        w.rg("RG")
    w.t("\n\n")
    _parties_block(w, p, company)
    _lawyer_block(w, lawyer)
    w.t("\n\nPremesso in fatto\n\n")
    _body(w, p, company, 2 + idx % 3)
    w.t("Il pagamento va effettuato sul conto intestato a ")
    w.company(company)
    w.t(", IBAN ")
    w.iban(company.iban, company.iban_variant)
    w.t(", entro ")
    w.non_birth_date("il ")
    w.t(". In alternativa, sul conto ")
    w.iban(company.iban, company.iban_variant, again=True)
    w.t(".\n\nIl sinistro ha coinvolto il veicolo targato ")
    w.plate()
    w.t(" e il veicolo targato ")
    w.plate()
    w.t(".\n\n")
    if sub == 1:
        w.t("In subordine, si richiama il precedente procedimento ")
        w.rg("RG")
        w.t(".\n\n")
    w.t("Conclusioni\n\nSi chiede la condanna al pagamento di ")
    w.amount()
    w.t(", oltre interessi e spese. ")
    w.filler()
    w.t("\n\nLuogo e data, ")
    w.t(f"{city[0]}\n")
    w.t("Avv. ")
    w.person(lawyer)


def build_contratto(w: Writer, idx: int) -> None:
    r = w.r
    a, b = make_person(r), make_person(r)
    company = make_company(r)
    sub = idx % 3
    names = (
        "CONTRATTO DI LOCAZIONE",
        "CONTRATTO DI COMPRAVENDITA DI AUTOVEICOLO",
        "CONTRATTO DI APPALTO",
    )
    w.t(names[sub] + "\n\nTra\n")
    w.t("il sig. ")
    w.person(a)
    w.t(" (C.F. ")
    w.cf(a)
    w.t("), ")
    w.born(a)
    w.t(", residente in ")
    w.address(a.city)
    w.t(" (di seguito, la Parte A)\n\ne\n")
    if sub == 2 or idx % 2 == 0:
        w.company(company)
        w.t(" (")
        w.piva_label(company)
        w.t("), con sede in ")
        w.address(company.city)
        w.t(" (di seguito, la Parte B)\n\n")
    else:
        w.t("la sig.ra ")
        w.person(b)
        w.t(" (C.F. ")
        w.cf(b)
        w.t("), ")
        w.born(b)
        w.t(" (di seguito, la Parte B)\n\n")
    w.t("Art. 1 - Oggetto\n")
    if sub == 0:
        w.t("L'immobile sito in ")
        w.address()
        w.t(" e concesso in locazione per un canone annuo di ")
        w.amount()
        w.t(". ")
    elif sub == 1:
        w.t("Il veicolo targato ")
        w.plate()
        w.t(" viene ceduto per il prezzo di ")
        w.amount()
        w.t(". ")
    else:
        w.t("I lavori ricadono nella disciplina del ")
        w.decoy("norm", f"D.Lgs. n. {r.randint(1, 300)}/{r.randint(1990, 2023)}")
        w.t(" e il corrispettivo e di ")
        w.amount()
        w.t(". ")
    w.filler()
    w.t("\n\nArt. 2 - Pagamenti\nI pagamenti avvengono con bonifico sul conto ")
    w.iban(company.iban, company.iban_variant)
    w.t(" intestato a ")
    w.company(company)
    w.t(" (")
    w.piva_label(company)
    w.t(") presso ")
    # A bank is a private body: SOCIETA for LABELING.md (D7); same text and draws as plan 005.
    w.ent("SOCIETA", r.choice(vocab.BANK_NAMES))
    w.t(". ")
    w.filler()
    w.decoy_sentence()
    w.t("\n\nArt. 3 - Durata\n")
    w.t("Il contratto decorre ")
    w.non_birth_date("dal ")
    w.t(". ")
    w.filler()
    w.decoy_sentence()
    w.t("\n\nArt. 4 - Comunicazioni\nOgni comunicazione va inviata a ")
    w.email(a.email_local, pec=idx % 3 == 0)
    w.t(" oppure al numero ")
    w.phone("tel.")
    w.t(". ")
    w.t("Il conto di rimborso e ")
    w.iban(company.iban, company.iban_variant, again=True)
    w.t(".\n\nLetto, approvato e sottoscritto.\n")
    w.person(a)
    w.t("\n")
    w.company(company)


def build_email(w: Writer, idx: int) -> None:
    r = w.r
    sender, client = make_person(r), make_person(r)
    company = make_company(r)
    w.t("Da: ")
    w.email(sender.email_local)
    w.t("\nA: ")
    w.email(client.email_local, pec=idx % 4 == 0)
    w.t("\nOggetto: ns. rif. ")
    w.rg("RG")
    w.t("\n\nGentile ")
    w.person(client, title="sig.")
    w.t(",\n\n")
    w.t("con riferimento alla pratica del Suo cliente ")
    w.person(client)
    w.t(" (C.F. ")
    w.cf(client)
    w.t(") Le confermo quanto segue. ")
    w.filler()
    w.decoy_sentence()
    if idx % 3 == 0:
        w.t("\nLe coordinate per il versamento sono ")
        w.iban(company.iban, company.iban_variant)
        w.t(", intestate a ")
        w.company(company)
        w.t(". ")
    if idx % 5 == 0:
        w.t("\nIl cliente, ")
        w.born(client)
        w.t(", e raggiungibile al ")
        w.phone()
        w.t(". ")
    w.filler()
    w.t("\n\nCordiali saluti\n")
    w.person(sender, title="avv.")
    w.t("\n")
    w.law_firm(sender)
    w.t("\nTel. ")
    w.phone()
    w.t(" - Cell. ")
    w.phone()
    w.t("\n")
    w.email(sender.email_local)
    w.t("\nP.IVA ")
    w.piva(company)
    w.t("\n")
    w.address()
    w.t("\n")


def build_verbale(w: Writer, idx: int) -> None:
    r = w.r
    a, b, witness = make_person(r), make_person(r), make_person(r)
    city = r.choice(vocab.CITIES)
    sub = idx % 3
    if sub == 0:
        w.t(f"VERBALE DI UDIENZA - Tribunale di {city[0]}\nProcedimento penale ")
        w.rg("RGNR")
        w.t(", ")
        w.rg("RG")
        w.t("\n\nSono presenti: ")
        w.person(a, title="dott.")
        w.t(" e ")
        w.person(b, title="avv.")
        w.t(".\n\n")
        w.t("Il teste ")
        w.person(witness)
        w.t(", ")
        w.born(witness)
        w.t(", dichiara di essere raggiungibile al ")
        w.phone()
        w.t(". ")
    elif sub == 1:
        w.t("VERBALE DI ASSEMBLEA CONDOMINIALE\nCondominio di ")
        w.address(city)
        w.t(", convocata ")
        w.non_birth_date("il ")
        w.t(".\n\n")
        w.t("Intervengono il sig. ")
        w.person(a)
        w.t(" (C.F. ")
        w.cf(a)
        w.t(") e la sig.ra ")
        w.person(b)
        w.t(", recapito ")
        w.phone("tel.")
        w.t(". ")
        w.t("L'amministratore e la societa ")
        company = make_company(r)
        w.company(company)
        w.t(" (")
        w.piva_label(company)
        w.t("). Le quote si versano sul conto ")
        w.iban(company.iban, company.iban_variant)
        w.t(". ")
    else:
        w.t("VERBALE DI CONSTATAZIONE AMICHEVOLE DI SINISTRO\n")
        w.t("Veicolo A targa ")
        w.plate()
        w.t(", conducente ")
        w.person(a)
        w.t(" (C.F. ")
        w.cf(a)
        w.t("), ")
        w.born(a)
        w.t(".\nVeicolo B targa ")
        w.plate()
        w.t(", conducente ")
        w.person(b)
        w.t(", tel. ")
        w.phone()
        w.t(".\n")
        w.t("Il sinistro e avvenuto in ")
        w.address(city)
        w.t(". ")
    w.filler()
    w.decoy_sentence()
    w.filler()
    w.decoy_sentence()
    w.t("\n\nLetto e sottoscritto.\n")
    w.person(a)


def build_bench(w: Writer, idx: int) -> None:
    """A document of about 2000 words with a realistic mix of entities."""
    r = w.r
    p, lawyer = make_person(r), make_person(r)
    company = make_company(r)
    w.t("TRIBUNALE DI ROMA\nATTO DI CITAZIONE\n")
    w.rg("RG")
    w.t("\n\n")
    _parties_block(w, p, company)
    _lawyer_block(w, lawyer)
    w.t("\n\n")
    while w.words() < 2000:
        _body(w, p, company, 1)
        if r.random() < 0.25:
            w.t("Il bonifico e stato eseguito sul conto ")
            w.iban(company.iban, company.iban_variant, again=r.random() < 0.5)
            w.t(". ")
        if r.random() < 0.15:
            w.t("Per contatti: ")
            w.email(lawyer.email_local)
            w.t(", ")
            w.phone("cell.")
            w.t(". ")
    w.t("\nAvv. ")
    w.person(lawyer)
    w.t("\n")


# -- plan 006, step 4: name variants, firms, abbreviated addresses, institutions and places ----
@dataclass
class _Named:
    first: str
    last: str
    female: bool


def _variant_people(r: random.Random, count: int) -> list[_Named]:
    surnames = list(vocab.SURNAMES + vocab.PARTICLE_SURNAMES + vocab.ACCENTED_SURNAMES)
    chosen = r.sample(surnames, count)
    people: list[_Named] = []
    for last in chosen:
        female = r.random() < 0.45
        if not female and r.random() < 0.15:
            first = r.choice(vocab.ACCENTED_FIRST_NAMES)
        else:
            first = r.choice(vocab.FEMALE_NAMES if female else vocab.MALE_NAMES)
        people.append(_Named(first, last, female))
    return people


def _full(w: Writer, p: _Named) -> None:
    """A full form: with a title, plain, inverted or uppercase."""
    roll = w.r.random()
    if roll < 0.45:
        titles = vocab.FEMALE_TITLES if p.female else vocab.MALE_TITLES
        w.t(w.r.choice(titles) + " ")
        w.ent("PERSONA", f"{p.first} {p.last}", "title")
    elif roll < 0.7:
        w.ent("PERSONA", f"{p.first} {p.last}")
    elif roll < 0.85:
        w.ent("PERSONA", f"{p.last} {p.first}", "inverted")
    else:
        w.ent("PERSONA", f"{p.last.upper()} {p.first}", "inverted")


def _short(w: Writer, p: _Named) -> None:
    """A reduced form: initial and surname (either order) or the surname alone."""
    roll = w.r.random()
    if roll < 0.3:
        w.ent("PERSONA", f"{p.first[0]}. {p.last}")
    elif roll < 0.5:
        w.ent("PERSONA", f"{p.last} {p.first[0]}.", "inverted")
    elif roll < 0.8:
        w.t("la " if p.female else "il ")
        w.ent("PERSONA", p.last)
    else:
        titles = ("Dott.ssa", "Avv.", "Sig.ra") if p.female else ("Dott.", "Avv.", "Sig.")
        w.t(w.r.choice(titles) + " ")
        w.ent("PERSONA", p.last, "title")


def _firm(w: Writer, owner: _Named, partner: _Named) -> None:
    r = w.r
    roll = r.random()
    if roll < 0.25:
        w.ent("SOCIETA", f"Ditta individuale {owner.last} {owner.first}")
    elif roll < 0.45:
        w.ent("SOCIETA", f"Studio Legale {owner.last} & {partner.last}")
    elif roll < 0.6:
        w.ent("SOCIETA", f"Studio Associato {owner.last} {partner.last}")
    elif roll < 0.75:
        w.ent("SOCIETA", f"{owner.last} {owner.first} & C. S.n.c.")
    else:
        w.ent(
            "SOCIETA",
            f"{r.choice(vocab.COMPANY_PREFIXES)} {r.choice(vocab.COMPANY_SECTORS)} "
            f"{r.choice(vocab.COOP_FORMS)}",
        )


def _variant_address(w: Writer, city: tuple[str, str, str, str]) -> None:
    r = w.r
    roll = r.random()
    number = str(r.randint(1, 180)) + r.choice(["", "", "/A", "b"])
    if roll < 0.4:
        toponym = r.choice(vocab.ABBREVIATED_TOPONYMS)
        value = f"{toponym} {r.choice(vocab.STREET_NAMES)} {number}, {city[2]} {city[0]}"
        w.ent("INDIRIZZO", value, "abbreviated")
    elif roll < 0.7:
        toponym = r.choice(vocab.RURAL_TOPONYMS)
        civic = r.choice(["snc", number, "n. " + number])
        value = f"{toponym} {r.choice(vocab.RURAL_PLACES)} {civic}, {city[2]} {city[0]} ({city[3]})"
        w.ent("INDIRIZZO", value, "rural")
    else:
        civic = r.choice(["snc", "n. " + number, number])
        w.ent("INDIRIZZO", f"Via {r.choice(vocab.STREET_NAMES)} {civic}, {city[0]}")


def _institution(w: Writer, city: tuple[str, str, str, str]) -> None:
    if w.r.random() < 0.6:
        w.decoy("institution", f"{w.r.choice(vocab.INSTITUTIONS_WITH_CITY)} {city[0]}")
    else:
        w.decoy("institution", w.r.choice(vocab.INSTITUTIONS))


def build_variante(w: Writer, idx: int) -> None:
    """Persons named in many forms, firms, abbreviated or rural addresses, institutions, places."""
    r = w.r
    a, b, c, d, e = _variant_people(r, 5)
    city, other = r.sample(list(vocab.CITIES), 2)
    w.t(r.choice(["VERBALE DI UDIENZA", "RELAZIONE DI CONSULENZA", "NOTA INTERNA"]) + "\n")
    w.t("Ufficio: ")
    _institution(w, city)
    w.t("\n\nSono presenti ")
    _full(w, a)
    w.t(", residente in ")
    w.decoy("place", city[0])
    w.t(", e ")
    _full(w, b)
    w.t(", nato a " if not b.female else ", nata a ")
    w.decoy("place", other[0])
    w.t(". Assiste ")
    _full(w, c)
    w.t(" per conto di ")
    _firm(w, d, e)
    w.t(", con sede in ")
    _variant_address(w, city)
    w.t(".\n\n")
    w.filler()
    w.t("Su domanda del giudice, ")
    _short(w, a)
    w.t(" dichiara di conoscere ")
    _short(w, b)
    w.t(" da molti anni. ")
    _short(w, c)
    w.t(" precisa che la pratica e seguita anche presso: ")
    w.decoy("institution", r.choice(vocab.INSTITUTIONS))
    w.t(". ")
    w.decoy_sentence()
    w.t("\n\n")
    _full(w, d)
    w.t(", domiciliata in " if d.female else ", domiciliato in ")
    _variant_address(w, other)
    w.t(", conferma. Interviene poi ")
    _short(w, d)
    w.t(" che chiede un rinvio; ")
    _short(w, a)
    w.t(" si oppone. ")
    w.filler()
    w.t("La sede secondaria si trova a ")
    w.decoy("place", other[0])
    w.t(" e la documentazione e depositata presso: ")
    _institution(w, other)
    w.t(".\n\n")
    w.t("Si da atto che ")
    _short(w, b)
    w.t(" e ")
    _short(w, c)
    w.t(" hanno sottoscritto il verbale. ")
    if idx % 2 == 0:
        w.t("Copia viene trasmessa a ")
        _full(w, e)
        w.t(" (")
        _short(w, e)
        w.t(" per brevita) presso ")
        _variant_address(w, city)
        w.t(". ")
    w.filler()
    w.t("\n\nFirmato: ")
    _short(w, a)
    w.t("\n")


Builder = Callable[[Writer, int], None]
BUILDERS: dict[str, Builder] = {
    "atti": build_atto,
    "contratti": build_contratto,
    "email": build_email,
    "verbali": build_verbale,
    "bench": build_bench,
    "varianti": build_variante,
}
