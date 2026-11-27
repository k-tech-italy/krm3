from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from django.utils.functional import Promise

from krm3.web.report_styles import (
    centered,
    header_alignment,
    header_fill,
    header_font,
    light_grey_fill,
    non_workday_fill,
    thin_border,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from openpyxl.cell.cell import Cell
    from openpyxl.worksheet.worksheet import Worksheet


def write_cell(ws: Worksheet, row: int, column: int, value: Any = None) -> Cell:
    if isinstance(value, Promise):
        value = str(value)
    return cast('Cell', ws.cell(row=row, column=column, value=value))


def style_header(cell: Cell) -> None:
    cell.font = header_font
    cell.fill = header_fill
    cell.border = thin_border
    cell.alignment = header_alignment


def style_day_header(cell: Cell, *, workday: bool) -> None:
    cell.alignment = header_alignment
    cell.border = thin_border
    if not workday:
        cell.fill = non_workday_fill


def style_label(cell: Cell, *, alternate: bool) -> None:
    cell.border = thin_border
    if alternate:
        cell.fill = light_grey_fill


def style_value(cell: Cell, *, workday: bool, alternate: bool) -> None:
    cell.alignment = centered
    cell.border = thin_border
    if not workday:
        cell.fill = non_workday_fill
    elif alternate:
        cell.fill = light_grey_fill


def has_data(rows: Iterable[tuple[object, ...]]) -> bool:
    return any(value not in (None, '', 0) for row in rows for value in row[1:])
