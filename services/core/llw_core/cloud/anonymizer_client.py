"""Client of the anonymizer's POST /analyze, fail-closed (INV-1, F-17, TRD 2.2).

Any error, any status other than a valid 200, any contract violation and any failed defensive
check is a blocking `CoreError`: no draft is created and nothing leaves the studio. Error
bodies of the anonymizer are never read. Texts and values are excluded from `repr`.
"""

import logging
import re
from dataclasses import dataclass, field

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from llw_core.cloud.store import MappingRow
from llw_core.errors import CoreError, ErrorCode

_log = logging.getLogger("llw_core.cloud")
TOKEN = re.compile(
    r"\[(CF|PIVA|IBAN|RG|TARGA|TELEFONO|EMAIL|DATA_NASCITA|PERSONA|SOCIETA|INDIRIZZO)_([0-9]{1,9})\]"
)
MIN_CHECKED_VALUE = 4


class _Entity(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str


class _Mapping(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pseudonym: str
    type: str
    value: str = Field(repr=False)


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")

    entities: list[_Entity]
    pseudonymized_text: str = Field(repr=False)
    proposed_mapping: list[_Mapping]


@dataclass(frozen=True)
class Analysis:
    text: str = field(repr=False)
    mapping: list[MappingRow]
    counts: dict[str, int]


def _block(reason: str) -> CoreError:
    _log.warning("anonymizer_blocked", extra={"outcome": reason})
    return CoreError(ErrorCode.ANON_BLOCKED)


def check_no_leftover(text: str, values: list[str]) -> bool:
    """True when no value (>= 4 chars, whole word, case-insensitive) is left in `text`."""
    for value in values:
        if len(value) < MIN_CHECKED_VALUE:
            continue
        pattern = r"(?<!\w)" + re.escape(value) + r"(?!\w)"
        if re.search(pattern, text, re.IGNORECASE):
            return False
    return True


class AnonymizerClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/analyze"

    async def aclose(self) -> None:
        await self._client.aclose()

    async def analyze(self, text: str, conversation_id: str, known: list[MappingRow]) -> Analysis:
        body = {
            "text": text,
            "conversation_id": conversation_id,
            "known_entities": [
                {"type": k.type, "value": k.value, "pseudonym": k.pseudonym} for k in known
            ],
        }
        try:
            response = await self._client.post(self._url, json=body)
        except httpx.HTTPError:
            raise _block("transport") from None
        if response.status_code == 413:
            _log.warning("anonymizer_blocked", extra={"outcome": "too_large"})
            raise CoreError(ErrorCode.ANON_TEXT_TOO_LARGE)
        if response.status_code != 200:
            raise _block(f"status_{response.status_code}")
        try:
            parsed = _Response.model_validate_json(response.content)
        except ValidationError:
            raise _block("contract") from None
        return self._verify(parsed, known)

    @staticmethod
    def _verify(parsed: _Response, known: list[MappingRow]) -> Analysis:
        mapping = [MappingRow(m.pseudonym, m.type, m.value) for m in parsed.proposed_mapping]
        by_pseudonym = {m.pseudonym: m for m in mapping}
        if len(by_pseudonym) != len(mapping):
            raise _block("contract")
        for m in mapping:
            shape = TOKEN.fullmatch(m.pseudonym)
            if shape is None or shape.group(1) != m.type:
                raise _block("contract")
        text = parsed.pseudonymized_text
        tokens = {m.group(0) for m in TOKEN.finditer(text)}
        if not tokens <= set(by_pseudonym):
            raise _block("unknown_token")
        for k in known:
            current = by_pseudonym.get(k.pseudonym)
            if current is not None and current.value != k.value:
                raise _block("known_value_changed")
        if not check_no_leftover(text, [m.value for m in mapping]):
            raise _block("value_left_in_text")
        counts: dict[str, int] = {}
        for token in sorted(tokens):
            kind = by_pseudonym[token].type
            counts[kind] = counts.get(kind, 0) + 1
        return Analysis(text=text, mapping=mapping, counts=counts)
