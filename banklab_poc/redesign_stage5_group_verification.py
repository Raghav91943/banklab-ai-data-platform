"""Read-only Stage 5 group verification against real legacy Fluree v2 schema.

Disambiguates Fluree internal parent subject IDs through an actual join,
compares full bounded graph and Silver parent membership, and checks Gold
borrower/facility joins using counts ONLY. No financial amount columns,
no production approvals, no agent execution or graph writes.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .redesign_stage5_group_preflight import (
    GroupPreflightError, ROOT_ID, MAX_PARTIES, MAX_RESPONSE_BYTES,
    PARTY_RE, _local_origin, _scalar, _silver_rows, _descendants,
)

LEDGER = 'bank/cib'
DATE = '2026-09-30'
BATCH = 'banklab-v2-medallion-2026-09-30'
MAX_PARENTS = MAX_PARTIES


def _query_legacy(origin, query, *, transport=None):
    origin = _local_origin(origin)
    url = origin + '/fdb/bank/cib/query'
    if transport is not None:
        data = transport(url, query)
    else:
        req = Request(url, json.dumps(query).encode('utf-8'), method='POST',
                      headers={'Content-Type':'application/json','Accept':'application/json'})
        try:
            with urlopen(req, timeout=15) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise GroupPreflightError('Legacy graph response exceeds size bound')
            data = json.loads(raw)
        except HTTPError as err:
            msg = err.read(250).decode('utf-8', 'replace')
            raise GroupPreflightError('Legacy Fluree HTTP %d: %s' % (err.code, msg)) from None
        except (URLError, OSError, TimeoutError):
            raise GroupPreflightError('Legacy Fluree bank/cib unavailable') from None
        except (UnicodeError, ValueError, TypeError) as err:
            raise GroupPreflightError('Invalid JSON from legacy Fluree') from err
    if not isinstance(data, list):
        raise GroupPreflightError('Unexpected legacy Fluree query result format')
    if len(data) > MAX_PARTIES:
        raise GroupPreflightError('Legacy Fluree result exceeds full bounded enumeration')
    return data


def _rows(data, width):
    parsed = []
    for row in data:
        if width == 1 and isinstance(row, str):
            row = [row]
        if not isinstance(row, list) or len(row) != width:
            raise GroupPreflightError('Legacy Fluree returned unexpected projection shape')
        values = [_scalar(v) for v in row]
        if any(not v for v in values):
            raise GroupPreflightError('Missing value in legacy Fluree row')
        parsed.append(values)
    return parsed


def _legacy_query(select, where):
    return {'select': select, 'where': where,
            'opts': {'limit': MAX_PARTIES + 1}}


def inspect_complete_legacy_group(*, origin='http://127.0.0.1:8090',
                                  transport=None, root=ROOT_ID, graph_mapping=None):
    """Bounded enumeration; completeness means relative to the exposed ledger, not legal certification."""
    if not isinstance(root, str) or not PARTY_RE.fullmatch(root):
        raise GroupPreflightError('Invalid root party ID')
    if graph_mapping is None:
        # Resolve registered predicate by local ontology meaning, never by an
        # unvalidated user-provided string or a fixed code-level query route.
        from .redesign_stage7_semantic_discovery import discover_graph_predicate, load_semantic_catalogue
        meta=load_semantic_catalogue()['catalogue']['relationships']
        parents=[e for e in meta if e['relationship_kind']=='PARENT_REFERENCE']
        if len(parents)!=1:
            raise GroupPreflightError('Ambiguous graph parent semantics')
        graph_mapping=discover_graph_predicate(parents[0]['local_ontology_iri'])
    pred=graph_mapping['predicate']
    ident=graph_mapping['entity_id_predicate']
    q_party = _legacy_query('?partyId', [['?party',ident,'?partyId']])
    q_raw = _legacy_query(['?childId','?parent'], [
        ['?child',ident,'?childId'],['?child',pred,'?parent']])
    q_joined = _legacy_query(['?childId','?parentId'], [
        ['?child',ident,'?childId'],['?child',pred,'?parent'],
        ['?parent',ident,'?parentId']])
    all_ids = [r[0] for r in _rows(_query_legacy(origin,q_party,transport=transport),1)]
    if not all_ids or len(set(all_ids)) != len(all_ids) or any(not PARTY_RE.fullmatch(x) for x in all_ids):
        raise GroupPreflightError('Duplicate, missing or invalid Fluree party IDs')
    if root not in all_ids:
        raise GroupPreflightError('Root party is absent in legacy Fluree')
    raw_links = _rows(_query_legacy(origin,q_raw,transport=transport),2)
    joined = _rows(_query_legacy(origin,q_joined,transport=transport),2)
    # A joined query may silently discard dangling parent nodes; compare to raw link count.
    if len(raw_links) != len(joined):
        raise GroupPreflightError('Legacy graph contains unresolved/dangling parent references')
    raw_by_child = {}
    for child, subj in raw_links:
        if child in raw_by_child or child not in all_ids or not subj.isdigit():
            raise GroupPreflightError('Duplicated/invalid legacy parent subject reference')
        raw_by_child[child] = subj
    parent_by_child = {}
    for child, parent in joined:
        if child in parent_by_child or child not in raw_by_child or parent not in all_ids:
            raise GroupPreflightError('Duplicated/invalid legacy parent join')
        parent_by_child[child] = parent
    if set(raw_by_child) != set(parent_by_child):
        raise GroupPreflightError('Legacy parent join did not preserve every raw parent edge')
    parties = {id_: {'party_id':id_, 'parent_party_id':parent_by_child.get(id_),'name':''}
               for id_ in all_ids}
    members = _descendants(parties, root)
    return {'source':'LIVE_LEGACY_FLUREE_BANK_CIB_READ_ONLY', 'ledger':LEDGER,
            'predicate':pred, 'party_count':len(parties),
            'parent_relationships_resolved':len(joined),
            'root_id':root, 'group_members':members,
            'group_edges': [{'child':x,'parent':parent_by_child[x]}
                            for x in members if x in parent_by_child],
            'parent_by_child':parent_by_child, 'all_party_ids':sorted(all_ids),
            'graph_scanned_with_bounded_full_enumeration': True,
            'effective_dated_ownership_verified': False,
            'legal_group_certified':False, 'financial_execution_authorised':False}


def verify_silver_agreement(graph, *, read=None, root=ROOT_ID, discovered_path=None):
    """Cross-check complete Fluree edges against the metadata-discovered Silver path."""
    if read is None:
        from . import postgres
        read=postgres._read
    if discovered_path is None:
        from .redesign_stage5_relational_group import _locate_borrower_semantics
        from .redesign_stage7_semantic_discovery import discover_group_join_path
        from . import redesign_stage3_measures as s3
        dataset=s3.load_registry()['calculation_scope']['gold_dataset']
        iri=_locate_borrower_semantics(dataset)
        discovered_path=discover_group_join_path(gold_dataset=dataset,borrower_ontology_iri=iri)
    from .redesign_stage7_semantic_discovery import validate_join_schema, query_observed_parties
    validate_join_schema(discovered_path,read=read,require_gold=False)
    parties,members=query_observed_parties(discovered_path,read=read,root=root)
    if set(parties)!=set(graph['all_party_ids']):
        raise GroupPreflightError('Fluree and Silver counterparty universes differ')
    graph_edges=graph['parent_by_child']
    silver_edges={k:v['parent_party_id'] for k,v in parties.items() if v['parent_party_id']}
    if graph_edges!=silver_edges:
        raise GroupPreflightError('Fluree and Silver parent edges disagree')
    if members!=graph['group_members']:
        raise GroupPreflightError('Fluree and Silver group closure disagree')
    return {'source':'LIVE_POSTGRES_SILVER_REFERENCE_READ_ONLY',
            'silver_party_count':len(parties),
            'group_members':[{'party_id':id_,'name':parties[id_]['name'],
                             'parent_party_id':parties[id_]['parent_party_id']} for id_ in members],
            'graph_and_silver_edges_agree':True,
            'complete_observed_reference_matched':True,
            'not_certified_legal_ownership':True}


def verify_gold_borrower_joins(members, silver_party_ids, *, read=None,
                               batch_id=BATCH, as_of_date=DATE):
    """Aggregated borrower/facility counts, not financial amounts or facility-level records."""
    if batch_id!=BATCH or as_of_date!=DATE:
        raise GroupPreflightError('Only the pinned synthetic reporting snapshot is supported')
    if read is None:
        from . import postgres
        read=postgres._read
    sql = ('SELECT borrower_party_id, COUNT(*) AS facility_count, '
           'COUNT(DISTINCT facility_id) AS unique_facility_count '
           'FROM gold.banklab_v2_credit_facilities '
           'WHERE batch_id=%s AND as_of_date=%s '
           'GROUP BY borrower_party_id ORDER BY borrower_party_id LIMIT %s')
    rows = list(read(sql, (batch_id,date.fromisoformat(as_of_date),MAX_PARTIES+1)))
    if not rows or len(rows)>MAX_PARTIES:
        raise GroupPreflightError('Gold borrower scope is empty or exceeds reference bound')
    known=set(silver_party_ids)
    seen=set()
    counts={x:0 for x in members}
    all_facilities=0
    for row in rows:
        if not isinstance(row,dict):
            raise GroupPreflightError('Malformed Gold borrower count result')
        pid=_scalar(row.get('borrower_party_id'))
        if not pid or pid in seen or pid not in known:
            raise GroupPreflightError('Unknown, duplicate or NULL borrower in Gold')
        seen.add(pid)
        n=row.get('facility_count')
        d=row.get('unique_facility_count')
        if type(n) is not int or type(d) is not int or n<=0 or n!=d:
            raise GroupPreflightError('Invalid or duplicated facility IDs in Gold borrower counts')
        all_facilities+=n
        if pid in counts: counts[pid]=n
    # Per-borrower DISTINCT cannot detect a facility duplicated across borrowers.
    # Cross-check global facility identity in a second, fixed aggregate read.
    audit_sql = ('SELECT COUNT(*) AS total_facilities, '
                 'COUNT(DISTINCT facility_id) AS unique_facilities '
                 'FROM gold.banklab_v2_credit_facilities '
                 'WHERE batch_id=%s AND as_of_date=%s')
    audit_rows = list(read(audit_sql, (batch_id, date.fromisoformat(as_of_date))))
    if (len(audit_rows) != 1 or not isinstance(audit_rows[0],dict)
            or type(audit_rows[0].get('total_facilities')) is not int
            or type(audit_rows[0].get('unique_facilities')) is not int
            or audit_rows[0]['total_facilities'] != all_facilities
            or audit_rows[0]['unique_facilities'] != all_facilities):
        raise GroupPreflightError('Gold facility IDs missing, duplicated across borrowers or counts inconsistent')
    if all_facilities<=0 or sum(counts.values())<=0:
        raise GroupPreflightError('No verified group facilities in Gold snapshot')
    return {'source':'LIVE_POSTGRES_GOLD_BORROWER_COUNTS_READ_ONLY',
            'dataset':'gold.banklab_v2_credit_facilities',
            'batch_id':batch_id,'as_of_date':as_of_date,
            'all_batch_facility_count':all_facilities,
            'group_facility_count':sum(counts.values()),
            'facility_counts_by_group_party':counts,
            'every_gold_borrower_in_silver':True,
            'duplicate_facility_id_detected_within_borrower':False,
            'financial_amount_columns_read':False,
            'facility_level_rows_returned':False,
            'financial_execution_authorised':False}


def run_group_verification(*, graph_origin='http://127.0.0.1:8090',
                           graph_transport=None, silver_read=None, gold_read=None,
                           root=ROOT_ID):
    report={'stage':'5_GROUP_SOURCE_VERIFICATION','status':'BLOCKED',
            'root_id':root,'as_of_date':DATE,'group_execution_authorised':False,
            'financial_amount_columns_read':False,'financial_query_executed':False,
            'production_execution_authorised':False}
    try:
        from .redesign_stage5_relational_group import _locate_borrower_semantics
        from .redesign_stage7_semantic_discovery import (
            discover_group_join_path,discover_graph_predicate,
            validate_join_schema,verify_gold_population,query_observed_parties)
        from . import redesign_stage3_measures as s3
        ds=s3.load_registry()['calculation_scope']['gold_dataset']
        iri=_locate_borrower_semantics(ds)
        path=discover_group_join_path(gold_dataset=ds,borrower_ontology_iri=iri)
        pred=discover_graph_predicate(path['local_parent_ontology_iri'])
        graph=inspect_complete_legacy_group(origin=graph_origin,transport=graph_transport,
                                            root=root,graph_mapping=pred)
        silver=verify_silver_agreement(graph,read=silver_read,root=root,discovered_path=path)
        if gold_read is None:
            from . import postgres
            gold_read=postgres._read
        validate_join_schema(path,read=gold_read,require_gold=True)
        parties,members=query_observed_parties(path,read=silver_read or gold_read,root=root)
        gold=verify_gold_population(path,read=gold_read,parties=parties,members=members)
        public_graph={k:v for k,v in graph.items() if k not in ('parent_by_child','all_party_ids')}
        report.update({'status':'OBSERVED_JOIN_VERIFIED_NOT_AUTHORISED',
                       'legacy_fluree':public_graph,'silver_counterparties':silver,
                       'gold_join_counts':gold,
                       'relationship_discovery':{'plan_sha256':path['plan_sha256'],
                         'catalogue_sha256':path['catalogue_sha256'],
                         'source_dataset':path['source_dataset'],
                         'parent_ontology_iri':path['local_parent_ontology_iri'],
                         'graph_predicate_mapping_id':pred['id']},
                       'blocker':'No effective-dated legal group certification'})
    except (GroupPreflightError, RuntimeError, OSError, ImportError, ValueError,TypeError,KeyError) as err:
        report.update({'status':'BLOCKED','blocker':str(err)})
    return report


def main(argv=None):
    p=argparse.ArgumentParser(description='Verify Fluree/Silver/Gold membership joins; no financial amount read')
    p.add_argument('--legacy-url',default='http://127.0.0.1:8090')
    args=p.parse_args(argv)
    print(json.dumps(run_group_verification(graph_origin=args.legacy_url),indent=2))

if __name__ == '__main__':
    main()
