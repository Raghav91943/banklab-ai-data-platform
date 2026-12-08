"""Stage 4 UI consolidation: category mode must show actual Fluree links, not examples."""
import types
import sys
from contextlib import nullcontext

from banklab_poc import redesign_stage4_live_graph as graphlib
from banklab_poc import redesign_stage4_interactive_graph as ui
from banklab_poc import redesign_stage4_tab as tab

BASE = 'https://banklab.example/catalogue/gold/'
DS1 = BASE + 'banklab_v2_credit_facilities'
DS2 = BASE + 'banklab_v2_exposure_by_currency'
META = 'https://banklab.example/ontology/metadata/'
M = 'https://banklab.example/measure/committed-exposure-gbp'
D = 'https://banklab.example/measure-definition/M01/v1'
REL = 'https://banklab.example/ontology/measures/hasGovernedDefinition'


def rows_for_gold():
    rows = []
    for ds, count in ((DS1, 16), (DS2, 6)):
        rows.append([ds, graphlib.RDFS_LABEL, ds.rsplit('/', 1)[-1]])
        for i in range(count):
            field = ds + '/field_' + str(i)
            term = 'https://banklab.example/ontology/credit/fieldProperty' + str(i)
            rows.extend([
                [ds, META + 'hasField', field],
                [field, META + 'fieldInDataset', ds],
                [field, META + 'mapsToOntologyTerm', term],
                [field, graphlib.RDFS_LABEL, 'field_' + str(i)],
            ])
    return graphlib.parse_triples(rows)


def test_category_gold_includes_both_datasets_all_22_fields_and_ontology_mappings():
    triples = rows_for_gold()
    selected = graphlib.category_graph(triples, 'Gold metadata')
    assert selected['source'] == 'LIVE_FLUREE_SUBGRAPH'
    assert selected['scope_resources_found'] == 24
    assert selected['scope_resources_shown'] == 24
    assert selected['is_subset'] is False
    assert len(selected['nodes']) == 40
    assert len(selected['edges']) == 66
    assert all(e in triples for e in selected['edges'])
    assert DS1 in selected['nodes'] and DS2 in selected['nodes']
    assert any(e['predicate'] == META + 'mapsToOntologyTerm' for e in selected['edges'])
    payload = ui.interactive_payload(selected, graphlib.node_index(triples), triples, 'sandbox')
    assert len(payload['edges']) == 66


def test_limits_report_bounded_category_not_silent_loss():
    triples = rows_for_gold()
    selected = graphlib.category_graph(triples, 'Gold metadata', max_nodes=8, max_edges=4)
    assert selected['is_subset']
    assert selected['scope_resources_found'] == 24
    assert selected['scope_resources_shown'] <= 8
    assert len(selected['nodes']) <= 8
    assert len(selected['edges']) <= 4
    assert all(e in triples for e in selected['edges'])


def test_category_invalid_and_blank_nodes_hidden():
    triples = rows_for_gold()
    assert '_:x' not in graphlib.category_graph(triples,'Gold metadata')['nodes']
    import pytest
    with pytest.raises(ValueError): graphlib.category_graph(triples, 'Not in Fluree')


def test_interactive_graph_scroll_and_fit_are_self_contained():
    triples = rows_for_gold()
    chosen = graphlib.category_graph(triples, 'Gold metadata')
    html = ui.interactive_html(chosen, graphlib.node_index(triples), triples, 'sandbox')
    assert 'function fitGraph()' in html
    assert 'overflow-y:auto' in html
    assert 'overscroll-behavior:contain' in html
    assert 'id="zoomIn"' in html and 'id="zoomOut"' in html
    assert 'Fit graph' in html
    assert 'fetch(' not in html and '<script src=' not in html


def test_stage4_page_offers_individual_or_category_dropdown_without_manual_iri(monkeypatch):
    class DummySt(types.ModuleType):
        def __init__(self, mode):
            super().__init__('streamlit')
            self.mode = mode
            self.session_state = {'stage4_live_snapshot':{
                'triples':graphlib.parse_triples([[M, REL, D]]) + rows_for_gold(),
                'triple_count':67, 'truncated':False, 'ledger':'sandbox'},
                'stage4_graph_base':'http://127.0.0.1:8091'}
            self.labels = []
            self.selection = None
        def header(self,*a,**kw):pass
        def subheader(self,*a,**kw):pass
        def write(self,*a,**kw):pass
        def caption(self,*a,**kw):pass
        def columns(self,n):
            if isinstance(n,int):return [self for _ in range(n)]
            return [self for _ in n]
        def button(self,*a,**kw):return False
        def info(self,*a,**kw):pass
        def warning(self,*a,**kw):pass
        def success(self,*a,**kw):pass
        def metric(self,*a,**kw):pass
        def radio(self,label,options,**kwargs):
            if label == 'Explore by':
                assert options == ['Individual','Category']
                return self.mode
            return options[0]
        def selectbox(self,label,options,**kwargs):
            self.labels.append(label)
            if label == 'Choose a category':
                assert 'Gold metadata' in options
                return 'Gold metadata'
            if label == 'Choose a resource':
                assert M in options
                return M
            return options[0]
        def expander(self,*a,**kw):return nullcontext()
        def text_input(self,*a,**kw):return kw.get('value','')
        def checkbox(self,*a,**kw):return False
        def divider(self):pass

    monkeypatch.setenv('BANKLAB_STAGE4_FLUREE_URL', 'http://127.0.0.1:8091')
    for mode in ['Individual','Category']:
        fake = DummySt(mode)
        monkeypatch.setitem(sys.modules, 'streamlit', fake)
        monkeypatch.setattr(tab, 'FlureeV4', lambda base: object())
        seen = {}
        monkeypatch.setattr(tab, '_render_graph', lambda st, g, idx, **kw: seen.setdefault('graph',g))
        tab.render()
        assert ('Choose a resource' if mode=='Individual' else 'Choose a category') in fake.labels
        assert seen['graph']['source'] == 'LIVE_FLUREE_SUBGRAPH'
        if mode == 'Category':
            assert seen['graph']['scope_resources_shown'] == 24
        else:
            assert seen['graph']['focus'] == M
