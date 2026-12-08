"""Offline Stage 3 exact-IRI registry, derivation, taxonomy and safe query tests."""
import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from banklab_poc import redesign_stage3_measures as s3


@pytest.fixture
def registry():
    return s3.load_registry()


def test_registry_exact_five_and_taxonomy(registry):
    assert len(registry['measures'])==5
    assert registry['taxonomy']['exposure_is_measure'] is False
    assert [m['parent_class_iri'].split('/')[-1] for m in registry['measures']] == [
        'Exposure','Exposure','Exposure','GovernedMeasureConcept','GovernedMeasureConcept']
    assert len({m['measure_iri'] for m in registry['measures']}) == 5
    assert len({m['definition_iri'] for m in registry['measures']}) == 5
    assert all(m['governance_status'].endswith('NOT_AUTHORISED_FOR_AGENT_EXECUTION') for m in registry['measures'])


def test_exact_gold_field_iris_not_legacy(registry):
    contract=s3._canonical_fields()
    indexed={(f['gold_dataset'],f['gold_column']):f['ontology_iri'] for f in contract['fields']}
    names=['commitment_gbp','drawn_gbp','facility_id','margin_bps']
    expected=[indexed['gold.banklab_v2_credit_facilities',n] for n in names]
    assert registry['measures'][0]['formula']['field_iri']==expected[0]
    assert registry['measures'][1]['formula']['field_iri']==expected[1]
    assert registry['measures'][3]['formula']['field_iri']==expected[2]
    assert registry['measures'][4]['formula']['field_iri']==expected[3]
    for f in s3.measure_table(registry):
        assert not f['authorized_for_agent_execution']


def test_formula_uses_iri_and_cycles_or_unknown_are_rejected(tmp_path,registry):
    broken=copy.deepcopy(registry)
    broken['measures'][2]['formula']['inputs'][0]['measure_iri']='https://banklab.example/measure/unknown'
    p=tmp_path/'registry.json';p.write_text(json.dumps(broken))
    with pytest.raises(ValueError, match='Unknown measure IRI'):
        s3.load_registry(p)
    broken=copy.deepcopy(registry)
    broken['measures'][0]['formula']['field_iri']='https://banklab.example/ontology/credit/not-a-real-field'
    p.write_text(json.dumps(broken))
    with pytest.raises(ValueError, match='does not uniquely resolve'):
        s3.load_registry(p)


def test_live_binding_resolves_metadata_without_approval(registry):
    st2=s3._canonical_fields()
    names=sorted({x['gold_dataset'] for x in st2['fields']})
    assets=[{'asset_id':'DS-'+str(i), 'schema_name':'gold','object_name':n.split('.',1)[1],'active':True} for i,n in enumerate(names)]
    ds={n:a['asset_id'] for n,a in zip(names,assets)}
    fields=[{'asset_id':ds[f['gold_dataset']],'column_name':f['gold_column'],
             'field_id':'FIELD-'+str(i),'active':True} for i,f in enumerate(st2['fields'])]
    table,bound=s3.validate_live_catalogue(registry,{'assets':assets,'fields':fields})
    assert bound['live_catalogue_check']['all_22_ids_resolved']
    assert all(x['gold_field_id'] for row in table for x in row['gold_inputs'])
    assert all(not row['authorized_for_agent_execution'] for row in table)
    with pytest.raises(ValueError,match='unresolved/duplicate'):
        s3.validate_live_catalogue(registry,{'assets':assets,'fields':fields[1:]})


def fake_rows():
    return [
        {'batch_id':'banklab-v2-medallion-2026-09-30','as_of_date':'2026-09-30','facility_id':'A',
         'commitment_gbp':Decimal('100.00'),'drawn_gbp':Decimal('65.00'),'margin_bps':Decimal('120.00')},
        {'batch_id':'banklab-v2-medallion-2026-09-30','as_of_date':'2026-09-30','facility_id':'B',
         'commitment_gbp':Decimal('200.00'),'drawn_gbp':Decimal('110.00'),'margin_bps':None},
        {'batch_id':'banklab-v2-medallion-2026-09-30','as_of_date':'2026-09-30','facility_id':'C',
         'commitment_gbp':Decimal('100.00'),'drawn_gbp':Decimal('50.00'),'margin_bps':Decimal('90.00')},
    ]


def test_reference_calculations_and_undrawn_dependency(registry):
    output=s3.evaluate_rows(fake_rows(),registry,batch_id='banklab-v2-medallion-2026-09-30',as_of_date='2026-09-30')
    assert [o['value'] for o in output]==['400.00','225.00','175.00','3','105.00']
    assert output[2]['measure_iri']==registry['measures'][2]['measure_iri']
    assert all(o['row_count']==3 for o in output)
    for o in output: assert not o['authorized_for_agent_execution']


def test_incorrect_grain_and_incomplete_population_fail(registry):
    rows=fake_rows()
    rows[0]['as_of_date']='2026-09-29'
    with pytest.raises(ValueError,match='Mixed batches/dates'):
        s3.evaluate_rows(rows,registry,batch_id='banklab-v2-medallion-2026-09-30',as_of_date='2026-09-30')
    rows=fake_rows();rows[0]['facility_id']='B'
    with pytest.raises(ValueError,match='duplicate'):
        s3.evaluate_rows(rows,registry,batch_id='banklab-v2-medallion-2026-09-30',as_of_date='2026-09-30')
    rows=fake_rows();rows[0]['commitment_gbp']=None
    with pytest.raises(ValueError,match='NULL'):
        s3.evaluate_rows(rows,registry,batch_id='banklab-v2-medallion-2026-09-30',as_of_date='2026-09-30')
    with pytest.raises(ValueError,match='No validated'):
        s3.evaluate_rows([],registry,batch_id='banklab-v2-medallion-2026-09-30',as_of_date='2026-09-30')


def test_query_uses_canonical_iri_inputs_readonly(registry):
    sql,columns=s3.compile_read_only_query(registry)
    assert sql.startswith('SELECT ')
    assert 'FROM gold.banklab_v2_credit_facilities' in sql
    assert 'WHERE batch_id=%s AND as_of_date=%s' in sql
    assert 'LIMIT %s' in sql
    assert {'batch_id','as_of_date','facility_id','commitment_gbp','drawn_gbp','margin_bps'}==set(columns)
    assert all(x not in sql.upper() for x in (' INSERT ',' UPDATE ',' DELETE ',' DROP ',' CREATE '))


def test_stage4_graph_contains_only_correct_taxonomy_and_measure_links(registry):
    graph=s3.stage4_semantic_export(registry)
    nodes={x['@id']:x for x in graph['@graph']}
    exposure=registry['taxonomy']['exposure_class_iri']
    for m in registry['measures'][:3]:
        assert nodes[m['concept_class_iri']]['rdfs:subClassOf']['@id']==exposure
    assert all(nodes[m['concept_class_iri']]['rdfs:subClassOf']['@id']!=exposure for m in registry['measures'][3:])
    dep=nodes[registry['measures'][2]['definition_iri']]
    assert [x['@id'] for x in dep[registry['ontology_namespace']+'dependsOnMeasure']]==[registry['measures'][0]['definition_iri'],registry['measures'][1]['definition_iri']]
    assert registry['measures'][0]['measure_iri'] in nodes
    assert not any(x.get('rdf:type')=='owl:TransitiveProperty' for x in graph['@graph'])
    try:
        from rdflib import Graph, URIRef
        from rdflib.namespace import RDFS, RDF
    except ImportError: return
    g=Graph().parse(data=json.dumps(graph),format='json-ld')
    assert (URIRef(registry['measures'][0]['concept_class_iri']),RDFS.subClassOf,URIRef(exposure)) in g
    assert (URIRef(registry['measures'][0]['measure_iri']),RDF.type,URIRef(registry['measures'][0]['concept_class_iri'])) in g
    assert (URIRef(registry['measures'][0]['measure_iri']),RDF.type,URIRef(exposure)) not in g


def test_publish_candidate_files_are_nonexecuting(tmp_path):
    report=s3.publish_candidate(tmp_path)
    assert report['measures']==5 and report['exposure_subclasses']==3 and report['independent_measures']==2
    assert report['postgres_modified'] is False and report['fluree_loaded'] is False
    assert report['agent_execution_authorized'] is False
    assert len(report['files'])==2
    for file in report['files']:json.loads(Path(file).read_text())
    c=json.loads((tmp_path/'stage3_measures_contract.json').read_text())
    assert not c['live_execution_approved']
    assert not c['verified_stable_gold_ids']


def test_stage3_streamlit_is_wired_and_stage4_is_fluree():
    app=(Path(__file__).parents[1]/'app_redesign.py').read_text()
    assert '3 · Business Measures & Semantics' in app
    assert '4 · Fluree — Ontology & Reasoning' in app
    assert 'from banklab_poc.redesign_stage3_tab import render' in app
    ui=(Path(__file__).parents[1]/'banklab_poc'/'redesign_stage3_tab.py').read_text()
    assert '3A · Measure Ontology' in ui and '3B · Governed Measure Registry' in ui


def test_end_to_end_live_demo_uses_safe_projection_and_full_scope(registry):
    st2=s3._canonical_fields()
    names=sorted({x['gold_dataset'] for x in st2['fields']})
    assets=[{'asset_id':'DS-'+str(i), 'schema_name':'gold','object_name':n.split('.',1)[1],'active':True} for i,n in enumerate(names)]
    ds={n:a['asset_id'] for n,a in zip(names,assets)}
    fields=[{'asset_id':ds[f['gold_dataset']],'column_name':f['gold_column'],
             'field_id':'FIELD-'+str(i),'active':True} for i,f in enumerate(st2['fields'])]
    calls=[]
    def fake_read(query,params):
        calls.append((query,params))
        return fake_rows()
    out=s3.evaluate_live('banklab-v2-medallion-2026-09-30','2026-09-30',registry,
                         catalog={'assets':assets,'fields':fields},pg_read=fake_read)
    assert len(out)==5 and out[2]['value']=='175.00'
    assert len(calls)==1 and calls[0][0].startswith('SELECT ')
    assert len(calls[0][1])==3
    assert calls[0][1][-1]==s3.MAX_SNAPSHOT_ROWS+1
