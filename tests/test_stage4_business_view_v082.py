"""Presentation-only filtering; never edit the underlying live snapshot."""
from copy import deepcopy
import sys
import types
from contextlib import nullcontext

from banklab_poc import redesign_stage4_live_graph as g
from banklab_poc import redesign_stage4_interactive_graph as ui
from banklab_poc import redesign_stage4_tab as tab

BASE = 'https://banklab.example/ontology/measures/'
EXPOSURE = BASE + 'Exposure'
COMMITTED = BASE + 'CommittedExposure'
DRAWN = BASE + 'DrawnExposure'
UNDRAWN = BASE + 'UndrawnExposure'
FIBO = 'https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/CurrencyIdentifier'
CLASS = g.OWL_NS + 'Class'
DATATYPE = 'http://www.w3.org/2001/XMLSchema#decimal'
MEASURE = 'https://banklab.example/measure/committed-exposure-gbp'
OTHER = 'https://banklab.example/ontology/credit/OnlyDeclared'


def fixture():
    return g.parse_triples([
        *[[x, g.RDF_TYPE, CLASS] for x in (EXPOSURE, COMMITTED, DRAWN, UNDRAWN, FIBO, OTHER)],
        *[[x, g.RDFS_SUBCLASS, EXPOSURE] for x in (COMMITTED, DRAWN, UNDRAWN)],
        [MEASURE, g.RDF_TYPE, COMMITTED],
        [COMMITTED, g.RDFS_LABEL, 'Committed Exposure GBP'],
        [COMMITTED, 'https://banklab.example/ontology/test/datatype', DATATYPE],
        [FIBO, g.RDFS_LABEL, 'CurrencyIdentifier'],
    ])


def test_business_view_prevents_technical_hub_from_connecting_unrelated_classes():
    triples = fixture()
    original = deepcopy(triples)
    view = g.choose_graph(triples, COMMITTED, hops=2, show_technical=False)
    assert {EXPOSURE, COMMITTED, DRAWN, UNDRAWN, MEASURE} <= set(view['nodes'])
    assert not {CLASS, FIBO, OTHER, DATATYPE} & set(view['nodes'])
    assert any(e['predicate'] == g.RDFS_SUBCLASS for e in view['edges'])
    assert any(e['predicate'] == g.RDF_TYPE for e in view['edges'])  # meaningful domain rdf:type retained
    assert all(e in original for e in view['edges'])
    assert triples == original


def test_technical_view_restores_original_asserted_relationships():
    triples = fixture()
    exact = g.choose_graph(triples, COMMITTED, hops=2)
    view = g.choose_graph(triples, COMMITTED, hops=2, show_technical=True)
    assert view == exact
    assert {CLASS, FIBO, DATATYPE} <= set(view['nodes'])


def test_category_and_search_preserve_domain_nodes_even_if_only_declared():
    triples = fixture()
    resources, count = g.search_nodes(triples, show_technical=False)
    assert OTHER in resources and FIBO in resources
    assert CLASS not in resources and DATATYPE not in resources
    assert count == len(resources)
    graph = g.category_graph(triples, 'All', show_technical=False)
    assert set(graph['nodes']) == set(resources)
    assert graph['scope_resources_shown'] == count
    assert all(not g.is_technical_resource(x) for x in graph['nodes'])
    assert CLASS in g.category_graph(triples, 'All', show_technical=True)['nodes']


def test_inspector_filtered_but_original_snapshot_available():
    triples = fixture()
    graph = g.choose_graph(triples, COMMITTED, show_technical=False)
    payload = ui.interactive_payload(graph, g.node_index(triples), g.display_triples(triples, False), 'sandbox')
    assert all(row['Object'] != CLASS for row in payload['details'][COMMITTED])
    assert any(row['Object'] == CLASS for row in g.inspection_rows(triples, COMMITTED))
    assert any(row['Object'] == 'Committed Exposure GBP' for row in payload['details'][COMMITTED])
    assert all(e in triples for e in graph['edges'])


def test_render_default_and_toggle_use_same_live_snapshot(monkeypatch):
    triples = fixture()
    class DummySt(types.ModuleType):
        def __init__(self, technical):
            super().__init__('streamlit')
            self.technical = technical
            self.session_state = {'stage4_live_snapshot': {'triples': triples, 'triple_count': len(triples), 'truncated':False, 'ledger':'sandbox'}, 'stage4_graph_base':'http://127.0.0.1:8091'}
            self.rows = []
        def __getattr__(self, name):
            if name.startswith('__'): raise AttributeError(name)
            return lambda *a, **kw: None
        def columns(self, n): return [self for _ in range(n if isinstance(n,int) else len(n))]
        def checkbox(self, label, **kwargs):
            if label == 'Show technical nodes':
                assert kwargs['value'] is False
                return self.technical
            return label == 'Show raw Fluree triples'
        def radio(self, label, options, **kw): return options[0]
        def selectbox(self, label, options, **kw):
            if label == 'Choose a resource':
                assert (CLASS in options) == self.technical
                return COMMITTED
            return options[0]
        def expander(self,*a,**kw): return nullcontext()
        def text_input(self,*a,**kw): return kw.get('value','')
        def dataframe(self, data, **kw): self.rows.extend(data)
    monkeypatch.setenv('BANKLAB_STAGE4_FLUREE_URL', 'http://127.0.0.1:8091')
    monkeypatch.setattr(tab, 'FlureeV4', lambda base: object())
    monkeypatch.setattr(tab, '_render_discovery', lambda *a: None)
    monkeypatch.setattr(tab, '_render_reasoning', lambda *a: None)
    original = deepcopy(triples)
    for technical in (False, True):
        fake = DummySt(technical)
        monkeypatch.setitem(sys.modules,'streamlit',fake)
        seen = {}
        monkeypatch.setattr(tab,'_render_graph',lambda st, graph,index,**kw: seen.update(graph=graph, triples=kw['triples']))
        tab.render()
        assert (CLASS in seen['graph']['nodes']) == technical
        assert any(r['Object']==CLASS for r in fake.rows) # advanced raw full regardless of switch
        assert fake.session_state['stage4_live_snapshot']['triples'] == original
