from datetime import date

import pytest
from django.core.management import call_command
from testutils.factories import ContractFactory, DayEntryFactory

SATURDAY = date(2024, 1, 6)
PUBLIC_HOLIDAY = date(2024, 1, 1)
WORKDAY = date(2024, 1, 2)


@pytest.fixture
def entries():
    contract = ContractFactory(period=(date(2024, 1, 1), None))

    def entry(day, **kwargs):
        return DayEntryFactory(resource=contract.resource, contract=contract, day=day, is_sick=True, **kwargs)

    return {
        'weekend': entry(SATURDAY, protocol_number='123'),
        'public_holiday': entry(PUBLIC_HOLIDAY),
        'workday': entry(WORKDAY, protocol_number='456'),
        'closed_weekend': entry(date(2024, 1, 7), closed=True),
    }


def _sick_flags(entries):
    for entry in entries.values():
        entry.refresh_from_db()
    return {name: (entry.is_sick, entry.protocol_number) for name, entry in entries.items()}


@pytest.mark.django_db
def test_dry_run_lists_zero_hour_sick_days_without_changing_them(entries, capsys):
    before = _sick_flags(entries)

    call_command('clear_zero_hour_sick_days')

    output = capsys.readouterr().out
    assert '2 zero-hour sick day(s) found' in output
    assert str(SATURDAY) in output
    assert str(PUBLIC_HOLIDAY) in output
    assert str(WORKDAY) not in output
    assert _sick_flags(entries) == before


@pytest.mark.django_db
def test_apply_clears_only_open_zero_hour_sick_days(entries, capsys):
    call_command('clear_zero_hour_sick_days', '--apply')

    assert '2 zero-hour sick day(s) cleared' in capsys.readouterr().out
    assert _sick_flags(entries) == {
        'weekend': (False, None),
        'public_holiday': (False, None),
        'workday': (True, '456'),
        'closed_weekend': (True, None),
    }
