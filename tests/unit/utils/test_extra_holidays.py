from collections import OrderedDict
from datetime import date

import pytest
from ktcalendars.calendar import KTCalendar
from testutils.factories import ExtraHolidayFactory

from krm3.utils._extra_holidays import extra_holidays


@pytest.fixture
def built_calendars(monkeypatch):
    built = []
    original_init = KTCalendar.__init__

    def spy_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        built.append(self.country_calendar_code)

    monkeypatch.setattr(KTCalendar, '__init__', spy_init)
    return built


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('day', 'expected'),
    [
        pytest.param(date(2025, 6, 9), False, id='before'),
        pytest.param(date(2025, 6, 10), True, id='first-day'),
        pytest.param(date(2025, 6, 11), True, id='last-day'),
        pytest.param(date(2025, 6, 12), False, id='upper-bound-excluded'),
    ],
)
def test_extra_holidays_are_looked_up_without_building_calendars(monkeypatch, built_calendars, day, expected):
    monkeypatch.setattr(extra_holidays, 'cache', OrderedDict())
    ExtraHolidayFactory(period=(date(2025, 6, 10), date(2025, 6, 12)), country_codes=['IT-RM'])

    extra_holidays.get(day.month, day.year)  # fetching a month is cached, looking its days up is not
    built_calendars.clear()

    assert extra_holidays.is_holiday(day) is expected
    # looking a day up needs its date only, not a holiday calendar
    assert built_calendars == []
