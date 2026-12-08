"""Stage 5 v0.7.2: clarification cardinality comes from live/registry agreement."""
import copy
import pytest

from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage5_measure_clarification as clar
from banklab_poc import redesign_stage5_experiment as exp

QUESTION = ('What is the exposure in GBP to Williams and Sons Group PLC (CP-0020), '
            'including subsidiaries, as of 2026-09-30?')


class NeverRoute:
    def propose(self, question):
        pytest.fail('Ambiguous question must not reach Gemini')


class NoGold:
    def query(self, value):
        pytest.fail('Clarification must never request Gold rows')


def mocked_taxonomy(monkeypatch, count):
    registry = copy.deepcopy(s3.load_registry())
    parent = registry['taxonomy']['exposure_class_iri']
    members = [m for m in registry['measures'] if m['parent_class_iri'] == parent]
    assert len(members) == 3
    if count == 2:
        registry['measures'] = [m for m in registry['measures'] if m['measure_id'] != 'M03']
    elif count == 4:
        extra = copy.deepcopy(members[0])
        extra.update({
            'measure_id': 'M06', 'name': 'Contingent Exposure GBP',
            'measure_iri': 'https://banklab.example/measure/contingent-exposure-gbp',
            'concept_class_iri': 'https://banklab.example/ontology/measures/ContingentExposure',
            'definition_iri': 'https://banklab.example/measure-definition/M06/v1',
        })
        registry['measures'].append(extra)
    elif count == 0:
        registry['measures'] = [m for m in registry['measures'] if m['parent_class_iri'] != parent]

    monkeypatch.setattr(s3, 'load_registry', lambda *args, **kwargs: registry)
    indexed = {m['measure_iri']: m for m in registry['measures']}
    discovered = [
        {'measure_iri': m['measure_iri'], 'measure_class_iri': m['concept_class_iri']}
        for m in registry['measures'] if m['parent_class_iri'] == parent
    ]

    def fake_discovery(client, parent_class=None):
        assert parent_class == parent
        return {'discovered_measures': list(discovered)}

    def fake_select(client, subject=None, predicate=None, **kwargs):
        if predicate == clar.RDFS + 'subClassOf':
            return [parent]
        if predicate == clar.RDFS + 'label':
            return [indexed[subject]['name']]
        pytest.fail('Unexpected Fluree request')

    monkeypatch.setattr(clar, 'semantic_discovery', fake_discovery)
    monkeypatch.setattr(clar, 'select_iri', fake_select)
    return registry, discovered


@pytest.mark.parametrize('count', [2, 3, 4])
def test_live_discovery_not_pinned_to_three(monkeypatch, count):
    registry, discovered = mocked_taxonomy(monkeypatch, count)
    out = exp.run_capability_experiment(QUESTION, NeverRoute(), NoGold())
    assert out['status'] == 'CLARIFICATION_REQUIRED'
    assert out['postgres_rows_read'] == 0
    assert out['evidence']['financial_data_read'] is False
    assert len(out['evidence']['choices']) == count
    assert f'{count} governed meanings' in out['answer']
    assert {m['measure_iri'] for m in out['evidence']['choices']} == {m['measure_iri'] for m in discovered}


def test_dynamic_fourth_measure_is_selectable_and_qualified(monkeypatch):
    mocked_taxonomy(monkeypatch, 4)
    assert clar.needs_exposure_clarification(QUESTION)
    selected = clar.qualified_exposure_question(QUESTION, 'Contingent Exposure GBP')
    assert 'contingent exposure in GBP' in selected
    assert not clar.needs_exposure_clarification(selected)
    with pytest.raises(ValueError):
        clar.qualified_exposure_question(QUESTION, 'Unknown Exposure GBP')


def test_empty_taxonomy_still_blocks(monkeypatch):
    mocked_taxonomy(monkeypatch, 0)
    out = exp.run_capability_experiment(QUESTION, NeverRoute(), NoGold())
    assert out['status'] == 'BLOCKED'
    assert out['postgres_rows_read'] == 0


def test_duplicate_live_measure_iri_still_blocks(monkeypatch):
    _, discovered = mocked_taxonomy(monkeypatch, 4)
    old = clar.semantic_discovery
    def duplicate(client, parent_class=None):
        result = old(client, parent_class=parent_class)
        result['discovered_measures'].append(dict(discovered[0]))
        return result
    monkeypatch.setattr(clar, 'semantic_discovery', duplicate)
    out = exp.run_capability_experiment(QUESTION, NeverRoute(), NoGold())
    assert out['status'] == 'BLOCKED'
    assert out['postgres_rows_read'] == 0


def test_ui_still_uses_live_choices_and_requires_second_submit():
    from pathlib import Path
    from banklab_poc import redesign_stage5_tab as ui
    source = Path(ui.__file__).read_text()
    assert "[c['measure_iri'] for c in choices]" in source
    assert "st.form_submit_button('Ask governed agent'" in source
    assert "st.session_state['stage5_question'] = qualified_exposure_question" in source
