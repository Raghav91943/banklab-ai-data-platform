"""v4.5 offline acceptance contracts for discovery-first governed agent.

No Gemini credentials, Docker, PostgreSQL or Fluree are required.
"""
import json
from pathlib import Path
from unittest.mock import MagicMock
import pytest

from banklab_poc import discovery, discovery_agent
from banklab_poc.agent import Switches

PID='DP-CIB-CREDIT-RISK-001'
ROOT=Path(__file__).resolve().parents[1]
QUESTION='What is committed exposure for Williams and Sons Group including subsidiaries as of 30 September 2026?'
IDS=['CP-0020','CP-0039','CP-0044','CP-0066','CP-0075','CP-0081','CP-0087']


def session(switches=None, roles=None, question=QUESTION):
    return discovery.DiscoverySession(
        switches=switches or Switches(),
        roles=frozenset(roles) if roles is not None else frozenset({'credit_analyst'}),
        requested_date=discovery.explicit_question_date(question))


def opened(s=None):
    s=s or session()
    found=discovery.discover('corporate group committed credit exposure',s)
    assert found['results'] and found['results'][0]['product_id']==PID
    contract=discovery.inspect(PID,s)
    assert contract['product_id']==PID
    return s


def test_generic_tools_do_not_expose_banking_functions_or_sql():
    names=discovery_agent.permitted_names(Switches())
    assert names==['discover_data_products','inspect_data_product','execute_governed_request']
    assert all(name not in names for name in ('get_group_members','query_governed_metric','resolve_fibo_context'))
    assert all('sql' not in schema['parameters_json_schema']['properties'] for schema in discovery_agent.GENERIC_TOOLS)
    assert 'PostgreSQL' not in json.dumps(discovery_agent.GENERIC_TOOLS)


def test_agent_choices_both_run_paths_remain_in_ui():
    app=(ROOT/'app_poc.py').read_text()
    assert 'run as run_discovery' in app
    assert 'selected_run = run_discovery' in app
    assert "'B · Direct tools'" in app
    assert "'C · Discovery-first'" in app
    assert "'Fluree - FIBO Ledger'" in app
    assert 'discovery.registry()' in app


def test_product_discovery_requires_relevance():
    s=session()
    assert discovery.discover('please tell me the weather forecast tomorrow',s)['results']==[]
    assert s.discovered==set()
    result=discovery.discover('What is our committed exposure to Williams and Sons Group?',s)
    assert result['results'][0]['product_id']==PID
    assert PID in s.discovered


def test_discovery_does_not_allow_llm_to_supply_registry_paths():
    assert discovery.REGISTRY_PATH.name=='discovery_products.yaml'
    assert 'registry_path' not in discovery_agent.GENERIC_TOOLS[0]['parameters_json_schema']['properties']
    assert discovery_agent.execute_generic('discover_data_products',{'query':'exposure','path':'/etc/passwd'},session(),QUESTION)['error']=='INVALID_DISCOVERY_ARGS'


def test_requires_discovery_then_inspection():
    s=session()
    assert discovery.inspect(PID,s)['error']=='DISCOVERY_REQUIRED'
    assert discovery.execute(PID,'lookup_entity',{'name_fragment':'Williams'},s)['error']=='INSPECTION_REQUIRED'
    discovery.discover('credit exposure',s)
    assert discovery.execute(PID,'lookup_entity',{'name_fragment':'Williams'},s)['error']=='INSPECTION_REQUIRED'
    assert discovery.inspect(PID,s)['product_id']==PID


def test_registry_is_only_current_published_product():
    products=discovery.registry()
    assert list(products)==[PID]
    assert 'committed_exposure' in products[PID]['supported_measures']
    assert products[PID]['trust'].startswith('POC_')
    assert len(products[PID]['operations'])==5


def test_catalogue_off_stops_discovery():
    s=session(Switches(metadata=False))
    assert discovery.discover('credit exposure',s)['error']=='CATALOG_DISABLED'
    assert discovery.inspect(PID,s)['error']=='DISCOVERY_REQUIRED'


def test_simulated_role_not_model_provided():
    s=session(roles=['viewer'])
    assert discovery.discover('credit exposure',s)['error']=='ACCESS_DENIED'
    assert discovery.execute(PID,'lookup_entity',{'name_fragment':'Williams'},s)['error']=='ACCESS_DENIED'
    assert all('roles' not in schema['parameters_json_schema']['properties'] for schema in discovery_agent.GENERIC_TOOLS)


def test_inspected_contract_obeys_switches():
    s=session(Switches(metadata=True,semantics=False,graph=False,ontology=False))
    discovery.discover('committed exposure',s)
    ops={o['operation'] for o in discovery.inspect(PID,s)['operations']}
    assert 'lookup_entity' in ops
    assert 'raw_facility_summary' in ops
    assert 'calculate_measure' not in ops
    assert 'resolve_group' not in ops
    assert 'validate_fibo_mapping' not in ops
    assert discovery.execute(PID,'calculate_measure',{'metric_name':'committed_exposure'},s)['error']=='OPERATION_DENIED'


def test_bad_or_guessed_operations_rejected():
    s=opened()
    assert discovery.execute(PID,'execute_sql',{'sql':'DROP TABLE x'},s)['error']=='OPERATION_DENIED'
    assert discovery.execute(PID,'lookup_entity',{'name_fragment':'Williams','sql':'SELECT *'},s)['error']=='UNAPPROVED_PARAMETERS'
    assert discovery_agent.execute_generic('query_governed_metric',{},s,QUESTION)['error']=='UNKNOWN_TOOL'


@pytest.mark.parametrize('bad', ['[]','not json','{"metric_name":','"hello"','{"x": 1}'+(' '*5000)])
def test_parameter_json_rejects_invalid_shapes(bad):
    assert discovery_agent._safe_json_parameters(bad).get('error')=='INVALID_PARAMETERS_JSON'


def test_entity_ids_must_have_evidence():
    s=opened()
    no_proof=discovery.execute(PID,'calculate_measure',
        {'metric_name':'committed_exposure','entity_ids':IDS,'group_by':'all'},s,group_question=True)
    assert no_proof['error']=='GROUP_SCOPE_DENIED'


def test_real_name_and_sql_hierarchy_build_a_scoped_session(monkeypatch):
    s=opened()
    monkeypatch.setattr(discovery.pg,'find_counterparties',lambda fragment:{
        'source':'silver.dim_counterparty','results':[{'party_id':'CP-0020','legal_name':'Williams and Sons Group PLC'}]})
    monkeypatch.setattr(discovery.pg,'group_members',lambda root:{
        'source':'PostgreSQL silver.dim_counterparty','root_party_id':root,
        'party_ids':IDS,'bounded_query_exhausted':False,
        'relationship_evidence':[{'child':'CP-0039','parent':'CP-0020'}],
        'scope_verified':False})
    events=[]
    def calc(metric, group, ids):
        events.append((metric,group,ids))
        return {'as_of_date':'2026-09-30','rows':[{'calculated_metric':'679350000.00',
            'active_facility_count':22}],'sql_executed':'SELECT from approved contract'}
    monkeypatch.setattr(discovery.certified_metrics,'query_certified_metric',calc)
    found=discovery.execute(PID,'lookup_entity',{'name_fragment':'Williams'},s)
    assert found['results'][0]['party_id']=='CP-0020'
    assert discovery.execute(PID,'resolve_group',{'root_party_id':'CP-0020'},s)['source'].startswith('PostgreSQL')
    result=discovery.execute(PID,'calculate_measure',{
        'metric_name':'committed_exposure','group_by':'all','entity_ids':IDS,'as_of_date':'2026-09-30'},
        s,group_question=True)
    assert result['rows'][0]['calculated_metric']=='679350000.00'
    assert result['execution_path']=='DISCOVERED_PRODUCT_APPROVED_MEASURE'
    assert events==[('committed_exposure','all',IDS)]
    assert s.group_ids==set(IDS)
    # Same group but omit zero-facility member: must be rejected.
    assert discovery.execute(PID,'calculate_measure',{
        'metric_name':'committed_exposure','entity_ids':IDS[:-1]},s,group_question=True)['error']=='GROUP_SCOPE_DENIED'
    assert discovery.execute(PID,'calculate_measure',{
        'metric_name':'committed_exposure','entity_ids':IDS+['CP-9999']},s,group_question=True)['error']=='GROUP_SCOPE_DENIED'


def test_wrong_root_in_question_cannot_be_replaced_by_other_group():
    s=opened()
    s.group_root='CP-0039';s.group_ids={'CP-0039'}
    params={'metric_name':'committed_exposure','entity_ids':['CP-0039']}
    assert discovery.execute(PID,'calculate_measure',params,s,
        group_question=True,question_ids=['CP-0020'])['error']=='GROUP_SCOPE_DENIED'


def test_relationship_off_allows_only_one_explicit_entity_for_partial_answer(monkeypatch):
    s=opened(session(Switches(graph=False)))
    s.named_ids.update(['CP-0020','CP-0039'])
    assert discovery.execute(PID,'resolve_group',{'root_party_id':'CP-0020'},s)['error']=='OPERATION_DENIED'
    assert discovery.execute(PID,'raw_facility_summary',{'entity_ids':['CP-0020','CP-0039']},s,
        group_question=True)['error']=='GROUP_RELATIONSHIPS_DISABLED'
    monkeypatch.setattr(discovery.pg,'exposure_summary',lambda ids:{'source':'silver.fact_loan_facility','rows':[]})
    out=discovery.execute(PID,'raw_facility_summary',{'entity_ids':['CP-0020']},s,
                          group_question=True)
    assert 'ENTITY_ONLY' in out['scope_caveat']


def test_dates_are_checked_against_question_and_latest_snapshot(monkeypatch):
    s=opened()
    s.group_ids=set(IDS);s.group_root='CP-0020'
    monkeypatch.setattr(discovery.certified_metrics,'query_certified_metric',lambda *a:{
        'as_of_date':'2026-09-30','rows':[{'calculated_metric':'679350000.00'}]})
    params={'metric_name':'committed_exposure','entity_ids':IDS}
    # If the model leaves the date out, we still enforce the date in the question.
    assert discovery.execute(PID,'calculate_measure',params,s,group_question=True)['rows']
    s.requested_date='2026-10-31'
    assert discovery.execute(PID,'calculate_measure',params,s,group_question=True)['error']=='REQUESTED_DATE_UNAVAILABLE'
    assert discovery.execute(PID,'calculate_measure',dict(params,as_of_date='2026-09-30'),s,
                              group_question=True)['error']=='QUESTION_DATE_MISMATCH'
    assert discovery.execute(PID,'calculate_measure',dict(params,as_of_date='2026-02-30'),s,
                              group_question=True)['error']=='INVALID_SNAPSHOT_DATE'


def test_date_parser_examples():
    assert discovery.explicit_question_date('As of 30 September 2026')=='2026-09-30'
    assert discovery.explicit_question_date('Snapshot 2026-09-30')=='2026-09-30'
    assert discovery.explicit_question_date('30 February 2026')==''


def test_fibo_mapping_is_a_separately_authorized_operation(monkeypatch):
    s=opened()
    monkeypatch.setattr('banklab_poc.semantic_bridge.resolve_fibo_context',
        lambda term:{'search_term':term,'source':'live Fluree bank/fibo','mapping_audit':[]})
    out=discovery.execute(PID,'validate_fibo_mapping',{'search_term':'commitment_amount'},s)
    assert out['source']=='live Fluree bank/fibo'
    s.switches=Switches(ontology=False)
    assert discovery.execute(PID,'validate_fibo_mapping',{'search_term':'commitment_amount'},s)['error']=='OPERATION_DENIED'


def test_multiple_sessions_do_not_share_discovery_authority():
    a=opened();b=session()
    assert a.inspected=={PID}
    assert not b.inspected and not b.discovered and not b.group_ids
    assert discovery.execute(PID,'lookup_entity',{'name_fragment':'Williams'},b)['error']=='INSPECTION_REQUIRED'


def test_prepared_registry_contains_no_credentials_or_executable_urls():
    s=(ROOT/'reference'/'discovery_products.yaml').read_text()
    assert 'password' not in s.lower() and 'api_key' not in s.lower()
    assert 'http://' not in s and 'https://' not in s


def test_discovery_finds_business_synonyms():
    s=session()
    assert discovery.discover('How much has our bank committed to Williams and Sons?',s)['results']
    assert discovery.discover('What is the corporate credit limit?',s)['results']


def test_complete_synthetic_gemini_agent_tool_loop_without_network(monkeypatch):
    """Exercise the genuine orchestration path using a mocked Google SDK.

    This is a wiring test only; it does not establish real Gemini model behaviour.
    """
    import sys
    from types import SimpleNamespace as NS, ModuleType
    requests=[]
    model_steps=[
        ('discover_data_products',{'query':'committed exposure'}),
        ('inspect_data_product',{'product_id':PID}),
        ('execute_governed_request',{'product_id':PID,'operation':'lookup_entity',
            'parameters_json':'{"name_fragment":"Williams"}'}),
        ('execute_governed_request',{'product_id':PID,'operation':'resolve_group',
            'parameters_json':'{"root_party_id":"CP-0020"}'}),
        ('execute_governed_request',{'product_id':PID,'operation':'calculate_measure',
            'parameters_json':json.dumps({'metric_name':'committed_exposure','entity_ids':IDS,
                                         'group_by':'all','as_of_date':'2026-09-30'})}),
    ]
    def fake_response(content):
        return NS(candidates=[NS(content=content)],usage_metadata=NS(prompt_token_count=30,candidates_token_count=10))
    def model_call(**kwargs):
        requests.append(kwargs)
        index=len(requests)-1
        if index<len(model_steps):
            name,args=model_steps[index]
            content=NS(parts=[NS(function_call=NS(name=name,args=args),text=None)])
        else:
            content=NS(parts=[NS(function_call=None,text='£679.35M, seven entities and 22 facilities; not independently certified.')])
        return fake_response(content)
    fake_client=NS(models=NS(generate_content=model_call),close=lambda:None)
    # The object constructors mirror the SDK's interfaces used by the real code.
    class Part:
        def __init__(self,**kw):self.function_call=kw.get('function_call');self.text=kw.get('text');self.function_response=kw.get('function_response')
        @classmethod
        def from_text(cls,text):return cls(text=text)
    class Content:
        def __init__(self,role=None,parts=None):self.role=role;self.parts=parts or []
    fake_types=ModuleType('google.genai.types')
    fake_types.Part=Part
    fake_types.Content=Content
    for cls in ('FunctionDeclaration','Tool','AutomaticFunctionCallingConfig','GenerateContentConfig','FunctionResponse'):
        setattr(fake_types,cls,lambda **kw:NS(**kw))
    fake_genai=ModuleType('google.genai'); fake_genai.types=fake_types
    fake_genai.Client=lambda api_key:fake_client
    fake_google=ModuleType('google'); fake_google.genai=fake_genai
    monkeypatch.setitem(sys.modules,'google',fake_google)
    monkeypatch.setitem(sys.modules,'google.genai',fake_genai)
    monkeypatch.setitem(sys.modules,'google.genai.types',fake_types)
    monkeypatch.setattr(discovery_agent,'settings',NS(gemini_key='offline-test-key',gemini_model='mock-model'))
    monkeypatch.setattr(discovery.pg,'find_counterparties',lambda _:{'source':'silver.dim_counterparty','results':[
        {'party_id':'CP-0020','legal_name':'Williams and Sons Group PLC'}]})
    monkeypatch.setattr(discovery.pg,'group_members',lambda root:{
        'source':'PostgreSQL silver.dim_counterparty','root_party_id':root,'party_ids':IDS,
        'bounded_query_exhausted':False,'scope_verified':False})
    monkeypatch.setattr(discovery.certified_metrics,'query_certified_metric',lambda *a:{
        'source':'metrics.yaml + PostgreSQL','as_of_date':'2026-09-30',
        'sql_executed':'SELECT approved',
        'rows':[{'calculated_metric':'679350000.00','active_facility_count':22}]})
    result=discovery_agent.run(QUESTION,Switches())
    assert result['status']=='MODEL_ANSWER'
    assert result['architecture']=='C_DISCOVERY_FIRST'
    assert '679.35M' in result['answer']
    assert result['discovered_products']==[PID]
    assert result['inspected_products']==[PID]
    assert len(result['trace'])==5
    assert result['trace'][4]['result']['rows'][0]['calculated_metric']=='679350000.00'
    assert result['input_tokens']==180
    assert set(s.name for s in requests[0]['config'].tools[0].function_declarations)==set(
        discovery_agent.permitted_names(Switches()))
