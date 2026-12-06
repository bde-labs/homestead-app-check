"""CLI entrypoint and output formatting for homestead-app-check."""
from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TextIO

from .models import CheckReport, InputError
from .validation import fail, load_json_text


def write_text_report(report: CheckReport, stdout: TextIO) -> None:
    for finding in report.findings:
        print(f'{finding.file}:{finding.id} {finding.check_id} {finding.severity}: {finding.message}', file=stdout)
    for app in report.applications:
        prefix = f"SUMMARY {app['file']}:{app['id']} tax_year={app['tax_year']} status={app['status']}"
        if not app['rules_loaded']:
            line = prefix + ' no_rule_loaded=true'
        else:
            line = (
                prefix
                + f" school_exemption={app['school_exemption'] or 'n/a'}"
                + f" school_taxable_value={app['school_taxable_value'] or 'n/a'}"
                + f" last_late_day={app['last_late_day']}"
            )
            if app['form_last_late_day'] != app['last_late_day']:
                line += f" form_last_late_day={app['form_last_late_day']}"
        line += f" errors={app['errors']} warnings={app['warnings']} infos={app['infos']}"
        if app['rules_loaded'] and app['school_exemption'] is not None:
            line += ' (local option exemptions 11.13(d),(n) out of scope)'
        print(line, file=stdout)


def run_cli(
    check_fn: Callable[[list[tuple[str, Any]]], CheckReport],
    argv: Sequence[str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    try:
        if args.count('--json') > 1 or any(x.startswith('-') and x != '--json' for x in args):
            fail('invalid option')
        json_output = '--json' in args
        files = [x for x in args if x != '--json']
        if not files:
            fail('missing FILE')
        documents: list[tuple[str, Any]] = []
        for filename in files:
            try:
                raw = Path(filename).read_text(encoding='utf-8')
                doc = load_json_text(raw)
            except (OSError, UnicodeError, InputError) as exc:
                raise InputError(f'{filename}: {exc}') from exc
            documents.append((filename, doc))
        report = check_fn(documents)
    except InputError as exc:
        print('error: ' + str(exc).replace('\n', ' '), file=err)
        return 2
    if json_output:
        print(json.dumps(report.as_dict()), file=out)
    else:
        write_text_report(report, out)
    return 1 if report.summary['errors'] else 0
