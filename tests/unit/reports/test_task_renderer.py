from decimal import Decimal
from typing import TYPE_CHECKING, cast

import pytest
from django.utils.translation import gettext as _

from testutils.date_utils import _dt

from krm3.core.models import Resource
from krm3.reports.renderers import TaskWorkbookRenderer
from krm3.reports.task import (
    TaskReportDatabook,
    TaskReportDay,
    TaskReportResourceData,
    TaskReportTask,
)
from krm3.utils import i18n
from krm3.web.report_styles import non_workday_fill

if TYPE_CHECKING:
    from openpyxl.worksheet.worksheet import Worksheet

DATES = (_dt('2025-06-01'), _dt('2025-06-02'), _dt('2025-06-03'))


def _day(date, *, is_workday=True, task_hours=None, **kwargs) -> TaskReportDay:
    return TaskReportDay(
        date=date,
        is_workday=is_workday,
        scheduled_hours=Decimal(8) if is_workday else Decimal(0),
        task_hours=task_hours or {},
        **kwargs,
    )


def _databook(*, tasks_only: bool = False, label: str = 'Project: Analysis') -> TaskReportDatabook:
    resource = Resource(last_name='Lovelace', first_name='Ada')
    task = TaskReportTask(id=1, label=label)
    days = (
        _day(DATES[0], is_workday=False),
        _day(DATES[1], task_hours={task.id: Decimal(8)}),
        _day(DATES[2], is_workday=False, holiday_hours=Decimal(8)),
    )
    resource_data = TaskReportResourceData(resource=resource, tasks=(task,), days=days)
    return TaskReportDatabook([resource_data], tasks_only=tasks_only)


def test_task_workbook_renders_legacy_layout():
    renderer = TaskWorkbookRenderer(title='June 2025')
    workbook = renderer(_databook())

    assert workbook.sheetnames == ['June 2025']
    ws = cast('Worksheet', workbook.active)
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == (
        'Lovelace Ada',
        f'{_("Days")} 1',
        f'{_("Total HH")} 8',
        *(f'{i18n.short_day_of_week(day)}\n{day.day}' for day in DATES),
    )
    assert ws.cell(row=1, column=1).font.bold is True

    assert rows[1] == (
        'Project: Analysis',
        1,
        8,
        None,
        8,
        None,
    )
    assert ws.cell(row=2, column=5).value == 8
    assert ws.cell(row=2, column=4).fill.fgColor.rgb == non_workday_fill.fgColor.rgb
    assert ws.cell(row=2, column=5).fill.fgColor.rgb != non_workday_fill.fgColor.rgb


def test_task_workbook_marks_resources_without_tasks():
    renderer = TaskWorkbookRenderer(title='June 2025')
    resource_data = TaskReportResourceData(
        resource=Resource(last_name='Idle', first_name='Resource'),
        tasks=(),
        days=tuple(_day(day) for day in DATES),
    )
    workbook = renderer(TaskReportDatabook([resource_data]))

    ws = cast('Worksheet', workbook.active)
    assert ws['A2'].value == _('No tasks assigned')


def test_task_workbook_separates_resources_with_a_blank_row():
    resource = Resource(last_name='Lovelace', first_name='Ada')
    days = tuple(_day(day, task_hours={}, is_workday=True) for day in DATES)
    databook = TaskReportDatabook(
        [
            TaskReportResourceData(resource=resource, tasks=(), days=days),
            TaskReportResourceData(resource=resource, tasks=(), days=days),
        ]
    )

    workbook = TaskWorkbookRenderer(title='June 2025')(databook)

    ws = cast('Worksheet', workbook.active)
    assert list(ws.iter_rows(values_only=True))[2] == (None, None, None, None, None, None)


def test_task_workbook_skips_absences_in_tasks_only_mode():
    renderer = TaskWorkbookRenderer(title='June 2025')
    workbook = renderer(_databook(tasks_only=True))

    ws = cast('Worksheet', workbook.active)
    labels = [row[0] for row in ws.iter_rows(values_only=True)]
    assert _('Absences') not in labels


def test_task_workbook_writes_zero_totals_as_numbers():
    workbook = TaskWorkbookRenderer(title='June 2025')(_databook())

    ws = cast('Worksheet', workbook.active)
    night_shift = next(row for row in ws.iter_rows(values_only=True) if row[0] == _('Night shift'))
    assert night_shift[1:] == (0, 0, None, None, None)


@pytest.mark.parametrize(
    'label',
    [
        pytest.param('Infinity', id='infinity'),
        pytest.param('-inf', id='negative-inf'),
        pytest.param('NaN', id='nan'),
        pytest.param('1e5', id='exponent'),
        pytest.param('2025', id='integer'),
    ],
)
def test_task_workbook_keeps_task_labels_as_text(label):
    workbook = TaskWorkbookRenderer(title='June 2025')(_databook(label=label))

    ws = cast('Worksheet', workbook.active)
    assert ws['A2'].value == label


def test_task_workbook_writes_hours_as_numbers_and_markers_as_text():
    workbook = TaskWorkbookRenderer(title='June 2025')(_databook())

    ws = cast('Worksheet', workbook.active)
    absences = next(row for row in ws.iter_rows(values_only=True) if row[0] == _('Absences'))
    # the holiday falls on a non-workday, so it adds no hours to the totals
    assert absences[1:] == (0, 0, None, None, 'F')
