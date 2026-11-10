"""Hand-written edge cases, as a sequence of segments (no hand-written offsets).

Literal codes below are the hand-computed vectors documented in ``tests/test_synth_codes.py``.
All values are synthetic.
"""

from __future__ import annotations

from llw_eval_anon import synth_codes
from llw_eval_anon.templates import Writer

CF_PLAIN = "RSSMRA85T10A562S"
CF_HOMOCODE_1 = "RSSMRA85T10A56NH"
CF_HOMOCODE_2 = "RSSMRA85T10A5SNT"
PIVA_A = "12345678903"
PIVA_B = "01234567897"
PIVA_C = "10000000009"
# Synthetic IBANs with valid check digits and fictitious bank codes (D7): no real bank code.
IBAN_SYNTH = synth_codes.iban_it("99001", "00100", "000012345678")
_DE_BBAN = "999999990123456789"
IBAN_DE = "DE" + synth_codes.iban_check_digits("DE", _DE_BBAN) + _DE_BBAN
_GB_BBAN = "TEST99999912345678"
IBAN_GB = "GB" + synth_codes.iban_check_digits("GB", _GB_BBAN) + _GB_BBAN
_FR_BBAN = "99999999991234567890100"
IBAN_FR = "FR" + synth_codes.iban_check_digits("FR", _FR_BBAN) + _FR_BBAN


def _ndate(w: Writer, lead: str, value: str) -> None:
    """A date that is not a birth date: it must stay readable."""
    w._gap()
    w.t(lead)
    w.decoy("date_non_birth", value)


def build_edge_cases(w: Writer, idx: int = 0) -> None:
    # Entity at the very start of the text.
    w.ent("CF", CF_PLAIN)
    w.t(" e il codice fiscale del cliente di prova.\n\n")

    w.t("1. Codici fiscali\n")
    w.t("Omocodia livello 1: ")
    w.ent("CF", CF_HOMOCODE_1, "omocodia")
    w.t("; livello 2: ")
    w.ent("CF", CF_HOMOCODE_2, "omocodia")
    w.t(".\nMinuscolo: ")
    w.ent("CF", CF_PLAIN.lower(), "lowercase")
    w.t(", senza spazio dopo l'etichetta C.F.:")
    w.ent("CF", CF_PLAIN)
    w.t(" e a fine frase ")
    w.ent("CF", CF_HOMOCODE_1, "omocodia")
    w.t(".\nCon controllo errato (struttura corretta): ")
    w.ent("CF", synth_codes.corrupt_cf(CF_PLAIN), "checksum_invalid")
    w.t(".\n\n")

    w.t("2. IBAN\n")
    w.t("Su una riga sola: ")
    w.ent("IBAN", IBAN_SYNTH)
    w.t("\nA gruppi di quattro: ")
    w.ent("IBAN", synth_codes.group4(IBAN_SYNTH), "spaced")
    w.t("\nCon controllo errato: ")
    w.ent("IBAN", synth_codes.corrupt_iban(IBAN_SYNTH), "checksum_invalid")
    w.t("\nEsteri: ")
    w.ent("IBAN", IBAN_DE, "foreign")
    w.t(", ")
    w.ent("IBAN", synth_codes.group4(IBAN_GB), "foreign")
    w.t(", ")
    w.ent("IBAN", IBAN_FR, "foreign")
    w.t(".\n\n")

    w.t("3. Partita IVA\n")
    w.t("P.IVA ")
    w.ent("PIVA", PIVA_A)
    w.t(", P. IVA ")
    w.ent("PIVA", PIVA_B)
    w.t(", partita IVA ")
    w.ent("PIVA", PIVA_C)
    w.t(", C.F./P.IVA ")
    w.ent("PIVA", PIVA_A)
    w.t(".\nControllo errato con parola chiave: P.IVA ")
    w.ent("PIVA", synth_codes.corrupt_piva(PIVA_A), "checksum_invalid")
    w.t(".\nNumero di protocollo di 11 cifre (controllo errato, nessuna parola chiave): prot. n. ")
    w.decoy("protocol_number", synth_codes.corrupt_piva(PIVA_B))
    w.t(".\nNumero di 10 cifre dopo prot.: prot. n. ")
    w.decoy("protocol_number", "3331234567")
    w.t(".\n\n")

    w.t("4. Telefoni\n")
    w.t("Tel. ")
    w.ent("TELEFONO", "+39 06 1234567", "intl_prefix")
    w.t(", cell. ")
    w.ent("TELEFONO", "0039 333 1234567", "intl_prefix")
    w.t(", mobile ")
    w.ent("TELEFONO", "333-1234567")
    w.t(", ")
    w.ent("TELEFONO", "333.123.4567")
    w.t(", fax ")
    w.ent("TELEFONO", "06/1234567")
    w.t(", telefono ")
    w.ent("TELEFONO", "061234567")
    w.t(".\nImporti e riferimenti che non sono telefoni: ")
    w.decoy("amount", "€ 1.234.567")
    w.t(" e art. 3331234.\n\n")

    w.t("5. Email\n")
    w.t("Scrivere a ")
    w.ent("EMAIL", "mario.rossi@studio.example")
    w.t(", a ")
    w.ent("EMAIL", "m.rossi+pratiche@mail.test")
    w.t(" o a ")
    w.ent("EMAIL", "studio-legale@pec.example.com", "pec")
    w.t(".\n\n")

    w.t("6. Numeri di procedimento\n")
    w.t("R.G. n. ")
    w.ent("RG", "1234/2025", "dotted")
    w.t("; RG ")
    w.ent("RG", "1234/2025", "undotted")
    w.t("; n. ")
    w.ent("RG", "1234/2025", "trailing")
    w.t(" R.G.; R.G.N.R. n. ")
    w.ent("RG", "5678/2024", "dotted")
    w.t("; N. ")
    w.ent("RG", "12/2025", "trailing")
    w.t(" R.G.E.; R.G.L. n. ")
    w.ent("RG", "345/2023", "dotted")
    w.t("; Reg. Gen. n. ")
    w.ent("RG", "99/2025", "dotted")
    w.t("; proc. n. ")
    w.ent("RG", "1234/2025", "dotted")
    w.t("; D.I. n. ")
    w.ent("RG", "567/2025", "dotted")
    w.t("; RG ")
    w.ent("RG", "123/25", "undotted")
    w.t(".\nRiferimenti da non mascherare: ")
    w.decoy("norm", "L. 241/1990")
    w.t(", ")
    w.decoy("norm", "D.Lgs. n. 196/2003")
    w.t(", ")
    w.decoy("norm", "Reg. (UE) 2016/679")
    w.t(", ")
    w.decoy("norm", "art. 1453 c.c.")
    w.t(", ")
    w.decoy("case_law", "Cass. civ., sez. III, n. 12345/2020")
    w.t(", ")
    w.decoy("case_law", "Cons. Stato n. 1234/2021")
    w.t(", importo ")
    w.decoy("amount", "€ 12.345,67")
    w.t(", e (limite noto, D3) la ")
    w.decoy("sentence_number", "sent. n. 1234/2025")
    w.t(" del Tribunale.\n\n")

    w.t("7. Targhe\n")
    w.t("Veicolo ")
    w.ent("TARGA", "AB123CD")
    w.t(", ")
    w.ent("TARGA", "AB 123 CD", "spaced")
    w.t(", ")
    w.ent("TARGA", "ab123cd", "lowercase")
    w.t(", motociclo targa ")
    w.ent("TARGA", "AA 12345", "keyword_other_format")
    w.t(". Codice prodotto che non e una targa: ")
    w.decoy("product_code", "UO123QI")
    w.t(".\n\n")

    w.t("8. Date\n")
    w.t("Il sig. ")
    w.ent("PERSONA", "Mario Rossi", "plain")
    w.t(" e nato a Roma il ")
    w.ent("DATA_NASCITA", "12/03/1980", "numeric")
    w.t(".\nLa sig.ra ")
    w.ent("PERSONA", "Anna Bianchi")
    w.t(", nata il ")
    w.ent("DATA_NASCITA", "1° gennaio 1975", "ordinal")
    w.t(".\nData di nascita: ")
    w.ent("DATA_NASCITA", "03.04.1990", "numeric")
    w.t(".\n\n")
    _ndate(w, "Prossima udienza del ", "15/11/2025")
    w.t(", contratto stipulato in data ")
    w.decoy("date_non_birth", "3 marzo 2024")
    w.t(", scadenza ")
    w.decoy("date_non_birth", "30.06.2026")
    w.t(".\n\n")

    w.t("9. Persone, societa e indirizzi\n")
    w.t("Difensore: avv. ")
    w.ent("PERSONA", "Paolo Verdi", "title")
    w.t(", controparte ")
    w.ent("PERSONA", "BIANCHI LUCA", "uppercase")
    w.t(", societa ")
    w.ent("SOCIETA", "Alfa Costruzioni S.r.l.")
    w.t(", sede in ")
    w.ent("INDIRIZZO", "Via Garibaldi 12, 00100 Roma")
    w.t(".\n\nPer informazioni scrivere a ")
    w.ent("EMAIL", "info@example.org")
