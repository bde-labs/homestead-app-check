# homestead-app-check

Check synthetic Texas homestead exemption applications for rule and data errors.

[![Checks](https://github.com/bde-labs/homestead-app-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/homestead-app-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen) ![License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

From a checkout containing the synthetic sample:

```sh
uvx --from git+https://github.com/bde-labs/homestead-app-check homestead-app-check samples/valid.json
pipx install git+https://github.com/bde-labs/homestead-app-check
homestead-app-check samples/valid.json
python3 -B -m homestead_app_check samples/valid.json
```

Example output (first line):

```text
samples/valid.json:valid-age65-disabled-2026 stacking info: both disabled and age65 claimed; one 60,000 school exemption applies (a different taxing unit may allow both local exemptions) (Tax Code 11.13(h))
```

This is an engineering demo using made-up data. It is not legal or tax advice. It does not decide eligibility. The chief appraiser decides eligibility.

Run from this directory with Python 3:

```
python3 -B -m homestead_app_check [--json] FILE...
```

Inputs are JSON objects containing an `applications` list. See `samples/` for the schema and synthetic examples. The exit code is 0 for valid inputs without errors, 1 for findings with errors, and 2 for invalid input or command errors. Files are checked together for duplicate owners. Amounts cover school exemptions under 11.13(b) and (c); local options and other exemptions are out of scope.

`RULES.json` records the rule values, effective years, and citations. Form 50-114 (Rev. 02-26) describes late filing as up to two years after the filing deadline. Tax Code 11.431(a) instead measures from the delinquency date under 31.02(a). This checker uses the statute date where the form differs, treating the resulting February 1 (`YYYY-02-01`) as inclusive. The form's General Instructions also cite nonexistent section 11.142; manufactured homes are addressed by 11.432.

Rule notes:

- The age 65 deadline is the first anniversary of the qualification date (the 65th birthday; a February 29 birthday qualifies on February 28). It applies when `age65` is claimed alone or together with `disabled`, because only one 11.13(c) school exemption applies to that pair. Any other claim, such as `general`, keeps the May 1 deadline.
- Birth years above 9934 cannot reach age 65 in a valid tax year (at most 9990). They give no qualification date instead of a date overflow.
- `license_address_matches` is checked only when an owner supplied a driver's license or personal ID (`id_doc: "dl"`). SSN-only, waived and missing identification have no license address to compare.

## Contributing

Report issues at https://github.com/bde-labs/homestead-app-check/issues and discuss ideas at https://github.com/bde-labs/homestead-app-check/discussions.
