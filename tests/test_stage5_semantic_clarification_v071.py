"""Stage 5 v0.7.1: live ontology-driven semantic clarification before Gemini routing."""
import pytest

from banklab_poc import redesign_stage5_measure_clarification as clar
from banklab_poc import redesign_stage5_experiment as exp
from banklab_poc import redesign_stage3_measures as s3
from banklab_poc.redesign_stage4_fluree import FlureeNotReady

Q = ('What is the exposure in GBP to Williams and Sons Group PLC (CP-0020), '
     'including all direct and indirect subsidiaries, as of 2026-09-30?')


class NoModelCall:
    def propose(self, question):
        pytest.fail('Ambiguous exposure must not be sent to Gemini to guess a measure')


class NoDatabaseRead:
    def query(self, query):
        pytest.fail('This test uses mocked Fluree discovery; no Gold call permitted')


def stubs(monkeypatch, *, omit=None, corrupt=None):
    r=s3.load_registry()
    exposure=r['taxonomy']['exposure_class_iri']
    ms=[m for m in r['measures'] if m['parent_class_iri']==exposure]
    info={m['measure_iri']:m for m in ms}
    discovered=[{'measure_iri':m['measure_iri'], 'measure_class_iri':m['concept_class_iri']}
                for m in ms if m['measure_id'] != omit]
    def discovery(client, parent_class=None):
        assert parent_class==exposure
        return {'discovered_measures':discovered}
    def iri(client, subject=None, predicate=None, **kw):
        if predicate==clar.RDFS+'subClassOf':
            if corrupt=='parent' and subject.endswith('/DrawnExposure'):
                return []
            return [exposure]
        if predicate==clar.RDFS+'label':
            val=info[subject]['name']
            if corrupt=='label' and val.startswith('Drawn'):
                val='Unknown label'
            return [val]
        pytest.fail('Unexpected semantic predicate queried')
    monkeypatch.setattr(clar,'semantic_discovery',discovery)
    monkeypatch.setattr(clar,'select_iri',iri)


def test_only_financial_ambiguity_requires_clarification():
    assert clar.needs_exposure_clarification(Q)
    assert clar.needs_exposure_clarification('What is the total exposure across the full batch?')
    assert not clar.needs_exposure_clarification('What is Exposure in our ontology?')
    assert not clar.needs_exposure_clarification('What is the total committed exposure in GBP to CP-0020?')
    assert not clar.needs_exposure_clarification('What is the total drawn exposure for the full batch?')
    assert not clar.needs_exposure_clarification('What is the total undrawn exposure for the full batch?')


def test_ambiguous_group_request_discovers_three_classes_without_model_or_gold(monkeypatch):
    stubs(monkeypatch)
    out=exp.run_capability_experiment(Q,NoModelCall(),NoDatabaseRead(),
        capabilities=exp.Capabilities(knowledge_graph=False),
        operator_submitted=True, group_enabled=True, sandbox_enabled=True)
    assert out['status']=='CLARIFICATION_REQUIRED'
    assert out['postgres_rows_read']==0
    assert out['evidence']['requested_scope']=='GROUP'
    assert out['evidence']['financial_data_read'] is False
    assert out['evidence']['source']=='FLUREE_LIVE_SEMANTIC_QUERIES'
    assert [x['measure_id'] for x in out['evidence']['choices']]==['M01','M02','M03']
    assert [x['name'] for x in out['evidence']['choices']]==[
        'Committed Exposure GBP','Drawn Exposure GBP','Undrawn Exposure GBP']
    assert [x['group_calculation_supported_in_current_sandbox']
            for x in out['evidence']['choices']]==[True,True,True]
    assert out['tool']=='semantic_measure_clarification'


def test_ambiguous_full_batch_exposes_three_options(monkeypatch):
    stubs(monkeypatch)
    out=exp.run_capability_experiment('What is the total exposure for the full reporting batch?',
                                      NoModelCall(),NoDatabaseRead(),operator_submitted=True,
                                      sandbox_enabled=True)
    assert out['status']=='CLARIFICATION_REQUIRED'
    assert out['evidence']['requested_scope']=='OTHER'
    assert out['postgres_rows_read']==0


@pytest.mark.parametrize('corrupt',['label','parent'])
def test_mismatched_live_ontology_fails_closed(monkeypatch,corrupt):
    stubs(monkeypatch,corrupt=corrupt)
    out=exp.run_capability_experiment(Q,NoModelCall(),NoDatabaseRead())
    assert out['status']=='BLOCKED'
    assert out['postgres_rows_read']==0
    assert out['evidence']['financial_data_read'] is False


def test_missing_measure_fails_closed(monkeypatch):
    stubs(monkeypatch,omit='M02')
    out=exp.run_capability_experiment(Q,NoModelCall(),NoDatabaseRead())
    assert out['status']=='BLOCKED'
    assert out['postgres_rows_read']==0


def test_unavailable_fluree_fails_closed(monkeypatch):
    monkeypatch.setattr(clar,'semantic_discovery',lambda *a,**kw: (_ for _ in ()).throw(FlureeNotReady('offline')))
    out=exp.run_capability_experiment(Q,NoModelCall(),NoDatabaseRead())
    assert out['status']=='BLOCKED'
    assert out['postgres_rows_read']==0
    assert 'offline' in out['answer']


def test_selection_changes_question_but_does_not_execute():
    q=clar.qualified_exposure_question(Q,'Committed Exposure GBP')
    assert 'committed exposure in GBP' in q
    assert not clar.needs_exposure_clarification(q)
    assert 'CP-0020' in q and '2026-09-30' in q
    with pytest.raises(ValueError):
        clar.qualified_exposure_question(Q,'Unregistered Exposure GBP')
    with pytest.raises(ValueError):
        clar.qualified_exposure_question('What is the committed exposure?', 'Drawn Exposure GBP')


def test_ui_persists_text_and_shows_exposure_choices():
    from pathlib import Path
    from banklab_poc import redesign_stage5_tab as ui
    code=Path(ui.__file__).read_text()
    assert "st.radio('Select the governed meaning of Exposure'" in code
    assert "key='stage5_measure_choice'" in code
    assert "st.session_state['stage5_question'] = qualified_exposure_question" in code
    assert "st.session_state['stage5_last_response'] = None" in code
    assert "st.button('Use selected measure in question'" in code
    assert "st.form_submit_button('Ask governed agent'" in code
