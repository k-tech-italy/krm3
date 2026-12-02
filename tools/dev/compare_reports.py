#!/usr/bin/env python
"""Compare the web reports of a local KRM3 instance with the online one.

For every month in the requested range the script opens, on both instances, the
pages of the *Report* (``/be/report/``), *Report by task* (``/be/task_report/``)
and *Availability report* (``/be/availability/``), compares the tables they show
and, when the page offers a "Download report" link, downloads the XLSX files and
compares their content cell by cell.

Credentials:

- online instance: ``ONLINE_KRM3_USER`` and ``ONLINE_KRM3_PASSWORD`` (required);
- local instance: ``LOCAL_KRM3_USER`` and ``LOCAL_KRM3_PASSWORD``, defaulting to
  the online ones (the local database is usually a clone of production).

Usage (from the repository root)::

    uv run python tools/dev/compare_reports.py --months 3
    uv run python tools/dev/compare_reports.py --months 1 --report task_report --save-dir /tmp/cmp

``--months N`` compares the current month and the N months before it. The exit
code is 0 when no difference was found, 1 when there are differences and 2 on
errors (login failure, unreachable instance, ...).
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import io
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import openpyxl
import requests
from bs4 import BeautifulSoup, Tag
from openpyxl.utils import get_column_letter

LOCAL_URL = 'http://localhost:8000'
ONLINE_URL = 'https://krm3.k-tech.it'
LOGIN_PATH = '/admin/login/'
TIMEOUT = 300

# report name -> path of the page for a month (YYYYMM)
REPORTS: dict[str, str] = {
    'report': '/be/report/{month}/',
    'task_report': '/be/task/{month}/',
    'availability': '/be/availability/{month}/',
}

Row = list[str]


class CompareError(Exception):
    pass


# --- HTTP -------------------------------------------------------------------------------------------------------------


class Site:
    """An authenticated session on one KRM3 instance."""

    def __init__(self, name: str, base_url: str, username: str, password: str) -> None:
        self.name = name
        self.base_url = base_url.rstrip('/')
        self.session = requests.Session()
        self.session.headers['User-Agent'] = 'krm3-compare-reports'
        self._login(username, password)

    def _send_secure_cookies_to_localhost(self) -> None:
        """Clear the ``Secure`` flag of the cookies of an http://localhost instance, as browsers ignore it there.

        KRM3 always sets the CSRF cookie as ``Secure``: requests would not send it back over http and
        the login POST would fail the CSRF check.
        """
        if urlparse(self.base_url).hostname in {'localhost', '127.0.0.1', '::1'}:
            for cookie in self.session.cookies:
                cookie.secure = False

    def url(self, path: str) -> str:
        return urljoin(self.base_url + '/', path.lstrip('/'))

    def _login(self, username: str, password: str) -> None:
        login_url = self.url(LOGIN_PATH)
        try:
            response = self.session.get(login_url, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise CompareError(f'{self.name}: cannot reach {login_url}: {e}') from e
        response.raise_for_status()
        self._send_secure_cookies_to_localhost()
        token = self.session.cookies.get('csrftoken')
        if not token:
            soup = BeautifulSoup(response.text, 'html.parser')
            field_ = soup.find('input', {'name': 'csrfmiddlewaretoken'})
            token = field_.get('value') if isinstance(field_, Tag) else None
        if not token:
            raise CompareError(f'{self.name}: CSRF token not found on {login_url}')
        response = self.session.post(
            login_url,
            data={'username': username, 'password': password, 'csrfmiddlewaretoken': token, 'next': '/admin/'},
            headers={'Referer': login_url},
            timeout=TIMEOUT,
            allow_redirects=False,  # a successful login redirects; following it could drop a Secure session cookie
        )
        self._send_secure_cookies_to_localhost()
        if response.status_code == 403 and 'CSRF' in response.text:
            raise CompareError(f'{self.name}: login rejected by the CSRF check')
        if response.status_code != 302 or 'sessionid' not in self.session.cookies:
            raise CompareError(f'{self.name}: login failed for user {username!r} (wrong credentials?)')

    def get(self, path: str) -> requests.Response:
        url = self.url(path)
        response = self.session.get(url, timeout=TIMEOUT)
        self._send_secure_cookies_to_localhost()
        if LOGIN_PATH in response.url:
            raise CompareError(f'{self.name}: redirected to the login page for {url}')
        if response.status_code != 200:
            raise CompareError(f'{self.name}: HTTP {response.status_code} for {url}')
        return response


# --- normalisation ----------------------------------------------------------------------------------------------------

_NUMBER = re.compile(r'^[-+]?\d+(?:[.,]\d+)?$')


def norm_text(value: Any) -> str:
    """Collapse whitespace and render empty values as ''."""
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, datetime.datetime | datetime.date):
        return value.isoformat()
    return ' '.join(str(value).split())


def same_value(a: str, b: str) -> bool:
    """Compare two normalised values, numerically when both are numbers (so '8' == '8.0')."""
    if a == b:
        return True
    if _NUMBER.match(a) and _NUMBER.match(b):
        return abs(float(a.replace(',', '.')) - float(b.replace(',', '.'))) < 1e-6
    return False


def same_row(a: Row, b: Row) -> bool:
    width = max(len(a), len(b))
    a = a + [''] * (width - len(a))
    b = b + [''] * (width - len(b))
    return all(same_value(x, y) for x, y in zip(a, b, strict=True))


def cell_diffs(a: Row, b: Row) -> list[tuple[int, str, str]]:
    width = max(len(a), len(b))
    a = a + [''] * (width - len(a))
    b = b + [''] * (width - len(b))
    return [(i, x, y) for i, (x, y) in enumerate(zip(a, b, strict=True)) if not same_value(x, y)]


def col_letter(index: int) -> str:
    return get_column_letter(index + 1)


# --- results ----------------------------------------------------------------------------------------------------------


@dataclass
class Result:
    title: str
    diffs: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.diffs and not self.errors


# --- HTML tables ------------------------------------------------------------------------------------------------------


def html_tables(html: str) -> dict[str, list[Row]]:
    """Return the report tables of a page, keyed by their title (first cell, without the leading "N - ")."""
    soup = BeautifulSoup(html, 'html.parser')
    tables = soup.select('table.report-table') or soup.find_all('table')
    result: dict[str, list[Row]] = {}
    for index, table in enumerate(tables):
        rows = [[norm_text(cell.get_text(' ')) for cell in tr.find_all(['td', 'th'])] for tr in table.find_all('tr')]
        rows = [r for r in rows if any(r)]
        title = rows[0][0] if rows and rows[0] else f'table #{index + 1}'
        key = re.sub(r'^\d+\s*-\s*', '', title) or f'table #{index + 1}'
        if rows and rows[0]:
            # the "N - " position shifts for every table after a missing one: order is checked separately
            rows[0][0] = key
        unique, n = key, 2
        while unique in result:
            unique, n = f'{key} ({n})', n + 1
        result[unique] = rows
    return result


def keyed_rows(rows: list[Row]) -> dict[str, Row]:
    """Key the rows of a table by their label (first cell); repeated labels get a counter."""
    result: dict[str, Row] = {}
    for index, row in enumerate(rows):
        label = re.sub(r'^\d+\s*-\s*', '', row[0]) if row and row[0] else f'row #{index + 1}'
        unique, n = label, 2
        while unique in result:
            unique, n = f'{label} ({n})', n + 1
        result[unique] = row
    return result


def compare_rows(key: str, local_rows: list[Row], online_rows: list[Row]) -> list[str]:
    """List the differences between two tables with the same title, matching rows by label."""
    local_map, online_map = keyed_rows(local_rows), keyed_rows(online_rows)
    diffs = [f'table {key!r}, row {k!r}: only online {r}' for k, r in online_map.items() if k not in local_map]
    diffs.extend(f'table {key!r}, row {k!r}: only local {r}' for k, r in local_map.items() if k not in online_map)
    for label, local_row in local_map.items():
        if label in online_map:
            diffs.extend(
                f'table {key!r}, row {label!r}, column {col + 1}: local {a!r} != online {b!r}'
                for col, a, b in cell_diffs(local_row, online_map[label])
            )
    return diffs


def compare_html(local_html: str, online_html: str, result: Result, max_diffs: int) -> None:
    local_tables, online_tables = html_tables(local_html), html_tables(online_html)
    if not local_tables and not online_tables:
        result.notes.append('no tables on either page')
        return
    result.notes.append(f'{len(local_tables)} local / {len(online_tables)} online tables')
    diffs: list[str] = []
    if list(local_tables) != list(online_tables) and set(local_tables) == set(online_tables):
        diffs.append('tables are in a different order')
    diffs.extend(f'table {k!r}: only online' for k in online_tables if k not in local_tables)
    diffs.extend(f'table {k!r}: only local' for k in local_tables if k not in online_tables)
    for key, local_rows in local_tables.items():
        if key in online_tables:
            diffs.extend(compare_rows(key, local_rows, online_tables[key]))
    add_diffs(result, 'HTML', diffs, max_diffs)


# --- XLSX -------------------------------------------------------------------------------------------------------------


def xlsx_sheets(content: bytes) -> dict[str, list[Row]]:
    workbook = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    sheets: dict[str, list[Row]] = {}
    for ws in workbook.worksheets:
        rows = [[norm_text(v) for v in row] for row in ws.iter_rows(values_only=True)]
        for row in rows:
            while row and row[-1] == '':
                row.pop()
        while rows and not rows[-1]:
            rows.pop()
        sheets[ws.title] = rows
    workbook.close()
    return sheets


def compare_sheet(name: str, local_rows: list[Row], online_rows: list[Row]) -> list[str]:
    """Align the rows of two sheets (to survive inserted/missing blocks) and list the differences."""
    diffs: list[str] = []
    local_keys = [tuple(r) for r in local_rows]
    online_keys = [tuple(r) for r in online_rows]
    matcher = difflib.SequenceMatcher(a=local_keys, b=online_keys, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            continue
        pairs = min(i2 - i1, j2 - j1) if tag == 'replace' else 0
        for k in range(pairs):
            li, oi = i1 + k, j1 + k
            if same_row(local_rows[li], online_rows[oi]):
                continue
            for col, a, b in cell_diffs(local_rows[li], online_rows[oi]):
                where = f'{col_letter(col)}{li + 1}' + (f' (online row {oi + 1})' if li != oi else '')
                diffs.append(f'sheet {name!r}, cell {where}: local {a!r} != online {b!r}')
        diffs.extend(f'sheet {name!r}, row {li + 1}: only local {local_rows[li]}' for li in range(i1 + pairs, i2))
        diffs.extend(
            f'sheet {name!r}, online row {oi + 1}: only online {online_rows[oi]}' for oi in range(j1 + pairs, j2)
        )
    return diffs


def compare_xlsx(local: bytes, online: bytes, result: Result, max_diffs: int) -> None:
    try:
        local_sheets, online_sheets = xlsx_sheets(local), xlsx_sheets(online)
    except Exception as e:  # noqa: BLE001 - any parsing problem is reported, not raised
        result.errors.append(f'XLSX: cannot read the file: {e}')
        return
    diffs: list[str] = []
    if list(local_sheets) != list(online_sheets):
        diffs.append(f'sheet names differ: local {list(local_sheets)} != online {list(online_sheets)}')
    # pair sheets by position, so a renamed sheet is still compared
    for (local_name, local_rows), (online_name, online_rows) in zip(
        local_sheets.items(), online_sheets.items(), strict=False
    ):
        name = local_name if local_name == online_name else f'{local_name}|{online_name}'
        diffs.extend(compare_sheet(name, local_rows, online_rows))
    add_diffs(result, 'XLSX', diffs, max_diffs)


def download_link(html: str) -> str | None:
    """Return the href of the page's export ("Download report") link, if any."""
    soup = BeautifulSoup(html, 'html.parser')
    for a in soup.find_all('a', href=True):
        if '/export/' in a['href']:
            return a['href']
    return None


def echo(*parts: object, file: Any = None, flush: bool = False) -> None:
    """Write a line to stdout (or `file`)."""
    stream = file or sys.stdout
    stream.write(' '.join(str(p) for p in parts) + '\n')
    if flush:
        stream.flush()


# --- driver -----------------------------------------------------------------------------------------------------------


def add_diffs(result: Result, kind: str, diffs: list[str], max_diffs: int) -> None:
    shown = diffs if max_diffs <= 0 else diffs[:max_diffs]
    result.diffs.extend(f'{kind}: {d}' for d in shown)
    if len(diffs) > len(shown):
        result.diffs.append(f'{kind}: ... and {len(diffs) - len(shown)} more differences')


def save(save_dir: Path | None, name: str, content: bytes) -> None:
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)
        (save_dir / name).write_bytes(content)


@dataclass
class Options:
    max_diffs: int
    save_dir: Path | None


def compare_report(local: Site, online: Site, report: str, month: str, options: Options) -> Result:
    max_diffs, save_dir = options.max_diffs, options.save_dir
    path = REPORTS[report].format(month=month)
    result = Result(f'{report} {month[:4]}-{month[4:]} ({path})')
    try:
        local_page, online_page = local.get(path), online.get(path)
    except (CompareError, requests.RequestException) as e:
        result.errors.append(str(e))
        return result
    save(save_dir, f'{report}_{month}_local.html', local_page.content)
    save(save_dir, f'{report}_{month}_online.html', online_page.content)
    compare_html(local_page.text, online_page.text, result, max_diffs)

    local_link, online_link = download_link(local_page.text), download_link(online_page.text)
    if not local_link and not online_link:
        return result
    if not (local_link and online_link):
        result.diffs.append(f'download link only {"local" if local_link else "online"}')
        return result
    try:
        local_file, online_file = local.get(local_link), online.get(online_link)
    except (CompareError, requests.RequestException) as e:
        result.errors.append(f'XLSX download: {e}')
        return result
    save(save_dir, f'{report}_{month}_local.xlsx', local_file.content)
    save(save_dir, f'{report}_{month}_online.xlsx', online_file.content)
    result.notes.append('XLSX compared')
    compare_xlsx(local_file.content, online_file.content, result, max_diffs)
    return result


def months_back(count: int, today: datetime.date | None = None) -> list[str]:
    """Return the current month and the `count` previous ones, oldest first, as YYYYMM."""
    first = (today or datetime.date.today()).replace(day=1)
    months = []
    for back in range(count, -1, -1):
        year, month = divmod(first.year * 12 + first.month - 1 - back, 12)
        months.append(f'{year}{month + 1:02d}')
    return months


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument(
        '-m', '--months', type=int, default=1, help='months to go back from the current one (default 1; 0 = current)'
    )
    parser.add_argument(
        '-r',
        '--report',
        action='append',
        choices=sorted(REPORTS),
        help='report to compare (repeatable; default all)',
    )
    parser.add_argument('--local-url', default=LOCAL_URL, help=f'local instance (default {LOCAL_URL})')
    parser.add_argument('--online-url', default=ONLINE_URL, help=f'online instance (default {ONLINE_URL})')
    parser.add_argument(
        '--max-diffs', type=int, default=30, help='differences shown per page/file (default 30; 0 = all)'
    )
    parser.add_argument('--save-dir', type=Path, help='save the downloaded pages and XLSX files here')
    args = parser.parse_args(argv)
    if args.months < 0:
        parser.error('--months must be >= 0')
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    online_user, online_password = os.environ.get('ONLINE_KRM3_USER'), os.environ.get('ONLINE_KRM3_PASSWORD')
    if not online_user or not online_password:
        echo('ONLINE_KRM3_USER and ONLINE_KRM3_PASSWORD must be set', file=sys.stderr)
        return 2
    local_user = os.environ.get('LOCAL_KRM3_USER', online_user)
    local_password = os.environ.get('LOCAL_KRM3_PASSWORD', online_password)

    try:
        local = Site('local', args.local_url, local_user, local_password)
        online = Site('online', args.online_url, online_user, online_password)
    except (CompareError, requests.RequestException) as e:
        echo(f'ERROR: {e}', file=sys.stderr)
        return 2

    reports = args.report or list(REPORTS)
    options = Options(args.max_diffs, args.save_dir)
    results: list[Result] = []
    for month in months_back(args.months):
        for report in reports:
            result = compare_report(local, online, report, month, options)
            results.append(result)
            status = 'OK  ' if result.ok else ('ERR ' if result.errors else 'DIFF')
            notes = f'  [{"; ".join(result.notes)}]' if result.notes else ''
            echo(f'{status} {result.title}{notes}', flush=True)
            for line in result.errors + result.diffs:
                echo(f'       {line}')

    different = [r for r in results if r.diffs]
    failed = [r for r in results if r.errors]
    echo(
        f'\n{len(results)} comparisons: {sum(r.ok for r in results)} identical, '
        f'{len(different)} with differences, {len(failed)} with errors'
    )
    if failed:
        return 2
    return 1 if different else 0


if __name__ == '__main__':
    sys.exit(main())
