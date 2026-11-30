from __future__ import annotations

from typing import TYPE_CHECKING, cast

import openpyxl
from django.utils.translation import gettext as _

from krm3.reports.renderers.xlsx import (
    style_day_header,
    style_header,
    style_label,
    style_value,
    write_cell,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    import tablib
    from openpyxl.worksheet.worksheet import Worksheet

    from krm3.reports.payslip import PayslipDatabook, PayslipDayData


class PayslipWorkbookRenderer:
    def __init__(self, title: str) -> None:
        self.title = title

    def __call__(self, databook: PayslipDatabook) -> openpyxl.Workbook:
        workbook = openpyxl.Workbook()
        ws = cast('Worksheet', workbook.active)
        ws.title = self.title
        ws.column_dimensions['A'].width = 30

        current_row = 1
        for resource_data, sheet, days in databook.export_data:
            if current_row > 1:
                current_row += 2
            current_row = self._write_sheet(ws, sheet, days, current_row, resource_data.has_data)

        return workbook

    def _write_sheet(
        self,
        ws: Worksheet,
        sheet: tablib.Dataset,
        days: Sequence[PayslipDayData],
        current_row: int,
        has_data: bool,
    ) -> int:
        for col, value in enumerate(tuple(sheet[0]), 1):
            style_header(write_cell(ws, current_row, col, value))
        current_row += 1

        for col, value in enumerate(sheet.headers or [], 1):
            workday = col <= 2 or days[col - 3].is_workday
            style_day_header(write_cell(ws, current_row, col, value), workday=workday)
        current_row += 1

        if not has_data:
            write_cell(ws, current_row, 1, _('No data available'))
            return current_row + 1

        rows = [tuple(row) for row in sheet[1:]]
        for lnum, row in enumerate(rows):
            label, total, *values = row
            alternate = bool(lnum % 2)

            style_label(write_cell(ws, current_row, 1, label), alternate=alternate)
            style_value(write_cell(ws, current_row, 2, total), workday=True, alternate=alternate)

            for day_index, value in enumerate(values):
                workday = days[day_index].is_workday
                cell = write_cell(ws, current_row, day_index + 3, None if value == 0 else value)
                style_value(cell, workday=workday, alternate=alternate)
            current_row += 1

        return current_row - 1
