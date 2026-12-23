from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from functools import cached_property
from typing import TYPE_CHECKING, Any, TypedDict, Unpack, override

import tablib
from constance import config
from django.db.models import Prefetch, QuerySet, prefetch_related_objects
from django.utils.translation import gettext_lazy as _
from ktcalendars import KTDateRange

from krm3.config import settings
from krm3.core.models import (
    Contract,
    DayEntry,
    Resource,
    SpecialLeaveReason,
    Task,
    TaskEntry,
    TimesheetSubmission,
    User,
)
from krm3.reports.days import Absences, absences, contract_day, scheduled_hours, task_hours
from krm3.reports.generator import Period, ReportGenerator
from krm3.reports.snapshots import (
    LegacySnapshotDay,
    SnapshotDay,
    contracts_span,
    decode_submission,
    snapshot_special_leave_reason_ids,
)
from krm3.utils import i18n
from krm3.utils.numbers import normal
from krm3.utils.numbers import safe_dec as decimal_or_zero

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


# days are fractions of the scheduled hours (e.g. 1h of 6h), which have no exact decimal form
TOTAL_DAYS_STEP = Decimal('0.01')


@dataclass(frozen=True)
class TaskReportCell:
    """A processed report cell: hours or an absence marker, plus the calendar information used for styling.

    `value` keeps its type (`None` for an empty cell) so renderers can write numbers as numbers.
    """

    value: Decimal | str | None = None
    is_workday: bool = True

    @classmethod
    def total(cls, hours: Decimal) -> TaskReportCell:
        """Return a totals cell: totals are always shown, zero included."""
        return cls(hours)

    @classmethod
    def daily(cls, value: Decimal | str, *, workday: bool) -> TaskReportCell:
        """Return a cell for a single day: zero hours and missing markers are left blank."""
        return cls(value or None, workday)

    def __str__(self) -> str:
        return normal(self.value)


@dataclass(frozen=True)
class TaskReportTask:
    id: int
    label: str


@dataclass(frozen=True)
class TaskReportDay:
    date: dt.date
    is_workday: bool
    scheduled_hours: Decimal
    task_hours: Mapping[int, Decimal] = field(default_factory=dict)
    night_shift_hours: Decimal = Decimal(0)
    on_call_hours: Decimal = Decimal(0)
    travel_hours: Decimal = Decimal(0)
    holiday_hours: Decimal = Decimal(0)
    sick_hours: Decimal = Decimal(0)
    leave_hours: Decimal = Decimal(0)
    special_leave_hours: Decimal = Decimal(0)

    @property
    def day_of_week_short_i18n(self) -> str:
        return i18n.short_day_of_week(self.date)

    @property
    def absence_hours(self) -> Decimal:
        return self.holiday_hours + self.sick_hours + self.leave_hours + self.special_leave_hours

    @property
    def absence_marker(self) -> str:
        if self.holiday_hours:
            return 'F'
        if self.sick_hours:
            return 'M'
        if self.leave_hours or self.special_leave_hours:
            return 'L'
        return ''


@dataclass(frozen=True)
class TaskReportResourceData:
    resource: Resource
    tasks: tuple[TaskReportTask, ...]
    days: tuple[TaskReportDay, ...]

    @property
    def label(self) -> str:
        return f'{self.resource.last_name} {self.resource.first_name}'

    @property
    def has_tasks(self) -> bool:
        return bool(self.tasks)

    @property
    def workdays(self) -> int:
        return sum(day.is_workday for day in self.days)

    @property
    def scheduled_hours(self) -> Decimal:
        return sum((day.scheduled_hours for day in self.days if day.is_workday), Decimal(0))


type TaskReportRawData = list[TaskReportResourceData]


class TaskReportFilters(TypedDict, total=False):
    """Optional filters of the task report; they apply only to users who can see every resource."""

    project: int | None
    resource: int | None
    task_title: str | None


class TaskReportDatabook(tablib.Databook):
    """One dataset per resource, with one row per task plus the summary rows."""

    def __init__(self, resource_data: TaskReportRawData, *, tasks_only: bool = False) -> None:
        super().__init__()
        self._raw_data = resource_data
        for resource in resource_data:
            self.add_sheet(self._build_sheet(resource, tasks_only=tasks_only))

    @property
    def resource_sheets(self) -> list[tuple[TaskReportResourceData, tablib.Dataset]]:
        return list(zip(self._raw_data, self.sheets(), strict=True))

    @classmethod
    def _build_sheet(cls, resource_data: TaskReportResourceData, *, tasks_only: bool) -> tablib.Dataset:
        days = resource_data.days
        sheet = tablib.Dataset(
            title=resource_data.label,
            headers=[
                resource_data.label,
                f'{_("Days")} {normal(resource_data.workdays)}',
                f'{_("Total HH")} {normal(resource_data.scheduled_hours)}',
                *[f'{day.day_of_week_short_i18n}\n{day.date.day}' for day in days],
            ],
        )
        for task in resource_data.tasks:
            sheet.append(cls._row(days, task.label, [day.task_hours.get(task.id, Decimal(0)) for day in days]))
        sheet.append(cls._row(days, _('Total per day'), [sum(day.task_hours.values(), Decimal(0)) for day in days]))
        for key, label in (
            ('night_shift_hours', _('Night shift')),
            ('on_call_hours', _('On call')),
            ('travel_hours', _('Travel')),
        ):
            sheet.append(cls._row(days, label, [getattr(day, key) for day in days], totals_from_workdays=True))
        if not tasks_only:
            sheet.append(
                cls._row(
                    days,
                    _('Absences'),
                    [day.absence_hours for day in days],
                    totals_from_workdays=True,
                    display_values=[day.absence_marker for day in days],
                )
            )
        return sheet

    @staticmethod
    def _row(
        days: Sequence[TaskReportDay],
        label: object,
        values: Sequence[Decimal],
        *,
        totals_from_workdays: bool = False,
        display_values: Sequence[str] | None = None,
    ) -> tuple[object, ...]:
        total_hours = sum(
            (value for day, value in zip(days, values, strict=True) if not totals_from_workdays or day.is_workday),
            Decimal(0),
        )
        total_days = sum(
            (
                value / day.scheduled_hours
                for day, value in zip(days, values, strict=True)
                if day.is_workday and value > 0 and day.scheduled_hours > 0
            ),
            Decimal(0),
        ).quantize(TOTAL_DAYS_STEP, rounding=ROUND_HALF_UP)
        display = display_values if display_values is not None else values
        return (
            str(label),
            TaskReportCell.total(total_days),
            TaskReportCell.total(total_hours),
            *(TaskReportCell.daily(value, workday=day.is_workday) for day, value in zip(days, display, strict=True)),
        )


class TaskReport(ReportGenerator[TaskReportRawData, TaskReportDatabook]):
    """The task report: the hours of each resource on its tasks, with its absences, day by day.

    Days covered by a closed timesheet submission come from the submission snapshot, the remaining days
    from the live contracts and entries. Task hours always come from live task entries.
    """

    @override
    def __init__(
        self, period: Period, user: User, *, tasks_only: bool = False, **filters: Unpack[TaskReportFilters]
    ) -> None:
        self.user = user
        self.tasks_only = tasks_only
        self.filters = filters
        super().__init__(period)

    @cached_property
    def default_schedule(self) -> dict[str, Any]:
        """Parse the configured default schedule once, and only if a day needs it."""
        return json.loads(config.DEFAULT_RESOURCE_SCHEDULE)

    @override
    def _collect(self) -> TaskReportRawData:
        user = self.user
        project = self.filters.get('project')
        resource = self.filters.get('resource')
        task_title = self.filters.get('task_title')
        last_day = self.period_end - dt.timedelta(days=1)
        period = KTDateRange.from_start_end(self.period_start, last_day)
        can_filter_all = user.has_any_perm('core.manage_any_timesheet', 'core.view_any_timesheet')

        resources = list(self._get_resources(user, can_filter_all, resource, period))
        if not can_filter_all:
            project = task_title = None

        tasks_by_resource = self._get_tasks([db_resource.pk for db_resource in resources], period, project, task_title)
        if project is not None or task_title:
            resources = [db_resource for db_resource in resources if db_resource.pk in tasks_by_resource]
        resource_ids = [db_resource.pk for db_resource in resources]

        submissions = TimesheetSubmission.objects.get_closed_in_period(self.period_start, last_day, resources).order_by(
            'period'
        )
        prefetch_related_objects(resources, Prefetch('timesheetsubmission_set', queryset=submissions))
        all_submissions = [
            submission for db_resource in resources for submission in db_resource.timesheetsubmission_set.all()
        ]
        # snapshots refer to the contracts of their whole period, which may extend beyond the month;
        # `prefetch_related_objects` limits the contracts to `resources` itself
        contracts = (
            Contract.objects.active_between(*contracts_span(self.period_start, last_day, all_submissions))
            # `Contract.calendar_code` reads the city and country of every contract
            .select_related('base_in__country')
            .order_by('period')
        )
        prefetch_related_objects(
            resources,
            Prefetch('contract_set', queryset=contracts),
            Prefetch(
                'dayentry_set',
                # `absences` reads the special leave reason of every live day entry
                queryset=DayEntry.objects.filter(day__range=(self.period_start, last_day)).select_related(
                    'special_leave_reason'
                ),
            ),
        )

        task_entries = self._get_task_entries(resource_ids, last_day)
        # one query for every special leave reason the snapshots reference, instead of one per submission
        special_leave_reasons = SpecialLeaveReason.objects.in_bulk(
            {reason_id for submission in all_submissions for reason_id in snapshot_special_leave_reason_ids(submission)}
        )
        return [
            self._collect_resource(db_resource, tasks_by_resource, task_entries, special_leave_reasons)
            for db_resource in resources
        ]

    @staticmethod
    def _get_resources(
        user: User,
        can_filter_all: bool,
        resource: int | None,
        period: KTDateRange,
    ) -> QuerySet[Resource]:
        if not can_filter_all:
            own_resource = user.get_resource()
            return Resource.objects.filter(pk=own_resource.pk) if own_resource is not None else Resource.objects.none()

        resources = Resource.objects.filter(contract__period__overlap=period)
        if resource is not None:
            resources = resources.filter(pk=resource)
        return resources.order_by('last_name', 'first_name').distinct()

    @staticmethod
    def _get_tasks(
        resource_ids: list[int],
        period: KTDateRange,
        project: int | None,
        task_title: str | None,
    ) -> dict[int, list[TaskReportTask]]:
        tasks = Task.objects.filter(resource_id__in=resource_ids, period__overlap=period).select_related('project')
        if project is not None:
            tasks = tasks.filter(project_id=project)
        if task_title:
            tasks = tasks.filter(title=task_title)
        tasks_by_resource: dict[int, list[TaskReportTask]] = defaultdict(list)
        for task in tasks:
            tasks_by_resource[task.resource_id].append(TaskReportTask(id=task.pk, label=str(task)))
        return tasks_by_resource

    def _get_task_entries(
        self, resource_ids: list[int], last_day: dt.date
    ) -> dict[tuple[int, dt.date], list[TaskEntry]]:
        task_entries: dict[tuple[int, dt.date], list[TaskEntry]] = defaultdict(list)
        entries = TaskEntry.objects.filter(
            day_entry__day__range=(self.period_start, last_day),
            day_entry__resource_id__in=resource_ids,
        ).select_related('day_entry')
        for entry in entries:
            task_entries[entry.day_entry.resource_id, entry.day_entry.day].append(entry)
        return task_entries

    def _collect_resource(
        self,
        db_resource: Resource,
        tasks_by_resource: dict[int, list[TaskReportTask]],
        task_entries: dict[tuple[int, dt.date], list[TaskEntry]],
        special_leave_reasons: dict[int, SpecialLeaveReason],
    ) -> TaskReportResourceData:
        resource_tasks = tuple(tasks_by_resource.get(db_resource.pk, ()))
        selected_task_ids = {task.id for task in resource_tasks}
        contracts = list(db_resource.contract_set.all())
        entries = {entry.day: entry for entry in db_resource.dayentry_set.all()}
        snapshots = self._get_snapshots(db_resource, contracts, special_leave_reasons)

        days = []
        for day in self.dates():
            day_task_entries = task_entries.get((db_resource.pk, day), [])
            match snapshots.get(day):
                case LegacySnapshotDay() as legacy_day:
                    days.append(self._build_legacy_day(legacy_day, day_task_entries, selected_task_ids))
                    continue
                case SnapshotDay() as snapshot_day:
                    days.append(self._build_snapshot_day(snapshot_day, day_task_entries, selected_task_ids))
                case None:
                    days.append(
                        self._build_live_day(day, contracts, entries.get(day), day_task_entries, selected_task_ids)
                    )
        return TaskReportResourceData(db_resource, resource_tasks, tuple(days))

    def _get_snapshots(
        self,
        resource: Resource,
        contracts: list[Contract],
        special_leave_reasons: dict[int, SpecialLeaveReason],
    ) -> dict[dt.date, SnapshotDay | LegacySnapshotDay]:
        snapshots: dict[dt.date, SnapshotDay | LegacySnapshotDay] = {}
        for submission in resource.timesheetsubmission_set.all():
            for snapshot_day in decode_submission(
                submission, contracts=contracts, special_leave_reasons=special_leave_reasons
            ):
                if self.period_start <= snapshot_day.date < self.period_end:
                    snapshots[snapshot_day.date] = snapshot_day
        return snapshots

    def _build_snapshot_day(
        self, snapshot_day: SnapshotDay, task_entries: list[TaskEntry], selected_task_ids: set[int]
    ) -> TaskReportDay:
        """Build a day from a snapshot: its entry, due hours and calendar, with the task hours of the live entries."""
        return self._build_day(
            snapshot_day.date,
            scheduled_hours(snapshot_day.contract, snapshot_day.date, self._default_schedule),
            is_workday=(
                snapshot_day.contract is not None and not snapshot_day.is_holiday and snapshot_day.due_hours > 0
            ),
            day_entry=snapshot_day.day_entry,
            due_hours=snapshot_day.due_hours,
            booked=self._get_task_hours(task_entries, selected_task_ids),
            # on-call hours come from the task entries the snapshot recorded
            on_call_hours=task_hours(snapshot_day.task_entries).on_call,
        )

    def _build_legacy_day(
        self, legacy_day: LegacySnapshotDay, task_entries: list[TaskEntry], selected_task_ids: set[int]
    ) -> TaskReportDay:
        """Build a day from a legacy snapshot: its figures are final, so they are shown as stored."""
        task_hours, night_shift_hours, travel_hours = self._get_task_hours(task_entries, selected_task_ids)
        return TaskReportDay(
            date=legacy_day.date,
            is_workday=legacy_day.is_workday,
            scheduled_hours=scheduled_hours(legacy_day.contract, legacy_day.date, self._default_schedule),
            task_hours=task_hours,
            night_shift_hours=night_shift_hours,
            on_call_hours=legacy_day.on_call_hours,
            travel_hours=travel_hours,
            holiday_hours=legacy_day.holiday_hours,
            sick_hours=legacy_day.sick_hours,
            leave_hours=legacy_day.leave_hours,
            special_leave_hours=legacy_day.special_leave_hours,
        )

    def _build_live_day(
        self,
        day: dt.date,
        contracts: list[Contract],
        day_entry: DayEntry | None,
        task_entries: list[TaskEntry],
        selected_task_ids: set[int],
    ) -> TaskReportDay:
        planned = contract_day(
            contracts,
            day,
            default_schedule=self._default_schedule,
            # task report rule: days without a contract take their holidays from the national calendar
            fallback_calendar=str(settings.HOLIDAYS_CALENDAR),
        )
        due_hours = decimal_or_zero(day_entry.due_hours if day_entry is not None else None)
        # task report rule: an entry without due hours falls back to the scheduled hours of a workday
        if not due_hours and planned.is_workday:
            due_hours = planned.scheduled_hours
        return self._build_day(
            day,
            planned.scheduled_hours,
            is_workday=planned.is_workday,
            day_entry=day_entry,
            due_hours=due_hours,
            booked=self._get_task_hours(task_entries, selected_task_ids),
            # task report rule: on-call hours of every task of the day, not only of the tasks shown
            on_call_hours=task_hours(task_entries).on_call,
        )

    def _build_day(  # noqa: PLR0913 -- live and snapshot days differ in each argument
        self,
        day: dt.date,
        scheduled_hours: Decimal,
        *,
        is_workday: bool,
        day_entry: DayEntry | None,
        due_hours: Decimal,
        booked: tuple[dict[int, Decimal], Decimal, Decimal],
        on_call_hours: Decimal,
    ) -> TaskReportDay:
        by_task, night_shift_hours, travel_hours = booked
        absent = absences(day_entry, due_hours) if day_entry is not None else Absences()
        return TaskReportDay(
            date=day,
            is_workday=is_workday,
            scheduled_hours=scheduled_hours,
            task_hours=by_task,
            night_shift_hours=night_shift_hours,
            on_call_hours=on_call_hours,
            travel_hours=travel_hours,
            holiday_hours=absent.holiday_hours,
            sick_hours=absent.sick_hours,
            leave_hours=absent.leave_hours,
            special_leave_hours=absent.special_leave_hours,
        )

    @staticmethod
    def _get_task_hours(
        task_entries: list[TaskEntry],
        selected_task_ids: set[int],
    ) -> tuple[dict[int, Decimal], Decimal, Decimal]:
        task_hours: dict[int, Decimal] = {}
        night_shift_hours = Decimal(0)
        travel_hours = Decimal(0)
        for entry in task_entries:
            if entry.task_id not in selected_task_ids:
                continue
            hours = entry.total_task_hours
            if hours > 0:
                task_hours[entry.task_id] = task_hours.get(entry.task_id, Decimal(0)) + hours
            night_shift_hours += entry.night_shift_hours
            travel_hours += entry.travel_hours
        return task_hours, night_shift_hours, travel_hours

    @override
    def _process(self, raw_data: TaskReportRawData) -> TaskReportDatabook:
        return TaskReportDatabook(raw_data, tasks_only=self.tasks_only)

    def _default_schedule(self) -> dict[str, Any]:
        return self.default_schedule
