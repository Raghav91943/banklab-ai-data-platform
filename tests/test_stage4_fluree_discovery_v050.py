"""Offline Stage 4 regression checks. Not proof of live Fluree reasoning."""
import json
from pathlib import Path

import pytest

from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage4_graph as g
from banklab_poc import redesign_stage4_fluree as f


def fake_catalogue():
    s=s3._canonical_fields()
    names=sorted({row['gold_dataset'] for row in s['fields']})
    assets=[{'asset_id':'DS-'+str(i),'schema_name':'gold',
             'object_name':name.split('.',1)[1],'active':True} for i,name in enumerate(names)]
    ref={name:item['asset_id'] for name,item in zip(names,assets)}
    fields=[{'asset_id':ref[row['gold_dataset']],'column_name':row['gold_column'],
             'field_id':'FIELD-'+str(i),'active':True}
            for i,row in enumerate(s['fields'])]
    return {'assets':assets,'fields':fields}


def test_22_metadata_fields_and_original_fibo_first_mappings():
    doc=g.build_metadata_graph()
    nodes={n['@id']:n for n in doc['@graph']}
    expected=s3._canonical_fields()['fields']
    for e in expected:
        key=g._field_iri(e['gold_dataset'],e['gold_column'])
        assert key in nodes
        n=nodes[key]
        assert n[g.META+'physicalColumn']==e['gold_column']
        assert n[g.META+'agentExecutionAuthorized'] is False
        if e['ontology_iri']:
            assert n[g.META+'mapsToOntologyTerm']=={'@id':e['ontology_iri']}
        else:
            assert g.META+'mapsToOntologyTerm' not in n
    assert len([n for n in doc['@graph'] if n.get(g.META+'physicalColumn')])==22
    assert len([n for n in doc['@graph'] if n.get(g.META+'mappingStatus')=='TECHNICAL_METADATA_ONLY'])==3


def test_gold_id_binding_reads_catalogue_but_never_grants_approval(tmp_path):
    report=g.prepare(output_dir=tmp_path,verify_live=True,catalog=fake_catalogue())
    assert report['stable_gold_ids_verified']
    doc=json.loads((tmp_path/'stage4_metadata_and_measures_TEST_ONLY.jsonld').read_text())
    nodes={n['@id']:n for n in doc['@graph']}
    for x in s3._canonical_fields()['fields']:
        node=nodes[g._field_iri(x['gold_dataset'],x['gold_column'])]
        assert node[g.META+'stableGoldFieldId'].startswith('FIELD-')
        assert not node[g.META+'agentExecutionAuthorized']
    assert report['agent_execution_authorized'] is False
    assert report['postgres_modified'] is False
    assert report['fluree_loaded'] is False


def test_candidate_graph_keeps_five_measures_exposure_subclasses(tmp_path):
    g.prepare(output_dir=tmp_path)
    from rdflib import Graph, URIRef
    from rdflib.namespace import RDF,RDFS
    gr=Graph()
    for name in ('stage4_banklab_tbox_TEST_ONLY.jsonld',
                 'stage4_metadata_and_measures_TEST_ONLY.jsonld',
                 'stage4_abox_fixture_TEST_ONLY.jsonld'):
        gr.parse(str(tmp_path/name),format='json-ld')
    r=s3.load_registry()
    exposure=URIRef(r['taxonomy']['exposure_class_iri'])
    for measure in r['measures'][:3]:
        assert (URIRef(measure['concept_class_iri']),RDFS.subClassOf,exposure) in gr
        assert (URIRef(measure['measure_iri']),RDF.type,exposure) not in gr
    for measure in r['measures'][3:]:
        assert (URIRef(measure['concept_class_iri']),RDFS.subClassOf,exposure) not in gr
    assert (URIRef(g.DEMO+'FAC-DEMO-001'),RDF.type,URIRef('https://banklab.example/ontology/credit/GoldReportingRecord')) not in gr
    assert len(gr)>200


def test_no_gold_financial_values_or_unapproved_inference(tmp_path):
    g.prepare(output_dir=tmp_path)
    data='\n'.join(p.read_text() for p in tmp_path.glob('*.jsonld'))
    assert 'owl:equivalentProperty' not in data
    assert 'owl:TransitiveProperty' not in data
    assert 'bank/cib' not in data
    assert '679350000' not in data
    assert '572219000' not in data



def test_blocked_relationships_are_described_not_asserted(tmp_path):
    g.prepare(output_dir=tmp_path)
    nodes=json.loads((tmp_path/'stage4_metadata_and_measures_TEST_ONLY.jsonld').read_text())['@graph']
    relationships=[x for x in nodes if x.get('@type')==g.META+'RelationshipDescriptor']
    assert len(relationships)==4
    assert sum('BLOCKED' in r[g.META+'relationshipStatus'] for r in relationships)==3
    assert all(r[g.META+'traversalPermitted'] is False for r in relationships)
    assert all(g.META+'joinEvidence' in r for r in relationships)


def test_fibo_source_inventory_is_not_fibo_ontology(tmp_path):
    manifest=g.prepare(output_dir=tmp_path)
    assert len(manifest['fibo_source_term_inventory'])==9
    assert manifest['fibo_selective_source_extracted'] is False
    assert manifest['fibo_import_closure_verified'] is False
    assert not (tmp_path/'stage4_fibo_selective_TEST_ONLY.jsonld').exists()


def test_fibo_selective_real_rdf_source_extraction_requires_modules(tmp_path):
    with pytest.raises(FileNotFoundError):
        g.build_fibo_selective_slice(tmp_path)
    from rdflib import Graph, URIRef, Literal
    from rdflib.namespace import RDF,RDFS,OWL
    for relative in ['FND/Accounting/CurrencyAmount.rdf','FND/Relations/Relations.rdf',
                     'FND/DatesAndTimes/FinancialDates.rdf','FBC/DebtAndEquities/Debt.rdf']:
        p=tmp_path/relative;p.parent.mkdir(parents=True,exist_ok=True)
        gr=Graph()
        for item in g.fibo_source_inventory():
            if '/'+relative.rsplit('/',1)[1].replace('.rdf','/') in item['iri']:
                gr.add((URIRef(item['iri']),RDF.type, OWL.Class if 'Class' in item['type'] else OWL.DatatypeProperty))
                gr.add((URIRef(item['iri']),RDFS.label,Literal(item['name'])))
        # All inventory terms assigned by appropriate FIBO namespace.
        gr.serialize(destination=str(p),format='xml')
    # Fixtures exercise extraction only; they are not real pinned FIBO files.
    selective, manifest = g.build_fibo_selective_slice(tmp_path)
    assert manifest['selected_term_count']==9
    assert manifest['extracted_triples']>=9
    assert manifest['import_closure_verified'] is False
    assert selective['@graph']


def test_local_http_only():
    for url in ('https://example.org','http://192.168.1.1:8090','file:///etc/passwd',
                'http://127.0.0.1:8090/v1/fluree','http://localhost:8090?token=abc'):
        with pytest.raises(ValueError):f.FlureeV4(url)
    assert f.FlureeV4('http://localhost:8090').origin=='http://localhost:8090'


def test_unknown_fluree_version_does_not_claim_compatibility(monkeypatch):
    client=f.FlureeV4()
    def fake_request(method,path,body=None):
        raise f.FlureeNotReady('404 missing well-known')
    monkeypatch.setattr(client,'_request',fake_request)
    outcome=client.probe()
    assert outcome['compatible'] is False
    with pytest.raises(f.FlureeNotReady):client.require_v4()


def test_cannot_write_without_source_fibo_or_gold_ids(tmp_path,monkeypatch):
    g.prepare(output_dir=tmp_path)
    c=f.FlureeV4()
    monkeypatch.setattr(c,'require_v4',lambda:{'compatible':True})
    with pytest.raises(f.FlureeNotReady,match='22 live Gold IDs'):
        c.bootstrap_isolated(tmp_path)
    g.prepare(output_dir=tmp_path,verify_live=True,catalog=fake_catalogue())
    with pytest.raises(f.FlureeNotReady,match='Pinned source-backed'):
        c.bootstrap_isolated(tmp_path)



def test_bootstrap_targets_only_new_fixed_ledger(tmp_path,monkeypatch):
    import hashlib
    m=g.prepare(output_dir=tmp_path,verify_live=True,catalog=fake_catalogue())
    fibo={'@context':g.CONTEXT,'@graph':[{'@id':'https://example.org/verified-by-mock','@type':'owl:Class'}]}
    raw=(json.dumps(fibo,indent=2)+'\n').encode()
    (tmp_path/'stage4_fibo_selective_TEST_ONLY.jsonld').write_bytes(raw)
    m['files_sha256']['stage4_fibo_selective_TEST_ONLY.jsonld']=hashlib.sha256(raw).hexdigest()
    m['fibo_selective_source_extracted']=True
    (tmp_path/'stage4_manifest.json').write_text(json.dumps(m))
    c=f.FlureeV4()
    def fake_probe():
        c.api_path='/v1/fluree'
        return {'compatible':True}
    monkeypatch.setattr(c,'require_v4',fake_probe)
    seen=[]
    def request(method,path,body=None):
        seen.append((method,path,body))
        return {'ledger':f.LEDGER,'t':len(seen)-1}
    monkeypatch.setattr(c,'_request',request)
    def query(doc):
        if doc.get('select')=='?type':
            return [doc['where']['@id'] == g.DEMO+'FAC-DEMO-001' and
                    'https://banklab.example/ontology/credit/CreditFacilityExposureSnapshot' or
                    s3.load_registry()['measures'][0]['concept_class_iri']]
        raise AssertionError('Unexpected query')
    monkeypatch.setattr(c,'query',query)
    answer=c.bootstrap_isolated(tmp_path)
    assert len(answer['validated_assertions'])==2
    assert answer['created_ledger']==f.LEDGER
    assert seen[0]==('POST','/v1/fluree/create',{'ledger':f.LEDGER})
    assert len(seen)==5
    assert all('bank/cib' not in path for _,path,_ in seen)
    assert all(f.LEDGER in path for _,path,_ in seen[1:])



class FakeQueryClient:
    """Deterministic query fixture; does NOT simulate actual Fluree's proof or performance."""
    def __init__(self):
        self.r=s3.load_registry()
        self.stage2=s3._canonical_fields()
    def query(self,doc):
        where=doc['where']; variable=doc['select'][0]
        assert variable=='?x'
        if '@type' in where:
            target=where['@type']
            root=self.r['taxonomy']['root_class_iri']
            exp=self.r['taxonomy']['exposure_class_iri']
            if target==exp:
                if doc['reasoning']=='none':return []
                return [m['measure_iri'] for m in self.r['measures'][:3]]
            if target.endswith('GoldReportingRecord'):
                if doc['reasoning']=='none':return []
                return [g.DEMO+'FAC-DEMO-001']
            raise AssertionError('Unexpected class')
        subject=where['@id'];pred=next(k for k in where if k!='@id')
        measures=self.r['measures']
        if pred==g.MEAS+'hasGovernedDefinition':
            return [next(m['definition_iri'] for m in measures if m['measure_iri']==subject)]
        if pred==g.MEAS+'usesGoldField':
            m=next(m for m in measures if m['definition_iri']==subject)
            return [g._field_iri(self.r['calculation_scope']['gold_dataset'],x['gold_column'])
                    for x in s3.measure_table(self.r)[int(m['measure_id'][1:])-1]['gold_inputs']]
        if pred in (g.MEAS+'dependsOnMeasure',g.MEAS+'dependsOnMeasureIRI'):
            m=next(m for m in measures if m['definition_iri']==subject)
            deps=s3._measure_references(m['formula'])
            if pred.endswith('dependsOnMeasureIRI'):
                return deps
            return [next(x['definition_iri'] for x in measures if x['measure_iri']==iri) for iri in deps]
        base=g._catalogue_iri(self.r['calculation_scope']['gold_dataset'])
        if pred==g.META+'fieldInDataset':return [base]
        col=subject.rsplit('/',1)[-1]
        if pred==g.META+'physicalColumn':return [col]
        if pred==g.META+'stableGoldFieldId':return ['FIELD-'+col]
        if pred==g.META+'mapsToOntologyTerm':
            return [next(x['ontology_iri'] for x in self.stage2['fields']
                         if x['gold_dataset']==self.r['calculation_scope']['gold_dataset'] and x['gold_column']==col)]
        raise AssertionError('Unexpected query: '+str(doc))


def test_evidence_requires_real_query_deltas():
    result=f.reasoning_experiment(FakeQueryClient())
    assert result['validated_three_exposure_inferences']
    assert result['validated_facility_snapshot_inference']
    assert len(result['newly_inferred'])==3
    assert all('reconstructed' in e['explanation_source'] for e in result['evidence'])


def test_discovery_comes_from_query_and_stays_unauthorised():
    result=f.semantic_discovery(FakeQueryClient())
    assert len(result['discovered_measures'])==3
    assert result['safe_to_execute'] is False
    by={m['measure_iri']:m for m in result['discovered_measures']}
    r=s3.load_registry()
    assert len(by[r['measures'][0]['measure_iri']]['discovered_gold_fields'])==1
    assert by[r['measures'][2]['measure_iri']]['discovered_gold_fields']==[]
    assert len(by[r['measures'][2]['measure_iri']]['dependent_measure_definition_iris'])==2
    assert set(by[r['measures'][2]['measure_iri']]['dependent_measure_iris'])=={r['measures'][0]['measure_iri'],r['measures'][1]['measure_iri']}
    assert all(not m['authorized_for_agent_execution'] for m in result['discovered_measures'])


def test_unknown_measure_fails_closed():
    class BadClient(FakeQueryClient):
        def query(self,doc):
            if '@type' in doc['where']:
                return ['https://bad.invalid/unknown-measure']
            return super().query(doc)
    with pytest.raises(f.FlureeNotReady,match='unknown measure IRI'):
        f.semantic_discovery(BadClient())


def test_stage4_ui_wiring_exists_without_changing_stage3():
    root=Path(__file__).parents[1]
    code=(root/'app_redesign.py').read_text()
    assert 'from banklab_poc.redesign_stage4_tab import render' in code
    assert '3 · Business Measures & Semantics' in code
    assert '4 · Fluree — Ontology & Reasoning' in code
    assert (root/'banklab_poc'/'redesign_stage4_tab.py').exists()


def test_stage4_streamlit_offline_screen_smoke(monkeypatch):
    """Stage 4 UI should render even when no live Fluree data is loaded."""
    import sys
    from banklab_poc import redesign_stage4_tab as tab

    class UI:
        def __init__(self):
            self.session_state={}
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def columns(self,num):return [self for _ in (num if isinstance(num,list) else range(num))]
        def selectbox(self,label,values,**kw):return list(values)[0]
        def button(self,*args,**kwargs):return False
        def expander(self,*args,**kwargs):return self
        def __getattr__(self,name):
            return lambda *a,**kw: None
    monkeypatch.setitem(sys.modules,'streamlit',UI())
    tab.render()


def test_fluree_jsonld_iri_binding_shape():
    # Real Fluree v4 tabular JSON-LD SELECT can return [{"@id": ...}].
    assert f._values([[{'@id':'https://example.org/thing'}]],'?x')==['https://example.org/thing']
    assert f._values([[{'@value':'my-column'}]],'?x')==['my-column']
    assert f._values({'results':{'bindings':[{'x':{'type':'uri','value':'https://example.org/f'}}]}},'?x')==['https://example.org/f']
    with pytest.raises(f.FlureeNotReady):f._values([[{'@value':1}]],'?x')



def test_stage4_v051_lineage_note_not_treated_as_an_object_property_iri(tmp_path):
    doc=g.build_relationship_descriptors()
    lines=[n for n in doc['@graph'] if n.get(g.META+'relationshipStatus')=='AVAILABLE_LINEAGE_NOT_OBJECT_PROPERTY']
    assert len(lines)==1
    line=lines[0]
    assert g.META+'proposedObjectProperty' not in line
    assert line[g.META+'proposedObjectPropertyNote'].startswith('NONE:')
    assert line[g.META+'traversalPermitted'] is False
    # This would fail under Fluree's JSON-LD parser before the fix.
    f._preflight_jsonld_ids(doc,'relationships')


def test_stage4_v051_preflight_rejects_unbound_curie_before_ledger_create(tmp_path,monkeypatch):
    m=g.prepare(output_dir=tmp_path,verify_live=True,catalog=fake_catalogue())
    fibo={'@context':g.CONTEXT,'@graph':[{'@id':'https://example.org/test','@type':'owl:Class'}]}
    raw=(json.dumps(fibo,indent=2)+'\n').encode()
    (tmp_path/'stage4_fibo_selective_TEST_ONLY.jsonld').write_bytes(raw)
    import hashlib
    m['files_sha256']['stage4_fibo_selective_TEST_ONLY.jsonld']=hashlib.sha256(raw).hexdigest()
    m['fibo_selective_source_extracted']=True
    # Deliberately introduce the original failure into the third document.
    name='stage4_metadata_and_measures_TEST_ONLY.jsonld'
    doc=json.loads((tmp_path/name).read_text())
    doc['@graph'][0][g.META+'badObjectProperty']={'@id':'NONE: aggregation lineage'}
    raw=(json.dumps(doc,indent=2)+'\n').encode()
    (tmp_path/name).write_bytes(raw)
    m['files_sha256'][name]=hashlib.sha256(raw).hexdigest()
    (tmp_path/'stage4_manifest.json').write_text(json.dumps(m))
    c=f.FlureeV4()
    def fake_probe():
        c.api_path='/v1/fluree'
        return {'compatible':True}
    monkeypatch.setattr(c,'require_v4',fake_probe)
    seen=[]
    monkeypatch.setattr(c,'_request',lambda *args,**kwargs:seen.append(args))
    with pytest.raises(f.FlureeNotReady,match='(Unresolved|Invalid) JSON-LD @id'):
        c.bootstrap_isolated(tmp_path)
    assert seen==[]  # Important: don't create a partial Fluree ledger.


def test_stage4_v051_all_locally_prepared_graph_ids_pass_preflight(tmp_path):
    g.prepare(output_dir=tmp_path,verify_live=True,catalog=fake_catalogue())
    for name in ('stage4_banklab_tbox_TEST_ONLY.jsonld',
                 'stage4_metadata_and_measures_TEST_ONLY.jsonld',
                 'stage4_abox_fixture_TEST_ONLY.jsonld'):
        doc=json.loads((tmp_path/name).read_text())
        assert f._preflight_jsonld_ids(doc,name)>0
    assert f.LEDGER=='banklab-stage4-sandbox-v052:main'



def test_stage4_v051_read_only_payloads_preflight_before_any_network(tmp_path):
    import hashlib
    m=g.prepare(output_dir=tmp_path,verify_live=True,catalog=fake_catalogue())
    fibo={'@context':g.CONTEXT,'@graph':[{'@id':'https://example.org/verified-test-term','@type':'owl:Class'}]}
    raw=(json.dumps(fibo,indent=2)+'\n').encode()
    (tmp_path/'stage4_fibo_selective_TEST_ONLY.jsonld').write_bytes(raw)
    m['files_sha256']['stage4_fibo_selective_TEST_ONLY.jsonld']=hashlib.sha256(raw).hexdigest()
    m['fibo_selective_source_extracted']=True
    (tmp_path/'stage4_manifest.json').write_text(json.dumps(m))
    c=f.FlureeV4()
    names,docs=c.payloads(tmp_path)
    assert len(names)==4 and len(docs)==4
    assert all(doc['@graph'] for doc in docs)
