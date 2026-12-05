"""Re-identification of the cloud answer (F-15, F-16). Pure function, no logging.

Known placeholders are replaced with the real value in a single pass (inserted values are
never rescanned). Unknown or altered placeholders stay in the text and produce an Italian
warning that lists only the placeholders, never values.
"""

import re
from dataclasses import dataclass

from llw_core.cloud.anonymizer_client import TOKEN
from llw_core.cloud.store import MappingRow

_KINDS = "CF|PIVA|IBAN|RG|TARGA|TELEFONO|EMAIL|DATA_NASCITA|PERSONA|SOCIETA|INDIRIZZO"
# Placeholder-like forms without the exact shape: PERSONA_1, [Persona 1], [PERSONA_01]...
_LOOSE = re.compile(r"\[?(?:" + _KINDS + r")[ _]0*[0-9]{1,9}\]?", re.IGNORECASE)


@dataclass(frozen=True)
class Reidentified:
    text: str
    warnings: list[str]


def reidentify(text: str, mapping: list[MappingRow]) -> Reidentified:
    values = {row.pseudonym: row.value for row in mapping}
    unknown: list[str] = []

    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token in values:
            return values[token]
        if token not in unknown:
            unknown.append(token)
        return token

    result = TOKEN.sub(replace, text)
    altered = 0
    for match in _LOOSE.finditer(text):
        found = match.group(0)
        if TOKEN.fullmatch(found) is None:
            altered += 1
    warnings: list[str] = []
    if unknown:
        warnings.append(
            "Segnaposto non riconosciuti nella risposta (lasciati invariati): "
            + ", ".join(unknown)
            + "."
        )
    if altered:
        warnings.append(
            "Segnaposto non riconosciuto: la risposta contiene forme alterate di segnaposto "
            f"({altered}) che non sono state sostituite."
        )
    return Reidentified(result, warnings)
