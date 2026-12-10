import datetime

# months outside this range cannot be shown: the reports link to the previous and next month
MIN_REPORT_YEAR = 1900
MAX_REPORT_YEAR = 9998


def parse_month(value: str) -> datetime.date:
    """Return the first day of the month written as `YYYYMM`.

    Raise `ValueError` if the value is not a month the reports can show.
    """
    start_of_month = datetime.datetime.strptime(value, '%Y%m').date()
    if len(value) != 6 or not MIN_REPORT_YEAR <= start_of_month.year <= MAX_REPORT_YEAR:
        raise ValueError(f'Month out of range: {value}')
    return start_of_month


class MonthConverter:
    """Match a month written as `YYYYMM` in a URL; any other value does not match, so the URL answers 404."""

    regex = r'\d{4}(?:0[1-9]|1[0-2])'

    def to_python(self, value: str) -> str:
        parse_month(value)
        return value

    def to_url(self, value: str | datetime.date) -> str:
        if isinstance(value, datetime.date):
            return value.strftime('%Y%m')
        return value
