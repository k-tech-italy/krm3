from __future__ import annotations

import datetime
import json
from collections import defaultdict
from decimal import Decimal
from typing import TYPE_CHECKING

from constance import config
from django.utils.translation import gettext_lazy as _
from typing_extensions import deprecated

from krm3.config import settings
from krm3.core.models import Contract, DayEntry, ExtraHoliday, Resource, TaskEntry, TimesheetSubmission
from krm3.timesheet.rules import Krm3Day
from ktcalendars import KTDay


if TYPE_CHECKING:
    from krm3.core.models import User as UserType


type _SubmissionPeriodData = dict[int, list[tuple[datetime.date, datetime.date]]]


def get_i18n_mapping() -> dict:
    return {
        'bank': _('Bank hours'),
        'due_hours': _('Due hours'),
        'regular_hours': _('Regular hours'),
        'day_shift': _('Day shift hours'),
        'night_shift': _('Night shift hours'),
        'on_call': _('On call'),
        'travel': _('Travel'),
        'holiday': _('Holiday'),
        'leave': _('Leave'),
        'rest': _('Rest'),
        'overtime': _('Overtime'),
        'meal_voucher': _('Meal voucher'),
    }


@deprecated(
    'Use the `krm3.reports` pipeline instead.',
    category=None,
)
class TimesheetReport:
    # TODO: consider changing this into an `enum.Flag`, or use marker mixins/traits
    need: set = set()  # allowed values: 'submissions', 'extra_holidays'

    def __init__(self, from_date: datetime.date, to_date: datetime.date, user: UserType, **kwargs) -> None:
        self.from_date = from_date
        self.to_date = to_date

        self.valid_contracts = Contract.objects.active_between(from_date, to_date)  # pyright: ignore
        self.resources = self._get_resources(user, **kwargs)
        self.default_schedule: dict[str, float] = json.loads(config.DEFAULT_RESOURCE_SCHEDULE)
        self.country_codes = {str(settings.HOLIDAYS_CALENDAR)}

        self.day_entries = self._get_day_entries()
        self.task_entries = self._get_task_entries()

        # loading submissions up front, no matter the flags passed in
        # `need`, allows us to access all the pre-computed data in their
        # `timesheet` json field
        self.submissions = TimesheetSubmission.objects.get_closed_in_period(
            self.from_date, self.to_date, resources=self.resources
        )

        self.resource_contracts: dict[int, list[Contract]] = {}
        for contract in self.valid_contracts:
            self.resource_contracts.setdefault(contract.resource.pk, []).append(contract)
            if contract.calendar_code and contract.calendar_code not in self.country_codes:
                self.country_codes.add(contract.calendar_code)

        # self.extra_holidays = self._get_extra_holidays() if 'extra_holidays' in self.need else {}  # noqa: ERA001
        self._holiday_cache = {}

        self.calendars = self._get_calendars()

    def _get_resources(self, user: UserType) -> list[Resource]:
        if user.has_any_perm('core.manage_any_timesheet', 'core.view_any_timesheet'):
            active_resource_ids = self.valid_contracts.values_list('resource', flat=True)
            return [*Resource.objects.filter(pk__in=active_resource_ids)]
        return [user.get_resource()]

    # def _get_holiday(self, day: KTDay, country_calendar_code: str) -> bool:  # noqa: ERA001
    #     """Return whether the day is holiday."""  # noqa: ERA001
    #     if res := self._holiday_cache.get((day.date, country_calendar_code)):  # noqa: ERA001
    #         return res  # noqa: ERA001
    #     if (eh := self.extra_holidays.get(day)) and (  # noqa: ERA001
    #         country_calendar_code in eh or country_calendar_code.split('-')[0] in eh  # noqa: ERA001
    #     ):  # noqa: ERA001
    #         hol = True  # noqa: ERA001
    #     else:  # noqa: ERA001
    #         cal = get_country_holidays(country_calendar_code=country_calendar_code)  # noqa: ERA001
    #         hol = not cal.is_working_day(day.date)  # noqa: ERA001
    #     return self._holiday_cache.setdefault((day.date, country_calendar_code), hol)  # noqa: ERA001

    def _get_calendars(self) -> dict[int, list[Krm3Day]]:
        """Return the dict of Krm3Day in the interval for the resource id.

        The KTDay is enriched with:
        - min_working_hours: the float min number of working hours expected by the resource in the day
        - is_holiday: is overridden with a bool
        """
        calendar_data: dict[int, list[Krm3Day]] = self._get_calendar_data_from_submissions()
        for resource in self.resources:
            resource_id = resource.pk
            contracts: list[Contract] = self.resource_contracts.get(resource_id) or []

            if resource_id not in calendar_data:
                calendar_data[resource_id] = list(Krm3Day(self.from_date, resource=resource).range_to(self.to_date))

            for calendar_day in KTDay(self.from_date).range_to(self.to_date):
                # XXX: highly inefficient!
                existing_day = next(
                    (
                        report_day
                        for report_day in calendar_data[resource_id]
                        if report_day.date == calendar_day.date
                    ),
                    None,
                )
                if existing_day is not None:
                    # NOTE: submission periods for the same resource are
                    #       not allowed to overlap
                    day = existing_day
                    if day.submitted:
                        continue
                else:
                    day = Krm3Day(calendar_day)
                    calendar_data[resource_id].append(day)

                day.resource = resource
                contract_day = None
                for contract in contracts:
                    contract_day = contract.get_ktday(day, silent=True)
                    if contract_day is not None:
                        day.contract = contract
                        break

                day.holiday = (
                    contract_day.is_holiday
                    if contract_day is not None
                    else KTDay(day, cal_country_code=str(settings.HOLIDAYS_CALENDAR)).is_holiday
                )
                min_working_hours = self._get_min_working_hours(day)
                day.nwd = day.contract is None or day.holiday or min_working_hours == 0
                if not day.nwd:
                    day.data_due_hours = Decimal(min_working_hours)
                day_entry = next(
                    (
                        candidate_day_entry
                        for candidate_day_entry in self.day_entries
                        if candidate_day_entry.resource.pk == resource_id and candidate_day_entry.day == day.date
                    ),
                    None,
                )
                task_entries = [
                    task_entry
                    for task_entry in self.task_entries
                    if task_entry.day_entry == day_entry
                ]
                day.apply(day_entry, task_entries)

        return calendar_data

    def _get_min_working_hours(self, kd: Krm3Day) -> float:
        """Return the minimum working hours for a given day.

        This function only takes working hours into account, disregarding
        whether or not the day is a holiday or not. If you need to check
        for holiday, you should do it at the call site.
        """
        if kd.contract and kd.contract.working_schedule:
            schedule = kd.contract.working_schedule
        else:
            schedule = self.default_schedule
        return schedule[kd.day_of_week_short.lower()]

    def _get_task_entries(self) -> list[TaskEntry]:
        """Return a list of task entries, preloading their special leave reason if any."""
        return list(
            TaskEntry.objects.select_related('day_entry').filter(
                day_entry__day__gte=self.from_date,
                day_entry__day__lte=self.to_date,
                day_entry__resource__in=self.resources,
            )
        )

    def _get_day_entries(self) -> list[DayEntry]:
        """Return the day entries for the report period and resources."""
        return list(
            DayEntry.objects.select_related('resource', 'special_leave_reason').filter(
                day__gte=self.from_date,
                day__lte=self.to_date,
                resource__in=self.resources,
            )
        )

    def _get_submission_period_data(self) -> _SubmissionPeriodData:
        submission_data = defaultdict(list)
        for ts in self.submissions:
            submission_data[ts.resource.pk].append((ts.period.lower, ts.period.upper))
        return submission_data

    def _get_extra_holidays(self) -> dict[KTDay, list[str]]:
        """Retrieve the extra holidays for the given country codes."""
        short_codes = {x.split('-')[0] for x in self.country_codes}
        result = {}
        extra_holidays = list(
            ExtraHoliday.objects.filter(
                country_codes__overlap=list(self.country_codes.union(short_codes)),
                period__overlap=(self.from_date, self.to_date),
            )
        )
        for eh in extra_holidays:
            for kd in KTDay(eh.period.lower).range_to(eh.period.upper - datetime.timedelta(days=1)):
                result.setdefault(kd, []).extend(eh.country_codes)
        return result

    def _get_calendar_data_from_submissions(self) -> dict[int, list[Krm3Day]]:
        calendar_data = defaultdict(list)

        for submission in self.submissions:
            calendar_data[submission.resource.pk].extend(
                day_data
                for day_data in Krm3Day.from_submission(submission)
                if self.from_date <= day_data.date <= self.to_date
            )

        return calendar_data
