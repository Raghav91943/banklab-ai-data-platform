"""Gemini 3.8 Flash request and error diagnostics regression tests. Offline only."""
import io
import json
from urllib.error import HTTPError
import pytest
from banklab_poc import redesign_stage5_agent as agent


def test_38_flash_payload_omits_unsupported_sampling_parameters():
    sent = []
    route = {'intent':'EXPLORE_KNOWLEDGE','tool':'explore_ontology',
             'search_text':'Exposure','measure_name':'','scope':'UNKNOWN',
             'as_of_date':'','group_name':'','reason':'Concept question'}
    def transport(request, timeout):
        sent.append(json.loads(request.data.decode('utf-8')))
        return json.dumps({'candidates':[{'finishReason':'STOP','content':{
            'parts':[{'text':json.dumps(route)}]}}]}).encode()
    result=agent.GeminiRouter(api_key='test-key',model='gemini-3.8-flash',transport=transport).propose('What is Exposure?')
    assert result == route
    cfg=sent[0]['generationConfig']
    assert 'temperature' not in cfg and 'topP' not in cfg and 'topK' not in cfg
    assert cfg['responseMimeType']=='application/json'
    assert 'responseJsonSchema' in cfg
    assert 'test-key' not in json.dumps(sent[0])


def test_400_reports_useful_status_and_message_but_not_secret(monkeypatch):
    from banklab_poc import redesign_stage5_agent as target
    secret='test-secret-api-key'
    response = {'error': {'code':400,'status':'INVALID_ARGUMENT',
               'message':'Unsupported temperature parameter; key='+secret}}
    err=HTTPError('https://generativelanguage.googleapis.com/',400,'Bad Request',{},
                  io.BytesIO(json.dumps(response).encode()))
    def raise_400(req, timeout):
        raise err
    monkeypatch.setattr(target,'urlopen',raise_400)
    with pytest.raises(agent.AgentRejected) as caught:
        agent.GeminiRouter(api_key=secret,model='gemini-3.8-flash').propose('What is Exposure?')
    m=str(caught.value)
    assert '400' in m and 'INVALID_ARGUMENT' in m and 'temperature' in m
    assert secret not in m


def test_400_without_json_response_still_fails_closed(monkeypatch):
    from banklab_poc import redesign_stage5_agent as target
    err=HTTPError('https://example.com',400,'Bad Request',{},io.BytesIO(b'not-json'))
    monkeypatch.setattr(target,'urlopen',lambda req,timeout: (_ for _ in ()).throw(err))
    with pytest.raises(agent.AgentRejected,match='Gemini API HTTP 400'):
        agent.GeminiRouter(api_key='testing').propose('What is Exposure?')
