"""Regression for older Streamlit chart APIs: no unsupported `alt` argument.

This test would fail on the Stage 4 v0.5.4 code, without requiring Streamlit
or a live Fluree server to be installed in the CI/test environment.
"""
from types import SimpleNamespace

from banklab_poc import redesign_stage4_tab as tab
from banklab_poc import redesign_stage4_live_graph as g

MEASURE = 'https://banklab.example/measure/committed-exposure-gbp'
DEFINITION = 'https://banklab.example/measure-definition/M01/v1'
LINK = 'https://banklab.example/ontology/measures/hasGovernedDefinition'


def _sample_graph():
    triples = g.parse_triples([[MEASURE, LINK, DEFINITION]])
    return g.choose_graph(triples, focus=MEASURE), g.node_index(triples)


class LegacyStreamlit:
    def __init__(self):
        self.dot = None
        self.width = None
        self.captions = []

    # Exact older implementation signature: no `alt` keyword support.
    def graphviz_chart(self, dot, *, width):
        self.dot = dot
        self.width = width

    def caption(self, message):
        self.captions.append(message)


def test_graphviz_fallback_works_without_alt_keyword():
    graph, index = _sample_graph()
    st = LegacyStreamlit()
    selected = tab._render_graph(st, graph, index)
    assert selected is None
    assert st.width == 'stretch'
    assert MEASURE.rsplit('/', 1)[-1] in st.dot
    assert st.captions


def test_echarts_also_does_not_require_alt_keyword():
    class OlderEcharts(LegacyStreamlit):
        def echarts_chart(self, spec, *, height, key, on_select):
            assert spec['series'][0]['type'] == 'graph'
            assert height == 560
            assert on_select == 'rerun'
            return SimpleNamespace(selection=SimpleNamespace(selected=[]))

    graph, index = _sample_graph()
    st = OlderEcharts()
    assert tab._render_graph(st, graph, index) is None
