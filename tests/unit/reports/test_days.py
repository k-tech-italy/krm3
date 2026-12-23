from datetime import date
from decimal import Decimal

import pytest
from testutils.factories import ContractFactory

from krm3.core.models import Contract, DayEntry, SpecialLeaveReason, TaskEntry
from krm3.reports.days import (
    Absences,
    ContractDay,
    ContractHolidays,
    TaskHours,
    absences,
    contract_day,
    scheduled_hours,
    task_hours,
)

DEFAULT_SCHEDULE = {'mon': 8, 'tue': 8, 'wed': 8, 'thu': 8, 'fri': 8, 'sat': 0, 'sun': 0}
REPUBLIC_DAY = date(2025, 6, 2)  # Italian public holiday, a Monday
TUESDAY = date(2025, 6, 3)
SATURDAY = date(2025, 6, 7)


@pytest.mark.parametrize(
    ('working_schedule', 'day', 'expected'),
    [
        pytest.param({'mon': 6, 'tue': 4, 'sat': 0}, TUESDAY, Decimal(4), id='contract-schedule'),
        pytest.param({'tue': 7.6}, TUESDAY, Decimal('7.6'), id='fractional-hours-stay-exact'),
        pytest.param(None, TUESDAY, Decimal(8), id='default-schedule-without-one'),
        pytest.param({}, SATURDAY, Decimal(0), id='default-schedule-when-empty'),
    ],
)
def test_scheduled_hours_come_from_the_contract_schedule_or_the_default(working_schedule, day, expected):
    contract = Contract(working_schedule=working_schedule)

    assert scheduled_hours(contract, day, lambda: DEFAULT_SCHEDULE) == expected


def test_scheduled_hours_read_the_default_schedule_only_when_needed():
    def unexpected_default():
        raise AssertionError('the default schedule is read from the configuration: only when needed')

    assert scheduled_hours(Contract(working_schedule={'tue': 4}), TUESDAY, unexpected_default) == Decimal(4)


def test_scheduled_hours_without_a_contract_come_from_the_default_schedule():
    assert scheduled_hours(None, SATURDAY, lambda: {**DEFAULT_SCHEDULE, 'sat': 3}) == Decimal(3)


@pytest.mark.django_db
def test_contract_day_takes_the_contract_covering_the_day():
    may = ContractFactory(period=(date(2025, 5, 1), date(2025, 6, 3)), working_schedule={'tue': 2})
    june = ContractFactory(resource=may.resource, period=(date(2025, 6, 3), None), working_schedule={'tue': 5})

    day = contract_day([may, june], TUESDAY, default_schedule=lambda: DEFAULT_SCHEDULE)

    assert day == ContractDay(TUESDAY, june, is_holiday=False, scheduled_hours=Decimal(5))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('day', 'is_holiday', 'is_workday', 'contract_due_hours'),
    [
        pytest.param(TUESDAY, False, True, Decimal(8), id='workday'),
        pytest.param(REPUBLIC_DAY, True, False, Decimal(0), id='public-holiday-of-the-contract-calendar'),
        pytest.param(SATURDAY, False, False, Decimal(0), id='no-scheduled-hours'),
    ],
)
def test_contract_day_reads_the_contract_calendar(day, is_holiday, is_workday, contract_due_hours):
    contract = ContractFactory(period=(date(2025, 1, 1), None), working_schedule=DEFAULT_SCHEDULE)

    result = contract_day([contract], day, default_schedule=lambda: DEFAULT_SCHEDULE)

    assert (result.is_holiday, result.is_workday, result.contract_due_hours) == (
        is_holiday,
        is_workday,
        contract_due_hours,
    )


@pytest.mark.parametrize(
    ('fallback_calendar', 'is_holiday'),
    [
        pytest.param(None, False, id='no-calendar-no-holiday'),
        pytest.param('IT', True, id='fallback-calendar'),
    ],
)
def test_contract_day_without_a_contract(fallback_calendar, is_holiday):
    result = contract_day(
        [], REPUBLIC_DAY, default_schedule=lambda: DEFAULT_SCHEDULE, fallback_calendar=fallback_calendar
    )

    assert result == ContractDay(REPUBLIC_DAY, None, is_holiday=is_holiday, scheduled_hours=Decimal(8))
    # without a contract there is nothing due
    assert (result.is_workday, result.contract_due_hours) == (False, Decimal(0))


@pytest.mark.django_db
def test_contract_day_reads_the_calendar_once(monkeypatch):
    first = ContractFactory(period=(date(2025, 1, 1), date(2025, 6, 1)))
    second = ContractFactory(resource=first.resource, period=(date(2025, 6, 1), None))
    calls = []
    original_get_ktday = Contract.get_ktday

    def spy_get_ktday(self, day, silent=False):
        calls.append(self.pk)
        return original_get_ktday(self, day, silent=silent)

    monkeypatch.setattr(Contract, 'get_ktday', spy_get_ktday)

    contract_day([first, second], TUESDAY, default_schedule=lambda: DEFAULT_SCHEDULE)

    assert calls == [second.pk]


@pytest.fixture
def get_ktday_calls(monkeypatch):
    calls = []
    original_get_ktday = Contract.get_ktday

    def spy_get_ktday(self, day, silent=False):
        calls.append((self.pk, day))
        return original_get_ktday(self, day, silent=silent)

    monkeypatch.setattr(Contract, 'get_ktday', spy_get_ktday)
    return calls


@pytest.mark.django_db
def test_contract_holidays_read_each_contract_day_calendar_once(get_ktday_calls):
    contract = ContractFactory(period=(date(2025, 1, 1), None))
    holidays = ContractHolidays()

    looked_up = [holidays.is_holiday(contract, day) for day in (REPUBLIC_DAY, TUESDAY, REPUBLIC_DAY)]

    assert looked_up == [True, False, True]
    assert get_ktday_calls == [(contract.pk, REPUBLIC_DAY), (contract.pk, TUESDAY)]


@pytest.mark.django_db
def test_contract_day_shares_the_given_holidays(get_ktday_calls):
    contract = ContractFactory(period=(date(2025, 1, 1), None))
    holidays = ContractHolidays()

    days = [
        contract_day([contract], REPUBLIC_DAY, default_schedule=lambda: DEFAULT_SCHEDULE, holidays=holidays)
        for _time in range(2)
    ]

    assert [day.is_holiday for day in days] == [True, True]
    assert get_ktday_calls == [(contract.pk, REPUBLIC_DAY)]


def _day_entry(**fields):
    return DayEntry(day=TUESDAY, **fields)


@pytest.mark.parametrize(
    ('entry', 'expected'),
    [
        pytest.param(_day_entry(), Absences(), id='no-absence'),
        pytest.param(_day_entry(asked_holiday=True), Absences(holiday_hours=Decimal(6)), id='holiday-is-the-due-hours'),
        pytest.param(_day_entry(is_sick=True), Absences(sick_hours=Decimal(6)), id='sick-is-the-due-hours'),
        pytest.param(
            _day_entry(is_sick=True, protocol_number='P-1'),
            Absences(sick_hours=Decimal(6), protocol_number='P-1'),
            id='sick-certificate',
        ),
        pytest.param(
            _day_entry(leave_hours=Decimal(2), rest_hours=Decimal(1)),
            Absences(leave_hours=Decimal(2), rest_hours=Decimal(1)),
            id='leave-and-rest-as-entered',
        ),
    ],
)
def test_absences(entry, expected):
    assert absences(entry, due_hours=Decimal(6)) == expected


def test_absences_special_leave_as_entered():
    reason = SpecialLeaveReason(title='Blood donation')
    entry = _day_entry(special_leave_hours=Decimal(3), special_leave_reason=reason)

    assert absences(entry, due_hours=Decimal(8)) == Absences(
        special_leave_hours=Decimal(3), special_leave_reason=reason
    )


def test_task_hours_sum_the_task_entries():
    entries = [
        TaskEntry(day_shift_hours=Decimal(5), night_shift_hours=Decimal(1), on_call_hours=Decimal(2)),
        TaskEntry(day_shift_hours=Decimal(1), travel_hours=Decimal('1.5')),
    ]

    hours = task_hours(entries)

    assert hours == TaskHours(day_shift=Decimal(6), night_shift=Decimal(1), on_call=Decimal(2), travel=Decimal('1.5'))
    # on-call hours are not worked hours
    assert hours.worked == Decimal('8.5')


def test_task_hours_without_entries_are_zero():
    assert task_hours([]) == TaskHours()
    assert task_hours([]).worked == Decimal(0)
