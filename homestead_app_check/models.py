"""Data models and rule loading for homestead application checks."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

EXEMPTIONS: set[str] = {
    'general',
    'disabled',
    'age65',
    'dv100',
    'dv_donated',
    'surviving_spouse_age65',
    'surviving_spouse_dv',
    'surviving_spouse_military',
    'surviving_spouse_first_responder',
}
SPOUSES: set[str] = {x for x in EXEMPTIONS if x.startswith('surviving_spouse_')}
DOCS: set[str] = {
    'affidavit',
    'death_certificate',
    'utility_bill',
    'court_cite',
    'heir_affidavits',
    'mh_ownership_proof',
}
APP_KEYS: set[str] = {
    'id',
    'tax_year',
    'filed',
    'declared_late',
    'exemptions',
    'appraised_value',
    'owners',
    'property',
    'docs',
    'affirmation_signed',
    'stated',
}
PROP_KEYS: set[str] = {
    'acquired',
    'occupied_since',
    'acres',
    'income_pct',
    'on_deed',
    'heir_property',
    'other_heirs_occupy',
    'manufactured',
    'license_address_matches',
    'address_waiver',
}
IDENT: str = r'[A-Za-z0-9._-]{1,64}'


class InputError(ValueError):
    """Raised when CLI arguments or JSON inputs fail validation."""


@dataclass
class Finding:
    file: str
    id: str
    check_id: str
    severity: str
    message: str


@dataclass
class CheckReport:
    rules_sources: dict[str, str]
    findings: list[Finding]
    applications: list[dict[str, Any]]
    summary: dict[str, int]

    def as_dict(self) -> dict[str, Any]:
        return {
            'rules_sources': self.rules_sources,
            'findings': [asdict(f) for f in self.findings],
            'applications': self.applications,
            'summary': self.summary,
        }


def load_rules(path: str | Path | None = None) -> dict[str, Any]:
    rules_path = Path(path) if path is not None else Path(__file__).resolve().parent / 'RULES.json'
    return json.loads(rules_path.read_text(encoding='utf-8'))
