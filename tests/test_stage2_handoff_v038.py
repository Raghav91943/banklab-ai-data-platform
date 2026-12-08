"""Offline Stage 2 → Stage 3 handoff tests. No database or ledger required."""
import json
from copy import deepcopy
from pathlib import Path

from banklab_poc import redesign_stage2_handoff as handoff


def test_contract_is_authoritative_fibo_first_and_22_fields():
    c=handoff.canonical_contract()
    rows=c['fields']
    assert len(rows)==22
    assert len({(x['gold_dataset'],x['gold_column']) for x in rows})==22
    assert {s:sum(x['ontology_source']==s for x in rows) for s in ['FIBO','BANKLAB','METADATA']} == {
        'FIBO':5,'BANKLAB':14,'METADATA':3}
    assert c['postgres_legacy_iri_bindings_are_not_primary'] is True
    assert all(x['gold_asset_id'] is None and x['gold_field_id'] is None for x in rows)
    assert all(not x['authorized_for_agent_execution'] for x in rows)


def test_metadata_fields_without_ontology_assertions_and_object_date():
    c=handoff.canonical_contract()
    for f in c['fields']:
        if f['ontology_source']=='METADATA':
            assert f['ontology_iri'] is None
        if f['gold_column']=='as_of_date':
            assert f['element_type']=='OBJECT_PROPERTY'
            assert f['projection_mechanism']=='OBJECT_LINK_REQUIRES_DATE_NODE'


def test_identity_resolution_and_no_implicit_approval():
    c=handoff.canonical_contract()
    datasets=sorted({r['gold_dataset'] for r in c['fields']})
    assets=[{'asset_id':f'GOLD-DS-{i}', 'schema_name':'gold',
             'object_name':ds.removeprefix('gold.'),'active':True} for i,ds in enumerate(datasets)]
    index={ds:a['asset_id'] for ds,a in zip(datasets,assets)}
    fields=[{'asset_id':index[f['gold_dataset']], 'column_name':f['gold_column'],
             'field_id':'GOLD-ATTR-'+str(i),'active':True} for i,f in enumerate(c['fields'])]
    old=[{'asset_id':x['asset_id'],'field_id':x['field_id'],'is_active':True,
          'mapping_scope':'FIELD','target_iri':'https://banklab.example/old/legacy'} for x in fields]
    bound=handoff.resolve_live_catalogue(c,assets,fields,old)
    assert bound['live_catalogue_check']['all_22_ids_resolved'] is True
    assert all(x['gold_field_id'] for x in bound['fields'])
    assert all(x['safe_for_agent_discovery'] for x in bound['fields'])
    assert all(not x['authorized_for_agent_execution'] for x in bound['fields'])
    assert any(x.get('registry_alignment')=='CANONICAL_TARGET_NOT_CURRENTLY_REGISTERED' for x in bound['fields'])


def test_identity_resolution_fails_closed_missing_duplicate_extra():
    c=handoff.canonical_contract()
    datasets=sorted({r['gold_dataset'] for r in c['fields']})
    assets=[{'asset_id':'ID'+str(i),'schema_name':'gold','object_name':x[5:],'active':True}
            for i,x in enumerate(datasets)]
    index={x:'ID'+str(i) for i,x in enumerate(datasets)}
    fields=[{'asset_id':index[f['gold_dataset']],'column_name':f['gold_column'],
             'field_id':'COL'+str(i),'active':True} for i,f in enumerate(c['fields'])]
    fields=fields[:-1]
    bound=handoff.resolve_live_catalogue(c,assets,fields)
    assert not bound['live_catalogue_check']['all_22_ids_resolved']
    assert not any(x['safe_for_agent_discovery'] for x in bound['fields'])
    fields.append(deepcopy(fields[0]))
    bound=handoff.resolve_live_catalogue(c,assets,fields)
    assert any(x['reason']=='MISSING_OR_DUPLICATE_ACTIVE_GOLD_FIELD' for x in bound['live_catalogue_check']['issues'])
    fields.append({'asset_id':index[datasets[0]],'column_name':'new_gold_field','field_id':'UNASSESSED','active':True})
    bound=handoff.resolve_live_catalogue(c,assets,fields)
    assert any(x['reason']=='UNASSESSED_ACTIVE_GOLD_FIELD' for x in bound['live_catalogue_check']['issues'])


def test_tbox_contains_only_explicitly_selected_local_axioms():
    tbox,manifest=handoff.test_tbox()
    assert manifest['selected_axiom_count']==34
    assert manifest['withheld_axioms']==8
    assert manifest['rejected_axioms']==4
    assert len(tbox['@graph'])==20
    assert not any('rdfs:subPropertyOf' in x or 'owl:inverseOf' in x or 'owl:equivalentClass' in x
                   for x in tbox['@graph'])
    a={x['@id']:x for x in tbox['@graph']}
    c='https://banklab.example/ontology/credit/'
    assert a[c+'CreditFacilityExposureSnapshot']['rdfs:subClassOf']['@id']==c+'GoldReportingRecord'
    assert a[c+'hasOriginalCurrencyCode']['rdfs:domain']['@id']==c+'GoldReportingRecord'
    assert a[c+'hasOriginalCurrencyCode']['rdfs:range']['@id'].endswith('#string')
    assert not any(x['@id'].startswith('https://spec.edmcouncil.org/fibo/') for x in tbox['@graph'])


def test_tbox_and_fixture_are_valid_jsonld_when_rdflib_available():
    try:
        from rdflib import Graph, URIRef
        from rdflib.namespace import RDF, RDFS
    except ImportError:
        return
    tbox,_=handoff.test_tbox()
    fixture,spec=handoff.reasoning_spec()
    g=Graph().parse(data=json.dumps(tbox),format='json-ld')
    a=Graph().parse(data=json.dumps(fixture),format='json-ld')
    c='https://banklab.example/ontology/credit/'
    assert (URIRef(c+'CreditFacilityExposureSnapshot'),RDFS.subClassOf,URIRef(c+'GoldReportingRecord')) in g
    fact=spec['expected_inferred_fact']
    assert (URIRef(fact['subject']),RDF.type,URIRef(fact['object'])) not in a
    assert len(a)==1


def test_handoff_outputs_are_stable_and_unexecuted(tmp_path):
    report=handoff.package_files(tmp_path)
    assert report['gold_fields']==22
    assert report['selected_axioms']==34
    assert len(report['files'])==5
    for name in report['files']:
        assert (tmp_path/name).is_file()
        json.loads((tmp_path/name).read_text())
    evidence=json.loads((tmp_path/'stage3_reasoning_evidence_spec.json').read_text())
    assert evidence['state']=='NOT_EXECUTED'
    assert evidence['negative_assertion_check']
