"""Read-only Fluree graph access for the user's actual legacy BankLab loader.

The uploaded loader writes `party/parent`, `facility/borrower`,
`facility/lender`, `covenant/facility`.  Group resolution uses a *targeted*
FlureeQL join, not the first N triples from an unrelated global scan.
"""
import re
from collections import deque
from urllib.parse import quote

import requests
from .config import settings

PID = re.compile(r'^CP-\d{4,}$', re.IGNORECASE)


def party_id(value):
    match = re.search(r'CP-\d{4,}', str(value), flags=re.IGNORECASE)
    return match.group(0).upper() if match else None


def is_control_edge(predicate):
    p = str(predicate).lower()
    return p == 'party/parent' or p.endswith('/fibocontrollingparty')


def _value(v):
    if isinstance(v, dict):
        return v.get('value', v.get('@id', v.get('@value', '')))
    return v


def _rows(data, columns):
    """Fluree v1 arrays, dict rows, and SPARQL binding dictionaries."""
    if isinstance(data, dict):
        if 'results' in data and isinstance(data['results'], dict):
            data = data['results'].get('bindings', [])
        elif 'data' in data:
            data = data['data']
    if not isinstance(data, list):
        raise ValueError('Unexpected Fluree result shape; expected an array of rows.')
    records=[]
    for row in data:
        if isinstance(row,(list,tuple)) and len(row)>=len(columns):
            records.append({col: str(_value(v)) for col,v in zip(columns,row)})
        elif isinstance(row,dict):
            parsed={col: _value(row.get(col,row.get('?'+col))) for col in columns}
            if all(v is not None for v in parsed.values()):
                records.append({k:str(v) for k,v in parsed.items()})
    return records


def parse_triples(data):
    """Normalise a legacy triple scan or SPARQL binding response."""
    return _rows(data, ['s','p','o'])


def _post_legacy(select, where, limit):
    cap=max(1,min(int(limit),5000))
    ledger=quote(settings.fluree_ledger.strip('/'),safe='/')
    url=f"{settings.fluree_base.rstrip('/')}/fdb/{ledger}/query"
    headers={'Content-Type':'application/json','Accept':'application/json'}
    if settings.fluree_token:
        headers['Authorization']=f'Bearer {settings.fluree_token}'
    response=requests.post(url,json={'select':select,'where':where,
                                      'opts':{'limit':cap,'prettyPrint':False}},
                           headers=headers,timeout=20)
    response.raise_for_status()
    return response.json()


def query_triples(limit=1000):
    """Exploratory bounded triple scan. Do NOT use for completeness claims."""
    limit=max(1,min(int(limit),5000))
    if settings.fluree_api == 'legacy':
        return parse_triples(_post_legacy(['?s','?p','?o'], [['?s','?p','?o']], limit))
    if settings.fluree_api != 'modern':
        raise ValueError('BANKLAB_FLUREE_API must be legacy or modern')
    # Modern versions use a ledger `from` clause on the common /v1/fluree/query endpoint.
    payload={'from':settings.fluree_ledger,'select':['?s','?p','?o'],
             'where':[{'@id':'?s','?p':'?o'}], 'limit':limit}
    headers={'Content-Type':'application/json','Accept':'application/json'}
    if settings.fluree_token: headers['Authorization']=f'Bearer {settings.fluree_token}'
    response=requests.post(f"{settings.fluree_base.rstrip('/')}/v1/fluree/query",
                           json=payload,headers=headers,timeout=20)
    response.raise_for_status()
    return parse_triples(response.json())


def _relationship_specs():
    """Actual predicates from uploaded load_fluree_graph.py."""
    return {
        'parent':(['?child_id','?parent_id'], [
            ['?child','party/parent','?parent'],
            ['?child','party/partyId','?child_id'],
            ['?parent','party/partyId','?parent_id']]),
        'borrower':(['?facility_id','?party_id'], [
            ['?facility','facility/borrower','?party'],
            ['?facility','facility/facilityId','?facility_id'],
            ['?party','party/partyId','?party_id']]),
        'lender':(['?facility_id','?party_id'], [
            ['?facility','facility/lender','?party'],
            ['?facility','facility/facilityId','?facility_id'],
            ['?party','party/partyId','?party_id']]),
        'covenant':(['?covenant_id','?facility_id'], [
            ['?covenant','covenant/facility','?facility'],
            ['?covenant','covenant/covenantId','?covenant_id'],
            ['?facility','facility/facilityId','?facility_id']]),
    }


def _edges_from_triples(triples):
    """Resolve Fluree numeric subject/object IDs using stored stable business IDs."""
    ids={}
    for t in triples:
        pred=t['p']
        if pred in ('party/partyId','facility/facilityId','covenant/covenantId'):
            ids[str(t['s'])]=str(t['o'])
    edges=[]
    for t in triples:
        pred=t['p']
        if pred not in ('party/parent','facility/borrower','facility/lender','covenant/facility') and not is_control_edge(pred):
            continue
        source=ids.get(str(t['s']),str(t['s']))
        target=ids.get(str(t['o']),str(t['o']))
        # Never represent internal numeric Fluree IDs as meaningful business IDs.
        if pred == 'party/parent' or is_control_edge(pred):
            source=party_id(source); target=party_id(target)
            kind='parent'
        elif pred in ('facility/borrower','facility/lender'):
            kind=pred.split('/')[-1]
        else: kind='covenant'
        if source and target and not str(source).isdigit() and not str(target).isdigit():
            edges.append({'source':str(source),'target':str(target),'relationship':kind,
                          'predicate':pred,'evidence':'Fluree triple'})
    return edges


def query_relationships(limit_per_type=1000, include_facilities=True, include_covenants=True):
    """Fetch typed, linked relationships directly from Fluree; no fabricated nodes."""
    cap=max(1,min(int(limit_per_type),5000))
    if settings.fluree_api != 'legacy':
        # Modern dialect only supports a bounded graph inspection, not guaranteed coverage.
        triples=query_triples(cap)
        edges=_edges_from_triples(triples)
        if not edges:
            return {'edges':[], 'truncated':len(triples)>=cap, 'warnings':[
                'Modern graph query returned no resolvable entity links; inspect IRI/ID shapes.']}
        return {'edges':edges,'truncated':len(triples)>=cap,'warnings':[
            'Modern graph fallback relies on bounded triples; graph coverage is not guaranteed.']}
    specs=_relationship_specs()
    kinds=['parent']
    if include_facilities: kinds.extend(['borrower','lender'])
    if include_covenants: kinds.append('covenant')
    edges=[]; warnings=[]; truncated=False
    for kind in kinds:
        select,where=specs[kind]
        names=[s[1:] for s in select]
        raw=_post_legacy(select,where,cap)
        found=_rows(raw,names)
        if len(found)>=cap:
            truncated=True
            warnings.append(f'{kind} relation query reached the {cap}-row limit; may be incomplete.')
        for pair in found:
            if kind=='parent':
                src,dst=party_id(pair.get('child_id')),party_id(pair.get('parent_id'))
                pred='party/parent'
            elif kind in ('borrower','lender'):
                src,dst=pair.get('facility_id'),party_id(pair.get('party_id'))
                pred=f'facility/{kind}'
            else:
                src,dst=pair.get('covenant_id'),pair.get('facility_id')
                pred='covenant/facility'
            if not src or not dst:
                warnings.append(f'Skipped invalid {kind} edge returned by Fluree: {pair}')
                continue
            edges.append({'source':str(src),'target':str(dst),
                          'relationship':kind,'predicate':pred,
                          'evidence':f'Fluree bank/cib via {pred}'})
    # Keep order stable and deduplicate joined matches.
    seen=set(); unique=[]
    for e in edges:
        key=(e['source'],e['target'],e['predicate'])
        if key not in seen: seen.add(key); unique.append(e)
    return {'edges':unique,'truncated':truncated,'warnings':warnings}


def group_members(root_party_id, triples=None):
    """Return descendant party IDs, with explicit bounded-query limitations.

    The optional `triples` argument is only for offline testing/backward compatibility.
    Live runs query the actual `party/parent` graph relationships in Fluree.
    """
    root=party_id(root_party_id)
    if not root or not PID.fullmatch(root) or root.upper()!=str(root_party_id).strip().upper():
        return {'error':'Root must be a party ID such as CP-0006'}
    if triples is None:
        source=query_relationships(limit_per_type=settings.fluree_max_triples,
                                   include_facilities=False,include_covenants=False)
        edges=[e for e in source['edges'] if e['relationship']=='parent']
        truncated=source['truncated']; warnings=list(source['warnings'])
    else:
        edges=[e for e in _edges_from_triples(triples) if e['relationship']=='parent']
        truncated=False;warnings=[]
    children={}
    for edge in edges:
        child,parent=party_id(edge['source']),party_id(edge['target'])
        if child and parent and child != parent:
            children.setdefault(parent,set()).add(child)
    seen={root};queue=deque([root]);paths=[]
    while queue:
        parent=queue.popleft()
        for child in sorted(children.get(parent,())):
            if child not in seen:
                seen.add(child);queue.append(child)
                paths.append({'child':child,'parent':parent,'predicate':'party/parent',
                              'evidence':'Fluree bank/cib'})
    return {'root_party_id':root,'party_ids':sorted(seen),
            'relationship_evidence':paths,'relationship_rows_seen':len(edges),
            'bounded_query_exhausted':truncated,'scope_verified':False,
            'warnings':warnings+[
              'Includes descendant links visible in Fluree, not proof of authoritative group hierarchy completeness.',
              'No intragroup lending elimination is performed by hierarchy resolution.']}
