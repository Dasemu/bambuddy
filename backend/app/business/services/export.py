"""CSV export of the module's data.

Two styles: ``excel`` (default) opens directly in a Spanish spreadsheet:
semicolons, decimal comma, UTF-8 with BOM. ``standard`` is plain CSV:
commas, decimal point, no BOM.
"""

import csv
import io
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo


class CsvStyle(StrEnum):
    EXCEL = "excel"
    STANDARD = "standard"


def _cell(value: object, style: CsvStyle, tz: ZoneInfo) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, Decimal):
        text = format(value, "f")
        return text.replace(".", ",") if style is CsvStyle.EXCEL else text
    if isinstance(value, datetime):
        aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
        return aware.astimezone(tz).strftime("%Y-%m-%d %H:%M")
    return str(value)


def to_csv(header: Sequence[str], rows: Iterable[Sequence[object]], style: CsvStyle, tz: ZoneInfo) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";" if style is CsvStyle.EXCEL else ",", lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(v, style, tz) for v in row])
    data = buffer.getvalue().encode("utf-8")
    return b"\xef\xbb\xbf" + data if style is CsvStyle.EXCEL else data
