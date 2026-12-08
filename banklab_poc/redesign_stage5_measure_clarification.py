"""Read-only semantic disambiguation for ambiguous financial exposure requests.

The options are discovered via the live Fluree RDFS Exposure class and are
validated against the governed measure registry. This module does not execute
Gold queries, approve measures, or modify the graph or the registry.
"""
from __future__ import annotations

import re

from . import redesign_stage3_measures as s3
from .redesign_stage4_fluree import FlureeNotReady, semantic_discovery, select_iri
from .redesign_stage5_agent import AgentRejected, TracedFluree, RDFS


_EXPOSURE = re.compile(r"\bexposure\b", re.IGNORECASE)
_CALCULATION = re.compile(
    r"\b(?:total|sum|amount|gbp|calculate|how much|portfolio|batch|group|subsidiar(?:y|ies)|counterparty|borrower|as of)\b|\bCP-\d+\b|£",
    re.IGNORECASE,
)
_GROUP = re.compile(r"\b(?:group|subsidiar(?:y|ies)|counterparty|borrower)\b|\bCP-\d+\b", re.IGNORECASE)


def _registered_exposure_measures():
    """Discover eligible clarification labels from the validated local registry.

    They must subsequently be corroborated by live Fluree before the user may
    choose one. This helper does not grant permission to execute any measure.
    """
    registry = s3.load_registry()
    parent = registry['taxonomy']['exposure_class_iri']
    return [m for m in registry['measures'] if m['parent_class_iri'] == parent]


def _explicit_exposure_measure(question):
    """Recognise registered measure names, not a static list of three keywords."""
    for measure in _registered_exposure_measures():
        name = measure['name']
        # Currency may be stated elsewhere in the question ("exposure in GBP").
        variants = {name, re.sub(r'\s+GBP$', '', name, flags=re.IGNORECASE)}
        if any(re.search(r'(?<!\w)' + re.escape(v) + r'(?!\w)', question,
                         flags=re.IGNORECASE) for v in variants if v):
            return True
    return False


def needs_exposure_clarification(question):
    """Conservative ambiguity check driven by registered semantic labels."""
    if not isinstance(question, str) or not _EXPOSURE.search(question) or not _CALCULATION.search(question):
        return False
    return not _explicit_exposure_measure(question)


def qualified_exposure_question(question, measure_name):
    """Insert a registry-backed selection; never execute a financial calculation."""
    if not needs_exposure_clarification(question):
        raise ValueError('Only an ambiguous exposure request can be qualified')
    approved_labels = {m['name'] for m in _registered_exposure_measures()}
    if not isinstance(measure_name, str) or measure_name not in approved_labels:
        raise ValueError('Unrecognised exposure measure')
    # Avoid "Exposure GBP in GBP" while preserving the requested currency.
    replacement = re.sub(r'\s+GBP$', '', measure_name, flags=re.IGNORECASE).lower()
    return _EXPOSURE.sub(lambda match: replacement, question, count=1)


def _group_allowed(measure_id):
    from .redesign_stage6_data_products import load_registry
    return any(measure_id in p.get('measure_ids',[]) and 'OBSERVED_GROUP' in p.get('allowlisted_scope',[])
               and p.get('lifecycle')=='SANDBOX_PUBLISHED' for p in load_registry()['products'])


def clarify_live_exposure(question, fluree):
    """Discover and validate any registered live Exposure child measures."""
    if not needs_exposure_clarification(question):
        raise AgentRejected('No ambiguous financial exposure request was detected')
    traced = TracedFluree(fluree)
    try:
        registry = s3.load_registry()
        parent = registry['taxonomy']['exposure_class_iri']
        discovery = semantic_discovery(traced, parent_class=parent)
        entries = discovery['discovered_measures']
        canonical = {m['measure_iri']:m for m in registry['measures'] if m['parent_class_iri'] == parent}
        live = {item['measure_iri']:item for item in entries}
        # Require exact agreement between the live ontology and governed
        # registry without imposing a number of Exposure subclasses.
        if not canonical or len(canonical) != sum(m['parent_class_iri'] == parent for m in registry['measures']):
            raise AgentRejected('No valid unique governed Exposure measure definitions found')
        if len(live) != len(entries) or set(live) != set(canonical):
            raise AgentRejected('Live Fluree Exposure measure taxonomy is incomplete, duplicated or unexpected')
        choices = []
        for iri, definition in canonical.items():
            entry = live[iri]
            if entry['measure_class_iri'] != definition['concept_class_iri']:
                raise AgentRejected('Fluree measure class disagrees with governed registry')
            superclass = select_iri(traced, subject=definition['concept_class_iri'],
                                    predicate=RDFS+'subClassOf')
            if parent not in superclass:
                raise AgentRejected('Governed measure lacks a live Exposure superclass assertion')
            labels = select_iri(traced, subject=iri, predicate=RDFS+'label')
            if labels != [definition['name']]:
                raise AgentRejected('Fluree measure label does not match the governed definition')
            choices.append({
                'measure_id':definition['measure_id'],
                'name':labels[0],
                'measure_iri':iri,
                'concept_class_iri':definition['concept_class_iri'],
                'definition_iri':definition['definition_iri'],
                'business_definition':definition['business_definition'],
                'formula':definition['formula_display'],
                'group_calculation_supported_in_current_sandbox': _group_allowed(definition['measure_id']),
            })
        scope = 'GROUP' if _GROUP.search(question) else 'OTHER'
        answer = ('Exposure has %d governed %s. Which measure do you want: ' %
                  (len(choices), 'meaning' if len(choices) == 1 else 'meanings')
                  + ', '.join(c['name'] for c in choices) + '?')
        return {'status':'CLARIFICATION_REQUIRED', 'answer':answer,
                'intent':'EXECUTE_GOVERNED_QUERY', 'tool':'semantic_measure_clarification',
                'evidence':{'source':'FLUREE_LIVE_SEMANTIC_QUERIES',
                            'concept_iri':parent,'choices':choices,
                            'requested_scope':scope,
                            'scope_note': ('Group calculations require a registered measure, product permission and observed hierarchy verification.'
                                           if scope=='GROUP' else 'No financial query has been executed.'),
                            'financial_data_read':False,
                            'production_execution_authorised':False},
                'trace':[{'step':'semantic_ambiguity_gate','status':'CLARIFICATION_REQUIRED',
                          'source':'live_fluree_exposure_taxonomy',
                          'user_must_choose':True, 'gold_rows_read':0},
                         {'step':'Fluree','status':'read_only', 'query_count':len(traced.queries)}],
                'fluree_queries':traced.queries, 'postgres_rows_read':0}
    except (FlureeNotReady, ValueError, AgentRejected) as exc:
        return {'status':'BLOCKED',
                'answer':'Exposure needs clarification, but governed choices could not be verified: '+str(exc),
                'intent':'EXECUTE_GOVERNED_QUERY','tool':'semantic_measure_clarification',
                'evidence':{'financial_data_read':False, 'reason':str(exc)},
                'trace':[{'step':'semantic_ambiguity_gate','status':'BLOCKED','reason':str(exc)}],
                'fluree_queries':traced.queries,'postgres_rows_read':0}
