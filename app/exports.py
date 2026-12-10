"""
Excel export. Builds a real .xlsx (not CSV) so that:
  - money stays a number formatted in dollars, dates stay dates,
  - each sheet is an Excel *table*, so filters, pivots and Power Query work,
  - the header row is frozen and columns are sized.

Every export goes through the same access filters as the screens: you can
only export what you can see. Times are written in Nairobi time, because
Excel has no time zones and people read them as local.

Security: a cell that starts with = + - @ is a formula to Excel. A deal
description like "=HYPERLINK(...)" typed by a user would run when Bob opens
the file ("formula injection"). Every text value is forced to plain text.
"""
from datetime import datetime, timezone
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from app.models import LOCAL_TZ

MONEY = '"$"#,##0.00'
DATE = "dd mmm yyyy"
DATETIME = "dd mmm yyyy hh:mm"
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def to_local(value):
    """Stored UTC (naive) datetime -> naive Nairobi datetime for Excel."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TZ).replace(tzinfo=None)


class SheetSpec:
    """A sheet: a name, columns as (header, width, number_format or None),
    and rows as lists in the same order."""

    def __init__(self, title, columns, rows):
        self.title, self.columns, self.rows = title, columns, rows


def build_workbook(sheets, about):
    wb = Workbook()
    wb.remove(wb.active)
    for spec in sheets:
        _write_sheet(wb.create_sheet(spec.title), spec)
    ws = wb.create_sheet("About")
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 90
    for i, (k, v) in enumerate(about, start=1):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        _set(ws.cell(row=i, column=2), v)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def _set(cell, value, number_format=None):
    if isinstance(value, str):
        cell.value = value
        if value.startswith(_FORMULA_START):
            cell.data_type = "s"          # store as text, never as a formula
            cell.quotePrefix = True
    else:
        cell.value = value
    if number_format and value is not None:
        cell.number_format = number_format


def _write_sheet(ws, spec):
    for col, (header, width, _fmt) in enumerate(spec.columns, start=1):
        c = ws.cell(row=1, column=col, value=header)
        c.font = Font(bold=True)
        c.alignment = Alignment(vertical="top", wrap_text=True)
        ws.column_dimensions[get_column_letter(col)].width = width
    for r, row in enumerate(spec.rows, start=2):
        for col, value in enumerate(row, start=1):
            _set(ws.cell(row=r, column=col), value, spec.columns[col - 1][2])
    ws.freeze_panes = "B2"
    last_row = max(2, len(spec.rows) + 1)   # a table needs at least one data row
    ref = f"A1:{get_column_letter(len(spec.columns))}{last_row}"
    name = "".join(ch for ch in spec.title.title() if ch.isalnum())
    table = Table(displayName=name, ref=ref)
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(table)


def export_filename(kind):
    return f"northstar-{kind}-{datetime.now(LOCAL_TZ).strftime('%Y-%m-%d-%H%M')}.xlsx"
