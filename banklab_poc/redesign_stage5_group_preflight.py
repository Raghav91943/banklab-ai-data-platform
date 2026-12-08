"""Stage 5 group preflight: read-only evidence discovery, NEVER a calculation.

Two physically distinct sources:
  * legacy Fluree v1 bank/cib on local port 8090: bounded triple probe
  * PostgreSQL silver.dim_counterparty: bounded source party reference

This diagnostic never changes Stage 4/5 ledgers or the agent permissions.
An observed hierarchy is not certified legal ownership or proof that a
complete snapshot exists. No Gold financial rows or amounts are accessed.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT_ID = 'CP-0020'
LEDGER = 'bank/cib'
MAX_GRAPH = 3000
MAX_PARTIES = 5000
MAX_RESPONSE_BYTES = 2_000_000
PARTY_RE = re.compile(r'^CP-[0-9]{4,8}$')


class GroupPreflightError(ValueError):
    pass


def _local_origin(origin):
    if not isinstance(origin, str):
        raise GroupPreflightError('Fluree origin must be a local HTTP URL')
    p = urlsplit(origin)
    if (p.scheme != 'http' or p.hostname not in ('localhost', '127.0.0.1', '::1')
            or p.username or p.password or p.path not in ('', '/') or p.query or p.fragment):
        raise GroupPreflightError('Only a local, credential-free Fluree HTTP origin is supported')
    return origin.rstrip('/')


def _scalar(v):
    if isinstance(v, dict):
        for k in ('value', '@value', '@id', 'id'):
            if k in v:
                return _scalar(v[k])
        return None
    if isinstance(v, (str, int, float)) and not isinstance(v, bool):
        return str(v)
    return None


def _triple_rows(data):
    """Conservative parsing: unsupported shapes fail instead of dropping edges."""
    if isinstance(data, dict):
        for key in ('data', 'result', 'results'):
            if key in data:
                data = data[key]
                break
        if isinstance(data, dict) and 'bindings' in data:
            data = data['bindings']
    if not isinstance(data, list):
        raise GroupPreflightError('Legacy Fluree returned an unrecognised triple result shape')
    triples = []
    for row in data:
        if isinstance(row, (list, tuple)) and len(row) == 3:
            values = [_scalar(x) for x in row]
        elif isinstance(row, dict):
            values = [_scalar(row.get(k, row.get('?'+k))) for k in ('s','p','o')]
        else:
            raise GroupPreflightError('Legacy Fluree triple row has an unexpected shape')
        if any(v is None for v in values):
            raise GroupPreflightError('Legacy Fluree triple row contained an unparseable value')
        triples.append(tuple(values))
    return triples


def probe_legacy_graph(origin='http://127.0.0.1:8090', *, max_triples=MAX_GRAPH, transport=None):
    """Perform one bounded legacy Fluree v1 read, no SPARQL/writes.

    `transport` is injectable for tests; HTTP endpoint and query shape are
    directly compatible with documented legacy BankLab v1 Fluree calls.
    This is a *sample*, not proof of source graph completeness.
    """
    origin = _local_origin(origin)
    if not isinstance(max_triples, int) or isinstance(max_triples, bool) or not 1 <= max_triples <= MAX_GRAPH:
        raise GroupPreflightError('max_triples must be between 1 and %d' % MAX_GRAPH)
    query = {'select': ['?s','?p','?o'], 'where': [['?s','?p','?o']],
             'opts': {'limit': max_triples+1, 'prettyPrint': False}}
    endpoint = origin + '/fdb/bank/cib/query'
    if transport is None:
        req = Request(endpoint, json.dumps(query).encode(),
                      headers={'Content-Type':'application/json','Accept':'application/json'},method='POST')
        try:
            with urlopen(req, timeout=12) as resp:
                raw = resp.read(MAX_RESPONSE_BYTES+1)
            if len(raw)>MAX_RESPONSE_BYTES:
                raise GroupPreflightError('Legacy Fluree response was too large')
            response = json.loads(raw)
        except HTTPError as err:
            raise GroupPreflightError('Legacy Fluree query HTTP %d; inspect API compatibility on port 8090' % err.code) from None
        except (URLError, TimeoutError, OSError):
            raise GroupPreflightError('Cannot reach legacy bank/cib Fluree on port 8090') from None
        except (UnicodeError, ValueError) as err:
            raise GroupPreflightError('Legacy Fluree did not return valid JSON') from err
    else:
        response = transport(endpoint, query)
    triples = _triple_rows(response)
    truncated = len(triples) > max_triples
    triples = triples[:max_triples]
    predicates = Counter(p for _,p,_ in triples)
    mentions = [(s,p,o) for s,p,o in triples if ROOT_ID in (s,o)]
    possible_parent = [(s,p,o) for s,p,o in triples
                       if any(term in p.lower() for term in ('parent', 'subsidiar', 'controll', 'group'))]
    party_id_literals = sorted({x for s,p,o in triples for x in (s,o) if PARTY_RE.fullmatch(x)})
    return {
      'source': 'LIVE_LEGACY_FLUREE_V1_READ_ONLY', 'origin': origin,
      'ledger': LEDGER, 'query_status': 'READ_ONLY_SAMPLE_OBTAINED',
      'triples_returned': len(triples), 'sample_truncated': truncated,
      'sample_is_not_complete_membership_proof': True,
      'root_id': ROOT_ID, 'root_seen_in_sample': bool(mentions),
      'root_sample_triples': [list(row) for row in mentions[:12]],
      'predicate_frequencies_in_sample': dict(predicates.most_common(35)),
      'relationship_candidate_triples': [list(row) for row in possible_parent[:30]],
      'party_ids_seen_in_sample': party_id_literals[:60],
      'membership_authorised': False,
      'no_graph_writes': True,
      'note': ('A bounded graph sample cannot certify complete ownership. '
               'Check the predicate shape, graph snapshot date and closure against the '
               'Silver party reference before any group-level Gold execution.'),
    }


def _silver_rows(rows):
    if not isinstance(rows, (list, tuple)):
        rows = list(rows)
    parties = {}
    for row in rows:
        if not isinstance(row, dict):
            raise GroupPreflightError('Silver counterparty query returned an unexpected row type')
        pid, par = _scalar(row.get('party_id')), _scalar(row.get('is_subsidiary_of'))
        if not pid or not PARTY_RE.fullmatch(pid):
            raise GroupPreflightError('Invalid Silver party ID')
        if par and not PARTY_RE.fullmatch(par):
            raise GroupPreflightError('Invalid Silver parent party ID')
        if pid in parties:
            raise GroupPreflightError('Duplicate party ID in Silver reference')
        parties[pid] = {'party_id':pid,'parent_party_id':par,
                        'name': _scalar(row.get('legal_name')) or ''}
    return parties


def _descendants(parties, root):
    if root not in parties:
        raise GroupPreflightError('Requested root not present in Silver reference')
    # The complete local reference is used, not only first-degree subsidiaries.
    for pid, party in parties.items():
        if party['parent_party_id'] and party['parent_party_id'] not in parties:
            raise GroupPreflightError('Silver parent reference is missing: '+pid)
    for pid in parties:
        seen = set()
        current = pid
        while current is not None:
            if current in seen:
                raise GroupPreflightError('Cycle detected in Silver parent relationships')
            seen.add(current)
            current = parties[current]['parent_party_id'] if current in parties else None
    found = {root}
    while True:
        additions = {pid for pid,party in parties.items() if party['parent_party_id'] in found}
        if additions.issubset(found):
            break
        found.update(additions)
    return sorted(found)


def probe_silver_counterparties(*, read=None, root=ROOT_ID):
    """Read only Silver reference identifiers; no PostgreSQL financial data."""
    if not isinstance(root,str) or not PARTY_RE.fullmatch(root):
        raise GroupPreflightError('Root ID is not a BankLab party identifier')
    if read is None:
        from . import postgres
        read = postgres._read
    sql = ('SELECT party_id, legal_name, is_subsidiary_of '
           'FROM silver.dim_counterparty ORDER BY party_id LIMIT %s')
    rows = list(read(sql, (MAX_PARTIES+1,)))
    if len(rows) > MAX_PARTIES:
        raise GroupPreflightError('Silver party reference exceeds bounded read; do not claim closure')
    parties = _silver_rows(rows)
    members = _descendants(parties, root)
    member_records = [parties[m] for m in members]
    return {
      'source': 'LIVE_POSTGRES_SILVER_REFERENCE_READ_ONLY',
      'table': 'silver.dim_counterparty', 'root_id':root,
      'total_parties_checked': len(parties),
      'observed_group_member_count': len(members),
      'observed_group_members': member_records,
      'observed_relationship_coverage': 'WHOLE_SILVER_REFERENCE_WITHIN_BOUND',
      'certified_legal_group': False,
      'group_exposure_authorised': False,
      'no_gold_financial_rows_read': True,
      'warning': ('Observed Silver parent references are not certified legal ownership. '
                  'These party IDs cannot authorise a group exposure calculation '
                  'until matched to complete, authoritative graph evidence.'),
    }


def run_preflight(*, graph_origin='http://127.0.0.1:8090',
                  max_triples=MAX_GRAPH, graph_transport=None, silver_read=None):
    """Do not let failure of one data source hide the result from the other."""
    report = {'stage':'5_GROUP_PREFLIGHT', 'status':'EVIDENCE_PENDING',
              'gold_rows_read':0, 'financial_query_executed':False,
              'group_execution_authorised':False, 'root_id':ROOT_ID}
    try:
        report['legacy_fluree'] = probe_legacy_graph(graph_origin,
                   max_triples=max_triples,transport=graph_transport)
    except (GroupPreflightError, RuntimeError) as err:
        report['legacy_fluree'] = {'status':'UNAVAILABLE_OR_INCOMPATIBLE',
                                   'reason':str(err)}
    try:
        report['silver_counterparties'] = probe_silver_counterparties(read=silver_read)
    except (GroupPreflightError, RuntimeError, OSError, ImportError) as err:
        report['silver_counterparties'] = {'status':'UNAVAILABLE_OR_INCOMPATIBLE',
                                           'reason':str(err)}
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description='BankLab group-level source preflight (strictly read-only)')
    p.add_argument('--legacy-url',default='http://127.0.0.1:8090')
    p.add_argument('--max-triples',type=int,default=MAX_GRAPH)
    args = p.parse_args(argv)
    output = run_preflight(graph_origin=args.legacy_url,max_triples=args.max_triples)
    print(json.dumps(output,indent=2))
    # Return 0 for a diagnostic even when sources are missing: the report itself
    # specifies blockers, and cannot be mistaken for an approved calculation.


if __name__ == '__main__':
    main()
