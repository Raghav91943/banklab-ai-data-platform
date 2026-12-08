"""Stage 5D controlled capability ablation for the existing BankLab agent.

The switches gate independently named capabilities rather than inventing alternative
SQL, measures or ownership evidence. All ON reuses the unchanged Stage 5C execution
boundary. When a required capability is unavailable, the gateway fails closed.

This is a *local synthetic architecture experiment*, not production execution
approval, legal ownership certification, or a claim about model accuracy.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from .redesign_stage5_agent import (
    DEFAULT_BATCH, DEFAULT_DATE, AgentRejected, TracedFluree, _clean_question,
    _select_measure, run_agent, validate_route,
)
from .redesign_stage4_fluree import FlureeNotReady, semantic_discovery
from .redesign_stage5_measure_clarification import needs_exposure_clarification, clarify_live_exposure


@dataclass(frozen=True)
class Capabilities:
    metadata: bool = True
    semantics: bool = True
    knowledge_graph: bool = True

    def __post_init__(self):
        if any(type(v) is not bool for v in (self.metadata, self.semantics, self.knowledge_graph)):
            raise ValueError('Capability switches must be booleans')

    def as_dict(self) -> Dict[str, bool]:
        return {'metadata': self.metadata, 'semantics': self.semantics,
                'knowledge_graph': self.knowledge_graph}


class _OneDecisionRouter:
    """Replays exactly one validated Gemini decision; avoids an extra model call."""
    def __init__(self, decision):
        self.decision = decision
        self.calls = 0

    def propose(self, question):
        self.calls += 1
        if self.calls != 1:
            raise AgentRejected('A routing decision may be used only once')
        return dict(self.decision)


def _boundary_result(question, route, capabilities, status, message, evidence=None, queries=None):
    return {
        'status': status,
        'answer': message,
        'intent': route['intent'],
        'tool': route['tool'],
        'evidence': evidence or {
            'method': 'CONTROLLED_CAPABILITY_ABLATION',
            'disabled_capabilities': [k for k, enabled in capabilities.as_dict().items() if not enabled],
            'financial_data_accessed': False,
            'not_a_model_accuracy_measurement': True,
        },
        'trace': [
            {'step': 'question', 'status': 'received'},
            {'step': 'intent', 'intent': route['intent'], 'tool': route['tool'],
             'model_reason': route['reason'][:220]},
            {'step': 'capability_gateway', 'status': status,
             'metadata': capabilities.metadata, 'semantics': capabilities.semantics,
             'knowledge_graph': capabilities.knowledge_graph,
             'financial_execution_authorised': False},
        ],
        'fluree_queries': queries or [],
        'postgres_rows_read': 0,
    }


def run_capability_experiment(question, router, fluree, *,
                              capabilities=None, sandbox_enabled=False,
                              group_enabled=False, operator_submitted=False,
                              batch_id=DEFAULT_BATCH, as_of_date=DEFAULT_DATE,
                              catalog=None, pg_read=None,
                              legacy_group_origin='http://127.0.0.1:8090'):
    """Execute a named-tool route with explicit component availability.

    Only a deliberate local UI submission, in a separately environment-enabled
    sandbox, can produce the per-request operator acknowledgement. Each financial
    gateway still enforces its own scope, plan, revalidation and read-only checks.
    """
    cap = capabilities if capabilities is not None else Capabilities()
    if not isinstance(cap, Capabilities):
        raise ValueError('Invalid capability configuration')
    question = _clean_question(question)
    # Independently detect ambiguous financial meaning BEFORE Gemini can guess a
    # measure. Retrieve candidate meanings from live Fluree RDFS semantics.
    # The user must explicitly choose and submit a qualified question; this
    # early return cannot acknowledge or execute a financial query.
    if needs_exposure_clarification(question) and cap.semantics and cap.metadata:
        return clarify_live_exposure(question, fluree)
    route = validate_route(router.propose(question))
    is_financial = route['intent'] == 'EXECUTE_GOVERNED_QUERY'
    scope = route['scope']

    if not cap.semantics:
        return _boundary_result(question, route, cap,
            'BLOCKED' if is_financial else 'PARTIAL',
            'Business semantics are switched off for this run. The agent cannot '
            'verify the governed meaning, formula or measure relationships. '
            'No calculation or measure-specific conclusion was produced.')

    if not cap.metadata:
        if route['intent'] == 'DISCOVER_GOVERNED_DATA':
            # Semantic measure discovery remains live, but DO NOT verify against
            # or disclose physical Gold bindings when metadata is disabled.
            try:
                traced = TracedFluree(fluree)
                discovery = semantic_discovery(traced)
                entry, label = _select_measure(discovery, traced, route['measure_name'])
                return _boundary_result(question, route, cap, 'PARTIAL',
                    'The semantic registry identifies %s, but live Gold metadata is '
                    'disabled. Dataset and field identities cannot be verified; '
                    'no financial calculation was attempted.' % label,
                    evidence={'source': discovery['source'],
                              'selected_measure': label,
                              'selected_measure_iri': entry['measure_iri'],
                              'physical_gold_bindings_verified': False,
                              'financial_data_accessed': False},
                    queries=traced.queries)
            except (AgentRejected, FlureeNotReady, ValueError) as exc:
                return _boundary_result(question, route, cap, 'BLOCKED',
                    'Cannot verify the governed data request with metadata disabled: ' + str(exc))
        if is_financial:
            return _boundary_result(question, route, cap, 'BLOCKED',
                'Live Gold metadata is switched off for this run. The policy gateway '
                'cannot validate dataset and field identities, so financial execution is blocked.')
        # Ontology class lookup is semantic, but linked Gold inputs could be
        # returned by the baseline ontology tool. Do not expose them here.
        return _boundary_result(question, route, cap, 'PARTIAL',
            'Ontology semantics are available, but the linked physical Gold '
            'metadata is disabled for this run. A complete source-backed '
            'explanation cannot be established.')

    # With the graph OFF, metadata and governed semantics stay ON. The group
    # executor must discover/validate its POC-declared Silver parent-child path
    # from PostgreSQL metadata, then traverse the complete Silver reference.
    # It MUST NOT call the legacy Fluree bank/cib relationship endpoint.
    relationship_mode = 'GRAPH' if cap.knowledge_graph else 'RELATIONAL'
    group_ack = bool(operator_submitted and group_enabled and is_financial and
                     scope == 'GROUP')
    batch_ack = bool(operator_submitted and sandbox_enabled and is_financial and
                     scope == 'FULL_BATCH')
    output = run_agent(
        question, _OneDecisionRouter(route), fluree,
        batch_id=batch_id, as_of_date=as_of_date, catalog=catalog,
        sandbox_execution_requested=batch_ack,
        sandbox_execution_enabled=bool(sandbox_enabled),
        group_execution_requested=group_ack,
        group_execution_enabled=bool(group_enabled),
        legacy_group_origin=legacy_group_origin, pg_read=pg_read,
        group_relationship_mode=relationship_mode,
    )
    # The decision log is generated by the Python backend, not Gemini.
    output['trace'] = [
        {'step': 'capability_gateway', 'status': 'ENABLED_TOOL_BOUNDARIES',
         'metadata': cap.metadata, 'semantics': cap.semantics,
         'knowledge_graph': cap.knowledge_graph,
         'group_relationship_method':relationship_mode,
         'operator_submitted': bool(operator_submitted),
         'production_execution_authorised': False},
    ] + output.get('trace', [])
    return output
