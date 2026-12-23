from collections import OrderedDict
from datetime import date
from decimal import Decimal

import pytest
from testutils.factories import (
    ContractFactory,
    DayEntryFactory,
    ResourceFactory,
    SpecialLeaveReasonFactory,
    TaskEntryFactory,
    TaskFactory,
    TimesheetSubmissionFactory,
    create_contract_without_scheduled_hours,
)

from krm3.core.models import Contract, DayEntry, TaskEntry
from krm3.reports.days import ContractHolidays
from krm3.reports.snapshots import (
    LegacySnapshotDay,
    SnapshotDay,
    decode_submission,
    snapshot_special_leave_reason_ids,
)
from krm3.utils._extra_holidays import extra_holidays

JANUARY_2025 = (date(2025, 1, 1), date(2025, 2, 1))
# not part of the snapshot's meaning: closing the timesheet sets them
SNAPSHOT_EXCLUDED = {'last_modified', 'closed', 'timesheet'}


@pytest.fixture
def extra_holidays_cached(monkeypatch):
    """Extra holidays are cached per month, process-wide: decoding must not depend on which tests ran before."""
    monkeypatch.setattr(extra_holidays, 'cache', OrderedDict({(1, 2024): {}, (1, 2025): {}}))


def _field_values(instance, exclude=()):
    return {
        field.attname: getattr(instance, field.attname)
        for field in type(instance)._meta.concrete_fields
        if field.name not in exclude
    }


def _contracts(resource):
    # as the reports load them: `Contract.calendar_code` reads the city and country
    return list(Contract.objects.filter(resource=resource).select_related('base_in__country').order_by('period'))


def _current_submission(resource, day_entries, *, days=None, schedule=None, task_entries=()):
    days = days if days is not None else sorted(entry['day'] for entry in day_entries)
    return TimesheetSubmissionFactory.build(
        resource=resource,
        period=JANUARY_2025,
        closed=True,
        timesheet={
            'days': days,
            'schedule': schedule if schedule is not None else dict.fromkeys(days, 8),
            'day_entries': list(day_entries),
            'task_entries': list(task_entries),
        },
    )


def _legacy_submission(resource, days, time_entries, schedule=None):
    return TimesheetSubmissionFactory.build(
        resource=resource,
        period=JANUARY_2025,
        closed=True,
        timesheet={
            'days': days,
            'schedule': schedule if schedule is not None else dict.fromkeys(days, 8),
            'time_entries': time_entries,
        },
    )


@pytest.mark.django_db
@pytest.mark.usefixtures('extra_holidays_cached')
def test_current_snapshot_decodes_to_the_entries_it_was_written_from(django_assert_num_queries):
    resource = ResourceFactory()
    contract = create_contract_without_scheduled_hours(resource, (date(2024, 1, 1), date(2024, 2, 1)))
    task = TaskFactory(resource=resource, period=(date(2024, 1, 1), date(2024, 2, 1)))
    worked = DayEntryFactory(
        resource=resource,
        contract=contract,
        day=date(2024, 1, 2),
        due_hours=Decimal('8.00'),
        bank=Decimal('-1.00'),
        comment='a note',
        meal_voucher_threshold=6,
        # the totals of its task entries, below
        day_hours=Decimal('6.00'),
        night_hours=Decimal('1.00'),
        on_call_hours=Decimal('2.00'),
        travel_hours=Decimal('1.00'),
        overtime_hours=Decimal('1.00'),
    )
    TaskEntryFactory(
        day_entry=worked,
        task=task,
        day_shift_hours=6,
        night_shift_hours=1,
        on_call_hours=2,
        travel_hours=1,
        comment='on site',
        metadata={'source': 'test'},
    )
    reason = SpecialLeaveReasonFactory()
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=date(2024, 1, 3),
        due_hours=Decimal('8.00'),
        special_leave_hours=Decimal('4.00'),
        special_leave_reason=reason,
        leave_hours=Decimal('2.00'),
        rest_hours=Decimal('2.00'),
    )
    DayEntryFactory(
        resource=resource,
        contract=contract,
        day=date(2024, 1, 4),
        due_hours=Decimal('8.00'),
        is_sick=True,
        protocol_number='P-1',
    )
    DayEntryFactory(resource=resource, contract=contract, day=date(2024, 1, 5), asked_holiday=True)
    # stored as it was computed when the entry was saved, even if the calendar changed since
    DayEntryFactory(resource=resource, contract=contract, day=date(2024, 1, 6), is_holiday=True)
    submission = TimesheetSubmissionFactory(resource=resource, period=('2024-01-01', '2024-01-08'), closed=True)
    submission.refresh_from_db()
    contracts = _contracts(resource)

    with django_assert_num_queries(0):
        days = decode_submission(submission, contracts=contracts, special_leave_reasons={reason.pk: reason})

    assert [day.date for day in days] == [date(2024, 1, day) for day in range(1, 8)]
    assert all(isinstance(day, SnapshotDay) and day.contract == contract for day in days)
    decoded = {day.date: day for day in days if day.day_entry is not None}
    stored = {entry.day: entry for entry in DayEntry.objects.filter(resource=resource)}
    assert decoded.keys() == stored.keys()
    # the comparison below only means something for fields that some entry sets
    defaults = _field_values(DayEntry(), exclude=SNAPSHOT_EXCLUDED)
    assert [
        name
        for name, default in defaults.items()
        if all(_field_values(entry, exclude=SNAPSHOT_EXCLUDED)[name] == default for entry in stored.values())
    ] == []
    for day, entry in stored.items():
        assert _field_values(decoded[day].day_entry, exclude=SNAPSHOT_EXCLUDED) == _field_values(
            entry, exclude=SNAPSHOT_EXCLUDED
        )
        assert decoded[day].meal_vouchers == entry.meal_voucher
        assert decoded[day].due_hours == entry.due_hours
        assert decoded[day].is_holiday == entry.is_holiday
        assert [_field_values(task_entry) for task_entry in decoded[day].task_entries] == [
            _field_values(task_entry) for task_entry in TaskEntry.objects.filter(day_entry=entry).order_by('pk')
        ]
    assert decoded[date(2024, 1, 3)].day_entry.special_leave_reason == reason


@pytest.mark.django_db
@pytest.mark.usefixtures('extra_holidays_cached')
def test_current_snapshot_days_without_entries_take_schedule_and_covering_contract():
    resource = ResourceFactory()
    contract = ContractFactory(
        resource=resource, period=(date(2025, 1, 1), date(2025, 1, 3)), working_schedule={'mon': 8}
    )
    submission = _current_submission(
        resource,
        [],
        days=['2025-01-02', '2025-01-03'],
        schedule={'2025-01-02': 6, '2025-01-03': 0},
    )

    covered, uncovered = decode_submission(submission, contracts=_contracts(resource), special_leave_reasons={})

    # the calendar decides holidays: an incomplete working schedule does not matter
    assert (covered.contract, covered.due_hours, covered.is_holiday) == (contract, Decimal(6), False)
    assert (covered.day_entry, covered.task_entries, covered.meal_vouchers) == (None, (), 0)
    assert (uncovered.contract, uncovered.due_hours, uncovered.is_holiday) == (None, Decimal(0), False)


@pytest.mark.django_db
@pytest.mark.usefixtures('extra_holidays_cached')
def test_current_snapshot_days_without_entries_share_the_given_holidays(monkeypatch):
    resource = ResourceFactory()
    contract = ContractFactory(resource=resource, period=(date(2025, 1, 1), None))
    days = ['2025-01-01', '2025-01-02']
    submission = _current_submission(resource, [], days=days)
    calls = []
    original_get_ktday = Contract.get_ktday

    def spy_get_ktday(self, day, silent=False):
        calls.append((self.pk, day))
        return original_get_ktday(self, day, silent=silent)

    monkeypatch.setattr(Contract, 'get_ktday', spy_get_ktday)
    holidays = ContractHolidays()

    decoded = [
        decode_submission(submission, contracts=[contract], special_leave_reasons={}, holidays=holidays)
        for _time in range(2)
    ]

    assert [[day.is_holiday for day in days] for days in decoded] == [[True, False], [True, False]]
    assert calls == [(contract.pk, date(2025, 1, 1)), (contract.pk, date(2025, 1, 2))]


@pytest.mark.django_db
def test_decoding_rejects_entries_whose_contract_is_not_given(django_assert_num_queries):
    resource = ResourceFactory()
    contract = ContractFactory(resource=resource, period=JANUARY_2025)
    submission = _current_submission(resource, [{'id': 10, 'day': '2025-01-02', 'contract': contract.pk}])

    with django_assert_num_queries(0), pytest.raises(KeyError):
        decode_submission(submission, contracts=[], special_leave_reasons={})


@pytest.mark.django_db
@pytest.mark.usefixtures('extra_holidays_cached')
@pytest.mark.parametrize('legacy', [pytest.param(False, id='current-format'), pytest.param(True, id='legacy-format')])
def test_special_leave_reasons_come_from_the_given_ones(django_assert_num_queries, legacy):
    resource = ResourceFactory()
    contract = ContractFactory(resource=resource, period=JANUARY_2025)
    given, missing = SpecialLeaveReasonFactory(), SpecialLeaveReasonFactory()
    if legacy:
        submission = _legacy_submission(
            resource,
            {'2025-01-02': {'hol': False, 'nwd': False}, '2025-01-03': {'hol': False, 'nwd': False}},
            [
                {'id': 1, 'date': '2025-01-02', 'special_leave_hours': '8.00', 'special_leave_reason': given.pk},
                {'id': 2, 'date': '2025-01-03', 'special_leave_hours': '8.00', 'special_leave_reason': missing.pk},
            ],
        )
    else:
        submission = _current_submission(
            resource,
            [
                {'id': 1, 'day': '2025-01-02', 'contract': contract.pk, 'special_leave_reason': given.pk},
                {'id': 2, 'day': '2025-01-03', 'contract': contract.pk, 'special_leave_reason': missing.pk},
            ],
        )
    contracts = _contracts(resource)

    assert snapshot_special_leave_reason_ids(submission) == {given.pk, missing.pk}
    with django_assert_num_queries(0):
        first, second = decode_submission(submission, contracts=contracts, special_leave_reasons={given.pk: given})

    reasons = [(day.special_leave_reason if legacy else day.day_entry.special_leave_reason) for day in (first, second)]
    # a reason missing from the given ones (e.g. deleted since) is left empty, not fetched
    assert reasons == [given, None]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('day_data', 'due_hours', 'entries', 'expected'),
    [
        pytest.param(
            {'hol': False, 'nwd': False},
            8,
            [{'holiday_hours': '4.00'}],
            {'holiday_hours': Decimal(4), 'is_holiday': False, 'is_workday': True},
            id='partial-holiday',
        ),
        pytest.param(
            {'hol': True, 'nwd': True},
            0,
            [{'holiday_hours': '8.00'}],
            {'holiday_hours': Decimal(8), 'is_holiday': True, 'is_workday': False, 'due_hours': Decimal(0)},
            id='holiday-on-a-non-working-day',
        ),
        pytest.param(
            {'hol': False, 'nwd': False},
            8,
            [{'sick_hours': '3.00', 'protocol_number': 'P-1'}, {'sick_hours': '5.00', 'protocol_number': 'P-2'}],
            {'sick_hours': Decimal(8), 'is_sick': True, 'protocol_number': 'P-1'},
            id='sick-hours-summed-first-protocol',
        ),
        pytest.param(
            {'hol': False, 'nwd': False},
            8,
            [
                {'task': 100, 'day_shift_hours': '5.00', 'night_shift_hours': '1.00', 'on_call_hours': '2.00'},
                {'task': 101, 'day_shift_hours': '1.00', 'travel_hours': '1.00'},
                {'bank_from': '2.00', 'leave_hours': '1.00', 'rest_hours': '1.00'},
            ],
            {
                'day_shift_hours': Decimal(6),
                'night_shift_hours': Decimal(1),
                'on_call_hours': Decimal(2),
                'travel_hours': Decimal(1),
                'leave_hours': Decimal(1),
                'rest_hours': Decimal(1),
                'bank': Decimal(-2),
                # worked 8, plus the 2 hours taken from the bank, capped at the due hours
                'regular_hours': Decimal(8),
                'has_entries': True,
            },
            id='work-and-bank',
        ),
        pytest.param(
            {'hol': False, 'nwd': False, 'overtime': 2, 'meal_voucher': 1},
            8,
            [],
            {'overtime_hours': Decimal(2), 'meal_vouchers': 1, 'has_entries': False, 'regular_hours': Decimal(0)},
            id='overtime-and-meal-vouchers-stored-per-day',
        ),
        pytest.param(
            {'hol': False, 'nwd': False},
            8,
            [],
            {'overtime_hours': Decimal(0), 'meal_vouchers': 0, 'sick_hours': Decimal(0), 'is_sick': False},
            id='early-snapshot-without-overtime-and-meal-vouchers',
        ),
    ],
)
def test_legacy_snapshot_days_keep_the_stored_figures(day_data, due_hours, entries, expected):
    resource = ResourceFactory()
    contract = ContractFactory(resource=resource, period=JANUARY_2025)
    submission = _legacy_submission(
        resource,
        {'2025-01-02': day_data},
        [{'id': index, 'date': '2025-01-02', **entry} for index, entry in enumerate(entries)],
        schedule={'2025-01-02': due_hours},
    )

    [day] = decode_submission(submission, contracts=[contract], special_leave_reasons={})

    assert isinstance(day, LegacySnapshotDay)
    assert (day.date, day.contract) == (date(2025, 1, 2), contract)
    assert {name: getattr(day, name) for name in expected} == expected


@pytest.mark.django_db
def test_legacy_snapshot_day_without_a_covering_contract_has_none(django_assert_num_queries):
    resource = ResourceFactory()
    submission = _legacy_submission(resource, {'2025-01-02': {'hol': False, 'nwd': True}}, [])

    with django_assert_num_queries(0):
        [day] = decode_submission(submission, contracts=[], special_leave_reasons={})

    assert day.contract is None
