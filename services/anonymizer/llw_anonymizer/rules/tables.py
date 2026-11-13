"""Column headers of plain-text tables and delimited exports (pipes, semicolons, tabs).

A value inside a table often has its keyword only in the header row ("Data di nascita",
"Telefono", "P.IVA"). ``column_header`` returns the header cell of the column that contains a
position, so a rule can use it as context. Linear in the size of the table; no regex
backtracking.
"""

_DELIMITERS = ("|", ";", "\t")
_MAX_ROWS_UP = 100
_MAX_LINE = 500  # longer lines are prose, not table rows (and keep the scan cheap)


def _line_bounds(text: str, pos: int) -> tuple[int, int]:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return start, len(text) if end == -1 else end


def _is_rule_line(line: str) -> bool:
    """Separator rows such as ``|-----|-----|`` or ``+---+---+``."""
    stripped = line.strip()
    return bool(stripped) and all(c in "|+-=:; \t" for c in stripped)


def column_header(text: str, pos: int) -> str | None:
    """Header cell (stripped) of the table column containing ``pos``, or ``None``."""
    start, end = _line_bounds(text, pos)
    if end - start > _MAX_LINE:
        return None
    line = text[start:end]
    for delimiter in _DELIMITERS:
        if line.count(delimiter) < 2:
            continue
        column = line.count(delimiter, 0, pos - start)
        header: str | None = None
        cursor = start
        for _ in range(_MAX_ROWS_UP):
            if cursor == 0:
                break
            prev_start, prev_end = _line_bounds(text, cursor - 1)
            previous = text[prev_start:prev_end]
            cursor = prev_start
            if prev_end - prev_start > _MAX_LINE:
                break
            if _is_rule_line(previous):
                continue  # "---+---" or "|---|---|" separators, with or without delimiters
            if previous.count(delimiter) < 2:
                break
            header = previous
        if header is None:
            return None
        cells = header.split(delimiter)
        if column < len(cells):
            return cells[column].strip()
        return None
    return None
