"""CSV -> XLSX.

CSV приходит байтами: UTF-8 с BOM или без. Заголовки и порядок столбцов
сохраняются. Целые и дробные значения пишутся числами Excel, пустые строки —
пустыми ячейками, остальное текстом. Ячейки с ведущими =, +, -, @, табуляцией
или CR, не являющиеся числом, остаются текстом: защита от подстановки формул.
"""

from __future__ import annotations

import csv
import io
from copy import copy
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook

MAX_CELL_LENGTH = 32767


def _parse_cell(text: str) -> object:
    if not text.strip():
        return None
    number = _as_number(text)
    if number is not None:
        return number
    if len(text) > MAX_CELL_LENGTH:
        return text[:MAX_CELL_LENGTH]
    return text


def _as_number(text: str) -> int | float | None:
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(Decimal(text))
    except (InvalidOperation, ValueError):
        return None


def decode_csv(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("CSV must be UTF-8 encoded") from error


def csv_to_xlsx(data: bytes, sheet_name: str = "Report") -> bytes:
    text = decode_csv(data)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    if not rows:
        raise ValueError("CSV is empty")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name[:31] or "Report"

    for row_index, row in enumerate(rows, start=1):
        for column_index, value in enumerate(row, start=1):
            parsed = _parse_cell(value)
            cell = sheet.cell(row=row_index, column=column_index, value=parsed)
            if isinstance(parsed, str):
                cell.data_type = "s"
            if row_index == 1:
                font = copy(cell.font)
                font.bold = True
                cell.font = font

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
