"""Strict JSON parsing, schema validation, and formatting helpers."""
from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable
from datetime import date
from decimal import Decimal
from typing import Any, NoReturn

from .models import APP_KEYS, DOCS, EXEMPTIONS, IDENT, PROP_KEYS, InputError


def fail(message: str) -> NoReturn:
    raise InputError(message)


def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            fail('duplicate JSON key: ' + key)
        result[key] = value
    return result


def bad_number(value: str) -> NoReturn:
    fail('JSON floats and non-finite numbers are not allowed')


def json_integer(value: str) -> int:
    """Parse integers in small chunks without changing the interpreter limit."""
    negative = value.startswith('-')
    digits = value[1:] if negative else value
    result = 0
    for start in range(0, len(digits), 9):
        chunk = digits[start:start + 9]
        result = result * (10 ** len(chunk)) + int(chunk)
    return -result if negative else result


def check_json_depth(text: str, max_depth: int = 64) -> None:
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in '{[':
            depth += 1
            if depth > max_depth:
                fail('JSON nesting too deep')
        elif ch in '}]':
            depth -= 1


def load_json_text(raw_json: str) -> Any:
    check_json_depth(raw_json)
    try:
        return json.loads(
            raw_json,
            object_pairs_hook=pairs,
            parse_int=json_integer,
            parse_float=bad_number,
            parse_constant=bad_number,
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise InputError(str(exc)) from exc


def keys(obj: Any, required: Collection[str], optional: Collection[str] = ()) -> None:
    if (
        not isinstance(obj, dict)
        or not set(required) <= obj.keys()
        or not obj.keys() <= set(required) | set(optional)
    ):
        fail('invalid object keys')


def match(value: Any, pattern: str) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII) is not None


def day(value: Any) -> date:
    if not match(value, r'[0-9]{4}-[0-9]{2}-[0-9]{2}'):
        fail('invalid date')
    try:
        return date(int(value[:4]), int(value[5:7]), int(value[8:]))
    except ValueError:
        fail('invalid date')


def number(value: Any, places: int, integer: bool = False, maximum: int | Decimal | None = None) -> Decimal:
    if integer and type(value) is int:
        value = str(Decimal(value))
    if not match(value, r'[0-9]+(?:\.[0-9]{1,' + str(places) + r'})?'):
        fail('invalid decimal value')
    result = Decimal(value)
    if maximum is not None and result > maximum:
        fail('decimal value out of range')
    return result


def choices(value: Any, allowed: Collection[str]) -> None:
    if (
        not isinstance(value, list)
        or any(not isinstance(x, str) or x not in allowed for x in value)
        or len(set(value)) != len(value)
    ):
        fail('invalid list of choices')


def money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == value.to_integral_value():
        return format(value.quantize(Decimal('1')), 'f')
    return format(value.quantize(Decimal('.01')), 'f')


def max_decimal_width(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    if isinstance(value, dict):
        return max((max_decimal_width(v) for v in value.values()), default=0)
    if isinstance(value, list):
        return max((max_decimal_width(v) for v in value), default=0)
    return len(str(Decimal(value))) if type(value) is int else 0


def validate(document: Any) -> list[dict[str, Any]]:
    keys(document, {'applications'})
    apps = document['applications']
    if not isinstance(apps, list):
        fail('applications must be a list')
    ids: set[str] = set()
    for a in apps:
        keys(a, APP_KEYS)
        if not match(a['id'], IDENT) or a['id'] in ids:
            fail('invalid or duplicate application id')
        ids.add(a['id'])
        if type(a['tax_year']) is not int or not 1900 <= a['tax_year'] <= 9990:
            fail('invalid tax year')
        day(a['filed'])
        for k in ('declared_late', 'affirmation_signed'):
            if type(a[k]) is not bool:
                fail('invalid boolean')
        choices(a['exemptions'], EXEMPTIONS)
        choices(a['docs'], DOCS)
        number(a['appraised_value'], 2)
        if not isinstance(a['owners'], list) or not a['owners']:
            fail('owners must be non-empty')
        refs: set[str] = set()
        for o in a['owners']:
            keys(o, {'ref', 'id_doc', 'pct'}, {'birth_date'})
            if not match(o['ref'], IDENT) or o['ref'] in refs:
                fail('invalid or duplicate owner ref')
            refs.add(o['ref'])
            if o.get('birth_date') is not None:
                day(o['birth_date'])
            if o['id_doc'] not in ('dl', 'ssn', 'waived_facility', 'waived_acp', 'none'):
                fail('invalid id_doc')
            number(o['pct'], 4, True, 100)
        p = a['property']
        keys(p, PROP_KEYS)
        day(p['acquired'])
        day(p['occupied_since'])
        number(p['acres'], 4, True)
        number(p['income_pct'], 4, True, 100)
        for k in ('on_deed', 'heir_property', 'other_heirs_occupy', 'manufactured', 'license_address_matches'):
            if type(p[k]) is not bool:
                fail('invalid property boolean')
        if p['address_waiver'] not in (None, 'active_duty', 'license_521_121'):
            fail('invalid address waiver')
        s = a['stated']
        keys(s, set(), {'school_exemption', 'school_taxable_value', 'last_late_day'})
        for k in ('school_exemption', 'school_taxable_value'):
            if s.get(k) is not None:
                number(s[k], 2)
        if s.get('last_late_day') is not None:
            day(s['last_late_day'])
    return apps


def validate_documents(documents: Iterable[tuple[str, Any]]) -> list[tuple[str, Any]]:
    materialized = list(documents)
    for _, document in materialized:
        validate(document)
    return materialized
