import io
import json
import tempfile
import unittest
from pathlib import Path

from homestead_app_check import check_documents, main


class FollowupChecks(unittest.TestCase):
    def setUp(self):
        self.a = json.loads(Path('samples/valid.json').read_text())['applications'][0]

    def findings(self, check, severity):
        report = check_documents([('test', {'applications': [self.a]})])
        return [f.message for f in report.findings if f.check_id == check and f.severity == severity]

    # Anniversary deadline covers age65 combined with disabled.
    def test_age65_and_disabled_use_qualification_anniversary(self):
        self.a.update(tax_year=2026, exemptions=['age65', 'disabled'], declared_late=False, filed='2026-08-15')
        self.a['owners'][0]['birth_date'] = '1961-07-15'
        self.assertEqual(self.findings('deadline', 'error'), [])
        self.a['filed'] = '2027-07-15'
        self.assertEqual(self.findings('deadline', 'error'), [])
        self.a['filed'] = '2027-07-16'
        self.assertEqual(self.findings('deadline', 'error'), ['late filing is not declared'])
        self.a['declared_late'] = True
        self.assertEqual(self.findings('deadline', 'error'), [])

    def test_age65_with_general_keeps_may_1_deadline(self):
        self.a.update(tax_year=2026, exemptions=['general', 'age65'], declared_late=False, filed='2026-08-15')
        self.a['owners'][0]['birth_date'] = '1961-07-15'
        self.assertEqual(self.findings('deadline', 'error'), ['late filing is not declared'])

    def test_disabled_alone_keeps_may_1_deadline(self):
        self.a.update(tax_year=2026, exemptions=['disabled'], declared_late=False, filed='2026-08-15')
        self.a['owners'][0]['birth_date'] = '1961-07-15'
        self.assertEqual(self.findings('deadline', 'error'), ['late filing is not declared'])

    # Address matching needs a supplied license or ID.
    def test_ssn_only_owner_skips_license_address_match(self):
        self.a['owners'][0]['id_doc'] = 'ssn'
        self.a['property']['license_address_matches'] = False
        self.assertEqual(self.findings('fields', 'error'), [])

    def test_license_with_ssn_co_owner_still_matches_address(self):
        self.a['owners'][0].update(pct=50)
        self.a['owners'].append({'ref': 'owner-02', 'id_doc': 'ssn', 'pct': 50, 'birth_date': '1980-01-01'})
        self.a['property']['license_address_matches'] = False
        self.assertEqual(self.findings('fields', 'error'), ['license address does not match and no waiver is given'])

    # Birth years that overflow the 65-year qualification date.
    def test_far_future_birth_year_does_not_crash(self):
        self.a.update(tax_year=2026, exemptions=['age65'], declared_late=False, filed='2026-04-15')
        for birth in ('9935-01-01', '9999-12-31', '9936-02-29'):
            with self.subTest(birth=birth):
                self.a['owners'][0]['birth_date'] = birth
                self.assertEqual(self.findings('amount', 'error'), ['no owner turns 65 in tax year 2026'])
                self.assertEqual(self.findings('deadline', 'error'), [])

    def test_far_future_birth_year_cli_reports_not_traceback(self):
        self.a.update(tax_year=2026, exemptions=['age65'], declared_late=False, filed='2026-04-15')
        self.a['owners'][0]['birth_date'] = '9999-01-01'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x.json'
            path.write_text(json.dumps({'applications': [self.a]}))
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main([str(path)], out, err), 1)
            self.assertEqual(err.getvalue(), '')
            self.assertIn('no owner turns 65 in tax year 2026', out.getvalue())

    def test_leap_day_birth_still_qualifies_on_february_28(self):
        self.a.update(tax_year=2025, exemptions=['age65'], declared_late=False, filed='2026-02-28')
        self.a['owners'][0]['birth_date'] = '1960-02-29'
        self.assertEqual(self.findings('deadline', 'error'), [])
        self.a['filed'] = '2026-03-01'
        self.assertEqual(self.findings('deadline', 'error'), ['late filing is not declared'])


if __name__ == '__main__':
    unittest.main()
