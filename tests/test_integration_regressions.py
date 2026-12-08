"""Offline integration contracts; real Fluree/Postgres/Gemini connectivity requires local Mac."""
from types import SimpleNamespace
import sys, types as python_types
from banklab_poc import fluree, certified_metrics, agent


def test_fluree_legacy_and_modern_formats():
    rows=[['party/CP-0002','party/fiboControllingParty','party/CP-0001']]
    bindings={'results':{'bindings':[{'s':{'value':'party/CP-0002'},
                'p':{'value':'party/fiboControllingParty'},'o':{'value':'party/CP-0001'}}]}}
    assert fluree.parse_triples(rows)==fluree.parse_triples(bindings)


def test_fluree_adapter_original_endpoint(monkeypatch):
    settings=SimpleNamespace(fluree_base='http://localhost:8090',fluree_ledger='bank/cib',
                             fluree_token='',fluree_api='legacy')
    monkeypatch.setattr(fluree,'settings',settings)
    seen={}
    def fake_post(url,**kwargs):
        seen['url']=url
        seen['json']=kwargs['json']
        return SimpleNamespace(raise_for_status=lambda:None,json=lambda:[['party/CP-0002','party/fiboControllingParty','party/CP-0001']])
    monkeypatch.setattr(fluree.requests,'post',fake_post)
    assert len(fluree.query_triples(10))==1
    assert seen['url']=='http://localhost:8090/fdb/bank/cib/query'
    assert seen['json']['where']==[['?s','?p','?o']]


def test_metric_source_fallback_is_exact_uploaded_file(monkeypatch, tmp_path):
    # The provided original measure catalogue is bundled unchanged as a fallback.
    monkeypatch.setattr(certified_metrics,'settings',SimpleNamespace(source_dir=tmp_path))
    cfg=certified_metrics.metric_config()
    assert len(cfg)==4
    assert cfg['committed_exposure']['aggregation_sql'] == (
        'ROUND(SUM(f.commitment_amount * COALESCE(fx.rate_to_gbp, 1.0))::numeric, 2)')
    assert certified_metrics.metric_path().name=='metrics.yaml'


def test_certified_tool_rejected_when_semantics_off():
    switch=agent.Switches(metadata=True,semantics=False,graph=True)
    assert 'query_governed_metric' not in agent.permitted_names(switch)
    assert 'disabled' in agent.execute_tool('query_governed_metric',{'metric_name':'committed_exposure'},switch)['error']


def test_gemini_function_response_role_and_id(monkeypatch):
    """Mock SDK to catch critical Gemini role/user response regression without API calls."""
    part_call=SimpleNamespace(function_call=SimpleNamespace(name='get_data_contract',args={},id='call-9'),text=None)
    model_content=SimpleNamespace(role='model',parts=[part_call])
    first=SimpleNamespace(candidates=[SimpleNamespace(content=model_content)],usage_metadata=None)
    done_part=SimpleNamespace(function_call=None,text='Evidence: silver.fact_loan_facility')
    second=SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(role='model',parts=[done_part]))],usage_metadata=None)
    requests=[]
    class Client:
        def __init__(self,**kwargs):
            self.models=SimpleNamespace(generate_content=self.generate)
        def generate(self,**kwargs):
            requests.append(kwargs)
            return [first,second][len(requests)-1]
        def close(self): pass
    class Dummy:
        def __init__(self,**kwargs): self.kwargs=kwargs
    class Content:
        def __init__(self,role,parts): self.role,self.parts=role,parts
    class FunctionResponse:
        def __init__(self, *, name, response, id=None):
            self.name, self.response, self.id = name, response, id
    class Part:
        def __init__(self, *, function_response=None):
            self.function_response = function_response
        @staticmethod
        def from_text(text): return SimpleNamespace(text=text)
        @staticmethod
        def from_function_response(*, name, response):
            # Mirror the actual SDK helper signature: id is unsupported.
            return Part(function_response=FunctionResponse(name=name, response=response))
    fake_types=python_types.ModuleType('google.genai.types')
    fake_types.FunctionResponse=FunctionResponse
    fake_types.FunctionDeclaration=Dummy
    fake_types.Tool=Dummy
    fake_types.GenerateContentConfig=Dummy
    fake_types.AutomaticFunctionCallingConfig=Dummy
    fake_types.Content=Content
    fake_types.Part=Part
    fake_genai=python_types.ModuleType('google.genai')
    fake_genai.types=fake_types
    fake_genai.Client=Client
    fake_google=python_types.ModuleType('google')
    fake_google.genai=fake_genai
    monkeypatch.setitem(sys.modules,'google',fake_google)
    monkeypatch.setitem(sys.modules,'google.genai',fake_genai)
    monkeypatch.setitem(sys.modules,'google.genai.types',fake_types)
    monkeypatch.setattr(agent,'settings',SimpleNamespace(gemini_key='fake-key',gemini_model='fake-model'))
    monkeypatch.setattr(agent.pg,'base_data_contract',lambda:{'schema':'silver'})
    res=agent.run('what tables?',agent.Switches(False,False,False))
    assert res['answer'].startswith('Evidence:')
    assert requests[1]['contents'][-1].role=='user'
    assert requests[1]['contents'][-1].parts[0].function_response.id=='call-9'
    assert requests[1]['contents'][-1].parts[0].function_response.name=='get_data_contract'
    assert res['trace'][0]['tool']=='get_data_contract'


def test_metadata_semantics_ablation_separates_business_definitions(monkeypatch):
    from banklab_poc import catalog
    sample={'column_name':'commitment_amount','business_definition':'Approved notion of commitment',
            'fibo_class':'fibo URI','data_steward':'Risk steward'}
    monkeypatch.setattr(catalog,'_rows',lambda table,max_rows=200:[sample] if table=='data_dictionary' else [])
    off=catalog.metadata_context(include_business_definitions=False)
    assert 'Approved notion' not in off
    assert 'fibo URI' not in off
    assert 'Risk steward' in off
    no_metadata=catalog.semantics_context(include_field_mappings=False)
    assert 'Not exposed: metadata access disabled' in no_metadata


def test_certified_metric_keeps_source_sql_and_snapshot(monkeypatch, tmp_path):
    import datetime
    (tmp_path/'metrics.yaml').write_text("""metrics:
  committed_exposure:
    business_name: Committed Exposure
    regulatory_framework: BCBS 239
    allowed_groupings: [all]
    aggregation_sql: SUM(f.commitment_amount)
""" ,encoding='utf-8')
    monkeypatch.setattr(certified_metrics,'settings',SimpleNamespace(source_dir=tmp_path))
    statements=[]
    def fake_read(query, params=None):
        statements.append(str(query))
        if 'MAX(as_of_date)' in query:return [{'snapshot_date':datetime.date(2026,10,31)}]
        if 'COUNT(*)-COUNT(DISTINCT facility_id)' in query:
            return [{'duplicate_facility_ids':0,'missing_critical_values':0,'missing_margin_values':0}]
        if 'SELECT DISTINCT currency' in query:return [{'currency':'GBP'}]
        if 'SELECT from_ccy, rate_to_gbp' in query:return []
        return [{'calculated_metric':42}]
    monkeypatch.setattr(certified_metrics.pg,'_read',fake_read)
    result=certified_metrics.query_certified_metric('committed_exposure',group_by='all',entity_ids=['CP-0001'])
    assert 'error' not in result
    assert result['rows']==[{'calculated_metric':42}]
    assert result['as_of_date']=='2026-10-31'
    assert 'SUM(f.commitment_amount)' in result['sql_executed']
    assert 'f.as_of_date = %(snapshot_date)s' in result['sql_executed']
    assert result['unit']=='GBP'
