"""Offline regression tests for the five-section marketplace and live DQ logic."""
import ast
from pathlib import Path
from banklab_poc import quality

ROOT = Path(__file__).resolve().parent.parent


def test_marketplace_uses_exactly_five_main_sections():
    tree = ast.parse((ROOT / 'app_poc.py').read_text())
    assignments = [node for node in tree.body if isinstance(node,ast.Assign)
                   and any(isinstance(t,ast.Name) and t.id=='NAV' for t in node.targets)]
    assert len(assignments) == 1
    assert ast.literal_eval(assignments[0].value) == [
        'Data Sources & Quality','Metadata & FIBO Mapping',
        'Fluree - FIBO Ledger','Gemini AI Agent','Data Products']


def _stub_checks(monkeypatch, overrides=None, fx=None):
    vals = {'facility_rows':22,'duplicate_facility_ids':0,'missing_critical_values':0,
            'missing_margin_values':0,'unknown_borrower_ids':0,'invalid_commitment_drawn':0,
            'undrawn_arithmetic_mismatch':0}
    vals.update(overrides or {})
    def fake_read(sql, params=None):
        if 'MAX(as_of_date)' in sql:
            return [{'snapshot_date':'2026-09-30'}]
        assert 'LEFT JOIN silver.dim_counterparty' in sql
        return [vals]
    monkeypatch.setattr(quality.pg,'_read',fake_read)
    monkeypatch.setattr(quality.certified_metrics,'_validate_fx',
                        lambda *a: fx if fx is not None else {
                            'fx_checked_currencies':['EUR','GBP','USD'],
                            'fx_rate_rows':3,
                            'fx_rule':'One positive GBP spot rate per non-GBP currency/date'})


def test_quality_reports_live_passes_without_certification_claim(monkeypatch):
    _stub_checks(monkeypatch)
    result=quality.run_snapshot_checks()
    assert result['status']=='CHECKED'
    assert result['snapshot']=='2026-09-30'
    assert result['facility_rows']==22
    assert result['failed']==0
    assert result['passed']==8
    assert 'NOT independent BCBS 239 certification' in result['disclaimer']
    categories={x['category'] for x in result['checks']}
    assert 'Metric execution guard' in categories
    assert 'Marketplace diagnostic' in categories


def test_quality_distinguishes_metric_guard_and_diagnostics(monkeypatch):
    _stub_checks(monkeypatch, {'unknown_borrower_ids':2,'duplicate_facility_ids':1},
                 {'error':'FX controls failed','failures':['EUR: rate missing']})
    result=quality.run_snapshot_checks()
    assert result['failed']==3
    failures={x['control']:x for x in result['checks'] if x['result']=='FAIL'}
    assert failures['Unique facility IDs per snapshot']['category']=='Metric execution guard'
    assert failures['Borrower IDs match counterparty reference']['category']=='Marketplace diagnostic'
    assert 'EUR: rate missing' in failures['GBP FX coverage, uniqueness and positive rates']['observed']


def test_quality_unavailable_is_not_fabricated(monkeypatch):
    monkeypatch.setattr(quality.pg,'_read',lambda *_args,**_kw: [{'snapshot_date':None}])
    result=quality.run_snapshot_checks()
    assert result['status']=='UNAVAILABLE'
    assert result['checks']==[]
