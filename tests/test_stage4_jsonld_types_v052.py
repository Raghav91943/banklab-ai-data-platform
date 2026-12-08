"""Stage 4 v0.5.2 JSON-LD class-term integrity (offline only)."""
import json
import pytest
from banklab_poc import redesign_stage4_graph as graph
from banklab_poc import redesign_stage4_fluree as fluree
from banklab_poc import redesign_stage3_measures as s3


def test_generated_graph_types_are_valid_jsonld_strings(tmp_path):
    graph.prepare(output_dir=tmp_path)
    for f in sorted(tmp_path.glob('*.jsonld')):
        doc=json.loads(f.read_text())
        fluree._preflight_jsonld_ids(doc,f.name)
        for node in doc['@graph']:
            if '@type' in node:
                assert isinstance(node['@type'],(str,list))
                if isinstance(node['@type'],list):
                    assert all(isinstance(t,str) for t in node['@type'])

def test_exact_asserted_fixture_type_and_five_measure_types(tmp_path):
    graph.prepare(output_dir=tmp_path)
    abox=json.loads((tmp_path/'stage4_abox_fixture_TEST_ONLY.jsonld').read_text())
    assert abox['@graph'][0]['@type']=='https://banklab.example/ontology/credit/CreditFacilityExposureSnapshot'
    meta=json.loads((tmp_path/'stage4_metadata_and_measures_TEST_ONLY.jsonld').read_text())
    by_iri={n['@id']:n for n in meta['@graph']}
    r=s3.load_registry()
    for m in r['measures']:
        assert by_iri[m['measure_iri']]['@type']==m['concept_class_iri']
        assert by_iri[m['definition_iri']]['@type']==r['ontology_namespace']+'GovernedMeasureDefinition'

def test_preflight_rejects_invalid_object_type_before_fluree_write():
    bad={'@context':{'ex':'https://example.org/'},'@graph':[
        {'@id':'ex:demo','@type':{'@id':'ex:Class'}}]}
    with pytest.raises(fluree.FlureeNotReady,match='Invalid JSON-LD @type'):
        fluree._preflight_jsonld_ids(bad,'bad.jsonld')

def test_preflight_rejects_unresolved_class_prefix():
    bad={'@context':{'ex':'https://example.org/'},'@graph':[
        {'@id':'ex:demo','@type':'notmapped:Class'}]}
    with pytest.raises(fluree.FlureeNotReady,match='Unresolved JSON-LD @type'):
        fluree._preflight_jsonld_ids(bad,'bad.jsonld')
