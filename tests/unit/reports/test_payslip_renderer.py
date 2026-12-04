from decimal import Decimal
from typing import cast

from django.utils.translation import gettext as _
from openpyxl.worksheet.worksheet import Worksheet

from testutils.date_utils import _dt

from krm3.core.models import Resource
from krm3.reports.payslip import PayslipDatabook, PayslipDay, PayslipDayData, PayslipResourceData
from krm3.reports.renderers import PayslipWorkbookRenderer
from krm3.utils import i18n
from krm3.web.report_styles import non_workday_fill

DATES = (_dt('2025-06-01'), _dt('2025-06-02'))


def _databook() -> PayslipDatabook:
    snapshot = (
        PayslipDayData(
            due_hours=Decimal('8.00'),
            regular_hours=Decimal('8.00'),
            special_leave_hours=Decimal('2.00'),
            special_leave_reason='Vacation',
            is_workday=True,
        ),
        PayslipDayData(
            due_hours=Decimal('8.00'),
            is_sick=True,
            protocol_number='P1',
            holiday=True,
        ),
    )
    days = tuple(
        PayslipDay(date=day, live=PayslipDayData(), persisted=False, snapshot=values)
        for day, values in zip(DATES, snapshot, strict=True)
    )
    resource_data = PayslipResourceData(
        index=1,
        resource=Resource(last_name='Lovelace', first_name='Ada'),
        days=days,
    )
    return PayslipDatabook([resource_data], DATES)


def _row_index(ws: Worksheet, label: str) -> int:
    return cast('int', next(row[0].row for row in ws.iter_rows() if row[0].value == label))


def test_payslip_workbook_renders_export_sheets_with_legacy_layout():
    renderer = PayslipWorkbookRenderer(title='Resource report June 2025')
    workbook = renderer(_databook())

    assert workbook.sheetnames == ['Resource report June 2025']
    ws = cast('Worksheet', workbook.active)
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == ('1 - LOVELACE Ada', '', '', 'X')
    assert rows[1] == (
        _('Days {working_days}').format(working_days=1),
        _('Total HH'),
        f'{i18n.short_day_of_week(DATES[0])}\n1',
        f'{i18n.short_day_of_week(DATES[1])}\n2',
    )
    assert ws.cell(row=1, column=1).font.bold is True

    regular_row = _row_index(ws, _('Regular hours'))
    assert ws.cell(row=regular_row, column=2).value == Decimal('8.00')
    assert ws.cell(row=regular_row, column=3).value == Decimal('8.00')
    assert ws.cell(row=regular_row, column=4).value is None
    assert ws.cell(row=regular_row, column=4).fill.start_color.rgb == non_workday_fill.start_color.rgb

    special_leave = _('Special leave ({sl_title})').format(sl_title='Vacation')
    assert ws.cell(row=_row_index(ws, special_leave), column=3).value == Decimal('2.00')
    sick_protocol = _('Sick {protocol}').format(protocol='P1')
    assert ws.cell(row=_row_index(ws, sick_protocol), column=4).value == Decimal('8.00')


def test_payslip_workbook_writes_no_data_message_for_empty_resource():
    days = tuple(PayslipDay(date=day, live=PayslipDayData(), persisted=False) for day in DATES)
    resource_data = PayslipResourceData(
        index=1,
        resource=Resource(last_name='Empty', first_name='Resource'),
        days=days,
    )
    renderer = PayslipWorkbookRenderer(title='Report')
    workbook = renderer(PayslipDatabook([resource_data], DATES))

    ws = cast('Worksheet', workbook.active)
    assert ws['A3'].value == _('No data available')


def test_payslip_workbook_renders_persisted_zero_entries():
    days = tuple(PayslipDay(date=day, live=PayslipDayData(), persisted=True) for day in DATES)
    resource_data = PayslipResourceData(
        index=1,
        resource=Resource(last_name='Zero', first_name='Resource'),
        days=days,
    )
    renderer = PayslipWorkbookRenderer(title='Report')
    workbook = renderer(PayslipDatabook([resource_data], DATES))

    ws = cast('Worksheet', workbook.active)
    assert ws['A3'].value == _('Regular hours')


def test_payslip_workbook_renders_snapshot_only_entries():
    days = tuple(
        PayslipDay(
            date=day,
            live=PayslipDayData(),
            persisted=False,
            snapshot=PayslipDayData(due_hours=Decimal(8), regular_hours=Decimal(8)),
        )
        for day in DATES
    )
    resource_data = PayslipResourceData(
        index=1,
        resource=Resource(last_name='Snapshot', first_name='Resource'),
        days=days,
    )
    renderer = PayslipWorkbookRenderer(title='Report')
    workbook = renderer(PayslipDatabook([resource_data], DATES))

    ws = cast('Worksheet', workbook.active)
    assert ws['A3'].value == _('Regular hours')
