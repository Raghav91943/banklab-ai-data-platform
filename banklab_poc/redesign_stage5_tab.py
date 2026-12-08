"""Stage 5D: streamlined, evidence-first BankLab agent demonstration.

One graph ON/OFF comparison; metadata and semantics stay enabled.
Financial execution is still constrained by the existing local-only environment
flags, pinned synthetic batch, backend validators and one deliberate user-submit
per run. The presentation makes no production or legal-ownership claim.
"""
import os
import time
from decimal import Decimal, InvalidOperation

from .redesign_stage5_agent import (
    AgentRejected, GeminiRouter, DEFAULT_DATE, DEFAULT_BATCH,
    DEFAULT_URL, DEFAULT_MODEL,
)
from .redesign_stage5_experiment import Capabilities, run_capability_experiment
from .redesign_stage4_fluree import FlureeV4, FlureeNotReady
from .redesign_stage5_measure_clarification import qualified_exposure_question

EXAMPLES = [
    'What is Committed Exposure in our ontology?',
    'Which governed Gold attribute supports Committed Exposure GBP?',
    'What is the total Committed Exposure GBP for the full reporting batch as of 2026-09-30?',
    'What is the total Drawn Exposure GBP for the full reporting batch as of 2026-09-30?',
    'What is the total Undrawn Exposure GBP for the full reporting batch as of 2026-09-30?',
    'What is the total committed exposure in GBP to Williams and Sons Group PLC, including all direct and indirect subsidiaries, as of 2026-09-30?',
    'What is the total number of credit facilities for legal entity Williams and Sons Group PLC, excluding its subsidiaries, as of 30 September 2026?',
    'What is the total Drawn Exposure GBP for Williams and Sons Group PLC, including all subsidiaries, as of 2026-09-30?',
]


def _fmt_gbp(value):
    """Format a computed result; never substitute a canned benchmark amount."""
    try:
        amount = Decimal(str(value))
        if not amount.is_finite():
            return None
        return '£{:,.2f}'.format(amount)
    except (InvalidOperation, TypeError, ValueError):
        return None


def _example_changed():
    import streamlit as st
    value = st.session_state.get('stage5_example', 'Custom question')
    if value != 'Custom question':
        st.session_state['stage5_question'] = value


def _summary(out):
    """Plain-English result, with guarded raw evidence kept in separate details."""
    status = out.get('status')
    if status in ('SANDBOX_EXECUTED', 'SANDBOX_GROUP_EXECUTED', 'SANDBOX_ENTITY_EXECUTED'):
        proof = out.get('evidence') or {}
        result = proof.get('result') or {}
        from .redesign_stage8_lineage import format_result
        return format_result(result)
    return out.get('answer', 'No answer returned.')


def _apply_exposure_choice():
    """Streamlit callback: change the question only; never execute automatically."""
    import streamlit as st
    result = (st.session_state.get('stage5_last_response') or {}).get('evidence') or {}
    choices = {c['measure_iri']:c for c in result.get('choices', [])}
    selected = choices.get(st.session_state.get('stage5_measure_choice'))
    if not selected:
        return
    group_request = result.get('requested_scope') == 'GROUP'
    if group_request and not selected['group_calculation_supported_in_current_sandbox']:
        return
    question = st.session_state.get('stage5_last_question','')
    st.session_state['stage5_question'] = qualified_exposure_question(question,selected['name'])
    st.session_state['stage5_example'] = 'Custom question'
    st.session_state['stage5_last_response'] = None


def render():
    import streamlit as st

    # Target the Streamlit form submit button, not other toolbar buttons.
    st.markdown('''<style>
      div[data-testid="stFormSubmitButton"] button[kind="primary"],
      div[data-testid="stFormSubmitButton"] button[data-testid="stBaseButton-primary"] {
        background-color: #2563eb !important;
        border-color: #2563eb !important;
        color: white !important;
        font-weight: 650;
        border-radius: 0.55rem;
      }
      div[data-testid="stFormSubmitButton"] button[kind="primary"]:hover,
      div[data-testid="stFormSubmitButton"] button[data-testid="stBaseButton-primary"]:hover {
        background-color: #1d4ed8 !important;
        border-color: #1d4ed8 !important;
        color: white !important;
      }
      div[data-testid="stFormSubmitButton"] button[kind="primary"]:focus-visible,
      div[data-testid="stFormSubmitButton"] button[data-testid="stBaseButton-primary"]:focus-visible {
        outline: 3px solid #93c5fd !important;
        outline-offset: 2px;
      }
    </style>''', unsafe_allow_html=True)

    st.header('Governed AI Agent')
    st.caption('BankLab v0.8.1 · Scoped measure execution and evidence lineage')
    st.caption('Ask a question. The agent discovers governed business meaning and source evidence, '
               'then runs only independently validated, read-only calculations on synthetic data.')

    url = os.getenv('BANKLAB_STAGE4_FLUREE_URL', DEFAULT_URL)
    model = os.getenv('BANKLAB_GEMINI_MODEL', DEFAULT_MODEL)
    key_present = bool(os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY'))
    sandbox_enabled = os.getenv('BANKLAB_ENABLE_STAGE5C_SANDBOX_EXECUTION', '') == '1'
    group_enabled = (sandbox_enabled and
                     os.getenv('BANKLAB_ENABLE_STAGE5C_OBSERVED_GROUP_EXECUTION', '') == '1')

    if 'stage5_question' not in st.session_state:
        st.session_state['stage5_question'] = ''
    st.selectbox('Example question', ['Custom question'] + EXAMPLES,
                 key='stage5_example', on_change=_example_changed)
    with st.form('stage5_query_form', clear_on_submit=False):
        st.markdown('##### Architecture experiment')
        graph = st.toggle('Knowledge Graph', value=True, key='stage5d_knowledge_graph',
                          help='ON: Fluree group relationships. OFF: discover and validate a parent-child path through Silver metadata and relational records.')
        metadata = True
        semantics = True
        st.caption('Fluree v4 ontology, metadata and governed semantics stay available in both modes. '
                   'The Knowledge Graph switch controls only Fluree v2 counterparty relationship traversal for groups. '
                   'An individual legal entity needs no hierarchy traversal. Both modes use the same read-only Data Product gateway.')
        question = st.text_area('Ask BankLab', key='stage5_question', height=105,
                                max_chars=1500,
                                placeholder='Ask about a business concept, Gold data or a counterparty group…')
        submitted = st.form_submit_button('Ask governed agent', type='primary',
                                          disabled=not key_present)
        st.caption('Local demonstration only. Submitting a question requests an eligible read-only '
                   'synthetic-data calculation if sandbox execution is enabled. '
                   'The backend independently checks every request.')
    capabilities = Capabilities(metadata=metadata, semantics=semantics, knowledge_graph=graph)

    if not key_present:
        st.info('The Gemini API key has not been loaded by the application process.')

    if submitted:
        if not question.strip():
            st.warning('Enter a question to continue.')
        else:
            started = time.perf_counter()
            try:
                with st.spinner('Finding the governed answer and validating the evidence…'):
                    response = run_capability_experiment(
                        question, GeminiRouter(model=model), FlureeV4(url),
                        capabilities=capabilities,
                        sandbox_enabled=sandbox_enabled,
                        group_enabled=group_enabled,
                        operator_submitted=True,
                        batch_id=DEFAULT_BATCH, as_of_date=DEFAULT_DATE)
            except (AgentRejected, FlureeNotReady, ValueError) as exc:
                response = {
                    'status': 'BLOCKED', 'answer': str(exc),
                    'evidence': None, 'intent': 'NOT_EXECUTED', 'tool': None,
                    'trace': [], 'fluree_queries': [], 'postgres_rows_read': 0,
                }
            elapsed = round(time.perf_counter() - started, 3)
            st.session_state['stage5_last_response'] = response
            st.session_state['stage5_last_question'] = question
            st.session_state['stage5_last_capabilities'] = capabilities.as_dict()
            history = st.session_state.setdefault('stage5d_history', [])
            executed_proof=response.get('evidence') or {}
            actual_route=executed_proof.get('relationship_method') or ('No hierarchy traversal' if executed_proof.get('scope')=='FULL_BATCH' else 'Not established')
            history.append({
                'Question': question,
                'Relationship route': actual_route,
                'Knowledge Graph': 'ON' if graph else 'OFF',
                'Status': response.get('status', 'UNKNOWN'),
                'Gold rows': response.get('postgres_rows_read'),
                'Fluree queries': len(response.get('fluree_queries') or []),
                'Elapsed (s)': elapsed,
            })
            # This is an in-memory, per-session experiment record; no approval
            # decisions or financial results are written to the data systems.
            st.session_state['stage5d_history'] = history[-50:]

    output = st.session_state.get('stage5_last_response')
    if output:
        st.divider()
        st.subheader('Answer & evidence')
        last_question = st.session_state.get('stage5_last_question')
        if last_question:
            st.caption('Question: ' + last_question)
        status = output.get('status', 'UNKNOWN')
        message = _summary(output)
        if status in ('BLOCKED', 'NOT_FOUND', 'PARTIAL'):
            st.warning(message)
        elif status in ('PLAN_ONLY', 'CLARIFICATION_REQUIRED'):
            st.info(message)
        else:
            st.success(message)

        proof = output.get('evidence') or {}
        if status == 'CLARIFICATION_REQUIRED':
            choices = proof.get('choices') or []
            names = {c['measure_iri']: c for c in choices}
            if choices:
                st.radio('Select the governed meaning of Exposure',
                         [c['measure_iri'] for c in choices],
                         format_func=lambda iri: (names[iri]['name'] + ' — ' +
                                                  names[iri]['business_definition']),
                         key='stage5_measure_choice')
                chosen = names[st.session_state['stage5_measure_choice']]
                unsupported = (proof.get('requested_scope') == 'GROUP' and
                               not chosen['group_calculation_supported_in_current_sandbox'])
                if unsupported:
                    st.info('This measure is defined in the ontology, but its group-level '
                            'calculation is not enabled in the current BankLab sandbox. '
                            'Check the Data Product scope and measure permissions.')
                st.button('Use selected measure in question', on_click=_apply_exposure_choice,
                          disabled=unsupported, key='stage5_apply_measure_choice')
                st.caption('This changes the question; click Ask governed agent again to '
                           'request a calculation. No financial rows were read for clarification.')
        if status in ('SANDBOX_EXECUTED', 'SANDBOX_GROUP_EXECUTED', 'SANDBOX_ENTITY_EXECUTED'):
            result = proof.get('result') or {}
            entity = proof.get('entity_resolution') or {}
            scope_label = ('Observed group: '+str(entity.get('legal_name','')) if status=='SANDBOX_GROUP_EXECUTED' else
                           'Individual entity: '+str(entity.get('legal_name','')) if status=='SANDBOX_ENTITY_EXECUTED' else 'Full reporting batch')
            name = scope_label+' · '+str(result.get('name','Governed measure'))
            st.caption(name + ' · ' + str(proof.get('as_of_date', DEFAULT_DATE)))
            if status == 'SANDBOX_GROUP_EXECUTED':
                route_label = proof.get('relationship_method') or 'GRAPH'
                st.caption(('Graph relationship path' if route_label == 'LEGACY_FLUREE_GRAPH' else
                            'Metadata + Silver relational relationship path') +
                           ' · Synthetic observed hierarchy; legal ownership dates are unverified.')
                breakdown = proof.get('entity_breakdown') or []
                st.subheader('Group entity breakdown')
                st.caption('Individual measure results; averages and other non-additive measures are not summed.')
                st.dataframe(breakdown, hide_index=True, use_container_width=True)
        st.caption('Execution: ' + status.replace('_', ' ').title() +
                   ' · Gold rows read: ' + str(output.get('postgres_rows_read', 0)))

        from .redesign_stage8_lineage import render_lineage
        render_lineage(st,output)

        with st.expander('Evidence and decision trace', expanded=False):
            st.caption('Read-only sources, governed bindings and system decisions. '
                       'Production execution has not been approved.')
            st.json(proof)
            st.dataframe(output.get('trace') or [], hide_index=True, use_container_width=True)
            st.markdown('**Fluree queries · technical detail**')
            st.json(output.get('fluree_queries') or [])

    if st.session_state.get('stage5d_history'):
        with st.expander('Compare capability configurations', expanded=False):
            st.caption('Measured results from both relationship paths, not predetermined scores. '
                       'Graph OFF retains metadata and semantics. Missing or ambiguous Silver '
                       'metadata must block execution. Latency includes routing and validation.')
            st.dataframe(st.session_state['stage5d_history'], hide_index=True,
                         use_container_width=True)

    with st.expander('System diagnostics · read-only', expanded=False):
        st.caption('Local synthetic development environment · '
                   'Fluree measures: ' + url + ' · Gemini: ' + model)
        st.caption('Calculation mode: ' + ('enabled for local testing' if sandbox_enabled
                                           else 'planning only') +
                   ' · Observed-group test: ' + ('enabled' if group_enabled else 'disabled'))
        st.caption('The legacy Fluree party graph is on localhost:8090; '
                   'source evidence is not legally certified or effective-dated.')
        if st.button('Inspect group source', key='stage5_run_group_preflight'):
            from .redesign_stage5_group_preflight import run_preflight
            with st.spinner('Inspecting legacy Fluree and Silver…'):
                st.session_state['stage5_group_preflight'] = run_preflight()
        if st.session_state.get('stage5_group_preflight'):
            st.json(st.session_state['stage5_group_preflight'])
        if st.button('Verify group and Gold joins', key='stage5_run_group_verification'):
            from .redesign_stage5_group_verification import run_group_verification
            with st.spinner('Checking hierarchy and borrower keys…'):
                st.session_state['stage5_group_verification'] = run_group_verification()
        if st.session_state.get('stage5_group_verification'):
            st.json(st.session_state['stage5_group_verification'])
