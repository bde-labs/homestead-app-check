"""Offline checks for synthetic residence homestead applications."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, TextIO

from .checker import check_validated_documents
from .cli import run_cli
from .models import CheckReport, Finding, InputError, load_rules
from .validation import load_json_text, money, validate

__all__ = [
    'CheckReport',
    'Finding',
    'InputError',
    'check_documents',
    'load_rules',
    'main',
    'money',
    'parse_and_check_text',
    'validate',
]


def check_documents(
    documents: Iterable[tuple[str, Any]],
    rules_data: dict[str, Any] | None = None,
) -> CheckReport:
    resolved_rules = rules_data if rules_data is not None else load_rules()
    return check_validated_documents(documents, resolved_rules)


def parse_and_check_text(
    source_name: str,
    raw_json: str,
    rules_data: dict[str, Any] | None = None,
) -> CheckReport:
    document = load_json_text(raw_json)
    return check_documents([(source_name, document)], rules_data)


def main(
    argv: Sequence[str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    return run_cli(check_documents, argv=argv, stdout=stdout, stderr=stderr)
