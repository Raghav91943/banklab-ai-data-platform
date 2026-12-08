"""Regression checks grounded in the uploaded metrics.yaml and Fluree loader.

All tests use local files/mocks and never connect to a live bank or model API.
"""
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import pytest
from banklab_poc import agent, fluree, certified_metrics as cm


HERE=Path(__file__).resolve().parents[1]


def test_uploaded_metric_exact_formulas_unchanged():
    cfg=cm.metric_config()
    assert set(cfg)==set(cm.ALLOWED_METRICS)
    assert 'SUM((f.commitment_amount - f.drawn_amount)' in cfg['undrawn_commitment']['aggregation_sql']
    assert 'f.margin_bps' in cfg['weighted_average_margin']['aggregation_sql']
    assert cfg['weighted_average_margin']['fibo_alignment']=='fibo-loan-ln:LoanInterestRate'
    for metric in cm.ALLOWED_METRICS:
        assert set(cfg[metric]['allowed_groupings'])==set(cm.ALLOWED_GROUPS)


def test_actual_loaded_parent_predicate_supported():
    assert fluree.is_control_edge('party/parent')
    assert fluree.is_control_edge('party/fiboControllingParty')


def test_legacy_query_joins_party_ids_in_fluree(monkeypatch):
    monkeypatch.setattr(fluree,'settings',SimpleNamespace(fluree_api='legacy',
        fluree_base='http://localhost:8090',fluree_ledger='bank/cib',
        fluree_token='',fluree_max_triples=1000))
    calls=[]
    def fake_post(url, **kw):
        assert url.endswith('/fdb/bank/cib/query')
        payload=kw['json'];calls.append(payload)
        select=payload['select']
        if select==['?child_id','?parent_id']:
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:[['CP-0010','CP-0006'],['CP-0011','CP-0010']])
        if select==['?facility_id','?party_id']:
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:[['FAC-00001','CP-0010']])
        if select==['?covenant_id','?facility_id']:
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:[['COV-00001','FAC-00001']])
        raise AssertionError(select)
    monkeypatch.setattr(fluree.requests,'post',fake_post)
    g=fluree.query_relationships(100,True,True)
    assert any(e['predicate']=='party/parent' and e['source']=='CP-0010' for e in g['edges'])
    assert any(e['predicate']=='facility/borrower' for e in g['edges'])
    assert any(e['predicate']=='facility/lender' for e in g['edges'])
    assert any(e['predicate']=='covenant/facility' for e in g['edges'])
    assert any(['?child','party/parent','?parent'] in c['where'] for c in calls)
    group=fluree.group_members('CP-0006')
    assert group['party_ids']==['CP-0006','CP-0010','CP-0011']
    assert len(group['relationship_evidence'])==2
    assert group['scope_verified'] is False


def test_bounded_parent_query_reports_incomplete(monkeypatch):
    monkeypatch.setattr(fluree,'settings',SimpleNamespace(fluree_api='legacy',
        fluree_base='http://localhost:8090',fluree_ledger='bank/cib',
        fluree_token='',fluree_max_triples=1))
    monkeypatch.setattr(fluree,'_post_legacy',lambda *a:[['CP-0010','CP-0006']])
    result=fluree.group_members('CP-0006')
    assert result['bounded_query_exhausted'] is True
    assert any('may be incomplete' in w for w in result['warnings'])


def test_numeric_internal_fluree_subjects_resolved():
    triples=[{'s':'100','p':'party/partyId','o':'CP-0010'},
             {'s':'101','p':'party/partyId','o':'CP-0006'},
             {'s':'100','p':'party/parent','o':'101'}]
    result=fluree.group_members('CP-0006',triples)
    assert result['party_ids']==['CP-0006','CP-0010']


@pytest.fixture
def fake_metric_db(monkeypatch):
    state={'currencies':['GBP','USD'],'fx':[{'from_ccy':'USD','rate_to_gbp':'0.8'}],
           'integrity':{'duplicate_facility_ids':0,'missing_critical_values':0,'missing_margin_values':0},
           'calls':[]}
    def read(query,params=None):
        state['calls'].append((query,params))
        if 'MAX(as_of_date)' in query:return [{'snapshot_date':date(2026,10,31)}]
        if 'COUNT(*)-COUNT(DISTINCT facility_id)' in query:return [state['integrity']]
        if 'SELECT DISTINCT currency' in query:return [{'currency':c} for c in state['currencies']]
        if 'SELECT from_ccy, rate_to_gbp' in query:return state['fx']
        return [{'portfolio_segment':'ALL_PORTFOLIO','active_facility_count':2,'calculated_metric':20}]
    monkeypatch.setattr(cm.pg,'_read',read)
    return state


def test_fx_allows_complete_rate_for_foreign_currency(fake_metric_db):
    data=cm.query_certified_metric('committed_exposure')
    assert 'error' not in data
    assert data['unit']=='GBP'
    assert data['fx_control']['fx_checked_currencies']==['GBP','USD']
    assert data['definition_status'].endswith('NOT_INDEPENDENTLY_CERTIFIED')


def test_fx_blocks_missing_foreign_currency_rate(fake_metric_db):
    fake_metric_db['fx']=[]
    assert 'FX controls failed' in cm.query_certified_metric('committed_exposure')['error']


def test_fx_blocks_duplicate_rates(fake_metric_db):
    fake_metric_db['fx']=[{'from_ccy':'USD','rate_to_gbp':'0.8'},
                          {'from_ccy':'USD','rate_to_gbp':'0.8'}]
    out=cm.query_certified_metric('committed_exposure')
    assert 'FX controls failed' in out['error']
    assert 'duplicates' in out['failures'][0]


def test_fx_blocks_bad_gbp_self_conversion(fake_metric_db):
    fake_metric_db['fx'].append({'from_ccy':'GBP','rate_to_gbp':0.9})
    assert 'GBP: self-conversion' in str(cm.query_certified_metric('funded_exposure'))


def test_weighted_margin_not_labelled_gbp(fake_metric_db):
    data=cm.query_certified_metric('weighted_average_margin')
    assert data['unit']=='basis points (bps)'


def test_snapshot_quality_failure_blocks_result(fake_metric_db):
    fake_metric_db['integrity']['duplicate_facility_ids']=1
    out=cm.query_certified_metric('committed_exposure')
    assert 'Snapshot grain' in out['error']
    assert not any('SELECT \'ALL_PORTFOLIO\'' in q for q,_ in fake_metric_db['calls'])


def test_only_approved_groupings_and_party_ids(fake_metric_db):
    assert 'error' in cm.query_certified_metric('committed_exposure',group_by='jurisdiction')
    assert 'error' in cm.query_certified_metric('committed_exposure',entity_ids=['invalid; DROP TABLE'])


def test_true_ablation_prevents_graph_and_semantics_leakage(monkeypatch):
    sw=agent.Switches(metadata=True,semantics=False,graph=False)
    assert 'get_group_members' not in agent.permitted_names(sw)
    assert 'get_semantics' not in agent.permitted_names(sw)
    monkeypatch.setattr(agent.fluree,'group_members',lambda *args:pytest.fail('graph should never run'))
    monkeypatch.setattr(agent.certified_metrics,'query_certified_metric',lambda *args:pytest.fail('metric should never run'))
    assert 'disabled' in agent.execute_tool('get_group_members',{'root_party_id':'CP-0006'},sw)['error']
    assert 'disabled' in agent.execute_tool('query_governed_metric',{'metric_name':'committed_exposure'},sw)['error']
