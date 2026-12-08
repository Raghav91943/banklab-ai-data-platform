"""Offline permission and validation tests; never reach live banking services."""
from unittest.mock import patch
from banklab_poc.agent import Switches, permitted_names, execute_tool, declared_tool_schemas
from banklab_poc import semantic_bridge


def test_ontology_tool_requires_metadata_and_ontology_but_not_measures_or_relationships():
    for sw in [Switches(False,True,True,True),Switches(True,True,True,False),
               Switches(False,False,False,False)]:
        assert 'resolve_fibo_context' not in permitted_names(sw)
        assert 'disabled' in execute_tool('resolve_fibo_context',{'search_term':'borrower'},sw)['error']
    assert 'resolve_fibo_context' in permitted_names(Switches(True,False,False,True))


def test_valid_ontology_tool_schema():
    name = [x for x in declared_tool_schemas(Switches(True,True,True)) if x['name']=='resolve_fibo_context'][0]
    assert name['parameters_json_schema']['required']==['search_term']
    assert name['parameters_json_schema']['properties']['search_term']['type']=='string'


def test_only_verified_exact_iri_can_query_ontology(tmp_path):
    mock_manifest=tmp_path/'fibo_slice.json'
    mock_manifest.write_text('''{"mappings":[
        {"source":"metric:funded_exposure","declared_fibo":"fibo-loan-ln:PrincipalBalance","resolved_iri":null,"status":"UNRESOLVED","possible_candidates":[]},
        {"source":"metric:committed_exposure","declared_fibo":"https://spec.edmcouncil.org/fibo/ontology/LOAN/TEST/CommittedAmount","resolved_iri":"https://spec.edmcouncil.org/fibo/ontology/LOAN/TEST/CommittedAmount","status":"VERIFIED_EXACT_IRI","possible_candidates":[]}]}''')
    with patch.object(semantic_bridge,'MANIFEST',mock_manifest), \
         patch.object(semantic_bridge,'_metadata_matches',return_value=[]), \
         patch.object(semantic_bridge.catalog,'yaml_documents',return_value={'metrics.yaml':{'metrics':{}}}), \
         patch.object(semantic_bridge,'_term_in_fluree',return_value={'status':'FOUND_IN_FLUREE'}) as reader:
        unresolved=semantic_bridge.resolve_fibo_context('funded_exposure')
        assert not unresolved['ontology_terms_in_fluree']
        reader.assert_not_called()
        resolved=semantic_bridge.resolve_fibo_context('committed_exposure')
        assert len(resolved['ontology_terms_in_fluree'])==1
        reader.assert_called_once()


def test_ontology_term_requires_official_namespace():
    assert 'error' in semantic_bridge._term_in_fluree('http://example.com/fake')
