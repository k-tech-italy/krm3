import djclick as click
from django.db import transaction
from django.utils import timezone

from krm3.core.models import DayEntry


def find_zero_hour_sick_days() -> list[DayEntry]:
    """Return the open sick day entries whose contract schedules no hours on that day."""
    candidates = (
        DayEntry.objects.open()
        .filter(is_sick=True, closed=False)
        .select_related('resource', 'contract__base_in__country')
        .order_by('resource_id', 'day')
    )
    result = []
    for entry in candidates:
        try:
            due_hours = entry.contract.get_due_hours(entry.day)
        except ValueError:
            continue
        if due_hours <= 0:
            result.append(entry)
    return result


@click.command()
@click.option('--apply', 'apply_changes', is_flag=True, default=False, help='Clear the sick flags (default: dry run).')
def command(apply_changes: bool) -> None:
    """Clear `is_sick` and `protocol_number` on open day entries that have no scheduled hours.

    Entries of closed timesheets are left untouched: reports already hide their empty sick rows.
    """
    entries = find_zero_hour_sick_days()
    for entry in entries:
        protocol = f' (protocol {entry.protocol_number})' if entry.protocol_number else ''
        click.echo(f'{entry.pk}: {entry.resource} {entry.day}{protocol}')

    if not apply_changes:
        click.echo(f'{len(entries)} zero-hour sick day(s) found. Run with --apply to clear them.')
        return

    with transaction.atomic():
        DayEntry.objects.filter(pk__in=[entry.pk for entry in entries]).update(
            is_sick=False, protocol_number=None, last_modified=timezone.now()
        )
    click.echo(f'{len(entries)} zero-hour sick day(s) cleared.')
