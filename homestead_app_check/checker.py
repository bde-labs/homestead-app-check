"""Rule checks for synthetic Texas Form 50-114 residence homestead applications."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Any

from .models import SPOUSES, CheckReport, Finding
from .validation import day, max_decimal_width, money, number, validate, validate_documents

AddFinding = Callable[[str, str, str], None]


def _rule_active(rules: dict[str, Any], name: str, year: int) -> bool:
    rule = rules[name]
    return rule['valid_from'] <= year and (rule['valid_to'] is None or year <= rule['valid_to'])


def _check_amounts(
    app: dict[str, Any],
    year: int,
    rules: dict[str, Any],
    add: AddFinding,
) -> tuple[Decimal | None, Decimal | None]:
    ex: list[str] = app['exemptions']
    stated: dict[str, Any] = app['stated']
    if not (_rule_active(rules, 'school_general', year) and _rule_active(rules, 'school_elderly_disabled', year)):
        add('amount', 'info', f'no rule loaded for tax year {year} school exemption amounts (loaded from 2025)')
        return None, None
    elderly = _rule_active(rules, 'age_rule', year) and any(
        o.get('birth_date') is not None and day(o['birth_date']).year <= year - 65
        for o in app['owners']
    )
    if _rule_active(rules, 'age_rule', year) and 'age65' in ex and not elderly:
        add('amount', 'error', f'no owner turns 65 in tax year {year}')
    school = (
        (Decimal(rules['school_general']['value']) if 'general' in ex else Decimal(0))
        + (Decimal(rules['school_elderly_disabled']['value']) if 'disabled' in ex or elderly else Decimal(0))
    )
    appraised = Decimal(app['appraised_value'])
    income_pct = number(app['property']['income_pct'], 4, True)
    income_share = (appraised * income_pct / Decimal(100)).quantize(Decimal('.01'))
    homestead_share = appraised - income_share
    taxable = max(Decimal(0), homestead_share - school) + income_share
    note = 'local option exemptions 11.13(d), (n) out of scope'
    if set(ex) & (SPOUSES | {'dv100', 'dv_donated'}):
        add('amount', 'info', 'non-11.13(b)/(c) and ' + note)
    for key, actual in (('school_exemption', school), ('school_taxable_value', taxable)):
        if stated.get(key) is not None and Decimal(stated[key]) != actual:
            add('amount', 'error', f'stated {key} {money(Decimal(stated[key]))} differs from {money(actual)} ({note})')
    return school, taxable


FIVE_YEAR_EXEMPTIONS: set[str] = {'dv100', 'dv_donated'}
# Only a driver's license or personal ID certificate carries an address to
# match. SSN-only, waived and missing identification have nothing to compare.
ADDRESS_ID_DOCS: set[str] = {'dl'}
# Exemptions whose filing deadline is the first anniversary of qualification.
ANNIVERSARY_EXEMPTIONS: set[str] = {'age65', 'disabled'}


def _add_years(d: date, years: int) -> date | None:
    """Return the same month and day ``years`` later, or None past date.max."""
    if d.year + years > date.max.year:
        return None
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return date(d.year + years, 2, 28)


def _age65_anniversary_deadline(app: dict[str, Any], year: int) -> date | None:
    ex = set(app['exemptions'])
    if 'age65' not in ex or not ex <= ANNIVERSARY_EXEMPTIONS:
        return None
    qual_dates = [
        q
        for o in app['owners']
        if o.get('birth_date') is not None
        # A birth year above 9934 cannot reach 65 in any valid tax year.
        and (q := _add_years(day(o['birth_date']), 65)) is not None
    ]
    if not qual_dates:
        return None
    earliest = min(qual_dates)
    if earliest.year == year:
        return _add_years(earliest, 1)
    return None


def _check_deadlines(
    app: dict[str, Any],
    year: int,
    rules: dict[str, Any],
    add: AddFinding,
) -> tuple[date | None, date | None, date | None]:
    ex: list[str] = app['exemptions']
    stated: dict[str, Any] = app['stated']
    dv_claims = [x for x in ex if x in FIVE_YEAR_EXEMPTIONS]
    non_dv_claims = [x for x in ex if x not in FIVE_YEAR_EXEMPTIONS]
    has_dv = bool(dv_claims)
    has_non_dv = bool(non_dv_claims) or not ex
    delinquency: date | None = None
    last_std: date | None = None
    last_dv: date | None = None
    if _rule_active(rules, 'delinquency', year):
        d = rules['delinquency']
        delinquency = date(year + d['year_offset'], d['month'], d['day'])
        if has_non_dv and _rule_active(rules, 'late_years', year):
            last_std = date(delinquency.year + rules['late_years']['value'], d['month'], d['day'])
        if has_dv and _rule_active(rules, 'late_years_dv', year):
            last_dv = date(delinquency.year + rules['late_years_dv']['value'], d['month'], d['day'])
    active_deadlines = [dt for dt in (last_std, last_dv) if dt is not None]
    last: date | None = min(active_deadlines) if active_deadlines else None
    spouse_only = bool(non_dv_claims) and all(x in SPOUSES for x in non_dv_claims)
    filed = day(app['filed'])
    may1: date | None = None
    if _rule_active(rules, 'deadline', year):
        deadline = rules['deadline']
        may1 = date(year, deadline['month'], deadline['day'])
    form: date | None = None
    if has_non_dv and not spouse_only:
        if last_std is not None and may1 is not None:
            form = date(year + 2, may1.month, may1.day) - timedelta(days=1)
    elif last is not None:
        form = last
    if filed < date(year, 1, 1):
        add('deadline', 'warning', 'filed before tax year')
    anniv = _age65_anniversary_deadline(app, year) if may1 is not None else None
    is_late = False
    if anniv is not None:
        is_late = filed > anniv
        if is_late and not app['declared_late']:
            add('deadline', 'error', 'late filing is not declared')
        if not is_late and app['declared_late']:
            add('deadline', 'warning', 'filing declared late before deadline')
    elif may1 is not None:
        is_late = filed >= may1
        if is_late and not app['declared_late']:
            add('deadline', 'error', 'late filing is not declared')
        if not is_late and app['declared_late']:
            add('deadline', 'warning', 'filing declared late before deadline')
    if has_dv and has_non_dv:
        if last_std is not None and filed > last_std:
            add('deadline', 'error', f'filed after last_late_day {last_std} for non-veteran exemptions')
        if last_dv is not None and filed > last_dv:
            add('deadline', 'error', f'filed after last_late_day {last_dv} for veteran exemptions')
    elif last is not None and filed > last:
        add('deadline', 'error', f'filed after last_late_day {last}')
    if last is not None and stated.get('last_late_day') is not None and day(stated['last_late_day']) != last:
        add('deadline', 'error', f'stated last_late_day differs from {last}')
    if (
        may1 is not None
        and last_std is not None
        and form is not None
        and (is_late or app['declared_late'])
        and form != last_std
    ):
        add(
            'deadline',
            'info',
            f'statute last_late_day is {last_std} (Tax Code 11.431(a), 31.02(a)); Form 50-114 wording (two years after filing deadline) gives {form}',
        )
    return delinquency, last, form


def _check_fields_and_stacking(
    app: dict[str, Any],
    year: int,
    rules: dict[str, Any],
    counts: Counter[tuple[int, str]],
    add: AddFinding,
) -> None:
    ex: list[str] = app['exemptions']
    prop: dict[str, Any] = app['property']
    if sum((number(o['pct'], 4, True) for o in app['owners']), Decimal(0)) != 100:
        add('fields', 'error', 'owner shares do not total 100%')
    for o in app['owners']:
        if o['id_doc'] == 'none':
            add('fields', 'error', f"owner {o['ref']} is missing identification")
        if o.get('birth_date') is None:
            add('fields', 'warning', f"owner {o['ref']} is missing birth_date; only the 65-or-older exemption is lost (Tax Code 11.43(l))")
    license_supplied = any(o['id_doc'] in ADDRESS_ID_DOCS for o in app['owners'])
    if license_supplied and not prop['license_address_matches'] and prop['address_waiver'] is None:
        add('fields', 'error', 'license address does not match and no waiver is given')
    if not prop['on_deed'] and 'affidavit' not in app['docs']:
        add('fields', 'error', 'owner not on deed requires affidavit')
    if prop['heir_property']:
        for doc in ('death_certificate', 'utility_bill'):
            if doc not in app['docs']:
                add('fields', 'error', f'heir property requires {doc}')
    if prop['other_heirs_occupy'] and 'heir_affidavits' not in app['docs']:
        add('fields', 'error', 'other heirs require heir_affidavits')
    if prop['manufactured'] and not set(app['docs']) & {'mh_ownership_proof', 'affidavit'}:
        add('fields', 'error', 'manufactured home requires ownership proof or affidavit')
    if _rule_active(rules, 'max_acres', year) and number(prop['acres'], 4, True) > Decimal(rules['max_acres']['value']):
        add('fields', 'warning', f"property.acres {number(prop['acres'], 4, True)} exceeds 20; exemption stops at 20 acres (Tax Code 11.13(j))")
    if number(prop['income_pct'], 4, True) > 0:
        add('fields', 'warning', f"property.income_pct is {prop['income_pct']}%; exemption does not apply to the income-producing portion (Tax Code 11.13(k))")
    if not app['affirmation_signed']:
        add('fields', 'error', 'affirmation is not signed')
    for o in app['owners']:
        if counts[(year, o['ref'])] > 1:
            add('stacking', 'error', f"owner {o['ref']} appears in multiple applications for tax year {year}")
    if 'surviving_spouse_age65' in ex and 'age65' in ex:
        add('stacking', 'error', 'surviving_spouse_age65 and age65 cannot be combined (Tax Code 11.13(r))')
    if 'disabled' in ex and 'age65' in ex:
        add('stacking', 'info', 'both disabled and age65 claimed; one 60,000 school exemption applies (a different taxing unit may allow both local exemptions) (Tax Code 11.13(h))')


def check_validated_documents(
    documents: Iterable[tuple[str, Any]],
    rules_data: dict[str, Any],
) -> CheckReport:
    materialized = validate_documents(documents)
    with localcontext() as context:
        context.prec = max(28, max((max_decimal_width(doc) for _, doc in materialized), default=0) + 20)
        return _evaluate_documents(materialized, rules_data)


def _evaluate_documents(
    documents: list[tuple[str, Any]],
    rules_data: dict[str, Any],
) -> CheckReport:
    rules: dict[str, Any] = rules_data['rules']
    entries: list[tuple[str, dict[str, Any]]] = []
    for filename, doc in documents:
        for app in validate(doc):
            entries.append((str(filename), app))
    counts: Counter[tuple[int, str]] = Counter(
        (a['tax_year'], o['ref'])
        for _, a in entries
        if any(_rule_active(rules, k, a['tax_year']) for k in rules)
        for o in a['owners']
    )
    findings: list[Finding] = []
    results: list[dict[str, Any]] = []
    for filename, app in entries:
        year: int = app['tax_year']
        current: list[Finding] = []

        def add(check: str, severity: str, message: str) -> None:
            current.append(Finding(filename, app['id'], check, severity, message))

        loaded = any(_rule_active(rules, k, year) for k in rules)
        school: Decimal | None = None
        taxable: Decimal | None = None
        delinquency: date | None = None
        last: date | None = None
        form: date | None = None
        if not loaded:
            add('rules', 'info', f'no rule loaded for tax year {year}')
        else:
            school, taxable = _check_amounts(app, year, rules, add)
            delinquency, last, form = _check_deadlines(app, year, rules, add)
            _check_fields_and_stacking(app, year, rules, counts, add)
        findings.extend(current)
        totals = Counter(f.severity for f in current)
        results.append(
            {
                'file': filename,
                'id': app['id'],
                'tax_year': year,
                'status': 'error' if totals['error'] else 'ok',
                'rules_loaded': loaded,
                'school_exemption': money(school),
                'school_taxable_value': money(taxable),
                'delinquency_date': str(delinquency) if delinquency else None,
                'last_late_day': str(last) if last else None,
                'form_last_late_day': str(form) if form else None,
                'errors': totals['error'],
                'warnings': totals['warning'],
                'infos': totals['info'],
            }
        )
    summary = {
        'applications': len(results),
        **{k: sum(a[k] for a in results) for k in ('errors', 'warnings', 'infos')},
    }
    return CheckReport({k: v['source'] for k, v in rules.items()}, findings, results, summary)
