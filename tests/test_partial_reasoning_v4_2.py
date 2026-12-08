"""Isolated fake Gemini tests; no network, database or Docker dependencies."""
from types import SimpleNamespace
import sys
import types as pytypes
from banklab_poc import agent


def mock_gemini(monkeypatch, replies):
    calls=[]
    def model_calls(*fn_calls):
        parts=[SimpleNamespace(function_call=SimpleNamespace(name=name,args=args,id=f'call-{i}'),text=None)
               for i,(name,args) in enumerate(fn_calls)]
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(role='model',parts=parts))],
                               usage_metadata=SimpleNamespace(prompt_token_count=10,candidates_token_count=3))
    def model_text(text):
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(role='model',parts=[
            SimpleNamespace(function_call=None,text=text)]))],
            usage_metadata=SimpleNamespace(prompt_token_count=12,candidates_token_count=25))
    output={'tool':model_calls,'text':model_text}
    class Client:
        def __init__(self,**kw):self.models=SimpleNamespace(generate_content=self.generate)
        def generate(self,**kw):
            calls.append(kw)
            typ,payload=replies.pop(0)
            return output[typ](*payload) if typ=='tool' else output[typ](payload)
        def close(self):pass
    class Stub:
        def __init__(self,**kw):self.kw=kw
    class Content:
        def __init__(self,role,parts): self.role,self.parts=role,parts
    class FunctionResponse:
        def __init__(self,**kw):self.kw=kw
    class Part:
        def __init__(self,**kw):self.function_response=kw.get('function_response')
        @staticmethod
        def from_text(text):return SimpleNamespace(text=text)
    fake_types=pytypes.ModuleType('google.genai.types')
    fake_types.FunctionDeclaration=Stub
    fake_types.GenerateContentConfig=Stub
    fake_types.Tool=Stub
    fake_types.AutomaticFunctionCallingConfig=Stub
    fake_types.Content=Content
    fake_types.FunctionResponse=FunctionResponse
    fake_types.Part=Part
    fake_genai=pytypes.ModuleType('google.genai')
    fake_genai.types=fake_types
    fake_genai.Client=Client
    fake_google=pytypes.ModuleType('google')
    fake_google.genai=fake_genai
    monkeypatch.setitem(sys.modules,'google',fake_google)
    monkeypatch.setitem(sys.modules,'google.genai',fake_genai)
    monkeypatch.setitem(sys.modules,'google.genai.types',fake_types)
    monkeypatch.setattr(agent,'settings',SimpleNamespace(gemini_key='fake',gemini_model='fake'))
    return calls


def test_graph_off_still_calls_model_and_uses_root_only(monkeypatch):
    calls=mock_gemini(monkeypatch,[
        ('tool',[('query_governed_metric',{'metric_name':'committed_exposure','entity_ids':['CP-0020']})]),
        ('text','CP-0020 alone has a governed committed amount. Group total is unknown without graph.')])
    used=[]
    def fake_exec(name,args,flags):
        used.append((name,args,flags.graph))
        return {'rows':[{'calculated_metric':'26880000'}], 'source':'synthetic test'}
    monkeypatch.setattr(agent,'execute_tool',fake_exec)
    flags=agent.Switches(True,True,False)
    result=agent.run('What is CP-0020 group exposure including all subsidiaries?',flags)
    assert result['status']=='MODEL_ANSWER'
    assert len(calls)==2
    assert result['input_tokens']>0
    assert used[0][0]=='query_governed_metric'
    assert used[0][2] is False
    assert 'EXPLICIT_ENTITIES_ONLY' in result['trace'][0]['result']['evidence_scope']
    assert 'get_group_members' not in agent.permitted_names(flags)
    assert 'graph is disabled' not in result['answer'].lower() or 'group' in result['answer'].lower()


def test_graph_off_cannot_ask_for_guessed_entities(monkeypatch):
    mock_gemini(monkeypatch,[
        ('tool',[('query_governed_metric',{'metric_name':'committed_exposure','entity_ids':['CP-0020','CP-0039']})]),
        ('text','Cannot verify group membership without Fluree.')])
    monkeypatch.setattr(agent,'execute_tool',lambda *args: (_ for _ in ()).throw(AssertionError('DB must not be read')))
    result=agent.run('All subsidiaries of CP-0020?',agent.Switches(True,True,False))
    assert result['status']=='MODEL_ANSWER'
    assert 'ENTITY_SCOPE_DENIED' in result['trace'][0]['result']['error']


def test_repeated_call_generates_evidence_bounded_model_answer(monkeypatch):
    calls=mock_gemini(monkeypatch,[
        ('tool',[('get_data_contract',{})]),
        ('tool',[('get_data_contract',{})]),
        ('text','From the contract I can identify available tables; group membership is unknown.')])
    monkeypatch.setattr(agent,'execute_tool',lambda *a:{'source':'silver','tables':['dim_counterparty']})
    result=agent.run('What data do you have?',agent.Switches(False,False,False))
    assert result['status']=='PARTIAL_MODEL_ANSWER'
    assert len(result['trace'])==1
    assert len(calls)==3
    assert calls[-1]['config'].kw.get('tools') is None
