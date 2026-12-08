"""Stage 3 v0.4.1 presentation-only hierarchy + ontology table regression tests."""
import importlib.util
import sys
import types

if importlib.util.find_spec('streamlit') is None:
    sys.modules.setdefault('streamlit', types.ModuleType('streamlit'))

from banklab_poc import redesign_stage3_measures as measures
from banklab_poc import redesign_stage3_tab as ui


class _Context:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def caption(self, *_args, **_kwargs):
        pass


class _SpyStreamlit:
    def __init__(self, search=''):
        self.search = search
        self.frames = []
        self.codes = []
        self.markdowns = []
        self.errors = []

    def __getattr__(self, name):
        if name in {'subheader', 'write', 'caption', 'divider', 'json', 'info'}:
            return lambda *args, **kwargs: None
        raise AttributeError(name)

    def markdown(self, value, **kwargs):
        self.markdowns.append((value, kwargs))

    def dataframe(self, df, **kwargs):
        self.frames.append((df, kwargs))

    def selectbox(self, label, values, **kwargs):
        return list(values)[0]

    def code(self, value, **kwargs):
        self.codes.append(value)

    def text_input(self, *args, **kwargs):
        return self.search

    def columns(self, count):
        return [_Context() for _ in range(count)]

    def expander(self, *_args, **_kwargs):
        return _Context()

    def button(self, *args, **kwargs):
        return False

    def error(self, value):
        self.errors.append(value)


def test_ontology_rows_match_the_five_governed_measures():
    registry = measures.load_registry()
    rows = ui.ontology_table(registry)
    assert len(rows) == 6
    assert rows[0]['Class'] == 'Exposure'
    assert rows[0]['Measure IRI'] == ''
    assert [r['Parent'] for r in rows] == ['GovernedMeasureConcept'] + ['Exposure'] * 3 + ['GovernedMeasureConcept'] * 2
    assert [r['Measure IRI'] for r in rows[1:]] == [m['measure_iri'] for m in registry['measures']]
    assert all(r['Relationship'] == 'rdfs:subClassOf' for r in rows)


def test_hierarchy_has_exact_five_measures_and_escapes_user_facing_names():
    import copy
    registry = measures.load_registry()
    html = ui.ontology_hierarchy_html(registry)
    assert html.count('bl-ont-id') >= 6  # CSS selector + five node labels
    assert html.count('<div class="bl-ont-child">') == 3
    assert html.count('bl-ont-independent"') == 2
    for m in registry['measures']:
        assert m['name'] in html
    assert 'Parent OWL class · not a measure' in html
    edited = copy.deepcopy(registry)
    edited['measures'][0]['name'] = '<script>alert(1)</script>'
    escaped = ui.ontology_hierarchy_html(edited)
    assert '<script>' not in escaped
    assert '&lt;script&gt;' in escaped


def test_ontology_table_and_inspector_render(monkeypatch):
    registry = measures.load_registry()
    spy = _SpyStreamlit()
    monkeypatch.setattr(ui, 'st', spy)
    ui._taxonomy(registry)
    assert len(spy.frames) == 1
    frame, opts = spy.frames[0]
    assert len(frame) == 6
    assert {'Ontology class','Parent class','Relationship','Class IRI','Linked measure'} <= set(frame.columns)
    assert opts.get('width') == 'stretch'
    assert any('bl-ont-chart' in v and kwargs.get('unsafe_allow_html') is True for v,kwargs in spy.markdowns)
    assert registry['taxonomy']['exposure_class_iri'] in spy.codes
    assert not spy.errors


def test_searchable_registry_retains_iri_dependencies(monkeypatch):
    registry = measures.load_registry()
    spy = _SpyStreamlit(search='undrawn')
    monkeypatch.setattr(ui, 'st', spy)
    fake_explorer = types.ModuleType('banklab_poc.redesign_explorer')
    fake_explorer.list_batches = lambda: []
    monkeypatch.setitem(sys.modules, 'banklab_poc.redesign_explorer', fake_explorer)
    ui._registry(registry)
    frame, _ = spy.frames[0]
    assert len(frame) == 1
    assert frame.iloc[0]['ID'] == 'M03'
    assert registry['measures'][2]['measure_iri'] in spy.codes
    assert registry['measures'][0]['measure_iri'] in spy.codes
    assert registry['measures'][1]['measure_iri'] in spy.codes
    assert not spy.errors
