"""v0.6.8: graph ON/OFF is a real alternative relationship-source experiment."""
from __future__ import annotations
import copy
import json
from pathlib import Path

import pytest

from banklab_poc import redesign_stage5_relational_group as rg
from banklab_poc import redesign_stage5_group_execution as gx
from banklab_poc import redesign_stage5_experiment as exp
from banklab_poc import redesign_stage5_tab as ui
from test_stage5_group_execution_v066 import (fixture_plan, row_data, Q, BATCH, COUNTS, db_reader)
from test_stage5_group_verification_v065 import _schema_fixture
from test_stage5_capability_ui_v067 import FakeRouter, route
from banklab_poc.redesign_stage5_execution import SandboxExecutionRejected, SandboxGoldReadFailed


SCHEMA_ROWS=[{'column_name':name,'data_type':'text','is_nullable':'YES'}
             for name in ['party_id','legal_name','is_subsidiary_of']]


def relational_reader(sql, params):
    if 'FROM information_schema.columns' in sql:
        return _schema_fixture(sql,params)
    return db_reader(sql,params)


def execute_relational(monkeypatch, **kwargs):
    catalog,_,plan=fixture_plan(monkeypatch)
    return gx.execute_observed_group_sandbox(
        None,plan,Q,operator_ack=True,feature_enabled=True,
        relationship_mode='RELATIONAL',catalog=catalog,
        pg_read=kwargs.pop('pg_read',relational_reader),**kwargs)


def test_relational_group_discovery_matches_synthetic_reference_without_graph(monkeypatch):
    monkeypatch.setattr(gx,'run_group_verification',lambda **kw: pytest.fail('KG must not be called'))
    out=execute_relational(monkeypatch)
    assert out['status']=='SANDBOX_GROUP_EXECUTED'
    assert out['relationship_method']=='SILVER_RELATIONAL_METADATA'
    assert out['knowledge_graph_used_for_relationships'] is False
    assert out['source_relationship_ledger']=='silver.dim_counterparty'
    assert out['fluree_silver_membership_agree'] is None
    assert out['result']['value']=='2200.00'
    assert out['postgres_rows_read']==22
    assert len(out['entity_breakdown'])==7
    assert sum(x['facility_count'] for x in out['entity_breakdown'])==22
    assert out['relationship_metadata_evidence']['contract_status']=='POC_REGISTERED_NOT_LEGALLY_CERTIFIED'
    assert out['discovered_join_plan']['discovery_method']=='LIVE_SEMANTIC_ROLE_TO_PHYSICAL_RELATIONSHIP'
    assert out['group_scope_legally_certified'] is False


def test_relation_source_reports_silver_not_legacy_graph():
    out=rg.run_relational_group_verification(silver_read=relational_reader,gold_read=relational_reader)
    assert out['status']=='RELATIONAL_SCOPE_VERIFIED_NOT_AUTHORISED'
    assert out['graph_traversal_used'] is False
    assert out['relational_hierarchy']['group_members']==sorted(COUNTS)
    assert out['gold_join_counts']['group_facility_count']==22
    assert out['relationship_metadata']['source']=='SEMANTIC_CATALOGUE_DISCOVERY_AND_LIVE_POSTGRES_SCHEMA'
    assert out['financial_amount_columns_read'] is False


def test_missing_silver_relationship_column_blocks_before_financial_read(monkeypatch):
    calls=[]
    def reader(sql,params):
        calls.append(sql)
        if 'information_schema.columns' in sql:
            return [row for row in SCHEMA_ROWS if row['column_name']!='is_subsidiary_of']
        return relational_reader(sql,params)
    with pytest.raises(SandboxExecutionRejected,match='Relational'):
        execute_relational(monkeypatch,pg_read=reader)
    assert not any('AND borrower_party_id IN (' in sql for sql in calls)


def test_tampered_relationship_descriptor_blocks(monkeypatch,tmp_path):
    from banklab_poc import redesign_stage7_semantic_discovery as sd
    x=json.loads(sd.CATALOGUE.read_text())
    for edge in x['relationships']:
        if edge['relationship_kind']=='PARENT_REFERENCE':
            edge['source_field']='unknown_parent_field'
    file=tmp_path/'tampered_metadata.json'
    file.write_text(json.dumps(x))
    monkeypatch.setattr(sd,'CATALOGUE',file)
    out=rg.run_relational_group_verification(silver_read=relational_reader,gold_read=relational_reader)
    assert out['status']=='BLOCKED'
    assert 'missing' in out['blocker'].lower()


def test_parent_cycle_blocks_pre_financial(monkeypatch):
    def cycle(sql,params):
        rows=relational_reader(sql,params)
        if 'FROM silver.dim_counterparty' in sql:
            rows=copy.deepcopy(rows)
            for r in rows:
                if r['party_id']=='CP-0020':
                    r['is_subsidiary_of']='CP-0039'
        return rows
    with pytest.raises(SandboxExecutionRejected,match='Relational'):
        execute_relational(monkeypatch,pg_read=cycle)


def test_missing_group_facility_blocks_after_read(monkeypatch):
    def drift(sql,params):
        out=relational_reader(sql,params)
        if 'AND borrower_party_id IN (' in sql:
            return out[:-1]
        return out
    with pytest.raises(SandboxGoldReadFailed,match='row count') as err:
        execute_relational(monkeypatch,pg_read=drift)
    assert err.value.rows_read==21


def test_post_read_relationship_drift_blocks(monkeypatch):
    count=[0]
    def drift(sql,params):
        out=relational_reader(sql,params)
        if 'FROM silver.dim_counterparty' in sql:
            count[0]+=1
            if count[0]==2:
                out=copy.deepcopy(out)
                for r in out:
                    if r['party_id']=='CP-0087':
                        r['is_subsidiary_of']=None
        return out
    with pytest.raises(SandboxGoldReadFailed,match='changed during'):
        execute_relational(monkeypatch,pg_read=drift)


def test_graph_off_gateway_uses_relational_method(monkeypatch):
    captured=[]
    def stub(q, router, fluree, **kw):
        captured.append(kw)
        return {'status':'PLAN_ONLY','answer':'Validated','evidence':{},'trace':[],
                'fluree_queries':[],'postgres_rows_read':0}
    monkeypatch.setattr(exp,'run_agent',stub)
    out=exp.run_capability_experiment(Q,FakeRouter(route(scope='GROUP')),object(),
        capabilities=exp.Capabilities(knowledge_graph=False),
        sandbox_enabled=True,group_enabled=True,operator_submitted=True)
    assert out['status']=='PLAN_ONLY'
    assert captured[0]['group_relationship_mode']=='RELATIONAL'
    assert captured[0]['group_execution_requested'] is True
    assert captured[0]['sandbox_execution_requested'] is False


def test_graph_on_gateway_preserved(monkeypatch):
    captured=[]
    def stub(q, router, fluree, **kw):
        captured.append(kw)
        return {'status':'PLAN_ONLY','answer':'Validated','evidence':{},'trace':[],
                'fluree_queries':[],'postgres_rows_read':0}
    monkeypatch.setattr(exp,'run_agent',stub)
    exp.run_capability_experiment(Q,FakeRouter(route(scope='GROUP')),object(),
        capabilities=exp.Capabilities(knowledge_graph=True),
        sandbox_enabled=True,group_enabled=True,operator_submitted=True)
    assert captured[0]['group_relationship_mode']=='GRAPH'


def test_no_authorisation_even_in_relational_mode(monkeypatch):
    cat,_,plan=fixture_plan(monkeypatch)
    with pytest.raises(SandboxExecutionRejected,match='consent'):
        gx.execute_observed_group_sandbox(None,plan,Q,operator_ack=False,
            feature_enabled=True,relationship_mode='RELATIONAL',catalog=cat,
            pg_read=lambda *a:pytest.fail('No reads'))


def test_ui_only_graph_switch_and_persistent_question():
    code=Path(ui.__file__).read_text()
    assert "st.toggle('Knowledge Graph'" in code
    assert "toggle('Metadata'" not in code
    assert "toggle('Semantics'" not in code
    assert 'clear_on_submit=False' in code
    assert "st.session_state['stage5_last_question'] = question" in code
    assert 'graph' in code
