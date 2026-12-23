from __future__ import annotations

import abc
import datetime
from decimal import Decimal
from textwrap import shorten
from typing import TYPE_CHECKING, Any, Iterable, Self, override, cast

from constance import config
from django.contrib.contenttypes.fields import GenericRelation
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import ArrayField, DateRangeField, RangeOperators
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q, QuerySet
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _
from ktcalendars import KTDateRange, KTDay
from psycopg.types.range import DateRange

from krm3.timesheet.operations import DayEntryProcessor
from krm3.timesheet.utils import calculate_regular_hours
from krm3.utils.db.postgresql.funcs import DateRangeIntersection, Unnest
from krm3.utils.models import CleanValidatorsMixin
from krm3.utils.numbers import safe_dec
from typing_extensions import deprecated

from .auth import Resource

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractUser
    from django.db.models.base import ModelBase

    from krm3.core.models import Task, TaskEntry

DAYTIME_WORK_HOURS_MAX = 16
NIGHTTIME_WORK_HOURS_MAX = 8
TOTAL_WORK_HOURS_MAX = 24
# Temporary fixed limit until daily bank movements are derived from the contract's working schedule.
DAILY_BANK_HOURS_MAX = 16


class SpecialLeaveReasonQuerySet(QuerySet):
    def valid_between(self, start_date: datetime.date | None, end_date: datetime.date | None) -> Self:
        match start_date, end_date:
            case None, None:
                return self
            case start, end if start is not None and end is not None:
                return self.filter(
                    models.Q(from_date__isnull=True, to_date__isnull=True)
                    | models.Q(from_date__isnull=True, to_date__gte=end)
                    | models.Q(from_date__lte=start, to_date__isnull=True)
                    | models.Q(from_date__lte=start, to_date__gte=end)
                )
            case _:
                raise ValueError('Start and end must both be either dates or None')


class SpecialLeaveReason(models.Model):
    """A reason for special leave."""

    title = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    from_date = models.DateField(blank=True, null=True)
    to_date = models.DateField(blank=True, null=True)

    objects = SpecialLeaveReasonQuerySet.as_manager()

    def __str__(self) -> str:
        if self.from_date and self.to_date:
            interval = f' ({self.from_date} - {self.to_date})'
        elif self.from_date:
            interval = f' ({self.from_date} - ...)'
        elif self.to_date:
            interval = f' (... - {self.to_date})'
        else:
            interval = ''
        return f'{self.title}{interval}'

    @override
    def save(
        self,
        *,
        force_insert: bool | tuple[ModelBase, ...] = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:
        self.full_clean()
        return super().save(
            force_insert=force_insert, force_update=force_update, using=using, update_fields=update_fields
        )

    @override
    def clean(self) -> None:
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValidationError(_('End date must be at least one day after start date'), code='invalid_date_interval')
        return super().clean()

    def is_not_valid_yet(self, date: datetime.date) -> bool:
        return self.from_date is not None and date < self.from_date

    def is_expired(self, date: datetime.date) -> bool:
        return self.to_date is not None and date > self.to_date

    def is_valid(self, date: datetime.date) -> bool:
        return not self.is_not_valid_yet(date) and not self.is_expired(date)


class TimesheetSubmissionQuerySet(QuerySet):
    def delete(self) -> tuple[int, dict[str, int]]:
        for submission in self:
            submission._verify_no_later_closed_submission()
        return super().delete()


class TimesheetSubmissionManager(models.Manager):
    """Custom Manager for TimesheetSubmission with utility methods."""

    def get_queryset(self) -> TimesheetSubmissionQuerySet:
        return TimesheetSubmissionQuerySet(self.model, using=self._db)

    def filter_acl(self, user: AbstractUser) -> TimesheetSubmissionQuerySet:
        """Return the queryset for the owned records.

        Superuser gets them all.
        """
        if user.is_superuser or user.get_all_permissions().intersection(
            {'core.manage_any_timesheet', 'core.view_any_timesheet'}
        ):
            return self.get_queryset()
        return self.get_queryset().filter(resource__user=user)

    def get_closed_in_period(
        self, from_date: datetime.date, to_date: datetime.date, resources: Resource | Iterable[Resource]
    ) -> QuerySet[TimesheetSubmission]:
        """
        Return all `TimesheetSubmission`s closed within the given date range for the given `resources`.

        `resources` may also be a singular `Resource`.
        """
        if isinstance(resources, Resource):
            resources = [resources]
        return self.filter(
            period__overlap=KTDateRange.from_start_end(from_date, to_date), closed=True, resource__in=resources
        )


class TimesheetSubmission(models.Model):
    """A submitted timesheet."""

    period = DateRangeField(help_text=_('N.B.: End date is the day after the actual end date'))
    closed = models.BooleanField(default=True)
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE)
    timesheet = models.JSONField(null=True, blank=True, default=dict)
    chat_threads = GenericRelation('core.ChatThread')

    objects: TimesheetSubmissionManager = TimesheetSubmissionManager()

    class Meta:
        constraints = [
            ExclusionConstraint(
                name='exclude_overlapping_timesheets',
                expressions=[
                    ('period', RangeOperators.OVERLAPS),
                    ('resource', RangeOperators.EQUAL),
                ],
            )
        ]

    def __str__(self) -> str:
        if self.period.lower.day == self.period.upper.day == 1:
            return self.period.lower.strftime('%Y %b')
        end_dt = self.period.upper - datetime.timedelta(days=1)
        return f'{self.period.lower.strftime("%Y-%m-%d")} - {end_dt.strftime("%Y-%m-%d")}'

    @override
    def save(
        self,
        *,
        force_insert: bool = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:  # noqa: D102, ANN001
        # We do not check for constraints as we want to surface the detailed errors from the DB when saving
        self.full_clean(validate_unique=False, validate_constraints=False)
        super().save(force_insert=force_insert, force_update=force_update, using=using, update_fields=update_fields)

    @override
    def clean(self) -> None:
        super().clean()
        if not self.resource_id or not self.period:
            return
        self._verify_no_later_closed_submission()
        self._verify_submission_order()
        if self._is_being_closed():
            self._verify_scheduled_hours_completed()
        self.timesheet = self.calculate_timesheet() if self.closed else None

    def _is_being_closed(self) -> bool:
        """Return whether this save creates a closed submission or closes an open one."""
        if not self.closed:
            return False
        if not self.pk:
            return True
        stored_closed = TimesheetSubmission.objects.filter(pk=self.pk).values_list('closed', flat=True).first()
        return stored_closed is not True

    @staticmethod
    def _period_start(period: DateRange | list | tuple) -> datetime.date:
        if isinstance(period, list | tuple):
            return KTDay(period[0]).date
        return KTDay(period.lower).date

    @staticmethod
    def _period_end(period: DateRange | list | tuple) -> datetime.date | None:
        if isinstance(period, list | tuple):
            return KTDay(period[1]).date
        if period.upper is None:
            return None
        if period.upper_inc:
            return period.upper + datetime.timedelta(days=1)
        return period.upper

    @staticmethod
    def _next_month(month: datetime.date) -> datetime.date:
        return (month.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)

    def _verify_scheduled_hours_completed(self) -> None:
        """Reject submissions containing incomplete scheduled workdays."""
        start = self._period_start(self.period)
        period_end = self._period_end(self.period)
        if period_end is None:
            return

        last_day = KTDay(period_end).date - datetime.timedelta(days=1)
        contract_map = self.resource.get_contract_map(start, last_day)
        day_entries = {
            entry.day: entry
            for entry in DayEntry.objects.filter(
                resource_id=self.resource_id,
                day__range=(start, last_day),
            )
        }

        for period, contract in contract_map.items():
            if contract is None:
                continue

            for kt_day in period:
                day = kt_day.date
                due_hours = contract.get_due_hours(day)
                if due_hours <= 0:
                    continue

                day_entry = day_entries.get(day)
                if day_entry is None:
                    raise ValidationError(
                        {
                            '__all__': ValidationError(
                                _('The timesheet has incomplete scheduled days.'),
                                code='incomplete_timesheet',
                            )
                        }
                    )

                day_entry.due_hours = due_hours
                if day_entry.remaining_hours > 0:
                    raise ValidationError(
                        {
                            '__all__': ValidationError(
                                _('The timesheet has incomplete scheduled days.'),
                                code='incomplete_timesheet',
                            )
                        }
                    )

    def _verify_submission_order(self) -> None:
        """Require contracted months after the first closed submission to be submitted in chronological order."""
        if not self.closed:
            return

        stored_closed = (
            TimesheetSubmission.objects.filter(pk=self.pk).values_list('closed', flat=True).first() if self.pk else None
        )
        if stored_closed is True:
            return

        current_month = self._period_start(self.period).replace(day=1)
        previous_periods = (
            TimesheetSubmission.objects.filter(
                resource_id=self.resource_id,
                closed=True,
            )
            .exclude(pk=self.pk)
            .values_list('period', flat=True)
        )
        previous_periods = [period for period in previous_periods if period.lower < current_month]
        if not previous_periods:
            return

        latest_period = max(previous_periods, key=lambda period: period.lower)
        month = self._next_month(latest_period.lower.replace(day=1))

        from krm3.core.models import Contract  # noqa: PLC0415

        while month < current_month:
            next_month = self._next_month(month)
            # TODO: check logic
            has_contract = Contract.objects.filter(
                resource_id=self.resource_id,
                period__overlap=DateRange(month, next_month, '[)'),
            ).exists()
            if has_contract:
                raise ValidationError(
                    _('The timesheet for {month} must be submitted first.').format(month=month.strftime('%Y-%m')),
                    code='previous_timesheet_not_submitted',
                )
            month = next_month

    @classmethod
    def _has_later_closed_submission(
        cls,
        resource_id: int,
        period: DateRange | list | tuple,
        *,
        exclude_pk: int | None = None,
    ) -> bool:
        period_end = cls._period_end(period)
        if period_end is None:
            return False
        return (
            cls.objects.filter(
                resource_id=resource_id,
                closed=True,
                period__overlap=KTDateRange.from_start_end(period_end, None),
            )
            .exclude(pk=exclude_pk)
            .exists()
        )

    def _verify_no_later_closed_submission(self) -> None:
        """Reject changes while a later closed timesheet exists for the resource."""
        states = [(self.resource_id, self.period)]
        if self.pk:
            stored = TimesheetSubmission.objects.filter(pk=self.pk).values_list('resource_id', 'period').first()
            if stored is not None:
                states.append(stored)

        if any(
            self._has_later_closed_submission(resource_id, period, exclude_pk=self.pk) for resource_id, period in states
        ):
            raise ValidationError(
                _('A later timesheet is closed. Reopen later timesheets first.'),
                code='later_timesheet_closed',
            )

    @override
    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        self._verify_no_later_closed_submission()
        return super().delete(*args, **kwargs)

    def calculate_timesheet(self) -> dict:
        """Retrieve the resource timesheet data (DTO dict) for a specific date interval."""
        from krm3.timesheet.api.serializers import TimesheetSerializer  # noqa: PLC0415
        from krm3.timesheet.dto import TimesheetDTO  # noqa: PLC0415

        lower = KTDay(self.period.lower).date
        upper = KTDay(self.period.upper).date
        last_day = upper if self.period.upper_inc else (KTDay(upper) - 1).date
        timesheet = TimesheetDTO().fetch(self.resource, lower, last_day)
        return TimesheetSerializer(timesheet).data


type TimeEntry = DayEntry | TaskEntry


class TimeEntryAwareQuerySet[T: TimeEntry](QuerySet[T], abc.ABC):
    @abc.abstractmethod
    def open(self) -> Self: ...

    @abc.abstractmethod
    def closed(self) -> Self: ...

    @abc.abstractmethod
    def filter_acl(self) -> Self: ...

    def delete(self) -> tuple[int, dict[str, int]]:
        if self.closed().exists():
            raise ValidationError(
                _('Closed time entries cannot be deleted. Reopen the timesheet first.'),
                code='timesheet_closed',
            )
        if any(entry.has_later_closed_submission for entry in self):
            raise ValidationError(
                _('A later timesheet is closed. Reopen later timesheets first.'),
                code='later_timesheet_closed',
            )
        return super().delete()


def acl_queryset_factory[T: models.Model](prefix: str) -> type[TimeEntryAwareQuerySet[T]]:
    class TimeEntryQuerySet(TimeEntryAwareQuerySet):
        _prefix = f'{prefix.rstrip("_")}__' if prefix else ''

        def open(self) -> Self:
            """Select the open time entries in this queryset.

            :return: the filtered queryset.
            """
            return self.filter(
                Q(**{f'{self._prefix}timesheet__isnull': True}) | Q(**{f'{self._prefix}timesheet__closed': False})
            )

        def closed(self) -> Self:
            """Select the closed time entries in this queryset.

            :return: the filtered queryset.
            """
            return self.filter(**{f'{self._prefix}timesheet__isnull': False, f'{self._prefix}timesheet__closed': True})

        def filter_acl(self, user: AbstractUser) -> Self:
            """Return the queryset for the owned records.

            Superuser gets them all.
            """
            if user.is_superuser or user.get_all_permissions().intersection(
                {'core.manage_any_timesheet', 'core.view_any_timesheet'}
            ):
                return self.all()
            return self.filter(**{f'{self._prefix}resource__user': user})

    return TimeEntryQuerySet


TaskEntryQuerySet: type[TimeEntryAwareQuerySet[TaskEntry]] = acl_queryset_factory(prefix='day_entry__')
DayEntryQuerySet: type[TimeEntryAwareQuerySet[DayEntry]] = acl_queryset_factory(prefix='')


class DayEntry(CleanValidatorsMixin, models.Model):
    """A day entry for a Resource under contract."""

    day = models.DateField(help_text=_('Day'))
    last_modified = models.DateTimeField(auto_now=True)
    closed = models.BooleanField(default=False, help_text=_('Submitted'))
    comment = models.TextField(null=True, blank=True, help_text=_('Notes'))
    contract = models.ForeignKey('Contract', on_delete=models.PROTECT)
    timesheet = models.ForeignKey(TimesheetSubmission, on_delete=models.SET_NULL, null=True, blank=True)
    resource = models.ForeignKey(Resource, on_delete=models.PROTECT, help_text=_('Resource'))

    bank = models.DecimalField(
        max_digits=4, decimal_places=2, default=0.0, help_text=_('Hours bank, positive deposits, negative withdrawals')
    )

    # Denormalised from contract
    due_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0, help_text=_('Due hours for the day'))

    # Denormalised from children TaskDay
    travel_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0, help_text=_('Travel hours'))
    day_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0, help_text=_('Day shift hours'))
    night_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0, help_text=_('Night shift hours'))
    on_call_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0, help_text=_('On call hours'))

    is_holiday = models.BooleanField(
        default=False, help_text=_("Is Holiday for resource according to contract's calendar")
    )
    asked_holiday = models.BooleanField(default=False, help_text=_('Holiday requested by resource'))
    leave_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0, help_text=_('Leave hours'))
    special_leave_hours = models.DecimalField(
        max_digits=4, decimal_places=2, default=0.0, help_text=_('Special leave hours')
    )
    special_leave_reason = models.ForeignKey(
        SpecialLeaveReason, on_delete=models.PROTECT, null=True, blank=True, help_text=_('Special leave reason')
    )
    protocol_number = models.CharField(null=True, blank=True, help_text=_('Sick certificate number'))
    is_sick = models.BooleanField(default=False, help_text=_('Resource called in sick'))
    rest_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0, help_text=_('Rest hours'))
    overtime_hours = models.DecimalField(
        max_digits=4, decimal_places=2, default=0.0, help_text=_('Overtime hours in the day')
    )
    meal_voucher_threshold = models.PositiveIntegerField(null=True, blank=True, help_text=_('Meal voucher threshold'))
    chat_threads = GenericRelation('core.ChatThread')

    objects = DayEntryQuerySet.as_manager()

    class Meta:
        verbose_name_plural = 'Day entries'
        constraints = [
            models.UniqueConstraint(fields=('resource', 'day'), name='unique_resource_day'),
            models.CheckConstraint(
                condition=models.Q(special_leave_hours__range=(0, 24)), name='special_leave_hours_range'
            ),
            models.CheckConstraint(condition=models.Q(leave_hours__range=(0, 24)), name='leave_hours_range'),
            models.CheckConstraint(
                condition=models.Q(bank__range=(-DAILY_BANK_HOURS_MAX, DAILY_BANK_HOURS_MAX)), name='bank_range'
            ),
            models.CheckConstraint(condition=models.Q(rest_hours__range=(0, 24)), name='rest_hours_range'),
        ]

    def __str__(self) -> str:
        return f'{self.resource} - {self.day}'

    @property
    def is_submitted(self) -> bool:
        return TimesheetSubmission.objects.filter(
            resource_id=self.resource_id,
            closed=True,
            period__contains=self.day,
        ).exists()

    @property
    def meal_voucher(self) -> int:
        if not self.meal_voucher_threshold:
            return 0
        return 1 if self.worked_hours - Decimal(self.bank) >= self.meal_voucher_threshold else 0

    @property
    def has_later_closed_submission(self) -> bool:
        return self._has_later_closed_submission(self.resource_id, self.day)

    @staticmethod
    def _has_later_closed_submission(resource_id: int, day: datetime.date) -> bool:
        return (
            TimesheetSubmission.objects.filter(
                resource_id=resource_id,
                closed=True,
                period__overlap=KTDateRange.from_start_end(day + datetime.timedelta(days=1), None),
            )
            .exclude(period__contains=day)
            .exists()
        )

    @override
    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.is_submitted:
            raise ValidationError(
                _('Closed time entries cannot be deleted. Reopen the timesheet first.'),
                code='timesheet_closed',
            )
        if self.has_later_closed_submission:
            raise ValidationError(
                _('A later timesheet is closed. Reopen later timesheets first.'),
                code='later_timesheet_closed',
            )
        return super().delete(*args, **kwargs)

    @property
    def effective_hours(self) -> Decimal:
        """Return the hours covered by work, absences and bank operations."""
        return (
            safe_dec(self.worked_hours)
            + safe_dec(self.leave_hours)
            + safe_dec(self.special_leave_hours)
            + safe_dec(self.rest_hours)
            - safe_dec(self.bank)
        )

    @property
    @deprecated('Use `not is_workday` instead')
    def nwd(self) -> bool:
        """Return True if the day is a non-workday.

        **Deprecated**. Use `not is_workday` instead.
        """
        return not self.is_workday

    @property
    def is_workday(self) -> bool:
        """Return True if the day is a workday."""
        return not self.is_holiday and self.due_hours > 0

    def get_ktday(self) -> KTDay:
        """Return the calendar-aware KTDay given the Resource's contract."""
        return cast('KTDay', self.contract.get_ktday(self.day))

    def apply_contract_day(self) -> None:
        """Set the due hours and the public holiday flag that the contract assigns to the day.

        Outside the contract period the values are left unchanged: validation reports that case.
        """
        ktday = self.contract.get_ktday(self.day, silent=True)
        if ktday is None:
            return
        self.due_hours = self.contract.get_due_hours(ktday)
        self.is_holiday = ktday.is_holiday

    def reset(self, full: bool = False, **kwargs) -> None:
        """
        Reset the day entry to initial values except for Contract, Resource, Comment, and day, that are left unchanged.

        If Comment is provided, it will override the existing comment.

        If full is False [default], only the fields calculated from the related TimeEntries are reset.
        """
        self.closed = self.timesheet.closed if self.timesheet else False
        self.is_holiday = self.contract.get_ktday(self.day).is_holiday
        self.due_hours = self.contract.get_due_hours(self.day)
        self.overtime_hours = Decimal(0.0)
        self.meal_voucher_threshold = self.contract.meal_threshold(self.day)
        self.taskentry_set.set(kwargs.pop('task_entries', []))

        self.travel_hours = Decimal(0.0)
        self.day_hours = Decimal(0.0)
        self.night_hours = Decimal(0.0)
        self.on_call_hours = Decimal(0.0)

        self.comment = kwargs.pop('comment', self.comment)

        if full:  # reset also non-calculated fields
            self.bank_hours = Decimal(0.0)
            self.asked_holiday = False
            self.leave_hours = Decimal(0.0)
            self.special_leave_hours = Decimal(0.0)
            self.special_leave_reason = None
            self.protocol_number = None
            self.is_sick = False
            self.rest_hours = Decimal(0.0)

    def refresh(self, task_entries: Iterable[TaskEntry] | None, drop_existing: bool = True, save: bool = True) -> None:
        """Recalculate the day entry based on the given task entries.

        Invokes clean() after the calculation.
        If drop_existing is True, existing TaskEntries are removed before recalculating.
        If task_entries is None, all children TaskEntries existing in the DB are used.
        """
        if drop_existing:
            self.taskentry_set.all().delete()

        if task_entries is None:
            task_entries = list(self.taskentry_set.all())

        self.day_hours = Decimal(sum([safe_dec(te.day_shift_hours) for te in task_entries]))
        self.night_hours = Decimal(sum([safe_dec(te.night_shift_hours) for te in task_entries]))
        self.travel_hours = Decimal(sum([safe_dec(te.travel_hours) for te in task_entries]))
        self.on_call_hours = Decimal(sum([safe_dec(te.on_call_hours) for te in task_entries]))
        self.refresh_derived_hours()

        self.clean()
        if save:
            self.save()

    def refresh_derived_hours(self) -> None:
        """Recalculate the meal voucher and overtime from the worked hours and the bank movement."""
        self.meal_voucher_threshold = self.contract.meal_threshold(self.day)

        if self.contract.overtime:
            # hours deposited to the bank are not overtime
            bank_deposit = max(Decimal(self.bank), Decimal(0))
            overtime = self.worked_hours - self.due_hours - bank_deposit
            self.overtime_hours = overtime if overtime > 0 else Decimal(0.0)
        else:
            self.overtime_hours = Decimal(0.0)

    def add_task_entry(self, task_entry: TaskEntry | None = None, **kwargs) -> DayEntry:
        """Add a single TaskEntry to the DayEntry using the DayEntryProcessor and refreshes."""
        dp = DayEntryProcessor(resource=self.resource, day=self.day, contract=self.contract)

        if task_entry is None:
            return dp.add_task_entry(day_entry=self, **kwargs)
        if kwargs:
            raise ValueError(_('Cannot have both task_entry and kwargs'))
        return dp.add_task_entry(task_entry=task_entry, day_entry=self, **kwargs)

    def del_task_entry(self, task_or_entry: 'int | TaskEntry | Task') -> 'DayEntry':
        """Delete a single TaskEntry from the DayEntry using the DayEntryProcessor and refreshes."""
        dp = DayEntryProcessor(resource=self.resource, day=self.day, contract=self.contract)
        return dp.del_task_entry(task_or_entry=task_or_entry)

    @property
    def worked_hours(self) -> Decimal:
        """The sum of Day Shift + Night Shift + Travel Hours recorded in the TaskEntries."""
        return Decimal(self.day_hours + self.night_hours + self.travel_hours)

    @property
    def regular_hours(self) -> Decimal:
        return calculate_regular_hours(
            worked_hours=self.worked_hours,
            bank=Decimal(self.bank),
            due_hours=Decimal(self.due_hours),
        )

    @property
    def remaining_hours(self) -> Decimal:
        if self.is_sick or self.asked_holiday:
            return Decimal(0)

        hours = Decimal(self.due_hours) - self.effective_hours
        return max(Decimal(0), hours)

    @property
    def is_leave(self) -> bool:
        return self.leave_hours > 0

    @property
    def is_special_leave(self) -> bool:
        return self.special_leave_hours > 0

    @property
    def is_rest(self) -> bool:
        return self.rest_hours > 0

    def verify_bank_hours_against_scheduled_hours(self) -> None:
        """Validate bank hours against the scheduled hours."""
        self._verify_bank_hours_against_scheduled_hours()

    def verify_bank_hours_restrictions_with_day_entries(self) -> None:
        """Validate bank operations against holidays, sickness, and absence hours."""
        self._verify_bank_hours_restrictions_with_day_entries()

    def _verify_bank_hours_against_scheduled_hours(self) -> None:
        """Ensure bank operations do not cross the scheduled-hours threshold."""
        if self.bank > 0 and self.effective_hours < self.due_hours:
            message = _(
                'Cannot deposit {bank_hours} bank hours. '
                'Total hours would become {task_hours}, '
                'which is below scheduled hours ({scheduled_hours}).'
            ).format(
                bank_hours=self.bank,
                task_hours=self.effective_hours,
                scheduled_hours=self.due_hours,
            )

            raise ValidationError(
                f'Invalid day entry for {self.day}: {message}',
                code='bank_deposit_below_scheduled_hours',
            )

        if self.bank < 0 and self.effective_hours > self.due_hours:
            message = _(
                'Cannot withdraw bank hours when effective hours '
                '({task_hours}) are higher than scheduled hours '
                '({scheduled_hours}).'
            ).format(
                task_hours=self.effective_hours,
                scheduled_hours=self.due_hours,
            )

            raise ValidationError(
                f'Invalid day entry for {self.day}: {message}',
                code='bank_withdraw_above_scheduled_hours',
            )

    def _verify_bank_hours_balance_limits(self) -> None:
        """Rebuild the balance from the changed day and reject the operation if any later value exceeds its limits."""
        balance_upper = Decimal(str(config.BANK_HOURS_UPPER_BOUND))
        balance_lower = Decimal(str(config.BANK_HOURS_LOWER_BOUND))

        stored = DayEntry.objects.filter(pk=self.pk).values_list('bank', 'day').first() if self.pk else None
        old_bank, old_day = (safe_dec(stored[0]), stored[1]) if stored else (Decimal(0), None)
        new_day = KTDay(self.day).date
        delta = safe_dec(self.bank) - old_bank

        if delta == 0 and old_day in (None, new_day):
            # Do not reject unrelated changes when the existing balance is already outside its limits.
            return

        check_from = min(old_day, new_day) if old_day is not None else new_day
        current_balance = self.resource.get_bank_hours_balance((KTDay(check_from) - 1).date)

        later_entries = DayEntry.objects.filter(resource=self.resource, day__gte=check_from)
        if self.pk:
            later_entries = later_entries.exclude(pk=self.pk)

        running = current_balance
        new_movement_applied = False
        new_bank = safe_dec(self.bank)
        for day, bank in later_entries.order_by('day').values_list('day', 'bank'):
            if not new_movement_applied and day >= new_day:
                running += new_bank
                new_movement_applied = True
                self._raise_if_balance_out_of_range(running, current_balance, delta, balance_upper, balance_lower)
            running += safe_dec(bank)
            self._raise_if_balance_out_of_range(running, current_balance, delta, balance_upper, balance_lower)
        if not new_movement_applied:
            running += new_bank
            self._raise_if_balance_out_of_range(running, current_balance, delta, balance_upper, balance_lower)

    @staticmethod
    def _raise_if_balance_out_of_range(
        running: Decimal, current_balance: Decimal, delta: Decimal, balance_upper: Decimal, balance_lower: Decimal
    ) -> None:
        """Raise a validation error when the running bank hours balance exceeds either configured limit."""
        if running > balance_upper:
            raise ValidationError(
                _(
                    'This transaction would exceed the maximum bank balance of {limit} hours. '
                    'Current balance: {current}, attempting to add: {change}'
                ).format(limit=balance_upper, current=current_balance, change=delta),
                code='bank_balance_exceeds_upper_limit',
            )
        if running < balance_lower:
            raise ValidationError(
                _(
                    'This transaction would exceed the minimum bank balance of {limit} hours. '
                    'Current balance: {current}, attempting to change by: {change}'
                ).format(limit=balance_lower, current=current_balance, change=delta),
                code='bank_balance_exceeds_lower_limit',
            )

    def _verify_timesheet_not_submitted(self) -> None:
        if self.is_submitted:
            raise ValidationError(_('Cannot modify entries for submitted timesheets'), code='timesheet_submitted')

    def _verify_no_later_closed_submission(self) -> None:
        """Reject changes when this entry precedes a closed timesheet."""
        states = [(self.resource_id, self.day)]
        if self.pk:
            stored = DayEntry.objects.filter(pk=self.pk).values_list('resource_id', 'day').first()
            if stored is not None:
                states.append(stored)

        if any(self._has_later_closed_submission(resource_id, day) for resource_id, day in states):
            raise ValidationError(
                _('A later timesheet is closed. Reopen later timesheets first.'),
                code='later_timesheet_closed',
            )

    def _verify_total_hours(self) -> None:
        if self.effective_hours > TOTAL_WORK_HOURS_MAX:
            raise ValidationError(
                _('Maximum 24 total hours per day.'),
                code='total_hours_above_limit',
            )

    def _verify_bank_hours_restrictions_with_day_entries(self) -> None:
        """Verify bank hours restrictions with different types of day entries."""
        if self.bank != 0.0 and (self.asked_holiday or self.is_sick):
            raise ValidationError(
                _('Cannot use bank hours during holidays or sick days'), code='bank_hours_not_allowed_on_holidays'
            )

        day_entry_types_no_deposits = self.is_leave or self.is_rest or self.is_special_leave
        if day_entry_types_no_deposits and self.bank > 0.0:
            day_type = 'leave' if self.is_leave else 'rest' if self.is_rest else 'special leave'
            raise ValidationError(
                _('Cannot deposit bank hours during a {day_type}').format(day_type=day_type),
                code='bank_deposits_not_allowed_on_day_entries',
            )

    def _verify_protocol_number(self) -> None:
        if self.protocol_number and not self.is_sick:
            raise ValidationError(
                _('Protocol number can be used only for sick days'), code='protocol_number_without_sick_day'
            )
        if self.protocol_number and not self.protocol_number.isdigit():
            raise ValidationError(_('Protocol number digits must be numeric'), code='protocol_number_not_numeric')

    def _verify_at_most_one_absence(self) -> None:
        has_partial_day_absence = self.is_leave or self.is_special_leave or self.is_rest
        has_too_many_day_entry_hours_logged = (
            len([cond for cond in (self.is_sick, self.asked_holiday, has_partial_day_absence) if cond]) > 1
        )
        if has_too_many_day_entry_hours_logged:
            raise ValidationError(
                _('You cannot log more than one kind of non-task hours in a day'),
                code='multiple_absence_kind',
            )

    def _verify_no_task_hours_during_full_day_absence(self) -> None:
        if (self.asked_holiday or self.is_sick) and (self.worked_hours > 0 or self.on_call_hours > 0):
            raise ValidationError(
                _('Task hours cannot be recorded on a sick day or requested holiday.'),
                code='task_hours_during_full_day_absence',
            )

    def _verify_no_overtime_during_partial_absence(self) -> None:
        """Leave, special leave and rest cover part of the due hours: with task hours they cannot exceed them."""
        has_partial_absence = self.is_leave or self.is_special_leave or self.is_rest
        if not has_partial_absence:
            return
        if not self.is_workday:
            raise ValidationError(
                _('Leave, special leave or rest hours cannot be recorded on a non-working day.'),
                code='partial_absence_on_non_workday',
            )
        if self.effective_hours > self.due_hours:
            raise ValidationError(
                _(
                    'Total hours ({hours}) cannot exceed the due hours ({due_hours}) '
                    'when leave, special leave or rest hours are logged.'
                ).format(hours=self.effective_hours, due_hours=self.due_hours),
                code='overtime_during_partial_absence',
            )

    def _verify_holiday_request(self) -> None:
        if self.is_holiday and self.asked_holiday:
            raise ValidationError(
                _('Cannot request holiday on a public holiday.'),
                code='holiday_requested_on_public_holiday',
            )
        if not self.is_workday and self.asked_holiday:
            raise ValidationError(
                _('Cannot request holiday on a non-working day.'),
                code='holiday_requested_on_non_workday',
            )


class TaskEntry(CleanValidatorsMixin, models.Model):
    """A timesheet task-related entry."""

    day_shift_hours = models.DecimalField(max_digits=4, decimal_places=2)
    night_shift_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0)
    on_call_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0)
    travel_hours = models.DecimalField(max_digits=4, decimal_places=2, default=0.0)
    comment = models.TextField(null=True, blank=True)
    metadata = models.JSONField(default=dict, null=True, blank=True)

    task = models.ForeignKey('Task', on_delete=models.PROTECT, related_name='task_entries')

    # this will need to be turned into not nullable after migrations
    day_entry = models.ForeignKey(DayEntry, on_delete=models.CASCADE)

    objects = TaskEntryQuerySet.as_manager()

    class Meta:
        verbose_name_plural = 'Task entries'
        permissions = [
            ('view_any_timesheet', "Can view(only) everybody's timesheets"),
            ('manage_any_timesheet', "Can view, and manage everybody's timesheets"),
        ]
        constraints = [
            models.UniqueConstraint(fields=('day_entry', 'task'), name='unique_day_entry_task'),
            models.CheckConstraint(
                condition=models.Q(day_shift_hours__range=(0, DAYTIME_WORK_HOURS_MAX)), name='day_shift_hours_range'
            ),
            models.CheckConstraint(
                condition=models.Q(night_shift_hours__range=(0, NIGHTTIME_WORK_HOURS_MAX)),
                name='night_shift_hours_range',
            ),
            models.CheckConstraint(condition=models.Q(on_call_hours__range=(0, 24)), name='on_call_hours_range'),
            models.CheckConstraint(condition=models.Q(travel_hours__range=(0, 24)), name='travel_hours_range'),
        ]

    @override
    def __str__(self) -> str:
        return f'{self.day_entry.day}: {self.day_entry.resource} on "{self.task}"'

    @override
    def save(
        self,
        *,
        force_insert: bool | tuple[ModelBase, ...] = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:
        self.full_clean()
        return super().save(
            force_insert=force_insert, force_update=force_update, using=using, update_fields=update_fields
        )

    @property
    def total_task_hours(self) -> Decimal:
        """Compute the total task-related hours logged on this entry.

        :return: the computed total.
        """
        # NOTE: could use sum() on a comprehension, but `sum()` may also
        #       return Literal[0], which trips up the type checker
        return Decimal(self.day_shift_hours) + Decimal(self.night_shift_hours) + Decimal(self.travel_hours)

    @property
    def is_submitted(self) -> bool:
        return self.day_entry.is_submitted

    @property
    def has_later_closed_submission(self) -> bool:
        return self.day_entry.has_later_closed_submission

    @override
    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.is_submitted:
            raise ValidationError(
                _('Closed time entries cannot be deleted. Reopen the timesheet first.'),
                code='timesheet_closed',
            )
        if self.has_later_closed_submission:
            raise ValidationError(
                _('A later timesheet is closed. Reopen later timesheets first.'),
                code='later_timesheet_closed',
            )
        return super().delete(*args, **kwargs)

    def _verify_timesheet_not_submitted(self) -> None:
        if self.day_entry.is_submitted:
            raise ValidationError(_('Cannot modify time entries for submitted timesheets'), code='timesheet_submitted')

    def _verify_no_later_closed_submission(self) -> None:
        """Reject changes when this entry precedes a closed timesheet."""
        day_entries = [self.day_entry]
        if self.pk:
            stored_day_entry = TaskEntry.objects.filter(pk=self.pk).values_list('day_entry_id', flat=True).first()
            if stored_day_entry is not None and stored_day_entry != self.day_entry_id:
                day_entries.append(DayEntry.objects.get(pk=stored_day_entry))

        if any(day_entry.has_later_closed_submission for day_entry in day_entries):
            raise ValidationError(
                _('A later timesheet is closed. Reopen later timesheets first.'),
                code='later_timesheet_closed',
            )

    def _verify_no_negative_hours(self) -> None:
        if any(
            field < 0
            for field in (
                self.day_shift_hours,
                self.night_shift_hours,
                self.travel_hours,
                self.on_call_hours,
            )
        ):
            raise ValidationError(_('All hours must be 0 or greater'), code='negative_hours')

    def _verify_no_task_during_full_day_absence(self) -> None:
        if self.day_entry.is_sick or self.day_entry.asked_holiday:
            raise ValidationError(
                _('Task entries cannot be added to a sick day or requested holiday.'),
                code='task_entry_during_full_day_absence',
            )

    def _verify_task_resource_matches_day_entry(self) -> None:
        if self.task.resource_id != self.day_entry.resource_id:
            raise ValidationError(
                _('The task is not assigned to the resource of the day entry.'),
                code='task_resource_mismatch',
            )

    def _verify_at_least_one_nonzero_hours_and_bank_field(self) -> None:
        hours_fields = (
            self.day_shift_hours,
            self.night_shift_hours,
            self.travel_hours,
            self.on_call_hours,
        )
        if all(field == 0 for field in hours_fields):
            raise ValidationError(_('At least one hours or bank field must be greater than 0'), code='all_zero_hours')


@receiver(models.signals.post_save, sender=TimesheetSubmission)
def link_entries(sender: TimesheetSubmission, instance: TimesheetSubmission, **kwargs: Any) -> None:
    instance.dayentry_set.update(timesheet=None, closed=False)
    if isinstance(instance.period, (list | tuple)):
        lower, upper = instance.period[0], instance.period[1]
        period_filter = {'day__gte': lower, 'day__lt': upper}
    else:
        lower, upper = instance.period.lower, instance.period.upper
        upper_lookup = 'day__lte' if instance.period.upper_inc else 'day__lt'
        period_filter = {'day__gte': lower, upper_lookup: upper}
    DayEntry.objects.filter(resource=instance.resource, **period_filter).update(
        timesheet=instance,
        closed=instance.closed,
    )


@receiver(models.signals.pre_delete, sender=TimesheetSubmission)
def unlink_entries(sender: TimesheetSubmission, instance: TimesheetSubmission, **kwargs: Any) -> None:
    instance.dayentry_set.update(timesheet=None, closed=False)


@receiver(models.signals.pre_save, sender=DayEntry)
def link_to_timesheet(sender: DayEntry, instance: DayEntry, **kwargs: Any) -> None:
    timesheet = TimesheetSubmission.objects.filter(resource=instance.resource, period__contains=instance.day).first()
    instance.timesheet = timesheet


class ExtraHolidayManager(models.Manager):
    def unnested(self) -> QuerySet[ExtraHoliday]:
        """Unnest the ExtraHoliday country codes."""
        return self.get_queryset().annotate(country_code=Unnest('country_codes'))

    def resolve(self, from_date: datetime.date, to_date: datetime.date) -> dict[datetime.date, list[str]]:
        """Unnest the ExtraHoliday country codes and return a dict mapping each day in period to its country codes."""
        search_range = KTDateRange.from_start_end(from_date, to_date)
        result = {}

        for eh in (
            self.get_queryset()
            .filter(period__overlap=search_range)
            .annotate(
                intersection=DateRangeIntersection(F('period'), search_range), country_code=Unnest('country_codes')
            )
        ):
            # plain dates, not KTDays: each KTDay would build a holiday calendar. Date ranges are always `[)`.
            intersection = eh.intersection
            for offset in range((intersection.upper - intersection.lower).days):
                day = intersection.lower + datetime.timedelta(days=offset)
                result.setdefault(day, []).append(eh.country_code)
        return result


class ExtraHoliday(models.Model):
    period = DateRangeField(help_text=_('N.B.: End date is the day after the actual end date'))
    # see https://holidays.readthedocs.io/en/latest/
    country_codes = ArrayField(
        models.CharField(help_text=_('holidays.code and optionally subdivision from holidays library'))
    )
    reason = models.CharField()

    objects = ExtraHolidayManager()

    def __str__(self) -> str:
        reason = shorten(self.reason, width=30, placeholder=' ...')
        end_dt = self.period.upper - datetime.timedelta(days=1)
        if self.period.lower == end_dt:
            return f'{self.period.lower.strftime("%Y-%m-%d")}: {reason}'
        return f'{self.period.lower.strftime("%Y-%m-%d")} - {end_dt.strftime("%Y-%m-%d")}: {reason}'

    def save(self, *args, **kwargs) -> None:
        self.full_clean()
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        if self.period.upper is None or self.period.lower is None:
            raise ValidationError({'period': _('Open-ended period not supported')})
        if self.period.upper < self.period.lower + datetime.timedelta(days=1):
            raise ValidationError({'period': _('End date must be at least one day after start date')})


@receiver([models.signals.post_save, models.signals.post_delete], sender=ExtraHoliday)
def clear_extra_holiday_cache(sender: type[ExtraHoliday], **kwargs: Any) -> None:
    from krm3.utils._extra_holidays import extra_holidays  # noqa: PLC0415

    extra_holidays.clear()
