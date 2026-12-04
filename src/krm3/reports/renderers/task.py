from __future__ import annotations

from typing import TYPE_CHECKING, cast

import openpyxl
from django.utils.translation import gettext as _
from openpyxl.utils import get_column_letter

from krm3.reports.renderers.xlsx import style_header, style_value, write_cell
from krm3.web.report_styles import non_workday_fill, thin_border

if TYPE_CHECKING:
    import tablib
    from openpyxl.worksheet.worksheet import Worksheet

    from krm3.reports.task import TaskReportDatabook, TaskReportResourceData


class TaskWorkbookRenderer:
    """Write the processed task report as an XLSX workbook, one block per resource."""

    def __init__(self, title: str) -> None:
        self.title = title

    def __call__(self, databook: TaskReportDatabook) -> openpyxl.Workbook:
        workbook = openpyxl.Workbook()
        ws = cast('Worksheet', workbook.active)
        ws.title = self.title
        ws.column_dimensions['A'].width = 40
        ws.column_dimensions['B'].width = 12
        ws.column_dimensions['C'].width = 14

        current_row = 1
        for resource_data, sheet in databook.resource_sheets:
            current_row = self._write_resource(ws, sheet, resource_data, current_row)
            # spacing between resources
            current_row += 1

        return workbook

    def _write_resource(
        self,
        ws: Worksheet,
        sheet: tablib.Dataset,
        resource_data: TaskReportResourceData,
        current_row: int,
    ) -> int:
        for col, value in enumerate(sheet.headers or [], 1):
            style_header(write_cell(ws, current_row, col, value))
        # room for the two-line day headers
        ws.row_dimensions[current_row].height = 30
        for col, day in enumerate(resource_data.days, 4):
            ws.column_dimensions[get_column_letter(col)].width = 6
            if not day.is_workday:
                ws.cell(row=current_row, column=col).fill = non_workday_fill
        current_row += 1

        if not resource_data.has_tasks:
            write_cell(ws, current_row, 1, str(_('No tasks assigned'))).border = thin_border
            return current_row + 1

        for row in sheet:
            label, total_days, total_hours, *day_cells = row
            # the label is always text: a task called e.g. '2025' or '1e5' must not become a number
            write_cell(ws, current_row, 1, str(label)).border = thin_border
            # cells keep their type: hours are written as numbers, absence markers as text
            for col, report_cell in enumerate((total_days, total_hours, *day_cells), 2):
                cell = write_cell(ws, current_row, col, report_cell.value)
                style_value(cell, workday=report_cell.is_workday, alternate=False)
            current_row += 1

        return current_row
