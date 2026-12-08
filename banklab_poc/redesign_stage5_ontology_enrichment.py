"""Stage 5 v0.6.2: optional, explicitly acknowledged *draft* concept text.

The sanctioned M01-M05 metric definitions already live in Fluree. These
proposed class-level descriptions are NOT a substitute for governance approval.
Writes are restricted to the existing disposable Stage-4 v052 sandbox and
must be explicitly requested via --apply --ack-sandbox-definition-write.
"""
from __future__ import annotations

import argparse
import json
import os

from . import redesign_stage3_measures as s3
from .redesign_stage4_graph import META, RDFS
from .redesign_stage4_fluree import FlureeV4, FlureeNotReady, LEDGER, select_iri

SKOS = 'http://www.w3.org/2004/02/skos/core#'

# Proposed *class* descriptions. Exact source measure definitions remain
# separate and are independently retrieved from live Fluree Mxx/v1 resources.
PROPOSED_TEXT = {
    'Exposure': ('A parent classification for governed lending exposure measures. '
                 'Its subclasses distinguish contractual commitments, drawn principal, '
                 'and amounts not drawn; each linked measure defines calculation and reporting context.'),
    'CommittedExposure': ('A lending exposure concept representing contractual amounts committed '
                          'under a facility. The linked governed measure specifies the aggregation, '
                          'currency and eligible reporting population.'),
    'DrawnExposure': ('A lending exposure concept representing facility principal already drawn. '
                      'The linked governed measure specifies the aggregation, currency and eligible population.'),
    'UndrawnExposure': ('A lending exposure concept representing committed amounts not yet drawn. '
                        'The linked governed measure defines the calculation and its population.'),
    'FacilityCount': ('A measure classification for the number of distinct facilities '
                      'in a defined reporting population.'),
    'AverageFacilityMargin': ('A measure classification for the average contractual facility margin '
                             'in a defined reporting population.'),
}


class EnrichmentRejected(RuntimeError):
    pass


def candidate_document():
    r = s3.load_registry()
    class_to_source = {r['taxonomy']['exposure_class_iri']:
                       [m['definition_iri'] for m in r['measures'][:3]]}
    for m in r['measures']:
        class_to_source[m['concept_class_iri']] = [m['definition_iri']]
    if len(class_to_source) != 6:
        raise EnrichmentRejected('Expected one Exposure parent and five governed measure classes')
    nodes = []
    for iri, sources in sorted(class_to_source.items()):
        name = iri.rsplit('/', 1)[-1]
        if name not in PROPOSED_TEXT:
            raise EnrichmentRejected('Unreviewed ontology class: '+iri)
        nodes.append({'@id': iri,
                      SKOS+'definition': PROPOSED_TEXT[name],
                      META+'definitionStatus': 'PROPOSED_NOT_APPROVED',
                      META+'definitionSourceRegistry': r['registry_id']+'@'+r['version'],
                      META+'sourceMeasureDefinitions': [{'@id': x} for x in sources]})
    return {'@context': {}, '@graph': nodes}


def _audit(client, doc):
    """Read-only checks before insert; do not overwrite a prior definition."""
    rows = []
    for node in doc['@graph']:
        iri = node['@id']
        types = select_iri(client, subject=iri, predicate=RDFS+'subClassOf')
        # All these specific concept classes have an asserted superclass.
        if len(types) != 1:
            raise EnrichmentRejected('Missing/ambiguous asserted subclass relation for '+iri)
        existing = select_iri(client, subject=iri, predicate=SKOS+'definition')
        statuses = select_iri(client, subject=iri, predicate=META+'definitionStatus')
        if len(existing) > 1 or len(statuses) > 1:
            raise EnrichmentRejected('Ambiguous existing definition for '+iri)
        if existing and (existing != [node[SKOS+'definition']] or statuses != ['PROPOSED_NOT_APPROVED']):
            raise EnrichmentRejected('A different definition is already stored for '+iri)
        if statuses and not existing:
            raise EnrichmentRejected('Existing definitionStatus without a corresponding definition: '+iri)
        rows.append({'iri': iri, 'state': 'ALREADY_PROPOSED' if existing else 'READY_TO_STAGE'})
    states = {row['state'] for row in rows}
    if len(states) != 1:
        raise EnrichmentRejected('Partial prior enrichment detected; investigate before writing anything')
    return rows


def run(client, *, apply=False, ack=False):
    if apply and not ack:
        raise EnrichmentRejected('--apply requires --ack-sandbox-definition-write')
    if ack and not apply:
        raise EnrichmentRejected('Acknowledgement provided without --apply')
    if type(client) is FlureeV4:
        if client.origin not in ('http://127.0.0.1:8091', 'http://localhost:8091'):
            raise EnrichmentRejected('Only the local Stage 4 test server on port 8091 is allowed')
        client.require_v4()
    doc = candidate_document()
    audited = _audit(client, doc)
    result = {'target_ledger': LEDGER, 'class_definitions': len(audited),
              'source': 'STAGE3_REGISTRY_DERIVED_PROPOSED_CLASS_DEFINITIONS',
              'approval_status': 'PROPOSED_NOT_APPROVED',
              'audit': audited, 'fluree_modified': False,
              'financial_execution_authorised': False}
    if not apply:
        return result
    if all(row['state'] == 'ALREADY_PROPOSED' for row in audited):
        result['already_staged'] = True
        return result
    if not all(row['state'] == 'READY_TO_STAGE' for row in audited):
        raise EnrichmentRejected('Unsafe partial enrichment')
    # Only this explicit insert mutates the current isolated sandbox.
    receipt = client._request('POST', client._ledger_path('insert'), doc)
    result['receipt'] = receipt
    for node in doc['@graph']:
        if select_iri(client, subject=node['@id'], predicate=SKOS+'definition') != [node[SKOS+'definition']]:
            raise EnrichmentRejected('Fluree accepted insertion but definition read-back did not verify: '+node['@id'])
        if select_iri(client, subject=node['@id'], predicate=META+'definitionStatus') != ['PROPOSED_NOT_APPROVED']:
            raise EnrichmentRejected('Unverifiable draft status after insertion: '+node['@id'])
    result['fluree_modified'] = True
    result['readback_verified'] = True
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description='Read-only preflight or explicit sandbox-only proposed ontology enrichment')
    actions = p.add_mutually_exclusive_group(required=True)
    actions.add_argument('--preflight', action='store_true', help='Read-only inspection and class definition diff')
    actions.add_argument('--apply', action='store_true', help='Insert draft class descriptions into the sandbox only')
    p.add_argument('--ack-sandbox-definition-write', action='store_true')
    p.add_argument('--url', default=os.getenv('BANKLAB_STAGE4_FLUREE_URL', 'http://127.0.0.1:8091'))
    args = p.parse_args(argv)
    try:
        result = run(FlureeV4(args.url), apply=args.apply, ack=args.ack_sandbox_definition_write)
    except (FlureeNotReady, EnrichmentRejected, ValueError) as e:
        p.error(str(e))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
