"""Stage 5 v0.6.6: isolated, deterministic synthetic group execution tests."""
from __future__ import annotations
import copy
from datetime import date
from decimal import Decimal

import pytest
from banklab_poc import redesign_stage5_group_execution as gx
from banklab_poc import redesign_stage5_group_verification as gv
from banklab_poc import redesign_stage5_agent as agent
from banklab_poc import redesign_stage4_execution as s4
from banklab_poc import redesign_stage3_measures as s3
from banklab_poc.redesign_stage5_execution import SandboxExecutionRejected, SandboxGoldReadFailed
from test_stage4_execution_owl_v053 import inputs
from test_stage5_group_verification_v065 import transport, silver_reader, IDS, gold_reader, _schema_fixture

Q='What is the total committed exposure in GBP to Williams and Sons Group PLC (CP-0020), including all direct and indirect subsidiaries, as of 2026-09-30?'
BATCH='banklab-v2-medallion-2026-09-30'
DATE='2026-09-30'
COUNTS={'CP-0020':10, 'CP-0039':3,'CP-0044':2,'CP-0066':3,'CP-0075':2,'CP-0081':2,'CP-0087':0}


def fixture_plan(monkeypatch):
    catalogue, discovery=inputs()
    m01=s3.load_registry()['measures'][0]['measure_iri']
    plan=s4.build_governed_plan(None,m01,BATCH,DATE,catalog=catalogue,discovery=discovery)
    monkeypatch.setattr(gx,'build_governed_plan',lambda client, iri, batch, day, *, catalog=None:
        s4.build_governed_plan(client, iri,batch,day,catalog=catalog,discovery=discovery))
    return catalogue, discovery, plan


def row_data():
    return [{'batch_id':BATCH,'as_of_date':date(2026,9,30),'facility_id':'FAC-%04d' % i,
             'borrower_party_id':party,'commitment_gbp':Decimal('100.00')} for party,count in COUNTS.items()
            for i in range(sum(COUNTS[k] for k in list(COUNTS)[:list(COUNTS).index(party)]),
                           sum(COUNTS[k] for k in list(COUNTS)[:list(COUNTS).index(party)+1]))]


def db_reader(sql, params):
    schema=_schema_fixture(sql,params)
    if schema is not None:return schema
    if 'FROM silver.dim_counterparty' in sql:
        return silver_reader(sql,params)
    if 'GROUP BY borrower_party_id' in sql or sql.startswith('SELECT COUNT(*)'):
        return gold_reader(sql,params)
    assert sql.startswith('SELECT ')
    assert 'FROM gold.banklab_v2_credit_facilities' in sql
    assert 'AND borrower_party_id IN (' in sql
    assert 'ORDER BY facility_id LIMIT %s' in sql
    assert '%s' in sql and '--' not in sql and ';' not in sql
    assert params==(BATCH,date(2026,9,30),*sorted(COUNTS),23)
    return row_data()


def full_verifier(**kwargs):
    assert kwargs['root']=='CP-0020'
    return gv.run_group_verification(graph_transport=transport,
                                     silver_read=kwargs['silver_read'],gold_read=kwargs['gold_read'],root='CP-0020')


def execute(monkeypatch, *, read=db_reader, verifier=full_verifier, question=Q, flags=None, plan=None):
    catalogue,discovery,original=fixture_plan(monkeypatch)
    if plan is not None: original.update(plan)
    arguments=dict(operator_ack=True,feature_enabled=True,catalog=catalogue,pg_read=read,verifier=verifier)
    arguments.update(flags or {})
    return gx.execute_observed_group_sandbox(None,original,question,**arguments)


def test_happy_path_operator_consent_correct_group_only(monkeypatch):
    out=execute(monkeypatch)
    assert out['status']=='SANDBOX_GROUP_EXECUTED'
    assert out['result']['value']=='2200.00'
    assert out['result']['unit']=='GBP'
    assert out['postgres_rows_read']==22
    assert out['root_id']=='CP-0020'
    assert len(out['entity_breakdown'])==7
    assert len(out['facility_evidence'])==22
    assert out['entity_breakdown'][-1]['facility_count']==0
    assert sum(Decimal(x['committed_gbp']) for x in out['entity_breakdown'])==Decimal('2200')
    assert out['group_scope_legally_certified'] is False
    assert out['production_agent_authorised'] is False
    assert out['not_atomic_cross_system_snapshot'] is True
    assert len(out['plan_sha256'])==64
    assert out['borrower_field_id']


def test_repeatable_evidence_hash(monkeypatch):
    a=execute(monkeypatch)
    b=execute(monkeypatch)
    assert a['plan_sha256']==b['plan_sha256']


@pytest.mark.parametrize('flags',[{'operator_ack':False},{'feature_enabled':False},{'operator_ack':None},{'feature_enabled':None}])
def test_no_financial_read_without_two_switches(monkeypatch,flags):
    with pytest.raises(SandboxExecutionRejected,match='consent'):
        execute(monkeypatch,flags=flags,read=lambda *_:pytest.fail('No Gold read'))


@pytest.mark.parametrize('question',[
    'Committed exposure in GBP for CP-0020 including all subsidiaries?',
    'Committed exposure in GBP for CP-0020 including subsidiaries as of 2026-09-29?',
    'Drawn exposure in GBP for CP-0020 including all subsidiaries as of 2026-09-30?',
    'Committed exposure in USD for CP-0020 including all subsidiaries as of 2026-09-30?',
    'Committed exposure in GBP for CP-0020 and CP-0021 including all subsidiaries as of 2026-09-30?',
    'Committed exposure in GBP for CP-0021 including all subsidiaries as of 2026-09-30?',
    'Committed exposure in GBP for CP-0020 excluding subsidiaries as of 2026-09-30?',
])
def test_wrong_population_measure_currency_or_date_rejected_before_gold(monkeypatch,question):
    with pytest.raises(SandboxExecutionRejected):
        execute(monkeypatch,question=question,read=lambda *_:pytest.fail('No financial read'))


@pytest.mark.parametrize('mutation',[
    {'selected_measure_iri':s3.load_registry()['measures'][1]['measure_iri']},
    {'source_ledger':'bank/cib'}, {'read_only':False},
    {'authorized_for_agent_execution':True},
    {'group_scope_verified':True},
    {'parameter_values':[BATCH,'2026-09-29',50001]},
    {'plan_sha256':'stale'},
])
def test_modified_fluree_plan_never_reads_amounts(monkeypatch,mutation):
    with pytest.raises(SandboxExecutionRejected):
        execute(monkeypatch,plan=mutation,read=lambda *_:pytest.fail('No Gold read'))


def test_verifier_block_never_reads_amount(monkeypatch):
    def blocked(**kwargs):return {'status':'BLOCKED','group_execution_authorised':False,'blocker':'Legacy graph mismatch'}
    with pytest.raises(SandboxExecutionRejected,match='preflight'):
        execute(monkeypatch,verifier=blocked,read=lambda *_:pytest.fail('No Gold read'))


def test_missing_facility_after_count_check_rejected(monkeypatch):
    def less(sql,params):
        result=db_reader(sql,params)
        if 'AND borrower_party_id IN (' in sql:return result[:-1]
        return result
    with pytest.raises(SandboxGoldReadFailed,match='row count') as err:
        execute(monkeypatch,read=less)
    assert err.value.rows_read==21


def test_cross_party_duplicate_facility_rejected_after_gold_read(monkeypatch):
    def duplicate(sql,params):
        result=db_reader(sql,params)
        if 'AND borrower_party_id IN (' in sql:
            result[1]['facility_id']=result[0]['facility_id']
        return result
    with pytest.raises(SandboxGoldReadFailed,match='duplicate facility'):
        execute(monkeypatch,read=duplicate)


def test_mismatched_gold_borrower_rejected_after_read(monkeypatch):
    def foreign(sql,params):
        result=db_reader(sql,params)
        if 'AND borrower_party_id IN (' in sql:result[0]['borrower_party_id']='CP-0011'
        return result
    with pytest.raises(SandboxGoldReadFailed,match='outside group'):
        execute(monkeypatch,read=foreign)


def test_null_amount_rejected_after_read(monkeypatch):
    def invalid(sql,params):
        result=db_reader(sql,params)
        if 'AND borrower_party_id IN (' in sql:result[0]['commitment_gbp']=None
        return result
    with pytest.raises(SandboxGoldReadFailed,match='after Gold read'):
        execute(monkeypatch,read=invalid)


def test_post_read_group_drift_rejected(monkeypatch):
    called=[0]
    def drift(**kwargs):
        called[0]+=1
        report=full_verifier(**kwargs)
        if called[0]==2:
            report['legacy_fluree']['group_edges']=report['legacy_fluree']['group_edges'][:-1]
        return report
    with pytest.raises(SandboxGoldReadFailed,match='changed during') as err:
        execute(monkeypatch,verifier=drift)
    assert err.value.rows_read==22
    assert called[0]==2


def test_postgres_unknown_read_count_not_misreported(monkeypatch):
    def fail(sql,params):
        if 'AND borrower_party_id IN (' in sql:
            raise RuntimeError('PostgreSQL connection reset')
        return db_reader(sql,params)
    with pytest.raises(SandboxGoldReadFailed,match='unknown') as err:
        execute(monkeypatch,read=fail)
    assert err.value.rows_read is None


def test_full_batch_agent_scope_is_still_separate():
    with pytest.raises(SandboxExecutionRejected,match='CP-0020'):
        gx.require_observed_group_question('Committed Exposure GBP for the entire batch as of 2026-09-30')


def test_sql_is_bounded_whitelisted_and_parameterised(monkeypatch):
    catalogue, discovery, plan=fixture_plan(monkeypatch)
    from banklab_poc.redesign_stage7_semantic_discovery import discover_group_join_path
    path=discover_group_join_path(gold_dataset=plan['gold_dataset'],borrower_ontology_iri='https://banklab.example/ontology/credit/hasBorrowerPartyIdentifier')
    sql=gx._read_only_group_sql(plan,sorted(COUNTS),group_path=path)
    assert sql.count('%s')==len(COUNTS)+3
    assert 'SELECT ' in sql
    assert "'CP-0020'" not in sql
    assert 'borrower_party_id' in sql
    plan['read_only_sql_template']=plan['read_only_sql_template']+'; DROP TABLE gold.x;'
    with pytest.raises(SandboxExecutionRejected):gx._read_only_group_sql(plan,sorted(COUNTS),group_path=path)


def test_agent_group_route_requires_separate_consent_and_returns_uncertified_status(monkeypatch):
    from test_stage5_sandbox_execution_v063 import Router, Fluree, enable_agent_mock
    cat,disc,plan=fixture_plan(monkeypatch)
    enable_agent_mock(monkeypatch,disc)
    router=Router(scope='GROUP')
    router.route['group_name']='Williams and Sons Group PLC'
    # Off by default must reject with no Gold read, even if the normal full-batch flag is enabled.
    out=agent.run_agent(Q,router,Fluree(),catalog=cat,
        sandbox_execution_enabled=True,
        group_execution_enabled=False,
        group_execution_requested=True,
        pg_read=lambda *_:pytest.fail('Gold read blocked'))
    assert out['status']=='BLOCKED'
    assert out['postgres_rows_read']==0
    # Live path invokes group-specific policy, NOT the Stage 5C whole-batch executor.
    original=agent.execute_scoped
    def observed(client, original_plan, question, **kwargs):
        assert kwargs['operator_ack'] is True
        assert kwargs['feature_enabled'] is True
        assert kwargs['pg_read'] is db_reader
        return execute(monkeypatch)
    monkeypatch.setattr(agent,'execute_scoped',observed)
    out=agent.run_agent(Q,router,Fluree(),catalog=cat,
        sandbox_execution_enabled=True,
        group_execution_enabled=True,
        group_execution_requested=True,
        pg_read=db_reader)
    assert out['status']=='SANDBOX_GROUP_EXECUTED'
    assert out['postgres_rows_read']==22
    assert out['evidence']['group_scope_legally_certified'] is False
    assert 'UNVERIFIED LEGAL GROUP' in out['answer']
    assert any(x['step']=='PostgreSQL Gold' and x['row_count']==22 for x in out['trace'])


def test_agent_wrong_route_and_dual_consent_still_block(monkeypatch):
    from test_stage5_sandbox_execution_v063 import Router, Fluree, enable_agent_mock
    cat,disc,_=fixture_plan(monkeypatch)
    enable_agent_mock(monkeypatch,disc)
    router=Router(scope='FULL_BATCH')
    router.route['group_name']='Williams and Sons Group'
    out=agent.run_agent(Q,router,Fluree(),catalog=cat,
        sandbox_execution_enabled=True,group_execution_enabled=True,
        group_execution_requested=True,pg_read=lambda *_:pytest.fail('no Gold read'))
    assert out['status']=='BLOCKED'
    router=Router(scope='GROUP')
    out=agent.run_agent(Q,router,Fluree(),catalog=cat,
        sandbox_execution_enabled=True,group_execution_enabled=True,
        group_execution_requested=True,sandbox_execution_requested=True,
        pg_read=lambda *_:pytest.fail('no Gold read'))
    assert out['status']=='BLOCKED'
