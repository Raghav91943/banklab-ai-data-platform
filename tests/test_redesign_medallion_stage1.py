"""Stage 1 tests: pure in-memory pipeline. No Gemini or live database required."""
from datetime import date
from decimal import Decimal
import copy
import pytest

from banklab_poc.redesign_medallion import (
    DQ_RULES, GROUP_IDS, DDL, transform_baseline, _assert_benchmark,
    _canonical_digest,
)


def base():
    return [
        dict(facility_id='F01',borrower_party_id='CP-0020',as_of_date=date(2026,8,31),
             currency='USD',commitment_amount=Decimal('100'), drawn_amount=Decimal('25'),
             undrawn_amount=Decimal('75'), margin_bps=Decimal('200')),
        dict(facility_id='F02',borrower_party_id='CP-0039',as_of_date=date(2026,8,31),
             currency='GBP',commitment_amount=Decimal('500'), drawn_amount=Decimal('50'),
             undrawn_amount=Decimal('450'), margin_bps=Decimal('250')),
        dict(facility_id='F03',borrower_party_id='CP-0044',as_of_date=date(2026,8,31),
             currency='EUR',commitment_amount=Decimal('900'), drawn_amount=Decimal('250'),
             undrawn_amount=Decimal('650'), margin_bps=Decimal('350')),
    ]


def fx():
    return {'GBP':[Decimal('1')], 'USD':[Decimal('0.768')], 'EUR':[Decimal('0.8525')]}


def test_replay_has_correction_duplicate_quarantine_and_reconciliation():
    result=transform_baseline(base(),{'CP-0020','CP-0039','CP-0044'},fx())
    assert len(result.raw_rows)==8
    assert len(result.clean_rows)==3
    assert result.counts()=={'ACCEPTED':2,'CORRECTED':1,'EXCLUDED_DUPLICATE':1,'QUARANTINED':4}
    assert {r['facility_id'] for r in result.clean_rows}=={'F01','F02','F03'}
    assert next(r for r in result.raw_rows if r['source_record_id']=='B00001')['currency']=='usd' if result.raw_rows[0]['facility_id']=='F01' else True
    assert next(r for r in result.clean_rows if r['facility_id']=='F01')['currency']=='USD'
    assert len(result.outcomes)==len(result.raw_rows)
    assert all(r['target_record_id'] is None for r in result.outcomes if r['outcome']=='QUARANTINED')
    assert all(r['target_record_id'] is not None for r in result.outcomes if r['outcome']=='CORRECTED')


def test_original_input_is_not_mutated():
    rows=base()
    untouched=copy.deepcopy(rows)
    transform_baseline(rows,{'CP-0020','CP-0039','CP-0044'},fx())
    assert rows==untouched


def test_issues_are_evidenced_by_rule():
    result=transform_baseline(base(),{'CP-0020','CP-0039','CP-0044'},fx())
    observed={(r['source_record_id'],r['rule_id']) for r in result.events}
    for key,rule in [('DQ-DUPLICATE','DQ02'),('DQ-MISSING-ID','DQ03'),
                     ('DQ-UNKNOWN-BORROWER','DQ04'),('DQ-NEGATIVE-COMMITMENT','DQ05'),
                     ('DQ-UNKNOWN-CURRENCY','DQ06')]:
        assert (key,rule) in observed
    assert any(e['rule_id']=='DQ01' and e['action']=='CORRECTED' for e in result.events)
    assert len(DQ_RULES)==6


def test_dirty_baseline_rejected():
    rows=base()
    rows[1]['commitment_amount']=Decimal('-1')
    with pytest.raises(ValueError,match='Baseline synthetic source'):
        transform_baseline(rows,{'CP-0020','CP-0039','CP-0044'},fx())


def test_missing_fx_baseline_rejected():
    with pytest.raises(ValueError,match='Baseline synthetic source'):
        transform_baseline(base(),{'CP-0020','CP-0039','CP-0044'}, {'GBP':[Decimal('1')], 'USD':[Decimal('.768')]})


def test_duplicate_fx_baseline_rejected():
    bad=fx()
    bad['USD'].append(Decimal('0.768'))
    with pytest.raises(ValueError,match='Baseline synthetic source'):
        transform_baseline(base(),{'CP-0020','CP-0039','CP-0044'},bad)


def test_duplicate_baseline_rejected():
    rows=base()
    rows[2]['facility_id']=rows[1]['facility_id']
    with pytest.raises(ValueError,match='Baseline synthetic source'):
        transform_baseline(rows,{'CP-0020','CP-0039','CP-0044'},fx())


def test_snapshot_mismatch_rejected():
    rows=base()
    rows[0]['as_of_date']=date(2026,7,31)
    with pytest.raises(ValueError,match='Only one source snapshot'):
        transform_baseline(rows,{'CP-0020','CP-0039','CP-0044'},fx())


def test_checksum_is_deterministic_for_identical_sources():
    one=transform_baseline(base(),{'CP-0020','CP-0039','CP-0044'},fx())
    two=transform_baseline(base(),{'CP-0020','CP-0039','CP-0044'},fx())
    assert one.checksum==two.checksum
    assert len(one.checksum)==64


def test_expected_benchmark_not_fabricated():
    result=transform_baseline(base(),{'CP-0020','CP-0039','CP-0044'},fx())
    assert _assert_benchmark(result.clean_rows,fx(),result.snapshot)['benchmark_status']=='NOT_APPLICABLE_DIFFERENT_SNAPSHOT'
    with pytest.raises(ValueError,match='Independent Williams Group benchmark mismatch'):
        _assert_benchmark(result.clean_rows,fx(),'2026-09-30')


def test_demo_database_objects_are_separate():
    assert 'CREATE TABLE IF NOT EXISTS bronze.banklab_v2_facility_raw' in DDL
    assert 'CREATE OR REPLACE VIEW gold.banklab_v2_credit_facilities' in DDL
    assert 'UPDATE silver.fact_loan_facility' not in DDL
    assert 'DELETE FROM silver.fact_loan_facility' not in DDL
    assert 'DROP TABLE' not in DDL
