"""Stage 6 enterprise-pattern product contract / DQ gate tests (offline)."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from banklab_poc import redesign_stage6_data_products as dp
from banklab_poc import redesign_stage5_execution as ex
from banklab_poc import redesign_stage5_group_execution as gx

BATCH_ROW = {
    'batch_id':dp.BATCH, 'bronze_count':313, 'silver_count':302,
    'quarantined_count':7, 'excluded_duplicate_count':4,
    'corrected_count':5,
}
GOLD_ROW = {
    'total_rows':302, 'unique_facilities':302, 'required_field_failures':0,
    'invalid_amount_failures':0, 'failed_rows':0,
}


def quality(**kw):
    row=copy.deepcopy(GOLD_ROW);row.update(kw)
    calls=[]
    def read(sql,params):
        calls.append((sql,params))
        assert sql==dp.QUALITY_SQL
        assert params[0]==dp.BATCH
        return [row]
    result=dp.evaluate_access(read=read, list_batches=lambda:[dict(BATCH_ROW)],
                              gold_count=lambda batch:302)
    return result,calls


def test_two_registered_data_products_cannot_be_mistaken_for_prod_approval():
    r=dp.load_registry()
    assert r['authorisation']=='NOT_PRODUCTION_APPROVED'
    assert len(r['products'])==2
    assert len({p['product_id'] for p in r['products']})==2
    assert r['products'][0]['lifecycle']=='SANDBOX_PUBLISHED'
    assert r['products'][1]['lifecycle']=='CATALOGUE_ONLY'
    assert r['products'][1]['measure_ids']==[]
    assert 'contract_sha256' in r


def test_readiness_requires_real_aggregate_and_medallion_counts():
    out,calls=quality()
    assert out['status']=='ALLOW_SANDBOX'
    assert out['quality_rule_pass_rate_pct']=='100.00'
    assert all(out['critical_checks'].values())
    assert out['counts']['gold_rows']==302
    assert out['counts']['quarantined']==7
    assert out['freshness']['realtime_freshness_sla_attested'] is False
    assert out['financial_detail_rows_read']==0
    assert len(calls)==1
    assert 'COUNT(DISTINCT facility_id)' in calls[0][0]
    assert 'SELECT *' not in calls[0][0]


@pytest.mark.parametrize('bad',[
    {'unique_facilities':301}, {'required_field_failures':1,'failed_rows':1},
    {'invalid_amount_failures':1,'failed_rows':1},
    {'failed_rows':2},
])
def test_failing_gold_quality_never_entitles_access(bad):
    out,_=quality(**bad)
    assert out['status']=='DENY'
    with pytest.raises(dp.ProductGateError):
        dp.enforce_access(assessment=lambda:out)


def test_medallion_publication_mismatch_fails_closed():
    out=dp.evaluate_access(read=lambda sql,p:[dict(GOLD_ROW)],
         list_batches=lambda:[dict(BATCH_ROW, silver_count=301)],
         gold_count=lambda batch:302)
    assert out['status']=='DENY'
    assert out['critical_checks']['PUBLISHED_GOLD_EQUALS_SILVER'] is False


def test_bronze_reconciliation_mismatch_fails_closed():
    out=dp.evaluate_access(read=lambda sql,p:[dict(GOLD_ROW)],
         list_batches=lambda:[dict(BATCH_ROW, bronze_count=900)],
         gold_count=lambda batch:302)
    assert out['status']=='DENY'
    assert out['critical_checks']['BRONZE_TO_SILVER_RECONCILIATION'] is False


def test_missing_or_unavailable_dq_returns_deny_not_fake_green():
    for source in (lambda:[],lambda:[],lambda:[]):
        out=dp.evaluate_access(read=lambda sql,p:[dict(GOLD_ROW)],
            list_batches=source, gold_count=lambda batch:302)
        assert out['status']=='DENY'
    out=dp.evaluate_access(read=lambda sql,p:(_ for _ in ()).throw(OSError('down')),
        list_batches=lambda:[dict(BATCH_ROW)],gold_count=lambda batch:302)
    assert out['status']=='DENY'
    assert out['quality_status']=='UNKNOWN'


def test_wrong_snapshot_denied_before_database_reads():
    calls=[]
    out=dp.evaluate_access(batch_id='another-batch',read=lambda sql,p:calls.append(1),
        list_batches=lambda:calls.append(2),gold_count=lambda b:302)
    assert out['status']=='DENY'
    assert not calls


def test_regression_source_registers_new_tab():
    app=Path(__file__).resolve().parents[1]/'app_redesign.py'
    text=app.read_text()
    assert 'redesign_stage6_tab' in text
    assert 'render_stage6()' in text


def test_execution_sources_enforce_product_before_read():
    batch=Path(ex.__file__).read_text()
    group=Path(gx.__file__).read_text()
    assert 'enforce_access(' in batch
    assert 'enforce_access(' in group
    assert batch.index('enforce_access(')<batch.index('rows = list(pg_read(sql')
    assert group.index('enforce_access(')<group.index('rows=list(pg_read(sql')


def test_enforce_access_accepts_strict_valid_decision():
    out,_=quality()
    assert dp.enforce_access(assessment=lambda:out)==out
    for bad in (None,{}, {'status':'ALLOW_SANDBOX', 'product_id':dp.CREDIT_ID},
                {'status':'ALLOW_SANDBOX', 'product_id':dp.CREDIT_ID,
                 'quality_status':'PASS','production_authorised':True}):
        with pytest.raises(dp.ProductGateError):
            dp.enforce_access(assessment=lambda bad=bad:bad)


def test_old_offline_test_readers_still_need_explicit_assessment_to_test_gate():
    assert dp.enforce_access(injected_test_reader=True) is None
    with pytest.raises(dp.ProductGateError):
        dp.enforce_access(injected_test_reader=True,
                          assessment=lambda:{'status':'DENY','product_id':dp.CREDIT_ID})


def test_readiness_does_not_consider_bronze_acceptance_rate_gold_pass_rate():
    # A pipeline with deliberately quarantined Bronze rows can still publish a
    # perfect curated Gold snapshot; the two rates must never be conflated.
    out,_=quality()
    assert out['quality_rule_pass_rate_pct']=='100.00'
    assert out['counts']['quarantined']==7
    assert 'upstream source' in out['note']


def test_group_product_deny_is_before_monetary_read(monkeypatch):
    from test_stage5_group_execution_v066 import execute, db_reader
    calls=[]
    def traced(sql,params):
        calls.append(sql)
        if 'AND borrower_party_id IN (' in sql:
            pytest.fail('Monetary SELECT must not run when DQ gate fails')
        return db_reader(sql,params)
    with pytest.raises(gx.SandboxExecutionRejected, match='Data product'):
        execute(monkeypatch, read=traced,
                flags={'product_assessment':lambda:{'status':'DENY','product_id':dp.CREDIT_ID}})
    assert not any('AND borrower_party_id IN (' in s for s in calls)


def test_group_product_pass_attached_to_success_evidence(monkeypatch):
    from test_stage5_group_execution_v066 import execute
    decision,_=quality()
    out=execute(monkeypatch,flags={'product_assessment':lambda:decision})
    assert out['status']=='SANDBOX_GROUP_EXECUTED'
    assert out['data_product_access_evidence']['status']=='ALLOW_SANDBOX'
    assert out['data_product_access_evidence']['quality_rule_pass_rate_pct']=='100.00'


def test_full_batch_product_deny_is_before_monetary_read(monkeypatch):
    from test_stage5_sandbox_execution_v063 import sample_plan, setup_revalidation, QUESTION
    cat,disc,plan=sample_plan()
    setup_revalidation(monkeypatch,disc)
    with pytest.raises(ex.SandboxExecutionRejected,match='Data product'):
        ex.execute_local_sandbox(None,plan,QUESTION,operator_ack=True,feature_enabled=True,
            catalog=cat,pg_read=lambda *_:pytest.fail('Monetary SELECT must not run'),
            product_assessment=lambda:{'status':'DENY','product_id':dp.CREDIT_ID})


def test_full_batch_product_pass_attached_to_success_evidence(monkeypatch):
    from test_stage5_sandbox_execution_v063 import sample_plan, setup_revalidation, sample_rows, QUESTION
    cat,disc,plan=sample_plan()
    setup_revalidation(monkeypatch,disc)
    decision,_=quality()
    # The live DQ count must match the returned full population.
    fixture=sample_rows()
    rows=[dict(fixture[i%len(fixture)],facility_id='F-'+str(i)) for i in range(decision['counts']['gold_rows'])]
    out=ex.execute_local_sandbox(None,plan,QUESTION,operator_ack=True,feature_enabled=True,
        catalog=cat,pg_read=lambda *_:rows,product_assessment=lambda:decision)
    assert out['status']=='SANDBOX_EXECUTED'
    assert out['data_product_access_evidence']['product_id']==dp.CREDIT_ID
