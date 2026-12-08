"""5D capability isolation and streamlined interface checks (offline)."""
from pathlib import Path
from types import SimpleNamespace
import pytest
from banklab_poc import redesign_stage5_experiment as exp
from banklab_poc import redesign_stage5_tab as ui

GROUP_Q = 'What is total committed exposure in GBP to CP-0020 including all subsidiaries as of 2026-09-30?'
FULL_Q = 'What is total committed exposure GBP for the full reporting batch as of 2026-09-30?'
DISC_Q = 'Which Gold field supports Committed Exposure GBP?'
CONCEPT_Q = 'What is Committed Exposure in our ontology?'


def route(intent='EXECUTE_GOVERNED_QUERY', scope='FULL_BATCH'):
    tools = {'EXECUTE_GOVERNED_QUERY': 'preview_financial_plan',
             'DISCOVER_GOVERNED_DATA': 'discover_measure',
             'EXPLORE_KNOWLEDGE': 'explore_ontology'}
    return dict(intent=intent, tool=tools[intent], search_text='Exposure',
                measure_name='Committed Exposure GBP', scope=scope,
                as_of_date='2026-09-30', group_name='Williams and Sons Group',
                reason='Question identifies requested business measure and scope')


class FakeRouter:
    def __init__(self, r):
        self.r = r
        self.calls = 0
    def propose(self, question):
        self.calls += 1
        return self.r


def stub_baseline(monkeypatch):
    passed = []
    def fake(question, router, fluree, **kwargs):
        passed.append(kwargs)
        assert router.propose(question) == kwargs.get('expected_decision', router.decision)
        return dict(status='PLAN_ONLY', answer='Validated plan, no rows',
                    evidence={'plan_sha256': 'test'}, fluree_queries=[],
                    trace=[], postgres_rows_read=0)
    monkeypatch.setattr(exp, 'run_agent', fake)
    return passed


def test_capability_values_strict():
    assert exp.Capabilities().as_dict() == {'metadata': True, 'semantics': True, 'knowledge_graph': True}
    with pytest.raises(ValueError):
        exp.Capabilities(metadata=1)


@pytest.mark.parametrize('missing,flag',[
    (exp.Capabilities(metadata=False), 'metadata'),
    (exp.Capabilities(semantics=False), 'semantics'),
])
def test_financial_dependencies_fail_closed_without_gold(monkeypatch, missing, flag):
    monkeypatch.setattr(exp,'run_agent',lambda *_args, **_kwargs: pytest.fail('Must not call baseline'))
    out = exp.run_capability_experiment(FULL_Q,FakeRouter(route()), object(), capabilities=missing,
                                        sandbox_enabled=True, operator_submitted=True)
    assert out['status']=='BLOCKED'
    assert out['postgres_rows_read']==0
    assert out['evidence']['disabled_capabilities']==[flag]


def test_group_routes_to_relational_silver_when_kg_off(monkeypatch):
    calls=stub_baseline(monkeypatch)
    out=exp.run_capability_experiment(GROUP_Q,FakeRouter(route(scope='GROUP')),object(),
                                      capabilities=exp.Capabilities(knowledge_graph=False),
                                      sandbox_enabled=True,group_enabled=True,operator_submitted=True)
    assert out['status']=='PLAN_ONLY'
    assert calls[0]['group_execution_requested'] is True
    assert calls[0]['group_relationship_mode']=='RELATIONAL'
    assert calls[0]['sandbox_execution_requested'] is False


def test_full_batch_without_kg_can_still_execute_when_enabled(monkeypatch):
    calls=stub_baseline(monkeypatch)
    router=FakeRouter(route())
    out=exp.run_capability_experiment(FULL_Q,router,object(),
                capabilities=exp.Capabilities(knowledge_graph=False),
                sandbox_enabled=True,group_enabled=True,operator_submitted=True)
    assert out['status']=='PLAN_ONLY'
    assert router.calls==1
    assert calls[0]['sandbox_execution_requested'] is True
    assert calls[0]['group_execution_requested'] is False


def test_group_baseline_only_acks_with_both_flags_and_button(monkeypatch):
    calls=stub_baseline(monkeypatch)
    for flag,submit in [(True,True),(True,False),(False,True)]:
        router=FakeRouter(route(scope='GROUP'))
        exp.run_capability_experiment(GROUP_Q,router,object(),
              sandbox_enabled=True, group_enabled=flag,operator_submitted=submit)
        assert calls[-1]['group_execution_requested'] == (flag and submit)
        assert calls[-1]['sandbox_execution_requested'] is False
        assert router.calls==1


def test_fullbatch_cannot_ack_without_operator_submit(monkeypatch):
    calls=stub_baseline(monkeypatch)
    exp.run_capability_experiment(FULL_Q,FakeRouter(route()),object(),
                                  sandbox_enabled=True, operator_submitted=False)
    assert calls[-1]['sandbox_execution_requested'] is False


def test_semantics_off_concept_partial_no_queries(monkeypatch):
    monkeypatch.setattr(exp,'run_agent',lambda *_args, **_kwargs: pytest.fail('No semantic access'))
    out=exp.run_capability_experiment(CONCEPT_Q,FakeRouter(route(intent='EXPLORE_KNOWLEDGE')),
                                      object(),capabilities=exp.Capabilities(semantics=False))
    assert out['status']=='PARTIAL'
    assert out['fluree_queries']==[]


def test_metadata_off_discovery_uses_semantics_but_not_catalog_or_gold(monkeypatch):
    calls=[]
    monkeypatch.setattr(exp,'semantic_discovery',lambda proxy:
        {'source':'LIVE_FLUREE','discovered_measures':[]})
    monkeypatch.setattr(exp,'_select_measure',lambda discovery, proxy, name:
        ({'measure_iri':'urn:meas:m01'},'Committed Exposure GBP'))
    monkeypatch.setattr(exp,'run_agent',lambda *_args, **_kwargs: pytest.fail('No calculation'))
    out=exp.run_capability_experiment(DISC_Q,FakeRouter(route(intent='DISCOVER_GOVERNED_DATA')),
        object(), capabilities=exp.Capabilities(metadata=False))
    assert out['status']=='PARTIAL'
    assert out['evidence']['physical_gold_bindings_verified'] is False
    assert out['postgres_rows_read']==0


def test_question_retained_and_blue_agent_button():
    text=Path(ui.__file__).read_text()
    assert 'clear_on_submit=False' in text
    assert "key='stage5_question'" in text
    assert 'clear_on_submit=True' not in text
    assert 'st.checkbox(' not in text
    assert "st.toggle('Knowledge Graph'" in text
    assert "toggle('Metadata'" not in text and "toggle('Semantics'" not in text
    assert "st.form_submit_button('Ask governed agent'" in text
    assert '#2563eb' in text and '#1d4ed8' in text
    assert 'run_capability_experiment(' in text
    assert 'stage5d_history' in text


def test_presented_group_amount_is_from_evidence_not_benchmark():
    out={'status':'SANDBOX_GROUP_EXECUTED','answer':'raw backend warning',
         'evidence':{'result':{'value':'12345.67','unit':'GBP'}}}
    assert ui._summary(out)=='£12,345.67'
    assert ui._summary({'status':'BLOCKED','answer':'No evidence'})=='No evidence'
    assert ui._fmt_gbp('not-a-number') is None


def test_real_agent_path_plan_only_without_operator_submit(monkeypatch):
    from test_stage5_sandbox_execution_v063 import Router, Fluree, enable_agent_mock, sample_plan
    cat, discovery, _ = sample_plan()
    enable_agent_mock(monkeypatch, discovery)
    out = exp.run_capability_experiment(FULL_Q, Router(), Fluree(), catalog=cat,
            sandbox_enabled=True, operator_submitted=False,
            pg_read=lambda *_:pytest.fail('No Gold read without submission'))
    assert out['status'] == 'PLAN_ONLY'
    assert out['postgres_rows_read'] == 0
    assert out['trace'][0]['step'] == 'capability_gateway'


def test_real_agent_path_per_run_operator_submit_executes_local_gold(monkeypatch):
    from test_stage5_sandbox_execution_v063 import (
        Router, Fluree, enable_agent_mock, sample_plan, sample_rows,
    )
    cat, discovery, _ = sample_plan()
    enable_agent_mock(monkeypatch, discovery)
    reads = []
    def reader(sql, params):
        reads.append(sql)
        return sample_rows()
    out = exp.run_capability_experiment(FULL_Q, Router(), Fluree(), catalog=cat,
            sandbox_enabled=True, operator_submitted=True, pg_read=reader)
    assert out['status'] == 'SANDBOX_EXECUTED'
    assert out['evidence']['result']['value'] == '300.75'
    assert len(reads) == 1 and reads[0].startswith('SELECT ')
    assert out['evidence']['production_agent_authorised'] is False
