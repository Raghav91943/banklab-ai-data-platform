"""Acceptance checks: ontology/metadata-to-physical discovery, no baked Silver join."""
from __future__ import annotations
import copy
import json
from pathlib import Path
from datetime import date
import pytest

from banklab_poc import redesign_stage7_semantic_discovery as sd
from banklab_poc import redesign_stage5_relational_group as rg
from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage6_data_products as dp
from banklab_poc import redesign_stage5_group_verification as gv
from test_stage5_group_execution_v066 import COUNTS
from test_stage5_group_verification_v065 import transport

GOLD='gold.banklab_v2_credit_facilities'
BORROWER='https://banklab.example/ontology/credit/hasBorrowerPartyIdentifier'
PARENT='https://banklab.example/ontology/credit/hasObservedParentPartyIdentifier'


def manifest(tmp_path, change):
    data=json.loads(sd.CATALOGUE.read_text())
    change(data)
    path=tmp_path/'semantic_catalogue.json'
    path.write_text(json.dumps(data))
    return path


def test_default_catalogue_proposes_discovered_chain_not_an_executable_query():
    path=sd.discover_group_join_path(gold_dataset=GOLD,borrower_ontology_iri=BORROWER)
    assert path['source_dataset']=='silver.dim_counterparty'
    assert path['party_parent_key']=='is_subsidiary_of'
    assert path['gold_borrower_key']=='borrower_party_id'
    assert path['local_parent_ontology_iri']==PARENT
    assert path['semantic_relationship_evidence']['not_a_verified_fibo_equivalence'] is True
    assert path['permission_granted'] is False
    assert len(path['plan_sha256'])==64


def test_unfamiliar_silver_schema_works_by_manifest_change_without_python_change(tmp_path):
    def rename(d):
        for e in d['relationships']:
            if e['relationship_kind']=='BORROWER_REFERENCE':
                e['target_dataset']='silver.obligor_alternate'
                e['target_field']='legal_id'
            if e['relationship_kind']=='PARENT_REFERENCE':
                e['source_dataset']='silver.obligor_alternate'
                e['target_dataset']='silver.obligor_alternate'
                e['source_field']='parent_legal_id'
                e['target_field']='legal_id'
                e['display_field']='legal_display'
    f=manifest(tmp_path,rename)
    seen=[]
    parties=[{'party_id':pid,'legal_name':'Name '+pid,
              'is_subsidiary_of':'CP-0020' if pid!='CP-0020' else None}
             for pid in COUNTS]
    counts=[{'borrower_party_id':pid,'facility_count':n,'unique_facility_count':n}
            for pid,n in COUNTS.items() if n>0]
    def reader(sql,params):
        seen.append(sql)
        if 'information_schema.columns' in sql:
            schema,table,limit=params
            if (schema,table)==('silver','obligor_alternate'):
                fields=['legal_id','parent_legal_id','legal_display']
            elif (schema,table)==('gold','banklab_v2_credit_facilities'):
                fields=['borrower_party_id','batch_id','as_of_date','facility_id','commitment_gbp']
            else: raise AssertionError((schema,table))
            return [{'column_name':col,'data_type':'text','is_nullable':'YES'} for col in fields]
        if 'FROM silver.obligor_alternate' in sql:
            assert 'legal_id AS party_id' in sql
            assert 'parent_legal_id AS is_subsidiary_of' in sql
            assert 'ORDER BY legal_id LIMIT %s' in sql
            return parties
        if 'GROUP BY borrower_party_id' in sql:
            return counts
        if 'COUNT(DISTINCT facility_id)' in sql:
            return [{'total_facilities':sum(COUNTS.values()),
                     'unique_facilities':sum(COUNTS.values())}]
        raise AssertionError(sql)
    report=rg.run_relational_group_verification(
        silver_read=reader,gold_read=reader,metadata_path=f)
    assert report['status']=='RELATIONAL_SCOPE_VERIFIED_NOT_AUTHORISED',report.get('blocker')
    assert report['relationship_metadata']['source_dataset']=='silver.obligor_alternate'
    assert report['relationship_metadata']['parent_key']=='parent_legal_id'
    assert report['gold_join_counts']['group_facility_count']==22
    assert report['relational_hierarchy']['group_members']==sorted(COUNTS)
    assert not any('FROM silver.dim_counterparty' in query for query in seen)
    assert not any('fdb/bank/cib' in query for query in seen)


def test_duplicate_join_mapping_is_ambiguous_and_fails_closed(tmp_path):
    def change(d):
        parent=next(e for e in d['relationships'] if e['relationship_kind']=='PARENT_REFERENCE')
        d['relationships'].append(dict(parent,id='another-plausible-parent-path'))
    f=manifest(tmp_path,change)
    with pytest.raises(sd.DiscoveryRejected,match='unique'):
        sd.discover_group_join_path(gold_dataset=GOLD,borrower_ontology_iri=BORROWER,catalogue_path=f)


def test_missing_mapping_never_falls_back_to_fixed_silver_join(tmp_path):
    f=manifest(tmp_path,lambda d: d['relationships'].clear())
    with pytest.raises(sd.DiscoveryRejected,match='No unique'):
        sd.discover_group_join_path(gold_dataset=GOLD,borrower_ontology_iri=BORROWER,catalogue_path=f)


def test_unverified_equivalence_and_injected_identifiers_denied(tmp_path):
    def claimed_equivalence(d):
        d['relationships'][0]['fibo_mapping_status']='VERIFIED_EQUIVALENT_FIBO'
    bad=manifest(tmp_path,claimed_equivalence)
    with pytest.raises(sd.DiscoveryRejected,match='verified local semantic'):
        sd.load_semantic_catalogue(bad)
    def attempted_injection(d):
        d['relationships'][0]['source_field']='parent_id;DROP TABLE gold.x'
    bad=manifest(tmp_path,attempted_injection)
    with pytest.raises(sd.DiscoveryRejected,match='Untrusted'):
        sd.load_semantic_catalogue(bad)


def test_wrong_live_schema_blocks_before_party_or_money_read():
    path=sd.discover_group_join_path(gold_dataset=GOLD,borrower_ontology_iri=BORROWER)
    calls=[]
    def reader(sql,params):
        calls.append(sql)
        if 'information_schema.columns' in sql:
            return [{'column_name':'party_id','data_type':'text'}]
        raise AssertionError('No data query should be performed on invalid schema')
    with pytest.raises(sd.DiscoveryRejected,match='missing'):
        sd.validate_join_schema(path,read=reader)
    assert all('information_schema.columns' in q for q in calls)


def test_graph_predicate_selected_by_ontology_and_can_be_changed(tmp_path):
    alt='party/observedParentRef'
    def change(d): d['graph_relationships'][0]['predicate']=alt
    f=manifest(tmp_path,change)
    mapping=sd.discover_graph_predicate(PARENT,catalogue_path=f)
    assert mapping['predicate']==alt
    seen=[]
    def fake_transport(endpoint,query):
        seen.append(query)
        return transport(endpoint,query)
    out=gv.inspect_complete_legacy_group(graph_mapping=mapping,transport=fake_transport)
    assert out['predicate']==alt
    assert out['group_members']==sorted(COUNTS)
    assert all(alt in str(q['where']) or q['select']=='?partyId' for q in seen)


def test_group_sql_is_compiled_from_semantic_plan_and_manifest_only():
    from test_stage5_group_execution_v066 import fixture_plan,BATCH
    from unittest.mock import Mock
    class Monkeypatch:
        def setattr(self,*a):pass
    # The SQL compiler itself needs only a governor-built plan shape, not a DB.
    path=sd.discover_group_join_path(gold_dataset=GOLD,borrower_ontology_iri=BORROWER)
    plan={'gold_dataset':GOLD,'read_only_sql_template':
          'SELECT as_of_date, batch_id, commitment_gbp, facility_id FROM '
          + GOLD+' WHERE batch_id=%s AND as_of_date=%s ORDER BY facility_id LIMIT %s'}
    sql=sd.build_group_sql(plan,path,7)
    assert sql.count('%s')==10
    assert 'AND borrower_party_id IN (' in sql
    assert ';' not in sql
    with pytest.raises(sd.DiscoveryRejected):
        sd.build_group_sql(dict(plan,read_only_sql_template=plan['read_only_sql_template']+';DROP TABLE X'),path,7)


def test_registry_accepts_fourth_governed_exposure_without_python_change(tmp_path):
    existing=s3.load_registry()
    new=copy.deepcopy(existing['measures'][0])
    new.update({'measure_id':'M06','name':'Stress-Scenario Committed Exposure GBP',
        'measure_iri':'https://banklab.example/measure/stress-scenario-committed-gbp',
        'concept_class_iri':'https://banklab.example/ontology/measures/StressScenarioCommittedExposure',
        'definition_iri':'https://banklab.example/measure-definition/M06/v1',
        'business_definition':'Synthetic extension used only to prove registration can expand; not executable.'})
    existing['measures'].append(new)
    path=tmp_path/'measures.json';path.write_text(json.dumps(existing))
    result=s3.load_registry(path)
    parent=result['taxonomy']['exposure_class_iri']
    assert len([m for m in result['measures'] if m['parent_class_iri']==parent])==4
    assert result['measures'][-1]['governance_status']=='DESIGN_NOT_AUTHORISED_FOR_AGENT_EXECUTION'


def test_additional_unapproved_product_is_discoverable_not_executable(tmp_path):
    existing=dp.load_registry()
    new=copy.deepcopy(existing['products'][1])
    new.update({'product_id':'DP-EXTRA-003','name':'Extra catalogue only',
                'dataset':'gold.synthetic_new_asset','measure_ids':[],
                'lifecycle':'CATALOGUE_ONLY','allowlisted_scope':[]})
    existing['products'].append(new)
    existing.pop('contract_sha256',None)
    f=tmp_path/'products.json';f.write_text(json.dumps(existing))
    result=dp.load_registry(f)
    assert len(result['products'])==3
    assert new['product_id'] not in {p['product_id'] for p in result['products'] if p['allowlisted_scope']}


def test_live_fluree_crosswalk_missing_ontology_assertion_blocks(monkeypatch):
    path=sd.discover_group_join_path(gold_dataset=GOLD,borrower_ontology_iri=BORROWER)
    import banklab_poc.redesign_stage4_fluree as f
    monkeypatch.setattr(f,'select_iri',lambda *_args,**_kwargs:[])
    with pytest.raises(sd.DiscoveryRejected,match='Live Fluree ontology'):
        sd.validate_live_fluree_crosswalk(object(),path,field_contract=s3._canonical_fields())


def test_live_fluree_crosswalk_reports_exact_ontology_iri(monkeypatch):
    path=sd.discover_group_join_path(gold_dataset=GOLD,borrower_ontology_iri=BORROWER)
    import banklab_poc.redesign_stage4_fluree as f
    names={'borrower_party_id':BORROWER,'observed_parent_party_id':PARENT}
    def find(client,*,subject,predicate):
        for key,iri in names.items():
            if subject.endswith('/'+key):return [iri]
        return []
    monkeypatch.setattr(f,'select_iri',find)
    out=sd.validate_live_fluree_crosswalk(object(),path,field_contract=s3._canonical_fields())
    assert set(out['bindings'])=={'local_parent_ontology_iri','local_borrower_ontology_iri'}
    assert out['fibo_equivalence_asserted'] is False
