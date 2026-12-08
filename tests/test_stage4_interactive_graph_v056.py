"""Stage 4 interactive viewer only renders assertions from the live query snapshot."""
import json
import pytest
from banklab_poc import redesign_stage4_interactive_graph as ui
from banklab_poc import redesign_stage4_live_graph as live
from banklab_poc import redesign_stage4_tab as tab

M='https://banklab.example/measure/committed-exposure-gbp'
D='https://banklab.example/measure-definition/M01/v1'
G='https://banklab.example/catalogue/gold/banklab_v2_credit_facilities/commitment_gbp'
C='https://banklab.example/ontology/measures/CommittedExposure'
P='https://banklab.example/ontology/measures/hasGovernedDefinition'
F='https://banklab.example/ontology/measures/usesGoldField'


def sample():
    rows=[
        [M,live.RDF_TYPE,C],
        [M,P,D],
        [M,live.RDFS_LABEL,'Committed Exposure GBP'],
        [D,F,G],
        [G,live.RDFS_LABEL,'commitment_gbp'],
    ]
    triples=live.parse_triples(rows)
    graph=live.choose_graph(triples,focus=M,hops=2)
    return graph,live.node_index(triples),triples


def test_interactive_graph_only_contains_live_asserted_edges():
    graph,index,triples=sample()
    payload=ui.interactive_payload(graph,index,triples,'banklab-stage4-sandbox-v052:main')
    assert payload['source']=='LIVE_FLUREE_ASSERTED_RDF_TRIPLES'
    assert payload['ledger']=='banklab-stage4-sandbox-v052:main'
    assert payload['focus']==M
    assert set(n['id'] for n in payload['nodes'])==set(graph['nodes'])
    assert len(payload['edges'])==len(graph['edges'])
    assert any(e['from']==D and e['to']==G and e['predicate']==F for e in payload['edges'])
    assert any(r['Object']==D for r in payload['details'][M])
    assert any(r['Object']=='Committed Exposure GBP' for r in payload['details'][M])


def test_refuses_fabricated_links_and_nonlive_source():
    graph,index,triples=sample()
    tampered={**graph,'edges':[dict(graph['edges'][0], predicate='https://invented.example/relation')]}
    with pytest.raises(ValueError,match='Refusing to visualise'):
        ui.interactive_payload(tampered,index,triples,'sandbox')
    with pytest.raises(ValueError,match='live Fluree'):
        ui.interactive_payload({**graph,'source':'LOCAL_FIXTURE'},index,triples,'sandbox')


def test_html_is_self_contained_and_escapes_rdf_text():
    graph,index,triples=sample()
    x='</script><img src=x onerror=alert(1)>'
    triples += live.parse_triples([[M,live.RDFS_LABEL,x]])
    html=ui.interactive_html(graph,index,triples,'banklab-stage4-sandbox-v052:main')
    assert '<script src=' not in html
    assert 'http://127.0.0.1' not in html
    assert 'fetch(' not in html
    assert 'innerHTML' not in html
    assert x not in html
    assert r'\u003c/script\u003e' in html
    assert 'textContent' in html
    assert 'LIVE_FLUREE_ASSERTED_RDF_TRIPLES' in html
    assert 'drag' in html.lower() and 'zoom' in html.lower()


def test_render_route_uses_bundled_browser_graph(monkeypatch):
    graph,index,triples=sample()
    captured={}
    class HTML:
        def html(self,text,**kwargs):
            captured.update(text=text,kwargs=kwargs)
    monkeypatch.setitem(__import__('sys').modules,'streamlit',__import__('types').ModuleType('streamlit'))
    import types,sys
    components=types.ModuleType('streamlit.components')
    v1=types.ModuleType('streamlit.components.v1')
    v1.html=HTML().html
    monkeypatch.setitem(sys.modules,'streamlit.components',components)
    monkeypatch.setitem(sys.modules,'streamlit.components.v1',v1)
    class ST:
        def caption(self,x):captured['caption']=x
    assert tab._render_graph(ST(),graph,index,triples=triples,ledger='banklab-stage4-sandbox-v052:main') is None
    assert captured['kwargs']=={'height':760,'scrolling':False}
    assert 'const DATA' in captured['text']
    assert M in captured['text']
    assert captured['caption']
