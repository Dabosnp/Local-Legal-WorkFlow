"""Hand-written regression sentences from the independent review of plan 005 (round 1).

Plan 006 (step 9) labels the person, the company and the address of these lines, which plan
005 left unlabeled because its rules did not cover those types (the text is unchanged).

One sentence per line. Markers: ``[[TYPE|variant|value]]`` is a gold entity, ``[[!kind|value]]``
a decoy that must stay readable. Offsets are computed while the text is assembled.
All codes are synthetic (valid check digits, fictitious bank codes).
"""

from __future__ import annotations

import re

from llw_eval_anon import synth_codes
from llw_eval_anon.templates import Writer

_MARKER = re.compile(r"\[\[(!?)([A-Za-z_]+)\|(?:([^|\]]*)\|)?([^\]]*)\]\]")

CF1 = synth_codes.cf_from_body("BNCNDR90D03F205")
CF2 = synth_codes.cf_from_body("FRRGLI85S55H501")
CF3 = synth_codes.cf_from_body("RSSLCU77A01L219", 1)
CF4 = synth_codes.cf_from_body("GLLSRA82M41A944", 3)
CF5 = CF1[:-1] + ("A" if CF1[-1] != "A" else "B")
CF6 = CF2[:7] + str((int(CF2[7]) + 1) % 10) + CF2[8:]
P1 = synth_codes.partita_iva(456789, 12)
P2 = synth_codes.partita_iva(1234567, 12)
P3 = synth_codes.partita_iva(987654, 99)
P_BAD = P2[:-1] + str((int(P2[-1]) + 3) % 10)
I1 = synth_codes.iban_it("99003", "01600", "000000456789")
I2 = synth_codes.iban_it("99005", "12345", "CC0012345678")
_DE_BBAN = "999900000123456789"
DE = "DE" + synth_codes.iban_check_digits("DE", _DE_BBAN) + _DE_BBAN
I_BAD = synth_codes.corrupt_iban(I1)
G1 = synth_codes.group4(I1)
SPLIT = G1[:14] + "\n" + G1[15:]


def _lines() -> list[str]:
    c = "[[{}|{}|{}]]".format
    d = "[[!{}|{}]]".format
    return [
        f"Il sig. {c('PERSONA', 'title', 'Andrea Bianco')} (C.F. {c('CF', 'plain', CF1)}) "
        "conviene in giudizio la convenuta.",
        f"codice fiscale: {c('CF', 'lowercase', CF1.lower())}, residente in Milano",
        f"La ricorrente, c.f.{c('CF', 'plain', CF2)}, chiede",
        f"CF omocodico {c('CF', 'omocodia', CF3)} e altro omocodico {c('CF', 'omocodia', CF4)}.",
        f"C.F. {c('CF', 'checksum_invalid', CF5)} (errore materiale nel carattere di controllo)",
        f"C.F. {c('CF', 'checksum_invalid', CF6)} come indicato nell atto",
        f"La societa, P.IVA {c('PIVA', 'plain', P1)}, con sede in Roma",
        f"{c('SOCIETA', 'plain', 'Alfa S.r.l.')} ({c('PIVA', 'plain', P2)}) ha emesso fattura",
        f"partita IVA n. {c('PIVA', 'checksum_invalid', P_BAD)} (come da visura)",
        f"C.F. e P.IVA {c('PIVA', 'plain', P3)}",
        f"bonifico su IBAN {c('IBAN', 'spaced', G1)} intestato al conduttore",
        f"iban: {c('IBAN', 'lowercase', I2.lower())}",
        f"IBAN {c('IBAN', 'split_line', SPLIT)}",
        f"conto estero IBAN {c('IBAN', 'foreign', DE)} presso banca tedesca",
        f"IBAN {c('IBAN', 'checksum_invalid', I_BAD)} (errato)",
        "scrivere a "
        + c("EMAIL", "plain", "avv.mario.rossi@pec.ordine.studio.example")
        + " oppure a "
        + c("EMAIL", "plain", "m.rossi+cause@mail.example.com")
        + ".",
        f"Tel. {c('TELEFONO', 'intl_prefix', '+39 02 1234 5678')} - Fax "
        f"{c('TELEFONO', 'plain', '02-87654321')}",
        f"cell. {c('TELEFONO', 'intl_prefix', '0039 347 123 4567')}",
        f"potete contattarmi al {c('TELEFONO', 'plain', '347.123.45.67')} in orario di ufficio",
        f"contattare il teste al {c('TELEFONO', 'plain', '339 12 34 567')}",
        f"recapito telefonico {c('TELEFONO', 'plain', '3471234567')}",
        f"tel. {c('TELEFONO', 'foreign', '+41 79 123 45 67')} (cellulare svizzero)",
        f"tel {c('TELEFONO', 'plain', '06.12345678')}",
        f"{c('TELEFONO', 'intl_prefix', '+39 333 123 4567')} e il numero del cliente",
        f"nel procedimento R.G. n. {c('RG', 'dotted', '4521/2024')} pendente",
        f"causa iscritta al n. {c('RG', 'trailing', '789/23')} R.G.",
        f"proc. pen. n. {c('RG', 'dotted', '1234/2023')} R.G.N.R.",
        f"p.p. n. {c('RG', 'dotted', '4567/2022')} a carico di ignoti",
        f"RGNR {c('RG', 'undotted', '9876/2021')} e RG GIP {c('RG', 'undotted', '5432/2022')}",
        f"r.g. {c('RG', 'undotted', '321/2025')}",
        f"Proc. n. {c('RG', 'trailing', '55/2024')} R.G.E.",
        f"R.G. n. {c('RG', 'dotted', '1234/2025')} e n. {c('RG', 'dotted', '1235/2025')}",
        f"veicolo targato {c('TARGA', 'spaced', 'AB 123 CD')} e motociclo targa "
        f"{c('TARGA', 'keyword_other_format', 'AB 12345')}",
        f"la vettura {c('TARGA', 'lowercase', 'fk987lm')} era parcheggiata",
        f"targa {c('TARGA', 'lowercase', 'ab 123 cd')}",
        f"nato a Milano il {c('DATA_NASCITA', 'textual', '3 aprile 1990')}",
        f"n. il {c('DATA_NASCITA', 'numeric', '03/04/90')} a Roma",
        f"nato a S. Giovanni Rotondo il {c('DATA_NASCITA', 'numeric', '12/03/1980')}",
        f"nata a Sesto S. Giovanni (MI) il {c('DATA_NASCITA', 'ordinal', '1° gennaio 1975')}",
        f"nato a S. Maria Capua Vetere il {c('DATA_NASCITA', 'numeric', '01/02/1970')}",
        f"nato il {c('DATA_NASCITA', 'numeric', '3.4.1990')}",
        f"data di nascita {c('DATA_NASCITA', 'numeric', '15-06-1972')}",
        f"nata il {c('DATA_NASCITA', 'numeric', '12/05/1980')}; udienza fissata il "
        f"{d('date_non_birth', '10/06/2025')}",
        f"Il prezzo e di {d('amount', '€ 12.345,67')} oltre IVA e un acconto di euro "
        f"{d('amount', '3.400.000,00')}",
        f"Prot. n. {d('protocol_number', '0034567/2024')} e protocollo "
        f"{d('protocol_number', '0612345678')}",
        f"{d('case_law', 'Cass. civ., sez. III, n. 12345/2020')} e "
        f"{d('case_law', 'Cass. n. 4321/19')}",
        f"ai sensi dell art. 2043 c.c. e della {d('norm', 'L. 241/1990')} nonche del "
        f"{d('norm', 'D.Lgs. 196/2003')}",
        f"{d('norm', 'Reg. (UE) 2016/679')} e {d('norm', 'Dir. 2019/1937')}",
        f"udienza del {d('date_non_birth', '12/03/2025')} ore 10.30, rinviata al "
        f"{d('date_non_birth', '3 aprile 2026')}",
        f"{d('sentence_number', 'sentenza n. 1234/2025')} del Tribunale di Milano, "
        f"{d('sentence_number', 'rep. 567/2025')}",
        f"si rinvia ai punti {d('prose', 'da 101 al')} 110 della CTU",
        f"fattura n. {d('invoice_number', '3331234567')} del 2024",
        f"codice prodotto {d('product_code', 'AB123CDE')} e lotto AB 1234",
        "Il contratto stipulato il 10/10/1990, nato da trattative",
        f"il decreto n. {d('sentence_number', '123/2024')} Rep. e il ruolo 3456789",
        "numero verde 800 123 456",
        "pari al 33,3333333% del capitale",
        "Cass. Sez. Un. 12 marzo 2020, n. 6789, sul nato vivo",
        f"il fascicolo telematico {d('invoice_number', '0612345678')} e il deposito telematico "
        "n. 06 1234567",
        f"residente in {c('INDIRIZZO', 'plain', 'via Roma 123, scala B, interno 12')}, CAP 00100",
        f"il veicolo e passato {d('prose', 'da 100 km')}/h a 130 km/h",
        f"vedi pagine {d('prose', 'da 120 al')} 135",
        # Round 2 (phones): a number label next to a phone keyword must not hide the number.
        f"Tel. n. {c('TELEFONO', 'plain', '06 1234567')}",
        f"cellulare n. {c('TELEFONO', 'plain', '333 1234567')}",
        f"cell. n. {c('TELEFONO', 'plain', '338 1234567')}",
        f"telefono n. {c('TELEFONO', 'plain', '3331234567')}",
        f"utenza telefonica n. {c('TELEFONO', 'plain', '06 44556677')} intestata alla vittima",
        f"utenza cellulare n. {c('TELEFONO', 'plain', '347 1122334')}",
        f"utenza n. {c('TELEFONO', 'plain', '3381234567')}",
        f"tel. {c('TELEFONO', 'intl_prefix', '00 39 06 1234567')}",
        f"Tel/Fax: {c('TELEFONO', 'plain', '051 223344')} - Cell.: "
        f"{c('TELEFONO', 'plain', '340-1234567')}",
        f"Telefono: {c('TELEFONO', 'intl_prefix', '(+39) 02-1234-5678')}",
        f"mob. {c('TELEFONO', 'foreign', '+44 7700 900123')} (UK)",
        f"tel. {c('TELEFONO', 'foreign', '0041 79 123 45 67')}",
        f"TELEFONO {c('TELEFONO', 'plain', '3201234567')} NATO IL "
        f"{c('DATA_NASCITA', 'numeric', '14/03/1991')}",
        f"prot. n. {d('protocol_number', '0612345678')}, "
        f"fattura n. {d('invoice_number', '3331234567')}",
    ]


def build_review_cases(w: Writer) -> None:
    """Assemble the lines, recording offsets while writing (no search afterwards)."""
    for line in _lines():
        position = 0
        for match in _MARKER.finditer(line):
            w.t(line[position : match.start()])
            if match.group(1) == "!":
                w.decoy(match.group(2), match.group(4))
            else:
                w.ent(match.group(2), match.group(4), match.group(3) or "plain")
            position = match.end()
        w.t(line[position:] + "\n")
