"""Runtime semantic relationship discovery, read-only planning and validation.

No physical table/column or party ID is baked into discovery logic. Candidates
come from a versioned governed metadata catalogue; local ontology IRIs and the
measure's live Gold binding are used to choose and validate candidate paths.
Unverified FIBO candidates NEVER confer equivalence or authorise a join.

This is POC-registered ontology/metadata, not autonomous interpretation of
arbitrary free-text descriptions. Unknown and ambiguous mappings fail closed.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from .redesign_stage5_group_preflight import (
    MAX_PARTIES, GroupPreflightError, _silver_rows, _descendants, PARTY_RE, _scalar,
)
from .redesign_stage5_group_verification import BATCH, DATE

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / 'reference' / 'stage7_semantic_relationship_catalogue.json'
SAFE = re.compile(r'^[a-z][a-z0-9_]*$')
PREFIX = 'https://banklab.example/ontology/credit/'
REQUIRED_KINDS = ('PARENT_REFERENCE', 'BORROWER_REFERENCE')
MAX_COLUMNS = 100


class DiscoveryRejected(GroupPreflightError):
    pass


def identifier(value):
    if not isinstance(value, str) or not SAFE.fullmatch(value):
        raise DiscoveryRejected('Untrusted physical SQL identifier in governed metadata')
    return value


def physical_dataset(value):
    if not isinstance(value, str) or len(value.split('.')) != 2:
        raise DiscoveryRejected('Expected one schema-qualified physical dataset')
    return '.'.join(identifier(x) for x in value.split('.'))


def load_semantic_catalogue(path=None):
    """Load versioned relationship assertions, without trusting them as SQL authority."""
    path = Path(path) if path is not None else CATALOGUE
    raw = path.read_bytes()
    document = json.loads(raw)
    if not isinstance(document, dict) or document.get('status') != 'POC_REGISTERED_NOT_LEGALLY_CERTIFIED':
        raise DiscoveryRejected('Unknown or ungoverned relationship catalogue')
    terms=document.get('ontology_terms')
    if not isinstance(terms,list) or not terms or len(terms)>200:
        raise DiscoveryRejected('Local ontology concept dictionary is missing')
    term_by_iri={t['local_iri']:t for t in terms if isinstance(t,dict) and t.get('local_iri')}
    if len(term_by_iri)!=len(terms):
        raise DiscoveryRejected('Duplicate or invalid ontology term descriptions')
    for term in terms:
        if (term.get('ontology_source')!='BANKLAB_LOCAL'
            or not term.get('local_iri','').startswith(PREFIX)
            or not term.get('business_definition') or not term.get('semantic_role')
            or term.get('fibo_mapping_status') not in
                ('RELATED_ONLY_NOT_EQUIVALENT','NO_VERIFIED_EQUIVALENCE')):
            raise DiscoveryRejected('Local ontology term is not governed or mapped unambiguously')
    entries = document.get('relationships')
    if not isinstance(entries, list) or len(entries) > 200:
        raise DiscoveryRejected('Malformed or excessive governed relationship catalogue')
    seen = set()
    for e in entries:
        if not isinstance(e, dict) or not e.get('id') or e['id'] in seen:
            raise DiscoveryRejected('Duplicate/malformed relationship mapping')
        seen.add(e['id'])
        if (e.get('mapping_status') != 'POC_VERIFIED_PHYSICAL_MAPPING'
                or e.get('relationship_kind') not in REQUIRED_KINDS
                or e.get('cardinality') != 'MANY_TO_ONE'
                or not isinstance(e.get('business_definition'), str)
                or not e['business_definition'].strip()
                or not isinstance(e.get('semantic_role'), str)
                or not e.get('local_ontology_iri','').startswith(PREFIX)
                or e.get('semantic_role')!=term_by_iri.get(e.get('local_ontology_iri'),{}).get('semantic_role')
                or e.get('fibo_mapping_status') not in (
                    'RELATED_ONLY_NOT_EQUIVALENT', 'NO_VERIFIED_EQUIVALENCE')):
            raise DiscoveryRejected('Relationship lacks a verified local semantic and physical mapping')
        for fld in ('source_dataset', 'target_dataset'):
            physical_dataset(e.get(fld))
        for fld in ('source_field', 'target_field'):
            identifier(e.get(fld))
        if e['relationship_kind'] == 'PARENT_REFERENCE':
            identifier(e.get('display_field'))
    return {'catalogue': document, 'sha256': hashlib.sha256(raw).hexdigest()}


def _one(candidates, message):
    if len(candidates) != 1:
        raise DiscoveryRejected(message + ' (found %d valid candidates)' % len(candidates))
    return candidates[0]


def discover_group_join_path(*, gold_dataset, borrower_ontology_iri,
                             parent_ontology_iri=None, catalogue_path=None):
    """Discover a connected Gold->Party->Parent path from semantic assertions.

    The caller obtains gold_dataset and borrower IRI from LIVE governed semantic
    measure/Gold metadata; it does not provide SQL or an unverified join key.
    """
    gold_dataset = physical_dataset(gold_dataset)
    if not isinstance(borrower_ontology_iri, str) or not borrower_ontology_iri.startswith(PREFIX):
        raise DiscoveryRejected('No valid governed borrower concept was discovered')
    entry = load_semantic_catalogue(catalogue_path)
    all_edges = entry['catalogue']['relationships']
    borrower = _one([e for e in all_edges if e['relationship_kind'] == 'BORROWER_REFERENCE'
                     and e['source_dataset'] == gold_dataset
                     and e['local_ontology_iri'] == borrower_ontology_iri],
                    'No unique ontology-linked Gold-to-borrower relationship')
    parent_candidates = [e for e in all_edges if e['relationship_kind'] == 'PARENT_REFERENCE'
                          and e['source_dataset'] == borrower['target_dataset']
                          and e['target_dataset'] == borrower['target_dataset']
                          and e['target_field'] == borrower['target_field']]
    if parent_ontology_iri:
        parent_candidates = [e for e in parent_candidates if e['local_ontology_iri'] == parent_ontology_iri]
    parent = _one(parent_candidates, 'No unique ontology-linked observed-parent relationship')
    # Parent relation semantics cannot be silently substituted for legal control.
    if parent['reference_kind'] != 'SELF_REFERENCE' or borrower['reference_kind'] != 'EXTERNAL_REFERENCE':
        raise DiscoveryRejected('Physical reference direction contradicts registered ontology roles')
    plan = {
        'discovery_method':'LIVE_SEMANTIC_ROLE_TO_PHYSICAL_RELATIONSHIP',
        'catalogue_sha256':entry['sha256'],
        'parent_relationship_id':parent['id'],
        'borrower_relationship_id':borrower['id'],
        'source_dataset':parent['source_dataset'],
        'party_key':parent['target_field'],
        'party_parent_key':parent['source_field'],
        'party_display_key':parent['display_field'],
        'gold_dataset':borrower['source_dataset'],
        'gold_borrower_key':borrower['source_field'],
        'local_parent_ontology_iri':parent['local_ontology_iri'],
        'local_borrower_ontology_iri':borrower['local_ontology_iri'],
        'fibo_mapping_status':parent['fibo_mapping_status'],
        'semantic_relationship_evidence':{
            'parent_business_definition':parent['business_definition'],
            'borrower_business_definition':borrower['business_definition'],
            'parent_semantic_role':parent['semantic_role'],
            'borrower_semantic_role':borrower['semantic_role'],
            'source':'VERSIONED_LOCAL_METADATA_CATALOGUE',
            'not_a_verified_fibo_equivalence':True,
        },
        'permission_granted':False,
    }
    plan['plan_sha256'] = hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()
    return plan


def _schema_columns(read, dataset):
    schema, table=physical_dataset(dataset).split('.')
    sql = ('SELECT column_name, data_type, is_nullable FROM information_schema.columns '
           'WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position LIMIT %s')
    rows=list(read(sql, (schema,table,MAX_COLUMNS+1)))
    if not rows or len(rows)>MAX_COLUMNS:
        raise DiscoveryRejected('Discovered physical dataset unavailable or exceeds metadata bound')
    cols={}
    for item in rows:
        name=identifier(item.get('column_name'))
        if name in cols:
            raise DiscoveryRejected('Duplicate physical schema column')
        cols[name]=str(item.get('data_type') or '')
    return cols


def _keys_compatible(a,b):
    # Text and varchar carry the same BankLab external party identifiers.
    # Numeric, date, byte and non-string types are NOT interchangeable keys.
    textual={'text','character varying','character'}
    return (a==b) or (a in textual and b in textual)


def validate_join_schema(path, *, read, require_gold=True, gold_fields=()):
    """Independent live PostgreSQL schema check. No financial detail SELECT."""
    silver=_schema_columns(read,path['source_dataset'])
    keys=(path['party_key'],path['party_parent_key'],path['party_display_key'])
    if not set(keys).issubset(silver):
        raise DiscoveryRejected('Discovered parent relationship is missing in live Silver schema')
    if path['party_key']==path['party_parent_key'] or path['party_key']==path['party_display_key']:
        raise DiscoveryRejected('Invalid self-relationship or display key mapping')
    # Both endpoints of a self-reference must be compatible physical key types.
    if not _keys_compatible(silver[path['party_key']],silver[path['party_parent_key']]):
        raise DiscoveryRejected('Parent-key data type incompatible with party ID')
    result={'source_schema_verified':True,'silver_column_types':{k:silver[k] for k in keys}}
    if require_gold:
        gold=_schema_columns(read,path['gold_dataset'])
        needed={'batch_id','as_of_date','facility_id',path['gold_borrower_key']}|set(gold_fields)
        if not needed.issubset(gold):
            raise DiscoveryRejected('Discovered borrower/measure key absent from live Gold schema')
        if not _keys_compatible(gold[path['gold_borrower_key']],silver[path['party_key']]):
            raise DiscoveryRejected('Borrower and counterparty keys have incompatible physical types')
        result['gold_schema_verified']=True
    return result


def read_party_reference(path, *, read, max_parties=MAX_PARTIES):
    """Bounded full-reference enumeration from metadata-selected identifiers."""
    ds=physical_dataset(path['source_dataset'])
    party=identifier(path['party_key'])
    parent=identifier(path['party_parent_key'])
    display=identifier(path['party_display_key'])
    sql=(f'SELECT {party} AS party_id, {display} AS legal_name, '
         f'{parent} AS is_subsidiary_of FROM {ds} ORDER BY {party} LIMIT %s')
    rows=list(read(sql, (max_parties+1,)))
    if not rows or len(rows)>max_parties:
        raise DiscoveryRejected('Observed counterparty universe incomplete or exceeds safe bound')
    return _silver_rows(rows)


def query_observed_parties(path, *, read, root, max_parties=MAX_PARTIES):
    if not isinstance(root,str) or not PARTY_RE.fullmatch(root):
        raise DiscoveryRejected("Invalid counterparty root identifier")
    parties=read_party_reference(path,read=read,max_parties=max_parties)
    return parties,_descendants(parties,root)


def verify_gold_population(path, *, read, parties, members, batch_id=BATCH, as_of_date=DATE, allow_empty=False):
    """Validate complete Gold borrower population/counts before financial reads."""
    if batch_id!=BATCH or as_of_date!=DATE:
        raise DiscoveryRejected('Historical sandbox execution scope is not permitted')
    ds=physical_dataset(path['gold_dataset'])
    borrow=identifier(path['gold_borrower_key'])
    statement=(f'SELECT {borrow} AS borrower_party_id, COUNT(*) AS facility_count, '
               f'COUNT(DISTINCT facility_id) AS unique_facility_count '
               f'FROM {ds} WHERE batch_id=%s AND as_of_date=%s '
               f'GROUP BY {borrow} ORDER BY {borrow} LIMIT %s')
    rows=list(read(statement, (batch_id,date.fromisoformat(as_of_date),MAX_PARTIES+1)))
    if not rows or len(rows)>MAX_PARTIES:
        raise DiscoveryRejected('Gold borrower population empty or exceeded bound')
    known=set(parties)
    counts={x:0 for x in members}
    seen=set();total=0
    for row in rows:
        pid=_scalar(row.get('borrower_party_id'))
        if not pid or pid not in known or pid in seen:
            raise DiscoveryRejected('Unresolved or duplicate borrower in Gold population')
        seen.add(pid)
        n=row.get('facility_count');distinct=row.get('unique_facility_count')
        if type(n)!=int or type(distinct)!=int or n<=0 or n!=distinct:
            raise DiscoveryRejected('Gold contains invalid/duplicate facility identities')
        if pid in counts:
            counts[pid]=n
        total+=n
    audit=(f'SELECT COUNT(*) AS total_facilities, COUNT(DISTINCT facility_id) AS unique_facilities '
           f'FROM {ds} WHERE batch_id=%s AND as_of_date=%s')
    records=list(read(audit,(batch_id,date.fromisoformat(as_of_date))))
    if (len(records)!=1 or records[0].get('total_facilities')!=total
            or records[0].get('unique_facilities')!=total):
        raise DiscoveryRejected('Unreconciled or cross-borrower duplicate facilities')
    if not (0 if allow_empty else 1)<=sum(counts.values())<=50000:
        raise DiscoveryRejected('No usable group facilities')
    return {'source':'LIVE_POSTGRES_GOLD_BORROWER_COUNTS_READ_ONLY',
            'dataset':ds,'batch_id':batch_id,'as_of_date':as_of_date,
            'all_batch_facility_count':total,'group_facility_count':sum(counts.values()),
            'facility_counts_by_group_party':counts,
            'every_gold_borrower_in_silver':True,
            'duplicate_facility_id_detected_within_borrower':False,
            'financial_amount_columns_read':False,'facility_level_rows_returned':False,
            'financial_execution_authorised':False}


def build_group_sql(plan, group_path, member_count):
    """Build parameterised financial SELECT using checked Stage4 plan & join path."""
    if not isinstance(member_count,int) or not 1<=member_count<=MAX_PARTIES:
        raise DiscoveryRejected('Invalid bounded group member count')
    sql=plan.get('read_only_sql_template','')
    ds=physical_dataset(plan.get('gold_dataset'))
    if ds != group_path['gold_dataset']:
        raise DiscoveryRejected('Discovered borrower join does not match the measure Gold dataset')
    # Validate exact structure generated by Stage4, never accept freehand SQL.
    match=re.fullmatch(r'SELECT ([a-z0-9_, ]+) FROM ([a-z0-9_.]+) '
                       r'WHERE batch_id=%s AND as_of_date=%s ORDER BY facility_id LIMIT %s',sql)
    if not match or match.group(2)!=ds:
        raise DiscoveryRejected('Unexpected governed SQL or dataset in financial plan')
    cols=match.group(1).split(', ')
    if len(set(cols))!=len(cols) or any(not SAFE.fullmatch(col) for col in cols):
        raise DiscoveryRejected('Untrusted SELECT projection')
    borrow=identifier(group_path['gold_borrower_key'])
    if borrow in cols:
        projected=', '.join(sorted(cols))
        if borrow != 'borrower_party_id':
            projected += f', {borrow} AS borrower_party_id'
    else:
        projected=', '.join(sorted(cols)) + f', {borrow} AS borrower_party_id'
    return (f'SELECT {projected} FROM {ds} WHERE batch_id=%s AND as_of_date=%s '
            f'AND {borrow} IN (' + ', '.join(['%s']*member_count) + ') '
            'ORDER BY facility_id LIMIT %s')


def discover_graph_predicate(parent_ontology_iri, *, catalogue_path=None):
    """Select the legacy Fluree relation from mapped local ontology meaning."""
    source=load_semantic_catalogue(catalogue_path)
    edges=source['catalogue'].get('graph_relationships',[])
    if not isinstance(edges,list):
        raise DiscoveryRejected('Malformed graph relationship registry')
    candidates=[]
    for edge in edges:
        if (edge.get('relationship_kind')=='PARENT_REFERENCE'
            and edge.get('local_ontology_iri')==parent_ontology_iri
            and edge.get('mapping_status')=='POC_VERIFIED_PHYSICAL_MAPPING'
            and edge.get('fibo_mapping_status')=='RELATED_ONLY_NOT_EQUIVALENT'):
            # Fluree's legacy predicate syntax is collection/field, never SQL.
            values=[edge.get('predicate'),edge.get('entity_id_predicate')]
            if (all(isinstance(x,str) and re.fullmatch(r'[a-z][a-z0-9_]*/[a-zA-Z][a-zA-Z0-9]*',x)
                    for x in values) and edge.get('ledger')=='bank/cib'):
                candidates.append(edge)
    return _one(candidates,'No unique ontology-linked legacy Fluree predicate')


def validate_live_fluree_crosswalk(client, group_path, *, field_contract):
    """Re-read ontology-to-Gold metadata bindings from live Fluree v4.

    This validates local ontology terms, not FIBO equivalences or legal control.
    It cannot grant query authorisation. Any missing/multiple mapping fails.
    """
    from .redesign_stage4_fluree import select_iri
    from .redesign_stage4_graph import _field_iri, META
    gold_ds=group_path['gold_dataset']
    bindings={}
    for semantic_key in ('local_borrower_ontology_iri','local_parent_ontology_iri'):
        local=group_path[semantic_key]
        matches=[f for f in field_contract['fields']
                 if f['gold_dataset']==gold_ds and f.get('ontology_iri')==local
                 and f.get('ontology_source')=='BANKLAB']
        if len(matches)!=1:
            raise DiscoveryRejected('Ontology bridge missing or ambiguous in canonical Gold metadata')
        node=_field_iri(gold_ds,matches[0]['gold_column'])
        observed=select_iri(client,subject=node,predicate=META+'mapsToOntologyTerm')
        if observed != [local]:
            raise DiscoveryRejected('Live Fluree ontology mapping disagrees with governed metadata')
        bindings[semantic_key]={'gold_field_node':node,'verified_live_ontology_iri':local}
    return {'source':'FLUREE_V4_LIVE_ONTOLOGY_TO_METADATA_CROSSWALK',
            'bindings':bindings,'fibo_equivalence_asserted':False}


def main(argv=None):
    """Read-only discovery and live semantic/schema preflight; no financial access."""
    import argparse
    parser=argparse.ArgumentParser(description='BankLab discovery-first metadata/ontology preflight')
    parser.add_argument('--validate-live',action='store_true',help='Read PostgreSQL schema and Fluree v4 ontology')
    parser.add_argument('--fluree-url',default='http://127.0.0.1:8091')
    args=parser.parse_args(argv)
    report={'stage':'7_DISCOVERY_FIRST_PREFLIGHT', 'status':'BLOCKED',
            'financial_query_executed':False,'production_execution_authorised':False}
    try:
        from . import redesign_stage3_measures as s3
        from .redesign_stage5_relational_group import _locate_borrower_semantics
        ds=s3.load_registry()['calculation_scope']['gold_dataset']
        iri=_locate_borrower_semantics(ds)
        path=discover_group_join_path(gold_dataset=ds,borrower_ontology_iri=iri)
        if args.validate_live:
            from .postgres import _read
            from .redesign_stage4_fluree import FlureeV4
            schema=validate_join_schema(path,read=_read)
            crosswalk=validate_live_fluree_crosswalk(FlureeV4(args.fluree_url),path,
                                                       field_contract=s3._canonical_fields())
            pred=discover_graph_predicate(path['local_parent_ontology_iri'])
            report.update({'status':'READY_FOR_CONTROLLED_SANDBOX_TEST',
                           'live_schema_evidence':schema,
                           'live_fluree_semantic_evidence':crosswalk,
                           'graph_predicate_mapping':pred['id']})
        else:
            report['status']='CATALOGUE_DISCOVERY_ONLY_NOT_LIVE_VERIFIED'
        report['discovered_path']=path
    except (DiscoveryRejected,ImportError,OSError,ValueError,TypeError,KeyError) as exc:
        report['reason']=str(exc)[:400]
    print(json.dumps(report,indent=2,sort_keys=True))
    return 0 if report['status']!='BLOCKED' else 2


if __name__=='__main__':
    raise SystemExit(main())
