"""Offline fail-closed tests; NOT proof of actual Fluree/PostgreSQL execution."""
from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal

import pytest

from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage4_execution as e
from banklab_poc import redesign_stage4_fluree as f
from banklab_poc import redesign_stage4_graph as g
from banklab_poc import redesign_stage4_owl_lab as owl
from test_stage4_fluree_discovery_v050 import fake_catalogue, FakeQueryClient

BATCH = 'banklab-v2-medallion-2026-09-30'
DATE = '2026-09-30'
MEASURES = s3.load_registry()['measures']


def inputs():
    catalog = fake_catalogue()
    discovery = f.semantic_discovery(FakeQueryClient())
    # Reconcile simulated query bindings with simulated catalogue IDs, not real ones.
    assets = {a['asset_id']: a['object_name'] for a in catalog['assets']}
    id_by_key = {(assets[field['asset_id']], field['column_name']):field['field_id']
                 for field in catalog['fields']}
    for item in discovery['discovered_measures']:
        for binding in item['discovered_gold_fields']:
            table = binding['gold_dataset_iri'].rsplit('/',1)[-1]
            binding['stable_gold_field_id'] = id_by_key[(table,binding['gold_column'])]
    return catalog, discovery


def plan(iri=None):
    catalog, discovery = inputs()
    return e.build_governed_plan(None, iri or MEASURES[0]['measure_iri'], BATCH, DATE,
                                 catalog=catalog, discovery=discovery)


def sample_rows():
    return [
        {'batch_id':BATCH,'as_of_date':date(2026,9,30),'facility_id':'F1',
         'commitment_gbp':Decimal('100.50'),'drawn_gbp':Decimal('40.25')},
        {'batch_id':BATCH,'as_of_date':date(2026,9,30),'facility_id':'F2',
         'commitment_gbp':Decimal('200.25'),'drawn_gbp':Decimal('100.00')}
    ]


@pytest.mark.parametrize('index,expected_cols,expected_result',[
    (0, ['commitment_gbp'], '300.75'),
    (1, ['drawn_gbp'], '140.25'),
    (2, ['commitment_gbp','drawn_gbp'], '160.50')
])
def test_fluree_selected_plan_uses_only_required_gold_columns(index,expected_cols,expected_result):
    result = plan(MEASURES[index]['measure_iri'])
    query = result['read_only_sql_template']
    assert query.startswith('SELECT ') and ' WHERE batch_id=%s AND as_of_date=%s ' in query
    assert query.endswith('ORDER BY facility_id LIMIT %s')
    assert 'gold.banklab_v2_credit_facilities' in query
    assert 'DROP ' not in query and 'INSERT ' not in query
    assert len(result['gold_bindings']) == len(expected_cols)
    assert sorted(x['gold_column'] for x in result['gold_bindings']) == expected_cols
    assert result['authorized_for_agent_execution'] is False
    assert result['group_scope_verified'] is False
    assert result['parameter_values'] == [BATCH,DATE,s3.MAX_SNAPSHOT_ROWS+1]
    output = e._calculate_rows(result,sample_rows())
    assert output['value'] == expected_result
    assert output['row_count'] == 2
    if index==2:
        assert output['calculation_dependencies'] == {
            MEASURES[0]['measure_iri']:'300.75',MEASURES[1]['measure_iri']:'140.25'}


def test_fluree_dependency_closure_protects_undrawn_calculation():
    result = plan(MEASURES[2]['measure_iri'])
    assert result['measure_closure_iris'] == [m['measure_iri'] for m in MEASURES[:3]]


def test_discovered_input_must_match_live_gold_field_id():
    catalog, discovery = inputs()
    discovery['discovered_measures'][0]['discovered_gold_fields'][0]['stable_gold_field_id']='FORGED'
    with pytest.raises(e.PlanRejected,match='mismatch'):
        e.build_governed_plan(None,MEASURES[0]['measure_iri'],BATCH,DATE,
                              catalog=catalog,discovery=discovery)


def test_discovered_dataset_or_physical_column_must_match():
    catalog, discovery = inputs()
    discovery['discovered_measures'][0]['discovered_gold_fields'][0]['gold_column']='bad_sql_column'
    with pytest.raises(e.PlanRejected,match='mismatch'):
        e.build_governed_plan(None,MEASURES[0]['measure_iri'],BATCH,DATE,
                              catalog=catalog,discovery=discovery)


def test_dependency_tampering_is_rejected():
    catalog,discovery=inputs()
    discovery['discovered_measures'][2]['dependent_measure_iris']=[]
    with pytest.raises(e.PlanRejected,match='dependency'):
        e.build_governed_plan(None,MEASURES[2]['measure_iri'],BATCH,DATE,
                              catalog=catalog,discovery=discovery)


def test_agent_approval_cannot_be_forged_by_fluree_response():
    catalog,discovery=inputs()
    discovery['safe_to_execute']=True
    with pytest.raises(e.PlanRejected,match='non-executable'):
        e.build_governed_plan(None,MEASURES[0]['measure_iri'],BATCH,DATE,
                              catalog=catalog,discovery=discovery)


def test_only_fluree_discovered_measures_are_plannable():
    catalog,discovery=inputs()
    with pytest.raises(e.PlanRejected,match='not discovered'):
        e.build_governed_plan(None,MEASURES[4]['measure_iri'],BATCH,DATE,
                              catalog=catalog,discovery=discovery)


@pytest.mark.parametrize('batch,snapshot',[
    ("banklab-v2-medallion-2026-09-30';DROP TABLE X",DATE),
    (BATCH,'2026-10-01'),
    (BATCH,'2026-09-99'),
    ('',DATE),
])
def test_snapshot_scope_is_strict(batch,snapshot):
    with pytest.raises(e.PlanRejected):
        e._scope(batch,snapshot)


def test_partial_null_duplicate_and_wrong_date_populations_fail_closed():
    valid=plan()
    bad = sample_rows()
    bad[0]['commitment_gbp']=None
    with pytest.raises(ValueError):e._calculate_rows(valid,bad)
    bad = sample_rows()
    bad[1]['facility_id']='F1'
    with pytest.raises(e.PlanRejected,match='duplicate'):e._calculate_rows(valid,bad)
    bad = sample_rows()
    bad[1]['as_of_date']=date(2026,9,29)
    with pytest.raises(e.PlanRejected,match='mixed'):e._calculate_rows(valid,bad)
    with pytest.raises(e.PlanRejected,match='empty'):e._calculate_rows(valid,[])


def test_undrawn_rejects_drawn_greater_than_committed():
    p=plan(MEASURES[2]['measure_iri'])
    rows=sample_rows()
    rows[0]['drawn_gbp']=Decimal('999.99')
    with pytest.raises(e.PlanRejected,match='Drawn exposure exceeds'):e._calculate_rows(p,rows)


def test_operator_preview_requires_ack_and_revalidates_live_source(monkeypatch):
    with pytest.raises(e.PlanRejected,match='acknowledgement'):
        e.operator_read_only_preview(None,MEASURES[0]['measure_iri'],BATCH,DATE)
    cat,discovery=inputs()
    monkeypatch.setattr(e,'semantic_discovery',lambda _, **kw: discovery)
    seen=[]
    def pg_read(sql,params):
        seen.append((sql,params))
        return sample_rows()
    result=e.operator_read_only_preview(object(),MEASURES[0]['measure_iri'],BATCH,DATE,
                                        ack_operator=True,catalog=cat,pg_read=pg_read)
    assert result['result']['value']=='300.75'
    assert result['authorized_for_agent_execution'] is False
    assert result['postgres_modified'] is False
    assert len(seen)==1 and seen[0][1]==(BATCH,date(2026,9,30),50001)


def test_owl_fixture_is_valid_jsonld_no_business_relationship():
    doc=owl.fixture()
    assert f._preflight_jsonld_ids(doc,'owl-proof')>0
    data=str(doc)
    assert 'parent' not in data.lower() and 'ownership' not in data.lower()
    assert 'bank/cib' not in data
    assert 'inverseOf' in data


class FakeOwlQuery:
    def query(self,doc):
        where=doc['where']
        if owl.OWL+'inverseOf' in where: return [owl.INVERSE]
        if owl.FORWARD in where: return [owl.FIELD]
        if owl.INVERSE in where:
            return [owl.DATASET] if doc['reasoning']=='owl2rl' else []
        raise AssertionError('Unexpected query')


def test_owl_specific_inference_needs_on_only_delta():
    result=owl.verify_owl_inverse(FakeOwlQuery())
    assert result['validated_owl_specific_inference'] is True
    assert result['mode_off']==[] and result['mode_rdfs']==[]
    assert result['mode_owl2rl']==[owl.DATASET]
    assert result['not_a_verified_business_relationship'] is True


def test_no_false_owl_success_if_rdfs_already_returns_reverse():
    class BadFake(FakeOwlQuery):
        def query(self,doc):
            if owl.INVERSE in doc['where']:
                return [owl.DATASET]
            return super().query(doc)
    assert owl.verify_owl_inverse(BadFake())['validated_owl_specific_inference'] is False


def test_owl_bootstrap_is_dedicated_ledger_only(monkeypatch):
    cli=owl.OwlProofClient()
    calls=[]
    def fake_probe():
        cli.api_path='/v1/fluree'
        return {'compatible':True}
    monkeypatch.setattr(cli,'require_v4',fake_probe)
    def fake_request(method,path,body=None):
        calls.append((method,path,body))
        return {'ledger_id':owl.OWL_LEDGER,'t':len(calls)-1}
    monkeypatch.setattr(cli,'_request',fake_request)
    monkeypatch.setattr(cli,'query',lambda doc:[owl.FIELD])
    result=owl.bootstrap_fixture(cli)
    assert result['asserted_forward_link_verified']
    assert calls[0]==('POST','/v1/fluree/create',{'ledger':owl.OWL_LEDGER})
    assert owl.OWL_LEDGER in calls[1][1]
    assert all('bank/cib' not in x[1] and 'v052' not in x[1] for x in calls)
