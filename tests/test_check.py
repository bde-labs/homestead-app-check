import copy
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from homestead_app_check import InputError, check_documents, load_rules, main, parse_and_check_text


class Checks(unittest.TestCase):
    def setUp(self):
        self.a = json.loads(Path('samples/valid.json').read_text())['applications'][0]

    def report(self, *apps):
        return check_documents([('test', {'applications': list(apps)})])

    def findings(self, a, check, severity):
        return [f for f in self.report(a).findings if f.check_id == check and f.severity == severity]

    def test_large_integer_acres(self):
        digits = '9' * 5000
        raw = json.dumps({'applications': [self.a]}).replace('"acres": 1', '"acres": ' + digits)
        report = parse_and_check_text('large.json', raw)
        self.assertEqual(report.summary['errors'], 0)
        self.assertEqual(report.summary['warnings'], 1)
        self.assertIn('property.acres ' + digits, report.findings[0].message)
        rules = load_rules()
        with patch.object(Path, 'read_text', return_value=raw), patch('homestead_app_check.load_rules', return_value=rules):
            for args in (['large.json'], ['--json', 'large.json']):
                out, err = io.StringIO(), io.StringIO()
                self.assertEqual(main(args, out, err), 0)
                self.assertIn(digits, out.getvalue())
                self.assertEqual(err.getvalue(), '')

    def test_deep_invalid_input_fails_closed(self):
        nested = '{}'
        for _ in range(400):
            nested = '{"extra":' + nested + '}'
        raw = '{"applications":[],"extra":' + nested + '}'
        with self.assertRaises(InputError):
            parse_and_check_text('deep', raw)
        with patch.object(Path, 'read_text', return_value=raw):
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main(['deep.json'], out, err), 2)
            self.assertEqual(out.getvalue(), '')
            self.assertEqual(len(err.getvalue().splitlines()), 1)

    def test_individual_rule_validity(self):
        self.a.update(filed='2035-05-01', declared_late=True,
                      stated={'last_late_day': '2020-01-01'})
        self.a['property']['acres'] = 25
        self.a['owners'][0]['birth_date'] = '1960-01-01'
        self.a['exemptions'].append('age65')
        def run(expired):
            rules = load_rules()
            for name in expired:
                rules['rules'][name]['valid_to'] = 2025
            return check_documents([('x', {'applications': [self.a]})], rules)
        for name in ('delinquency', 'late_years'):
            r = run([name])
            self.assertIsNone(r.applications[0]['last_late_day'])
            self.assertFalse(any(f.check_id == 'deadline' and f.severity == 'error' for f in r.findings))
        r = run(['deadline'])
        self.assertEqual(r.applications[0]['last_late_day'], '2029-02-01')
        self.assertIsNone(r.applications[0]['form_last_late_day'])
        r = run(['max_acres', 'age_rule'])
        self.assertEqual(r.applications[0]['school_exemption'], '140000')
        self.assertFalse(any('acres' in f.message for f in r.findings))
        self.a['exemptions'] = ['dv100']
        r = run(['late_years_dv'])
        self.assertIsNone(r.applications[0]['last_late_day'])
        self.assertFalse(any(f.check_id == 'deadline' and f.severity == 'error' for f in r.findings))
        r = run(['school_general'])
        self.assertIsNone(r.applications[0]['school_exemption'])

    def test_rules_json_metadata_and_no_11_142_source(self):
        data = load_rules()
        self.assertEqual(set(data['rules']), {'school_general','school_elderly_disabled','delinquency','late_years','late_years_dv','deadline','max_acres','age_rule'})
        for rule in data['rules'].values():
            self.assertTrue({'source','valid_from','valid_to'} <= rule.keys())
            self.assertNotIn('11.142', rule['source'])
        self.assertIn('11.142', str(data['form_notes'])); self.assertIn('11.431', str(data['form_notes']))

    def test_amount_general_2026_comptroller_example(self):
        a = self.report(self.a).applications[0]
        self.assertEqual((a['school_exemption'],a['school_taxable_value'],a['errors']), ('140000','160000',0))

    def test_amount_age65_owner_2026(self):
        self.a['owners'][0]['birth_date']='1960-07-01'
        a=self.report(self.a).applications[0]
        self.assertEqual((a['school_exemption'],a['school_taxable_value'],a['errors']), ('200000','100000',0))

    def test_amount_taxable_floor_at_zero(self):
        self.a['owners'][0]['birth_date']='1960-01-01'; self.a['appraised_value']='150000'
        a=self.report(self.a).applications[0]; self.assertEqual((a['school_exemption'],a['school_taxable_value']),('200000','0'))

    def test_amount_income_producing_share_remains_taxable(self):
        self.a['appraised_value'] = '100000'
        self.a['property']['income_pct'] = 50
        self.a['stated'] = {'school_taxable_value': '0'}
        r = self.report(self.a)
        self.assertEqual(r.applications[0]['school_taxable_value'], '50000')
        self.assertTrue(any(f.check_id == 'amount' and f.severity == 'error' and '50000' in f.message for f in r.findings))
        self.a['stated'] = {'school_taxable_value': '50000'}
        self.assertEqual(self.report(self.a).summary['errors'], 0)

    def test_deadline_mixed_veteran_and_general_windows(self):
        self.a.update(tax_year=2024, exemptions=['general', 'dv100'], declared_late=True, filed='2027-02-01')
        r = self.report(self.a)
        self.assertEqual(r.applications[0]['last_late_day'], '2027-02-01')
        self.assertEqual(self.findings(self.a, 'deadline', 'error'), [])
        self.a['filed'] = '2030-02-01'
        errs = self.findings(self.a, 'deadline', 'error')
        self.assertEqual(len(errs), 1)
        self.assertIn('2027-02-01', errs[0].message)
        self.a['filed'] = '2030-02-02'
        errs = self.findings(self.a, 'deadline', 'error')
        self.assertEqual(len(errs), 2)
        self.assertTrue(any('2027-02-01' in e.message for e in errs))
        self.assertTrue(any('2030-02-01' in e.message for e in errs))

    def test_amount_disabled_and_age65_single_60k(self):
        self.a['owners'][0]['birth_date']='1960-01-01'; self.a['exemptions'] += ['age65','disabled']
        self.assertEqual(self.report(self.a).applications[0]['school_exemption'],'200000'); self.assertEqual(len(self.findings(self.a,'stacking','info')),1)

    def test_amount_stated_mismatch_errors(self):
        self.a['stated']={'school_exemption':'100000.00','school_taxable_value':'1.5'}
        f=self.findings(self.a,'amount','error'); self.assertEqual(len(f),2); self.assertTrue(all('11.13(d)' in x.message for x in f))
        self.assertIn('stated school_exemption 100000 differs from 140000', f[0].message)
        self.assertIn('stated school_taxable_value 1.50 differs from 160000', f[1].message)

    def test_amount_age65_birth_year_boundaries(self):
        self.a['exemptions'].append('age65')
        for birth,year,amount,errors in [('1961-12-31',2026,'200000',0),('1962-01-01',2026,'140000',1),('1962-01-01',2027,'200000',0)]:
            self.a['owners'][0]['birth_date']=birth; self.a['tax_year']=year; self.a['filed']=f'{year}-04-01'
            result=self.report(self.a).applications[0]; self.assertEqual((result['school_exemption'],result['errors']),(amount,errors))

    def test_tax_year_pre_2024_no_rule_loaded(self):
        self.a.update(tax_year=2023,filed='2023-04-01',affirmation_signed=False)
        other=copy.deepcopy(self.a); other['id']='second'
        r=self.report(self.a,other); self.assertEqual(len(r.findings),2); self.assertTrue(all(f.check_id=='rules' and f.severity=='info' for f in r.findings))

    def test_tax_year_2024_skips_amount_runs_other_checks(self):
        self.a.update(tax_year=2024,filed='2024-05-01',affirmation_signed=False,stated={'school_exemption':'1'})
        b=copy.deepcopy(self.a); b['id']='second'
        r=self.report(self.a,b); self.assertIsNone(r.applications[0]['school_exemption']); self.assertEqual({f.check_id for f in r.findings},{'amount','deadline','fields','stacking'})

    def test_deadline_2025_on_time_and_may1_late(self):
        self.a.update(tax_year=2025,filed='2025-04-30'); self.assertEqual(self.report(self.a).summary['errors'],0)
        self.a['filed']='2025-05-01'; self.assertEqual(len(self.findings(self.a,'deadline','error')),1)
        self.a['declared_late']=True; r=self.report(self.a); self.assertEqual(r.applications[0]['last_late_day'],'2028-02-01'); self.assertIn('2027-04-30',self.findings(self.a,'deadline','info')[0].message)
        self.a.update(filed='2024-12-31',declared_late=False); self.assertTrue(self.findings(self.a,'deadline','warning'))
        self.a.update(filed='2025-04-15',declared_late=True); self.assertTrue(self.findings(self.a,'deadline','warning'))

    def test_deadline_2024_late_window_statute_vs_form(self):
        self.a.update(tax_year=2024,filed='2026-06-01',declared_late=True)
        self.assertIn('2026-04-30',self.findings(self.a,'deadline','info')[0].message)
        self.a['filed']='2027-02-01'; self.assertFalse(self.findings(self.a,'deadline','error'))
        self.a['filed']='2027-02-02'; self.assertTrue(self.findings(self.a,'deadline','error'))
        self.a['stated']={'last_late_day':'2026-04-30'}; self.assertEqual(len(self.findings(self.a,'deadline','error')),2)

    def test_deadline_veteran_5yr_vs_surviving_spouse_2yr(self):
        self.a.update(tax_year=2024,declared_late=True)
        for ex,good,bad in [
            ('dv100','2030-02-01','2030-02-02'),
            ('dv_donated','2030-02-01','2030-02-02'),
            ('surviving_spouse_dv','2027-02-01','2027-02-02'),
            ('surviving_spouse_military','2027-02-01','2027-02-02'),
            ('surviving_spouse_first_responder','2027-02-01','2027-02-02'),
            ('surviving_spouse_age65','2027-02-01','2027-02-02'),
        ]:
            self.a.update(exemptions=[ex],filed=good); self.assertFalse(self.findings(self.a,'deadline','error')); self.assertFalse(self.findings(self.a,'deadline','info'))
            self.a['filed']=bad; self.assertTrue(self.findings(self.a,'deadline','error'))

    def test_deadline_age65_qualification_anniversary(self):
        self.a.update(tax_year=2026, exemptions=['age65'], declared_late=False, filed='2026-08-15')
        self.a['owners'][0]['birth_date'] = '1961-07-15'
        self.assertEqual(self.findings(self.a, 'deadline', 'error'), [])
        self.assertEqual(self.findings(self.a, 'deadline', 'warning'), [])
        self.a['filed'] = '2027-07-15'
        self.assertEqual(self.findings(self.a, 'deadline', 'error'), [])
        self.a['filed'] = '2027-07-16'
        self.assertEqual(len(self.findings(self.a, 'deadline', 'error')), 1)
        self.a['declared_late'] = True
        self.assertEqual(self.findings(self.a, 'deadline', 'error'), [])

    def test_fields_owner_shares_and_id_doc_and_affirmation(self):
        self.a['owners'][0]['pct']=60; o=copy.deepcopy(self.a['owners'][0]); o.update(ref='other',pct=30); self.a['owners'].append(o)
        self.a['owners'][0]['id_doc']='none'; self.a['affirmation_signed']=False; self.assertEqual(len(self.findings(self.a,'fields','error')),3)
        self.a['owners'][0].update(pct=70,id_doc='waived_facility'); self.a['owners'][1]['id_doc']='waived_acp'; self.a['affirmation_signed']=True; self.assertFalse(self.findings(self.a,'fields','error'))

    def test_fields_address_match_and_waivers(self):
        self.a['property']['license_address_matches']=False
        self.assertTrue(self.findings(self.a,'fields','error'))
        for waiver in ('active_duty','license_521_121'):
            self.a['property']['address_waiver']=waiver; self.assertFalse(self.findings(self.a,'fields','error'))
        self.a['property']['address_waiver']=None
        for id_doc in ('waived_facility','waived_acp'):
            self.a['owners'][0]['id_doc']=id_doc; self.assertFalse(self.findings(self.a,'fields','error'))

    def test_fields_deed_heir_and_manufactured_docs(self):
        self.a['property'].update(on_deed=False,heir_property=True,other_heirs_occupy=True,manufactured=True)
        self.assertEqual(len(self.findings(self.a,'fields','error')),5)
        self.a['docs']=['affidavit','death_certificate','utility_bill','heir_affidavits']; self.assertFalse(self.findings(self.a,'fields','error'))
        self.a['property']['on_deed']=True; self.a['docs']=['mh_ownership_proof','death_certificate','utility_bill','heir_affidavits']; self.assertFalse(self.findings(self.a,'fields','error'))
        for doc in ('death_certificate','utility_bill'):
            self.a['docs'].remove(doc); self.assertTrue(self.findings(self.a,'fields','error')); self.a['docs'].append(doc)

    def test_fields_warnings_acres_income_and_birth_date(self):
        self.a['property'].update(acres=25,income_pct=10); self.a['owners'][0].pop('birth_date')
        f=self.findings(self.a,'fields','warning'); self.assertEqual(len(f),3); self.assertIn('only the 65-or-older exemption is lost',f[0].message); self.assertIn('exemption stops at 20 acres',f[1].message)
        self.assertEqual(self.report(self.a).summary['errors'],0)

    def test_stacking_duplicate_owner_single_and_multi_file(self):
        b=copy.deepcopy(self.a); b['id']='second'
        self.assertEqual(self.report(self.a,b).summary['errors'],2)
        self.assertEqual(check_documents([('a',{'applications':[self.a]}),('b',{'applications':[b]})]).summary['errors'],2)
        b.update(tax_year=2025,filed='2025-04-01'); self.assertEqual(self.report(self.a,b).summary['errors'],0)

    def test_stacking_surviving_spouse_and_disabled_age65(self):
        self.a['owners'][0]['birth_date']='1960-01-01'; self.a['exemptions']=['age65','surviving_spouse_age65']
        self.assertIn('11.13(r)',self.findings(self.a,'stacking','error')[0].message)
        self.a['exemptions']=['age65','disabled']; self.assertIn('11.13(h)',self.findings(self.a,'stacking','info')[0].message)

    def test_samples_cli_text_and_json(self):
        for name,code,summary in [('valid',0,{'applications':5,'errors':0,'warnings':3,'infos':5}),('fail',1,{'applications':12,'errors':20,'warnings':0,'infos':6})]:
            for option in ([],['--json']):
                out=io.StringIO(); err=io.StringIO(); self.assertEqual(main(option+[f'samples/{name}.json'],out,err),code); self.assertEqual(err.getvalue(),'')
                if option: self.assertEqual(json.loads(out.getvalue())['summary'],summary)
                else:
                    summary_lines = [line for line in out.getvalue().splitlines() if line.startswith('SUMMARY ')]
                    self.assertEqual(len(summary_lines), summary['applications'])
                    for key in ('errors', 'warnings', 'infos'):
                        total = sum(int(line.split(f'{key}=', 1)[1].split()[0]) for line in summary_lines)
                        self.assertEqual(total, summary[key])
                    if name == 'valid': self.assertEqual(out.getvalue(), Path('samples/valid.expected.txt').read_text())

    def test_exit2_cli_and_missing_required_keys(self):
        for args in ([],['--bogus'],['--json','--json','samples/valid.json'],['missing-file']):
            out=io.StringIO(); err=io.StringIO(); self.assertEqual(main(args,out,err),2); self.assertEqual(out.getvalue(),''); self.assertEqual(len(err.getvalue().splitlines()),1)
        with self.assertRaises(InputError): check_documents([('x',{})])
        for container in ('app','owner','property'):
            original={'app':self.a,'owner':self.a['owners'][0],'property':self.a['property']}[container]
            for key in original:
                if container=='owner' and key=='birth_date': continue
                a=copy.deepcopy(self.a); target={'app':a,'owner':a['owners'][0],'property':a['property']}[container]; del target[key]
                with self.subTest(container=container,key=key), self.assertRaises(InputError): self.report(a)

    def test_exit2_fail_closed_parsing_and_allowlists(self):
        for raw in ('{','{"applications":[],"applications":[]}','{"applications":100.0}','{"applications":NaN}','{"applications":Infinity}','{"applications":-Infinity}'):
            with self.subTest(raw=raw), self.assertRaises(InputError): parse_and_check_text('x',raw)
        cases=[('tax_year','2026'),('tax_year',True),('tax_year',9991),('filed','20260415'),('filed','2026-W15-1'),('filed','2026-02-29'),('appraised_value','-1'),('appraised_value','１'),('appraised_value','1_0'),('appraised_value','1e2'),('appraised_value',100),('exemptions',['general','general']),('exemptions',['other']),('docs',['affidavit','affidavit']),('docs',['other']),('owners',[])]
        for key,value in cases:
            a=copy.deepcopy(self.a); a[key]=value
            with self.subTest(key=key,value=value), self.assertRaises(InputError): self.report(a)
        for container,key,value in [('app','extra',1),('owner','extra',1),('property','extra',1),('stated','extra',1),('owner','id_doc','waived_other'),('property','address_waiver','other'),('owner','pct','101'),('property','income_pct','-1'),('property','acres','1e2')]:
            a=copy.deepcopy(self.a); target={'app':a,'owner':a['owners'][0],'property':a['property'],'stated':a['stated']}[container]; target[key]=value
            with self.subTest(container=container,key=key), self.assertRaises(InputError): self.report(a)
        with self.assertRaises(InputError): check_documents([('x',{'applications':[],'extra':1})])
        b=copy.deepcopy(self.a)
        with self.assertRaises(InputError): self.report(self.a,b)
        b['id']='other'; b['owners'].append(copy.deepcopy(b['owners'][0]))
        with self.assertRaises(InputError): self.report(b)


if __name__ == '__main__': unittest.main()
