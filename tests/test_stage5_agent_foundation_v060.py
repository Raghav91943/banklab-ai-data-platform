"""Stage 5A/B offline safety tests. They cannot substitute for live Gemini or Fluree tests."""
import json
from types import SimpleNamespace

import pytest

from banklab_poc import redesign_stage5_agent as a
from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage4_fluree as f


class Router:
    def __init__(self, intent='EXPLORE_KNOWLEDGE', tool='explore_ontology', **changes):
        self.d = dict(intent=intent, tool=tool, search_text='Committed Exposure',
                      measure_name='Committed Exposure GBP', scope='UNKNOWN',
                      as_of_date='', group_name='', reason='Select safe read-only discovery')
        self.d.update(changes)

    def propose(self, question):
        return self.d.copy()


class QueryClient:
    def __init__(self):
        self.docs=[]

    def query(self, doc):
        self.docs.append(doc)
        if doc.get('where', {}).get('@type') in (a.OWL+'Class', a.RDFS+'Class'):
            if doc['where']['@type']==a.OWL+'Class':
                return ['https://banklab.example/ontology/measures/Exposure',
                        'https://banklab.example/ontology/measures/CommittedExposure']
            return []
        where=doc.get('where',{})
        if where.get(a.RDFS+'label')=='?x':
            name=where['@id'].rsplit('/',1)[-1]
            return ['Committed Exposure' if name=='CommittedExposure' else 'Exposure']
        if where.get(a.RDFS+'subClassOf')=='?x':
            return ['https://banklab.example/ontology/measures/Exposure'] if where['@id'].endswith('CommittedExposure') else []
        if where.get(a.RDFS+'comment')=='?x':
            return ['Governed measure concept for committed exposure.']
        return []


def test_route_rejects_unknown_tool_or_mismatched_intent():
    p=Router().propose('x')
    p['tool']='preview_financial_plan'
    with pytest.raises(a.AgentRejected,match='unauthorised'):
        a.validate_route(p)
    p=Router().propose('x')
    p['tool']='fluree_execute_arbitrary_sparql'
    with pytest.raises(a.AgentRejected):a.validate_route(p)
    p=Router().propose('x')
    p['postgres_sql']='DROP TABLE gold.credit'
    with pytest.raises(a.AgentRejected):a.validate_route(p)


def test_bad_date_and_scope_are_rejected():
    with pytest.raises(a.AgentRejected):a.validate_route(Router(as_of_date='2026-99-90').propose('x'))
    with pytest.raises(a.AgentRejected):a.validate_route(Router(scope='WORLD').propose('x'))


def test_trace_proxy_only_allows_known_read_modes_and_caps_queries():
    stub=QueryClient()
    client=a.TracedFluree(stub)
    q={'@context':{},'select':'?x','where':{'@id':'?x'},'reasoning':'none'}
    assert client.query(q)==[]
    assert client.queries==[q]
    with pytest.raises(a.AgentRejected): client.query({'reasoning':'arbitrary'})
    assert len(stub.docs)==1


def test_gemini_api_routing_parses_structured_json_without_making_external_network_calls():
    captured=[]
    route=Router().propose('x')
    reply={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps(route)}]}}]}
    def transport(req,timeout):
        captured.append((req,timeout))
        return json.dumps(reply).encode()
    got=a.GeminiRouter(api_key='test-key',model='gemini-2.5-flash',transport=transport).propose('Question')
    assert got == route
    sent=json.loads(captured[0][0].data)
    assert 'responseJsonSchema' in sent['generationConfig']
    assert sent['contents'][0]['parts'][0]['text']=='Question'
    assert captured[0][0].get_header('X-goog-api-key') == 'test-key'
    assert 'test-key' not in captured[0][0].full_url


def test_no_api_key_fails_closed_without_http():
    with pytest.raises(a.AgentRejected,match='GEMINI_API_KEY'):
        a.GeminiRouter(api_key='',transport=lambda *a:pytest.fail('network called')).propose('Question')


def test_gemini_invalid_and_partial_content_is_not_trusted():
    def transport(*args):
        return json.dumps({'candidates':[{'finishReason':'MAX_TOKENS','content':{'parts':[{'text':'{}'}]}}]}).encode()
    with pytest.raises(a.AgentRejected,match='finish'):
        a.GeminiRouter(api_key='x',transport=transport).propose('x')


def test_ontology_question_reads_class_definitions_from_fluree_only():
    client=QueryClient()
    result=a.run_agent('What does Committed Exposure mean?',Router(),client)
    assert result['status']=='FOUND'
    assert result['tool']=='explore_ontology'
    assert any(x['label']=='Committed Exposure' for x in result['evidence']['matches'])
    assert any(x['parents'] for x in result['evidence']['matches'])
    assert result['postgres_rows_read']==0
    assert client.docs and all(d.get('reasoning') == 'none' for d in client.docs)


def test_search_does_not_invent_missing_classes():
    result=a.run_agent('What is an imaginary term?',Router(search_text='ImaginaryFinance'),QueryClient())
    assert result['status']=='NOT_FOUND'
    assert result['evidence']['matches']==[]


def test_group_request_rejected_without_fluree_or_postgres_access_even_if_model_says_full_batch():
    client=QueryClient()
    proposal=Router(intent='EXECUTE_GOVERNED_QUERY', tool='preview_financial_plan', scope='FULL_BATCH')
    result=a.run_agent('What is exposure to Williams and Sons Group including subsidiaries?',proposal,client)
    assert result['status']=='BLOCKED'
    assert len(client.docs)==0
    assert result['postgres_rows_read']==0
    assert 'group' in result['answer'].lower() or 'entity' in result['answer'].lower()


def test_group_scope_flag_rejected_even_without_group_keywords():
    result=a.run_agent('Committed exposure',Router(intent='EXECUTE_GOVERNED_QUERY',tool='preview_financial_plan',scope='GROUP'),QueryClient())
    assert result['status']=='BLOCKED'


def test_missing_measure_fails_closed(monkeypatch):
    from banklab_poc import redesign_stage5_agent as mod
    fake={'source':'FLUREE_LIVE_SEMANTIC_QUERIES','discovered_measures':[], 'ledger':f.LEDGER,'safe_to_execute':False}
    monkeypatch.setattr(mod,'semantic_discovery',lambda client, **kw:fake)
    result=a.run_agent('Where is exposure?',Router(intent='DISCOVER_GOVERNED_DATA',tool='discover_measure'),QueryClient())
    assert result['status']=='BLOCKED' and result['postgres_rows_read']==0


def test_unknown_or_missing_model_route_never_calls_tools():
    stub=QueryClient()
    with pytest.raises(a.AgentRejected): a.run_agent('x',Router(tool='anything'),stub)
    assert stub.docs==[]


@pytest.mark.parametrize('text', ['', ' ', 'x'*1501])
def test_input_length_check(text):
    with pytest.raises(a.AgentRejected):a.run_agent(text,Router(),QueryClient())


def test_stage5_streamlit_tab_is_separate_and_has_no_financial_execution():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    app=(root/'app_redesign.py').read_text()
    code=(root/'banklab_poc'/'redesign_stage5_agent.py').read_text()
    assert 'from banklab_poc.redesign_stage5_tab import render as render_stage5' in app
    assert 'with tabs[5]:' in app
    assert 'operator_read_only_preview(' not in code
    assert 'from . import postgres' not in code
    assert 'semantic_discovery(' in code
    assert 'build_governed_plan(' in code


def test_discovery_uses_fluree_labels_and_exact_discovered_iris(monkeypatch):
    sample=s3.load_registry()['measures'][0]
    d={'source':'FLUREE_LIVE_SEMANTIC_QUERIES','ledger':f.LEDGER,'safe_to_execute':False,
       'discovered_measures':[{'measure_iri':sample['measure_iri'],
          'measure_definition_iri':sample['definition_iri'],
          'discovered_gold_fields':[{'gold_column':'commitment_gbp','ontology_iri':'urn:demo'}],
          'dependent_measure_iris':[]}]}
    monkeypatch.setattr(a,'semantic_discovery',lambda client, **kw:d)
    monkeypatch.setattr(a,'build_governed_plan',lambda *args,**kwargs: {'gold_bindings': [{'gold_column':'commitment_gbp'}]})
    class Live:
        def query(self,doc):
            if doc['where'].get(a.RDFS+'label')=='?x': return ['Committed Exposure GBP']
            return []
    result=a.run_agent('Which Gold field is used for committed exposure?',
              Router(intent='DISCOVER_GOVERNED_DATA',tool='discover_measure'),Live())
    assert result['status']=='FOUND'
    assert result['evidence']['selected_measure_iri']==sample['measure_iri']
    assert result['evidence']['gold_fields'][0]['gold_column']=='commitment_gbp'
    assert result['postgres_rows_read']==0


def test_valid_plan_only_and_catalogue_mismatch_uses_stage4_gate(monkeypatch):
    from test_stage4_execution_owl_v053 import inputs
    catalog,discovery=inputs()
    monkeypatch.setattr(a,'semantic_discovery',lambda client, **kw:discovery)
    canonical=s3.load_registry()['measures'][0]
    class Live:
        def query(self,doc):
            if doc['where'].get(a.RDFS+'label')=='?x':
                leaf=doc['where']['@id'].rsplit('/',1)[-1]
                return [{'committed-exposure-gbp':'Committed Exposure GBP',
                         'drawn-exposure-gbp':'Drawn Exposure GBP',
                         'undrawn-exposure-gbp':'Undrawn Exposure GBP'}[leaf]]
            return []
    route=Router(intent='EXECUTE_GOVERNED_QUERY',tool='preview_financial_plan',scope='FULL_BATCH',as_of_date=a.DEFAULT_DATE)
    result=a.run_agent('What is total committed exposure across the full reporting batch?',route,Live(),catalog=catalog)
    assert result['status']=='PLAN_ONLY'
    assert result['evidence']['operator_only_plan'] is True
    assert result['evidence']['postgres_rows_read']==0
    assert result['postgres_rows_read']==0
    # A forged / unresolvable physical ID must make the gateway block the plan.
    broken=__import__('copy').deepcopy(discovery)
    broken['discovered_measures'][0]['discovered_gold_fields'][0]['stable_gold_field_id']='FORGED'
    monkeypatch.setattr(a,'semantic_discovery',lambda client, **kw:broken)
    result=a.run_agent('What is total committed exposure across the full reporting batch?',route,Live(),catalog=catalog)
    assert result['status']=='BLOCKED' and result['postgres_rows_read']==0


def test_ambiguous_total_request_must_not_silently_become_full_batch():
    client=QueryClient()
    route=Router(intent='EXECUTE_GOVERNED_QUERY',tool='preview_financial_plan',scope='FULL_BATCH')
    result=a.run_agent('How much is committed exposure to Williams and Sons?',route,client)
    assert result['status']=='BLOCKED'
    assert len(client.docs)==0
    assert 'complete batch' in result['answer'].lower()


def test_requested_alternate_date_cannot_silently_use_september_snapshot():
    route=Router(intent='EXECUTE_GOVERNED_QUERY',tool='preview_financial_plan',scope='FULL_BATCH')
    result=a.run_agent('Full reporting batch total today?',route,QueryClient())
    assert result['status']=='BLOCKED'
    assert 'date' in result['answer'].lower()
