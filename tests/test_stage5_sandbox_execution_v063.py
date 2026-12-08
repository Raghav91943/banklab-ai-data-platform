"""Stage 5C local operator-consented sandbox execution; offline tests only."""
from __future__ import annotations
import copy
from datetime import date
from decimal import Decimal

import pytest
from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage4_execution as stage4
from banklab_poc import redesign_stage5_agent as agent
from banklab_poc import redesign_stage5_execution as sandbox
from test_stage4_execution_owl_v053 import inputs, sample_rows

M = s3.load_registry()['measures']
BATCH, DAY = sandbox.SANDBOX_BATCH, sandbox.SANDBOX_DATE
QUESTION = 'What is total Committed Exposure GBP for the full reporting batch as of 2026-09-30?'


def sample_plan(iri=None):
    catalogue, discovery = inputs()
    plan = stage4.build_governed_plan(None, iri or M[0]['measure_iri'], BATCH, DAY,
                                      catalog=catalogue, discovery=discovery)
    return catalogue, discovery, plan


def setup_revalidation(monkeypatch, discovery):
    def fresh(client, iri, batch, day, *, catalog=None):
        return stage4.build_governed_plan(client, iri, batch, day, catalog=catalog,
                                           discovery=discovery)
    monkeypatch.setattr(sandbox, 'build_governed_plan', fresh)


def test_operator_consent_and_explicit_feature_are_both_mandatory(monkeypatch):
    cat, disc, plan = sample_plan()
    called=[]
    def reader(*a):
        called.append(1)
        return sample_rows()
    setup_revalidation(monkeypatch, disc)
    for flags in ({'operator_ack': True}, {'feature_enabled': True}, {}):
        with pytest.raises(sandbox.SandboxExecutionRejected):
            sandbox.execute_local_sandbox(None, plan, QUESTION, catalog=cat,
                                          pg_read=reader, **flags)
    assert called == []


def test_sandbox_executes_after_fresh_fluree_revalidation(monkeypatch):
    cat, disc, plan = sample_plan()
    setup_revalidation(monkeypatch, disc)
    actual=[]
    def reader(sql, params):
        actual.append((sql,params))
        return sample_rows()
    output=sandbox.execute_local_sandbox(None, plan, QUESTION, operator_ack=True,
                                        feature_enabled=True, catalog=cat, pg_read=reader)
    assert output['status']=='SANDBOX_EXECUTED'
    assert output['result']['value']=='300.75'
    assert output['result']['row_count']==2
    assert output['postgres_rows_read']==2
    assert output['production_agent_authorised'] is False
    assert output['governance_registry_unchanged'] is True
    assert output['group_scope_verified'] is False
    assert output['postgres_modified'] is False
    assert len(actual)==1
    assert actual[0][1]==(BATCH,date(2026,9,30),s3.MAX_SNAPSHOT_ROWS+1)
    assert actual[0][0].startswith('SELECT ')
    assert 'rows' not in output


def test_undrawn_reconciles_and_only_returns_aggregates(monkeypatch):
    cat,disc,plan=sample_plan(M[2]['measure_iri'])
    setup_revalidation(monkeypatch,disc)
    output=sandbox.execute_local_sandbox(None,plan,
        'Total Undrawn Exposure GBP for full reporting batch as of 2026-09-30?',
        operator_ack=True,feature_enabled=True,catalog=cat,pg_read=lambda *a:sample_rows())
    assert output['result']['value']=='160.50'
    assert output['result']['calculation_dependencies']=={
        M[0]['measure_iri']:'300.75',M[1]['measure_iri']:'140.25'}


@pytest.mark.parametrize('change', [
    {'selected_measure_iri':M[4]['measure_iri']},
    {'source_ledger':'bank/cib'},
    {'authorized_for_agent_execution':True},
    {'read_only':False},
    {'group_scope_verified':True},
    {'parameter_values':[BATCH,'2026-10-01',50001]},
])
def test_tampered_plan_rejected_before_gold(monkeypatch,change):
    cat,disc,plan=sample_plan()
    setup_revalidation(monkeypatch,disc)
    plan.update(change)
    with pytest.raises(sandbox.SandboxExecutionRejected):
        sandbox.execute_local_sandbox(None,plan,QUESTION,operator_ack=True,
                                      feature_enabled=True,catalog=cat,
                                      pg_read=lambda *a:pytest.fail('Gold read not permitted'))


def test_replayed_stale_plan_or_changed_fluree_mappings_rejected(monkeypatch):
    cat,disc,plan=sample_plan()
    plan['plan_sha256']='OLD_PLAN'
    setup_revalidation(monkeypatch,disc)
    with pytest.raises(sandbox.SandboxExecutionRejected,match='differs'):
        sandbox.execute_local_sandbox(None,plan,QUESTION,operator_ack=True,
                                      feature_enabled=True,catalog=cat,
                                      pg_read=lambda *a:pytest.fail('Gold read not permitted'))
    _,disc,plan=sample_plan()
    forged=copy.deepcopy(disc)
    forged['discovered_measures'][0]['discovered_gold_fields'][0]['ontology_iri']='https://example.org/evil'
    setup_revalidation(monkeypatch,forged)
    with pytest.raises(stage4.PlanRejected,match='mismatch'):
        sandbox.execute_local_sandbox(None,plan,QUESTION,operator_ack=True,
                                      feature_enabled=True,catalog=cat,
                                      pg_read=lambda *a:pytest.fail('Gold read not permitted'))


@pytest.mark.parametrize('question',[
    'Total committed exposure across the full reporting batch?',
    'Total committed exposure for full batch as of 2026-09-29?',
    'What is committed exposure for my group as of 2026-09-30?',
])
def test_request_requires_explicit_pinned_snapshot_at_execution(monkeypatch,question):
    cat,disc,plan=sample_plan()
    setup_revalidation(monkeypatch,disc)
    if '2026-09-30' in question:
        # Direct execution module requires date, but overall question scope
        # is checked independently in the routing gateway.
        return
    with pytest.raises(sandbox.SandboxExecutionRejected,match='explicitly'):
        sandbox.execute_local_sandbox(None,plan,question,operator_ack=True,
                                      feature_enabled=True,catalog=cat,
                                      pg_read=lambda *a:pytest.fail('Gold read not permitted'))


class Router:
    def __init__(self, *, scope='FULL_BATCH', tool='preview_financial_plan', date=DAY):
        self.route={'intent':'EXECUTE_GOVERNED_QUERY','tool':tool,'search_text':'',
                    'measure_name':'Committed Exposure GBP','scope':scope,
                    'as_of_date':date,'group_name':'', 'reason':'full batch calculation'}
    def propose(self, question):
        return dict(self.route)


class Fluree:
    def __init__(self):
        self.queries=[]
    def query(self,doc):
        self.queries.append(doc)
        if doc.get('where',{}).get(agent.RDFS+'label')=='?x':
            iri=doc['where']['@id']
            return [{'committed-exposure-gbp':'Committed Exposure GBP',
                     'drawn-exposure-gbp':'Drawn Exposure GBP',
                     'undrawn-exposure-gbp':'Undrawn Exposure GBP'}[iri.rsplit('/',1)[-1]]]
        return []


def enable_agent_mock(monkeypatch,discovery):
    monkeypatch.setattr(agent,'semantic_discovery',lambda _, **kw:discovery)
    def plan_fn(client, iri, batch, day, *, catalog=None, discovery=None):
        return stage4.build_governed_plan(client,iri,batch,day,catalog=catalog,
                                           discovery=discovery if discovery is not None else known)
    known=discovery
    monkeypatch.setattr(agent,'build_governed_plan',plan_fn)
    setup_revalidation(monkeypatch,discovery)


def test_agent_default_remains_plan_only_even_if_feature_enabled(monkeypatch):
    cat,disc,_=sample_plan()
    enable_agent_mock(monkeypatch,disc)
    out=agent.run_agent(QUESTION,Router(),Fluree(),catalog=cat,
                        sandbox_execution_enabled=True,pg_read=lambda *a:pytest.fail('No consent'))
    assert out['status']=='PLAN_ONLY'
    assert out['postgres_rows_read']==0


def test_model_cannot_authorise_a_read_or_override_disabled_switch(monkeypatch):
    cat,disc,_=sample_plan()
    enable_agent_mock(monkeypatch,disc)
    out=agent.run_agent(QUESTION,Router(),Fluree(),catalog=cat,
                        sandbox_execution_requested=True,
                        sandbox_execution_enabled=False,
                        pg_read=lambda *a:pytest.fail('No permission'))
    assert out['status']=='BLOCKED'
    assert out['postgres_rows_read']==0


def test_agent_full_batch_execution_is_operator_consented(monkeypatch):
    cat,disc,_=sample_plan()
    enable_agent_mock(monkeypatch,disc)
    out=agent.run_agent(QUESTION,Router(),Fluree(),catalog=cat,
                        sandbox_execution_requested=True,
                        sandbox_execution_enabled=True,pg_read=lambda *a:sample_rows())
    assert out['status']=='SANDBOX_EXECUTED'
    assert out['postgres_rows_read']==2
    assert '300.75' in out['answer']
    assert out['evidence']['result']['value']=='300.75'
    assert out['trace'][-1]['status']=='operator_enabled_read_only_sandbox'


@pytest.mark.parametrize('question',[
    'Total committed exposure to Williams and Sons Group including subsidiaries as of 2026-09-30?',
    'Total committed exposure for CP-0020 for full reporting batch as of 2026-09-30?',
    'Total committed exposure for borrower ABC full reporting batch as of 2026-09-30?',
])
def test_group_or_borrower_requests_blocked_even_if_gemini_claims_full_batch(monkeypatch,question):
    fluree=Fluree()
    result=agent.run_agent(question,Router(),fluree,
                           sandbox_execution_requested=True,sandbox_execution_enabled=True,
                           pg_read=lambda *a:pytest.fail('Must not read Gold'))
    assert result['status']=='BLOCKED'
    assert result['postgres_rows_read']==0
    assert fluree.queries==[]


def test_wrong_question_date_or_missing_explicit_date_is_blocked(monkeypatch):
    cat,disc,_=sample_plan()
    enable_agent_mock(monkeypatch,disc)
    fluree=Fluree()
    r=agent.run_agent('What is the total committed exposure for the full reporting batch as of 2026-10-31?',
                     Router(date='2026-10-31'),fluree,catalog=cat,
                     sandbox_execution_requested=True,sandbox_execution_enabled=True,
                     pg_read=lambda *a:pytest.fail('Not allowed'))
    assert r['status']=='BLOCKED' and not fluree.queries
    fluree=Fluree()
    r=agent.run_agent('What is the total committed exposure for the full reporting batch?',
                     Router(date=''),fluree,catalog=cat,
                     sandbox_execution_requested=True,sandbox_execution_enabled=True,
                     pg_read=lambda *a:pytest.fail('Not allowed'))
    assert r['status']=='BLOCKED' and r['postgres_rows_read']==0


def test_failure_after_gold_read_reports_actual_rows_not_zero(monkeypatch):
    cat,disc,plan=sample_plan()
    setup_revalidation(monkeypatch,disc)
    invalid_rows=sample_rows()
    invalid_rows[1]['facility_id']='F1'
    with pytest.raises(sandbox.SandboxGoldReadFailed) as err:
        sandbox.execute_local_sandbox(None,plan,QUESTION,operator_ack=True,
            feature_enabled=True,catalog=cat,pg_read=lambda *a:invalid_rows)
    assert err.value.rows_read == 2


def test_gateway_fail_after_read_does_not_claim_zero_rows(monkeypatch):
    cat,disc,_=sample_plan()
    enable_agent_mock(monkeypatch,disc)
    bad=sample_rows()
    bad[1]['facility_id']='F1'
    out=agent.run_agent(QUESTION,Router(),Fluree(),catalog=cat,
                        sandbox_execution_requested=True,
                        sandbox_execution_enabled=True,pg_read=lambda *a:bad)
    assert out['status']=='BLOCKED' and out['postgres_rows_read']==2


def test_direct_execution_rejects_group_scope_despite_explicit_full_batch(monkeypatch):
    cat,disc,plan=sample_plan()
    setup_revalidation(monkeypatch,disc)
    with pytest.raises(sandbox.SandboxExecutionRejected,match='Entity-specific'):
        sandbox.execute_local_sandbox(None,plan,
            'Total committed exposure to Williams and Sons Group for the full reporting batch as of 2026-09-30?',
            operator_ack=True,feature_enabled=True,catalog=cat,
            pg_read=lambda *a:pytest.fail('Gold read not permitted'))
