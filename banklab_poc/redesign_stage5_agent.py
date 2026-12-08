"""BankLab Stage 5A/B: Gemini intent routing + read-only governed Fluree tools.

The model chooses an intent and a *named tool*, never SQL, FlureeQL or a
physical column. The Python gateway independently validates each operation.
Financial requests remain plan-only by default. An explicitly operator-enabled
local sandbox preview may execute through the separate Stage 5C gateway.
There is no general agent authorisation or Fluree write path.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .redesign_stage4_fluree import (
    FlureeV4, FlureeNotReady, semantic_discovery, _values, select_iri,
)
from .redesign_stage4_execution import build_governed_plan, PlanRejected, _scope
from .redesign_stage5_execution import execute_local_sandbox, SandboxExecutionRejected, SandboxGoldReadFailed
from .redesign_stage8_scoped_execution import execute_scoped, requested_scope
from . import redesign_stage3_measures as s3
from .redesign_stage4_graph import META, MEAS, _field_iri

DEFAULT_URL = 'http://127.0.0.1:8091'
DEFAULT_MODEL = 'gemini-3.5-flash-lite'  # Current supported Gemini API default
DEFAULT_BATCH = 'banklab-v2-medallion-2026-09-30'
DEFAULT_DATE = '2026-09-30'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
OWL = 'http://www.w3.org/2002/07/owl#'
SKOS = 'http://www.w3.org/2004/02/skos/core#'
ALLOWED = {
    'EXPLORE_KNOWLEDGE': 'explore_ontology',
    'DISCOVER_GOVERNED_DATA': 'discover_measure',
    'EXECUTE_GOVERNED_QUERY': 'preview_financial_plan',
}
MAX_QUESTION = 1500
MAX_CLASS_QUERY = 300
MAX_MODEL_RESPONSE = 65536


class AgentRejected(RuntimeError):
    """Blocked by policy, unavailable evidence or malformed agent request."""


ROUTE_SCHEMA = {
    'type': 'object',
    'properties': {
        'intent': {'type': 'string', 'enum': list(ALLOWED)},
        'tool': {'type': 'string', 'enum': list(ALLOWED.values())},
        'search_text': {'type': 'string'},
        'measure_name': {'type': 'string'},
        'scope': {'type': 'string', 'enum': ['FULL_BATCH', 'GROUP', 'UNKNOWN']},
        'as_of_date': {'type': 'string'},
        'group_name': {'type': 'string'},
        'reason': {'type': 'string'},
    },
    'required': ['intent', 'tool', 'search_text', 'measure_name', 'scope',
                 'as_of_date', 'group_name', 'reason'],
    'additionalProperties': False,
}

SYSTEM_INSTRUCTION = """You are BankLab's routing agent, not a query generator.
Select exactly one allowed intent and its paired tool:
- EXPLORE_KNOWLEDGE / explore_ontology: conceptual RDF, ontology or subclass questions.
- DISCOVER_GOVERNED_DATA / discover_measure: which governed measure, definition,
  metadata, Gold dataset/field or lineage is associated with a concept.
- EXECUTE_GOVERNED_QUERY / preview_financial_plan: any request for an actual
  financial total, exposure amount, real facility records or calculation.
Do not write SQL, SPARQL or FlureeQL. The gateway will independently enforce policy.
Set scope=GROUP for every specific legal entity, counterparty or group request,
including individual entities excluding subsidiaries; FULL_BATCH only for explicitly whole-population
requests; UNKNOWN when unclear. Never invent an as-of date: leave empty if absent.
Set measure_name to the most specific requested governed measure (e.g.
'Committed Exposure GBP', 'Drawn Exposure GBP', 'Undrawn Exposure GBP',
'Facility Count' (number of credit facilities), 'Average Facility Margin').
For conceptual questions, set search_text to a concise concept (e.g. 'Exposure').
No business financial values are supplied to you. Be conservative with scope."""


class GeminiRouter:
    """REST client, no extra SDK dependency and no key in URL/logs."""
    def __init__(self, api_key=None, model=None, timeout=25, transport=None):
        self.api_key = api_key if api_key is not None else (os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY') or '')
        self.model = model or os.getenv('BANKLAB_GEMINI_MODEL', DEFAULT_MODEL)
        self.timeout = timeout
        self.transport = transport
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{1,99}', self.model):
            raise AgentRejected('Invalid Gemini model identifier')

    def propose(self, question):
        if not self.api_key:
            raise AgentRejected('GEMINI_API_KEY / GOOGLE_API_KEY is not set. Configure it in the terminal; no model call was made.')
        endpoint = ('https://generativelanguage.googleapis.com/v1beta/models/'
                    + self.model + ':generateContent')
        body = {
            'systemInstruction': {'parts': [{'text': SYSTEM_INSTRUCTION}]},
            'contents': [{'role': 'user', 'parts': [{'text': question}]}],
            'generationConfig': {'maxOutputTokens': 1200,
                                 'responseMimeType': 'application/json',
                                 'responseJsonSchema': ROUTE_SCHEMA},
        }
        req = Request(endpoint, data=json.dumps(body).encode('utf-8'), method='POST',
                      headers={'Content-Type': 'application/json',
                               'x-goog-api-key': self.api_key,
                               'Accept': 'application/json'})
        try:
            if self.transport is None:
                with urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read(MAX_MODEL_RESPONSE + 1)
            else:
                raw = self.transport(req, self.timeout)
        except HTTPError as err:
            # The HTTP status alone is not enough to diagnose a rejected Gemini
            # request. Surface Google's structured status and a bounded message,
            # while never exposing the configured API key or an entire response.
            status = ''
            message = ''
            try:
                payload = json.loads(err.read(4096))
                info = payload.get('error') if isinstance(payload, dict) else None
                if isinstance(info, dict):
                    status = str(info.get('status') or '')[:48]
                    message = str(info.get('message') or '')
            except (ValueError, UnicodeError, OSError, TypeError):
                pass
            if message:
                message = ' '.join(message.split())[:400]
                if self.api_key:
                    message = message.replace(self.api_key, '[REDACTED API KEY]')
                # Do not reproduce URL query strings or common credential tokens.
                message = re.sub(r'(?i)(key|api_key|x-goog-api-key)\s*[=:]\s*[^\s,;&]+',
                                 r'\1=[REDACTED]', message)
            detail = (' (' + status + ')' if status else '')
            detail += (': ' + message if message else ': request rejected; inspect model configuration and project access')
            raise AgentRejected('Gemini API HTTP %s%s' % (err.code, detail)) from None
        except (URLError, OSError, TimeoutError) as err:
            raise AgentRejected('Gemini API could not be reached: %s' % type(err).__name__) from None
        if isinstance(raw, dict):
            payload = raw
        else:
            if len(raw) > MAX_MODEL_RESPONSE:
                raise AgentRejected('Gemini response exceeded size limit')
            try:
                payload = json.loads(raw)
            except (ValueError, TypeError) as err:
                raise AgentRejected('Invalid Gemini API response') from err
        try:
            candidate = payload['candidates'][0]
            if candidate.get('finishReason') not in (None, 'STOP'):
                raise AgentRejected('Gemini response did not finish cleanly')
            parts = candidate['content']['parts']
            content = ''.join(p.get('text', '') for p in parts if 'text' in p and not p.get('thought'))
            proposal = json.loads(content)
        except (KeyError, IndexError, TypeError, ValueError) as err:
            raise AgentRejected('Gemini did not return a valid routing decision') from err
        return proposal


def _clean_question(question):
    if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION:
        raise AgentRejected('Question must be between 1 and %d characters' % MAX_QUESTION)
    return question.strip()


def validate_route(proposal):
    if not isinstance(proposal, dict) or set(proposal) != set(ROUTE_SCHEMA['required']):
        raise AgentRejected('Gemini route has missing or unexpected properties')
    if any(not isinstance(v, str) or len(v) > 500 for v in proposal.values()):
        raise AgentRejected('Gemini route includes invalid or overly long values')
    if proposal['intent'] not in ALLOWED or proposal['tool'] != ALLOWED[proposal['intent']]:
        raise AgentRejected('Gemini requested an unauthorised tool/intent combination')
    if proposal['scope'] not in ('FULL_BATCH', 'GROUP', 'UNKNOWN'):
        raise AgentRejected('Unrecognised financial population scope')
    if proposal['as_of_date']:
        try:
            date.fromisoformat(proposal['as_of_date'])
        except ValueError as err:
            raise AgentRejected('Invalid requested as-of date') from err
    return proposal


class TracedFluree:
    """Read-only Fluree proxy. Trace *actual* bounded graph queries for UI evidence."""
    def __init__(self, client):
        self.client = client
        self.queries = []

    def query(self, document):
        if not isinstance(document, dict) or document.get('reasoning', 'none') not in ('none', 'rdfs', 'owl2rl'):
            raise AgentRejected('Unapproved Fluree reasoning mode')
        if len(self.queries) >= 512:
            raise AgentRejected('Too many Fluree queries')
        self.queries.append(json.loads(json.dumps(document)))
        return self.client.query(document)


def _normalized(value):
    return re.sub(r'[^a-z0-9]+', ' ', value.casefold()).strip()


def _linked_governed_measure_evidence(client, class_iri):
    """Follow *live* class -> measure -> definition -> Gold links.

    The immutable Stage 2/3 contracts are validators, never substitute graph
    answers. A missing link is reported as incomplete, never manufactured.
    """
    registry = s3.load_registry()
    matching = [m for m in registry['measures'] if m['concept_class_iri'] == class_iri]
    if not matching:
        return [], 'NOT_APPLICABLE'
    actual = select_iri(client, object_class=class_iri, reasoning='none')
    expected = {m['measure_iri'] for m in matching}
    if not actual:
        return [], 'NO_ASSERTED_MEASURE_INSTANCE'
    if set(actual) != expected:
        raise AgentRejected('Live ontology class contains unexpected or incomplete governed measures')
    fields = s3._iri_fields(s3._canonical_fields())
    linked = []
    for m in matching:
        iri = m['measure_iri']
        definitions = select_iri(client, subject=iri, predicate=MEAS+'hasGovernedDefinition')
        if definitions != [m['definition_iri']]:
            raise AgentRejected('Live measure-to-definition IRI does not match the governed registry')
        descriptions = select_iri(client, subject=m['definition_iri'], predicate=RDFS+'comment')
        if descriptions != [m['business_definition']]:
            raise AgentRejected('Live measure business definition is missing or differs from the governed registry')
        observed_refs = select_iri(client, subject=m['definition_iri'], predicate=MEAS+'usesGoldField')
        expected_fields = []
        for field_iri in s3._field_references(m['formula']):
            mappings = fields.get(field_iri, [])
            if len(mappings) != 1:
                raise AgentRejected('Ambiguous Gold ontology IRI in canonical Stage 2 contract')
            f = mappings[0]
            expected_fields.append((_field_iri(f['gold_dataset'], f['gold_column']), field_iri, f))
        if set(observed_refs) != {x[0] for x in expected_fields}:
            raise AgentRejected('Live Gold field links differ from canonical governed measure inputs')
        gold = []
        for ref, semantic_iri, field in expected_fields:
            checks = (
                (META+'physicalColumn', field['gold_column']),
                (META+'mapsToOntologyTerm', semantic_iri),
            )
            if any(select_iri(client, subject=ref, predicate=prop) != [value]
                   for prop, value in checks):
                raise AgentRejected('Live Gold field metadata does not match canonical semantic binding')
            gold.append({'gold_field_iri': ref, 'gold_dataset': field['gold_dataset'],
                         'gold_column': field['gold_column'], 'ontology_iri': semantic_iri})
        dependencies = select_iri(client, subject=m['definition_iri'],
                                  predicate=MEAS+'dependsOnMeasureIRI')
        if set(dependencies) != set(s3._measure_references(m['formula'])):
            raise AgentRejected('Live measure dependencies differ from governed measure definition')
        linked.append({'measure_id': m['measure_id'], 'measure_iri': iri,
                       'measure_definition_iri': m['definition_iri'],
                       'business_definition': descriptions[0],
                       'formula': m['formula_display'], 'gold_fields': gold,
                       'dependent_measure_iris': dependencies,
                       'governance_status': m['governance_status'],
                       'source': 'LIVE_FLUREE_CROSS_CHECKED_AGAINST_STAGE3_REGISTRY'})
    return linked, 'VERIFIED_DESIGN_LINKS_NOT_EXECUTION_AUTHORITY'


def _search_ontology(client, target):
    if not isinstance(target, str) or len(target) > 150 or not target.strip():
        raise AgentRejected('A specific ontology concept is required')
    names = []
    for type_iri in (OWL+'Class', RDFS+'Class', OWL+'ObjectProperty', OWL+'DatatypeProperty'):
        doc = {'@context': {}, 'select': '?term',
               'where': {'@id': '?term', '@type': type_iri},
               'reasoning': 'none', 'limit': MAX_CLASS_QUERY}
        names += _values(client.query(doc), '?term')
    names = sorted(set(x for x in names if isinstance(x,str) and x.startswith('http')))
    if not names:
        raise AgentRejected('No ontology classes returned by Fluree')
    query = _normalized(target)
    compact = query.replace(' ', '')
    # Prefer IRI-local-name matching before fetching labels, to avoid an
    # N+1 query explosion when a selective FIBO slice contains many classes.
    # In the label-only fallback, cap candidate requests and mark incomplete search.
    iri_matches = [iri for iri in names if compact in _normalized(
        iri.rsplit('#',1)[-1].rstrip('/').rsplit('/',1)[-1]).replace(' ', '')]
    candidates = iri_matches if iri_matches else names[:60]
    scored = []
    for iri in candidates:
        label = select_iri(client, subject=iri, predicate=RDFS+'label')
        name = label[0] if label else iri.rsplit('#',1)[-1].rstrip('/').rsplit('/',1)[-1]
        norm = _normalized(name)
        leaf = _normalized(iri.rsplit('#',1)[-1].rstrip('/').rsplit('/',1)[-1])
        if query in norm or compact in leaf.replace(' ', ''):
            rank = (0 if query == norm else 1 if compact == leaf.replace(' ', '') else 2, len(norm), iri)
            scored.append((rank, iri, name))
    scored.sort()
    results = []
    for _, iri, label in scored[:8]:
        parents = select_iri(client, subject=iri, predicate=RDFS+'subClassOf')
        comments = select_iri(client, subject=iri, predicate=RDFS+'comment')
        skos_definitions = select_iri(client, subject=iri, predicate=SKOS+'definition')
        statuses = select_iri(client, subject=iri, predicate=META+'definitionStatus')
        if len(skos_definitions) > 1 or len(comments) > 1 or len(statuses) > 1:
            raise AgentRejected('Ambiguous ontology class definition provenance')
        parent_properties = select_iri(client, subject=iri, predicate=RDFS+'subPropertyOf')
        domain = select_iri(client, subject=iri, predicate=RDFS+'domain')
        range_ = select_iri(client, subject=iri, predicate=RDFS+'range')
        linked, link_status = _linked_governed_measure_evidence(client, iri)
        definition = skos_definitions[0] if skos_definitions else (comments[0] if comments else None)
        results.append({'iri': iri, 'label': label, 'parents': parents[:10],
                        'sub_property_of': parent_properties[:10],
                        'domain': domain[:10], 'range': range_[:10],
                        'definition': definition,
                        'definition_status': (statuses[0] if statuses else
                                              ('NOT_STORED' if not definition else 'UNSPECIFIED')),
                        'linked_governed_measures': linked,
                        'measure_link_status': link_status})
    return {'source': 'FLUREE_LIVE_ONTOLOGY_READ', 'search': target,
            'matches': results, 'resource_types': 'owl:Class / rdfs:Class / owl:ObjectProperty / owl:DatatypeProperty',
            'truncation_possible': (len(names) >= MAX_CLASS_QUERY or (not iri_matches and len(names) > 60))}


def _select_measure(discovery, client, requested_name):
    if not isinstance(requested_name, str) or not requested_name.strip() or len(requested_name) > 150:
        raise AgentRejected('A specific governed measure is required')
    wanted = _normalized(requested_name)
    found = []
    registered={m['measure_iri']:m for m in s3.load_registry()['measures']}
    for entry in discovery['discovered_measures']:
        iri = entry['measure_iri']
        labels = select_iri(client, subject=iri, predicate=RDFS+'label')
        if len(labels) != 1:
            raise AgentRejected('Missing or ambiguous live Fluree measure label for '+iri)
        label = labels[0]
        norm = _normalized(label)
        trimmed = re.sub(r' gbp$', '', norm)
        definition=registered.get(iri)
        if not definition or _normalized(definition['name'])!=norm:
            raise AgentRejected('Live measure label does not match the governed registry')
        aliases={_normalized(x) for x in definition.get('question_aliases',[])}
        if wanted in (norm, trimmed) or wanted in aliases:
            found.append((entry, label))
    if len(found) != 1:
        raise AgentRejected('No unique governed measure found in Fluree. Specify a registered measure name.')
    return found[0]


# Tool policy is *never* based on Gemini's self-reported confidence.
def _safe_plan_scope(question, route, expected_date):
    if route['scope'] != 'FULL_BATCH' or route['group_name'].strip():
        raise AgentRejected('Group/entity scope is not authorised. Verified counterparty membership and joins are not available.')
    # This guard is independent of the model's route classification.
    group_indicators = (r'\bsubsidiar(?:y|ies)\b', r'\bgroup\b', r'\bholdings\b',
                        r'\bborrower\b', r'\bclient\b', r'\bcounterpart(?:y|ies)\b',
                        r'\bparty\s+id\b', r'\bcp-\d+\b', r'\bfac-\d+\b', r'\blegal entity\b', r'\bstandalone\b',
                        r'\bfacilit(?:y|ies)\s+(?:of|for|belonging to)\b')
    if any(re.search(p, question, flags=re.IGNORECASE) for p in group_indicators):
        raise AgentRejected('Entity/group request detected independently of Gemini; group-level execution is blocked.')
    if not re.search(r'\b(?:full|entire|whole|all)\b.{0,90}\b(?:batch|portfolio|population|book|dataset|facilities)\b',
                     question, flags=re.IGNORECASE):
        raise AgentRejected('Financial population must be explicitly the complete batch/portfolio; otherwise request clarification instead of guessing.')
    if route['as_of_date'] and route['as_of_date'] != expected_date:
        raise AgentRejected('Requested reporting date differs from validated BankLab snapshot')
    if (not route['as_of_date'] and
            re.search(r'\b(?:20\d{2}|today|yesterday|tomorrow|last month|last week|this month|this week)\b', question, re.IGNORECASE)):
        raise AgentRejected('Date requested but the model did not provide a verified reporting date; do not substitute the default snapshot')


def run_agent(question, router, fluree, *, batch_id=DEFAULT_BATCH,
              as_of_date=DEFAULT_DATE, catalog=None, sandbox_execution_requested=False,
              sandbox_execution_enabled=False, pg_read=None,
              group_execution_requested=False, group_execution_enabled=False,
              group_relationship_mode='GRAPH', legacy_group_origin="http://127.0.0.1:8090"):
    """Route one turn through strictly controlled tools. Default: plan-only.

    Local sandbox financial execution requires both independent environment
    enablement and per-request operator consent. No model-authored queries.
    """
    question = _clean_question(question)
    _scope(batch_id, as_of_date)
    trace = [{'step': 'question', 'status': 'received'},
             {'step': 'policy', 'status': 'sandbox_execution_requires_operator_consent; default_plan_only'}]
    route = validate_route(router.propose(question))
    trace.append({'step': 'intent', 'intent': route['intent'],
                  'tool': route['tool'], 'measure_name': route['measure_name'], 'requested_scope': route['scope'], 'model_reason': route['reason'][:220]})
    proxy = TracedFluree(fluree)
    try:
        if route['tool'] == 'explore_ontology':
            result = _search_ontology(proxy, route['search_text'])
            status = ('FOUND' if result['matches'] and
                      (result['matches'][0]['definition'] or result['matches'][0]['linked_governed_measures'])
                      else 'PARTIAL' if result['matches'] else 'NOT_FOUND')
            if result['matches']:
                best = result['matches'][0]
                summary = best['label'] + ' (ontology class).'
                if best['parents']:
                    summary += ' Parent class: %s.' % ', '.join(x.rsplit('/',1)[-1] for x in best['parents'][:3])
                if best['definition']:
                    status_note = (' Proposed, not approved:' if best['definition_status'] == 'PROPOSED_NOT_APPROVED'
                                   else ' Definition:')
                    summary += status_note + ' ' + best['definition']
                elif not best['linked_governed_measures']:
                    summary += ' No class definition or linked governed measure explanation was found in Fluree.'
                else:
                    summary += ' No standalone class definition is stored in Fluree.'
                for linked in best['linked_governed_measures']:
                    names = ', '.join(f['gold_dataset']+'.'+f['gold_column'] for f in linked['gold_fields'])
                    summary += (' Governed measure %s (%s) defines the calculation as: %s'
                                ' Formula: %s.' % (linked['measure_id'], linked['measure_definition_iri'],
                                                     linked['business_definition'], linked['formula']))
                    if names:
                        summary += ' Gold inputs: %s.' % names
                    if linked['dependent_measure_iris']:
                        summary += ' Dependencies: %s.' % ', '.join(linked['dependent_measure_iris'])
                if len(result['matches']) > 1:
                    summary += ' Additional matching ontology resources are listed in the evidence.'
            else:
                summary = 'No matching ontology resource was found in the bounded Fluree search.' 
        elif route['tool'] == 'discover_measure':
            discovery = semantic_discovery(proxy, parent_class=s3.load_registry()['taxonomy']['root_class_iri'])
            entry, label = _select_measure(discovery, proxy, route['measure_name'])
            # Discovery is not a claim of validated physical identity until the
            # Fluree references match all live Gold catalogue IDs.
            verified = build_governed_plan(proxy, entry['measure_iri'], batch_id,
                                           as_of_date, catalog=catalog,
                                           discovery=discovery)
            result = {'source': discovery['source'], 'selected_measure': label,
                      'selected_measure_iri': entry['measure_iri'],
                      'governed_definition_iri': entry['measure_definition_iri'],
                      'gold_fields': entry['discovered_gold_fields'],
                      'catalogue_verified_bindings': verified['gold_bindings'],
                      'governed_measure_definitions': verified.get('measure_definitions',[]),
                      'live_gold_catalogue_verified': True,
                      'dependencies': entry['dependent_measure_iris'],
                      'authorised_for_agent_execution': False}
            status = 'FOUND'
            cols = ', '.join(x['gold_column'] for x in entry['discovered_gold_fields'])
            deps = len(entry['dependent_measure_iris'])
            summary = ('Fluree discovered %s. Gold inputs: %s. Dependent measures: %d. '
                       'No financial data was retrieved.' % (label, cols or 'through other governed measures', deps))
        elif route['tool'] == 'preview_financial_plan':
            if sandbox_execution_requested and group_execution_requested:
                raise AgentRejected('Choose either full-batch or observed-group consent, not both.')
            if group_execution_requested and route['scope'] != 'GROUP':
                raise AgentRejected('Group consent is only valid for a validated group-scoped question.')
            if route['scope'] == 'GROUP':
                # Dedicated allowlist: never bypass the existing full-batch
                # _safe_plan_scope / execution gateway with an entity filter.
                requested_scope(question)
                if route['as_of_date'] not in ('', as_of_date):
                    raise AgentRejected('Group reporting date differs from pinned snapshot.')
                if not group_execution_requested or not group_execution_enabled:
                    raise AgentRejected('Group calculation remains blocked by default. Enable the separate observed-group sandbox switch and consent for this request.')
                discovery = semantic_discovery(proxy, parent_class=s3.load_registry()['taxonomy']['root_class_iri'])
                entry, label = _select_measure(discovery, proxy, route['measure_name'])
                plan = build_governed_plan(proxy, entry['measure_iri'], batch_id, as_of_date,
                                           catalog=catalog, discovery=discovery)
                execution = execute_scoped(
                    proxy, plan, question, operator_ack=True,
                    feature_enabled=group_execution_enabled,
                    legacy_origin=legacy_group_origin, catalog=catalog, pg_read=pg_read,
                    relationship_mode=group_relationship_mode)
                result = execution
                status = execution['status']
                summary = ('%s: %s %s across %d Gold facilities. %s' %
                           (execution['result']['name'], execution['result']['value'],
                            execution['result']['unit'], execution['result']['row_count'], execution['warning']))
            else:
                _safe_plan_scope(question, route, as_of_date)
                discovery = semantic_discovery(proxy, parent_class=s3.load_registry()['taxonomy']['root_class_iri'])
                entry, label = _select_measure(discovery, proxy, route['measure_name'])
                plan = build_governed_plan(proxy, entry['measure_iri'], batch_id, as_of_date,
                                           catalog=catalog, discovery=discovery)
                if plan['authorized_for_agent_execution'] or not plan['read_only']:
                    raise AgentRejected('Unexpected executable plan returned by Stage 4')
                result = {'source': plan['semantic_source'], 'selected_measure': label,
                          'selected_measure_iri': plan['selected_measure_iri'],
                          'plan_sha256': plan['plan_sha256'],
                          'Gold_bindings': plan['gold_bindings'],
                          'governed_measure_definitions': plan.get('measure_definitions',[]),
                          'scope': plan['population'], 'batch_id': batch_id,
                          'as_of_date': as_of_date,
                          'operator_only_plan': True,
                          'authorised_for_agent_execution': False,
                          'postgres_rows_read': 0}
                status = 'PLAN_ONLY'
                summary = ('Fluree identified %s and Python validated its Gold bindings. '
                           'Financial execution is blocked for the agent; this is a plan-only result, not an exposure amount.' % label)
                if sandbox_execution_requested:
                    execution = execute_local_sandbox(
                        proxy, plan, question, operator_ack=True,
                        feature_enabled=sandbox_execution_enabled,
                        catalog=catalog, pg_read=pg_read)
                    result = execution
                    status = 'SANDBOX_EXECUTED'
                    amount = execution['result']['value']
                    unit = execution['result']['unit']
                    summary = ('Local sandbox read-only result — %s: %s %s across %d Gold facilities '
                               'for %s. This is an operator-consented POC test, NOT production agent '
                               'execution approval or group-level exposure.' %
                               (label, amount if amount is not None else 'not available', unit,
                                execution['result']['row_count'], execution['as_of_date']))
        else:
            raise AgentRejected('Tool is not permitted')
    except (AgentRejected, FlureeNotReady, PlanRejected, SandboxExecutionRejected, ValueError) as exc:
        rows_read = exc.rows_read if isinstance(exc, SandboxGoldReadFailed) else 0
        trace.append({'step': 'gateway', 'status': 'blocked', 'reason': str(exc)[:250],
                      'postgres_rows_read': rows_read})
        return {'status': 'BLOCKED', 'answer': 'Governed lookup could not be completed: ' + str(exc),
                'intent': route['intent'], 'tool': route['tool'], 'evidence': None,
                'trace': trace, 'fluree_queries': proxy.queries,
                'postgres_rows_read': rows_read}
    trace.append({'step': 'Fluree', 'status': 'read_only', 'query_count': len(proxy.queries)})
    trace.append({'step': 'gateway', 'status': status, 'production_agent_authorised': False})
    if status in ('SANDBOX_EXECUTED', 'SANDBOX_GROUP_EXECUTED', 'SANDBOX_ENTITY_EXECUTED'):
        trace.append({'step': 'PostgreSQL Gold', 'status': 'operator_enabled_read_only_sandbox',
                      'row_count': result['postgres_rows_read'],
                      'plan_sha256': result['plan_sha256'],
                      'scope': result.get('scope','FULL_BATCH')})
    return {'status': status, 'answer': summary, 'intent': route['intent'],
            'tool': route['tool'], 'evidence': result, 'trace': trace,
            'fluree_queries': proxy.queries,
            'postgres_rows_read': result['postgres_rows_read'] if status in ('SANDBOX_EXECUTED', 'SANDBOX_GROUP_EXECUTED', 'SANDBOX_ENTITY_EXECUTED') else 0}


def main(argv=None):
    p = argparse.ArgumentParser(description='BankLab governed Gemini agent: Stage 5A/B discovery-only')
    p.add_argument('--question', required=True)
    p.add_argument('--url', default=os.getenv('BANKLAB_STAGE4_FLUREE_URL', DEFAULT_URL))
    p.add_argument('--model', default=os.getenv('BANKLAB_GEMINI_MODEL', DEFAULT_MODEL))
    args = p.parse_args(argv)
    output = run_agent(args.question, GeminiRouter(model=args.model), FlureeV4(args.url))
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
