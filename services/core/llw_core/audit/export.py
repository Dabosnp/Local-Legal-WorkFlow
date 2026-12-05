"""CSV export of the audit log for admins (F-22): UTF-8 with BOM, `;` separator (D10).

Spreadsheet formulas are neutralized (cells starting with = + - @ tab or CR get a leading
apostrophe). The sent text is the pseudonymized payload: the mapping table never appears.
Pure function; the route logs only the row count.
"""

import csv
import io
import json
from datetime import UTC, datetime

from llw_core.audit.chain import AuditRow, VerifyResult

HEADERS = (
    "data_ora",
    "utente",
    "provider",
    "modello",
    "evento",
    "esito",
    "entita_mascherate",
    "correzioni_manuali",
    "token_prompt",
    "token_risposta",
    "costo_stimato_usd",
    "impronta_sha256",
    "testo_inviato",
    "integrita",
)
_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def neutralize(cell: str) -> str:
    return "'" + cell if cell.startswith(_DANGEROUS) else cell


def sent_text_of(payload_json: str) -> str:
    try:
        body = json.loads(payload_json)
        return "\n\n".join(f"[{m['role']}] {m['content']}" for m in body["messages"])
    except (ValueError, KeyError, TypeError):
        return payload_json


def build_csv(rows: list[AuditRow], verification: VerifyResult) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(HEADERS)
    for row in rows:
        r = row.record
        intact = verification.ok or (
            verification.broken_at is not None and row.seq < verification.broken_at
        )
        counts = ", ".join(f"{k}={v}" for k, v in sorted(r.entity_counts.items()))
        cells = [
            datetime.fromtimestamp(row.ts, tz=UTC).isoformat(timespec="seconds"),
            f"{r.user_name} ({r.user_id})" if r.user_name else r.user_id,
            r.provider,
            r.model,
            r.event,
            r.outcome + (f" ({r.error_type})" if r.error_type else ""),
            counts,
            f"+{r.manual_added}/-{r.manual_removed}",
            str(r.prompt_tokens),
            str(r.completion_tokens),
            f"{r.cost_usd:.6f}",
            r.payload_sha256,
            sent_text_of(r.sent_text) if r.sent_text else "",
            "OK" if intact else "ALTERATO",
        ]
        writer.writerow([neutralize(c) for c in cells])
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")
