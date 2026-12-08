"""v0.8.1: registry-driven scoped execution on the pinned synthetic product.
No freehand SQL, no model-supplied party identifiers or authorisation. The old
M01-only executor is retained for legacy offline diagnostics, not agent calls.
"""
from __future__ import annotations
import hashlib
import json
import re
from datetime import date
from collections import Counter
from . import redesign_stage3_measures as s3
from . import redesign_stage6_data_products as dp
from . import redesign_stage7_semantic_discovery as sd
from .redesign_stage4_execution import build_governed_plan, _calculate_rows, PlanRejected
from .redesign_stage5_execution import SandboxExecutionRejected, SandboxGoldReadFailed, SANDBOX_BATCH, SANDBOX_DATE, validate_measure_request
from .redesign_stage5_group_preflight import _descendants
from .redesign_stage5_group_verification import inspect_complete_legacy_group
from .redesign_stage5_relational_group import _locate_borrower_semantics


def _normal(text):
    return ' '.join(re.findall(r'[\w]+', text.casefold()))


def _contains(text, candidate):
    return bool(candidate and re.search(r'(?<!\w)'+re.escape(candidate)+r'(?!\w)', text))


def resolve_party(question, parties):
    """Exact full registered legal-name or explicit ID; never fuzzy-pick a party."""
    text=_normal(question)
    ids={x.upper() for x in re.findall(r'\bCP-\d+\b',question,re.I)}
    names={pid for pid,p in parties.items() if _contains(text,_normal(p['name']))}
    if ids:
        if len(ids)!=1 or not ids.issubset(parties) or (names and not names.issubset(ids)):
            raise SandboxExecutionRejected('Counterparty references conflict or are ambiguous. Specify one exact name or ID.')
        # A supplied name must agree, if it was recognised; never substitute a different ID.
        root=next(iter(ids))
        method='EXPLICIT_ID_VERIFIED_AGAINST_SILVER'
    else:
        if len(names)!=1:
            raise SandboxExecutionRejected('No unique legal entity name resolved. Supply one exact legal name or counterparty ID.')
        root=next(iter(names)); method='EXACT_LEGAL_NAME_RESOLVED_FROM_SILVER'
    return root, {'method':method,'party_id':root,'legal_name':parties[root]['name']}


def requested_scope(question):
    """Require explicit population; legal name containing 'Group' is not a scope."""
    q=question.casefold()
    if not re.search(r'\b(?:2026-09-30|30\s+september\s+2026|september\s+30,?\s+2026)\b',q):
        raise SandboxExecutionRejected('Explicit reporting date 2026-09-30 required.')
    date_stripped=re.sub(r'\b(?:2026-09-30|30\s+september\s+2026|september\s+30,?\s+2026)\b','',q)
    if re.search(r'\b20\d{2}\b',date_stripped) or re.search(r'\b(?:today|yesterday|current|latest|tomorrow|last month)\b',q):
        raise SandboxExecutionRejected('Conflicting reporting dates are not supported.')
    if re.search(r'\b(?:top|bottom|only subsidiaries|except|other than|between|greater than|less than|where|sector|country|currency breakdown)\b',q):
        raise SandboxExecutionRejected('Additional filters or ranked populations are not supported.')
    exclude=r'\b(?:excluding|exclude|without|not including)\s+(?:all\s+|its\s+|any\s+)*subsidiar(?:y|ies)\b'
    exclude_match=bool(re.search(exclude,q))
    stripped=re.sub(exclude,'',q)
    include=bool(re.search(r'\b(?:including|include|with|and)\b.{0,65}\bsubsidiar(?:y|ies)\b',stripped))
    if re.search(r'\b(?:excluding|exclude|without|other than|except|only)\b',stripped) and not re.search(r'\b(?:entity only|legal entity only)\b',stripped):
        raise SandboxExecutionRejected('Unsupported population filter.')
    if exclude_match and include:
        raise SandboxExecutionRejected('Conflicting entity/group scope; clarify whether to include subsidiaries.')
    if include:
        if re.search(r'\b(?:direct only|direct subsidiaries|some subsidiaries|excluding|exclude)\b',stripped):
            raise SandboxExecutionRejected('Only full observed descendant closure is supported.')
        return 'OBSERVED_GROUP'
    if exclude_match or re.search(r'\b(?:legal entity|individual entity|standalone|entity only)\b',q):
        if re.search(r'\bsubsidiar(?:y|ies)\b',stripped):
            raise SandboxExecutionRejected('Clarify whether to include subsidiaries.')
        return 'ENTITY'
    raise SandboxExecutionRejected('Specify individual legal entity (excluding subsidiaries), or include all subsidiaries.')


def permitted_product(plan, scope):
    registry=dp.load_registry()
    valid=[p for p in registry['products'] if p['product_id']==plan.get('discovered_product_id')]
    if len(valid)!=1:
        raise SandboxExecutionRejected('Product is not uniquely registered.')
    product=valid[0]
    byiri={m['measure_iri']:m for m in s3.load_registry()['measures']}
    closure=plan.get('measure_closure_iris') or []
    if (not closure or plan.get('selected_measure_iri') not in closure or
        any(i not in byiri for i in closure) or
        not {byiri[i]['measure_id'] for i in closure}.issubset(product['measure_ids']) or
        scope not in product['allowlisted_scope'] or product['lifecycle']!='SANDBOX_PUBLISHED' or
        product['access']!='LOCAL_OPERATOR_ENABLED_READ_ONLY_SANDBOX' or
        product['dataset']!=plan.get('gold_dataset') or product['version']!=plan.get('product_contract_version') or
        product['batch_id']!=SANDBOX_BATCH or product['as_of_date']!=SANDBOX_DATE or
        product['product_id']!=dp.CREDIT_ID):
        raise SandboxExecutionRejected('Measure, scope, snapshot or product lacks a supported live DQ permission.')
    return product,registry['contract_sha256']


def measure_evidence(plan,product):
    return {'governed_measure_definitions':plan.get('measure_definitions',[]),
            'data_product_declared_lineage':product['lineage'],
            'data_product_lineage_status':'DECLARED_CONTRACT_NOT_ROW_LEVEL_TRACE'}


def execute_scoped(client,original_plan,question,*,operator_ack=False,feature_enabled=False,
                   relationship_mode='GRAPH',legacy_origin='http://127.0.0.1:8090',
                   catalog=None,pg_read=None,product_assessment=None,graph_transport=None):
    if operator_ack is not True or feature_enabled is not True:
        raise SandboxExecutionRejected('Scoped sandbox requires enablement and per-request consent.')
    if relationship_mode not in ('GRAPH','RELATIONAL'):
        raise SandboxExecutionRejected('Unknown relationship mode.')
    scope=requested_scope(question)
    validate_measure_request(question,original_plan.get('selected_measure_iri'))
    if (original_plan.get('read_only') is not True or original_plan.get('authorized_for_agent_execution') is not False or
        original_plan.get('group_scope_verified') is not False or original_plan.get('source_ledger')!='banklab-stage4-sandbox-v052:main' or
        original_plan.get('parameter_values')!=[SANDBOX_BATCH,SANDBOX_DATE,s3.MAX_SNAPSHOT_ROWS+1]):
        raise SandboxExecutionRejected('Unexpected plan permission or snapshot.')
    fresh=build_governed_plan(client,original_plan['selected_measure_iri'],SANDBOX_BATCH,SANDBOX_DATE,catalog=catalog)
    if fresh['plan_sha256']!=original_plan.get('plan_sha256'):
        raise SandboxExecutionRejected('Governed plan changed before execution.')
    product,contract_hash=permitted_product(fresh,scope)
    selected=next(m for m in fresh['measure_definitions'] if m['measure_iri']==fresh['selected_measure_iri'])
    if selected['unit']=='GBP' and not re.search(r'\bGBP\b|\bpounds?\b|£',question,re.I):
        raise SandboxExecutionRejected('Specify GBP for this monetary measure.')
    if re.search(r'\b(?:USD|EUR|JPY|dollars?|euros?)\b',question,re.I):
        raise SandboxExecutionRejected('Alternative reporting currencies are not supported.')
    injected=pg_read is not None
    if pg_read is None:
        from . import postgres
        pg_read=postgres._read
    borrower_iri=_locate_borrower_semantics(fresh['gold_dataset'])
    path=sd.discover_group_join_path(gold_dataset=fresh['gold_dataset'],borrower_ontology_iri=borrower_iri)
    schema=sd.validate_join_schema(path,read=pg_read,require_gold=True,gold_fields=[b['gold_column'] for b in fresh['gold_bindings']])
    crosswalk=sd.validate_live_fluree_crosswalk(client,path,field_contract=s3._canonical_fields())
    parties=sd.read_party_reference(path,read=pg_read)
    root,resolution=resolve_party(question,parties)
    resolution.update({'dataset':path['source_dataset'],'id_field':path['party_key'],'name_field':path['party_display_key']})
    # Independently verify observed scope before and after the financial read.
    graph_used=scope=='OBSERVED_GROUP' and relationship_mode=='GRAPH'
    def snapshot(party_reference):
        observed=_descendants(party_reference,root) if scope=='OBSERVED_GROUP' else [root]
        if len(observed)>100:
            raise SandboxExecutionRejected('Observed group exceeds sandbox bound.')
        graph=None
        if graph_used:
            mapping=sd.discover_graph_predicate(path['local_parent_ontology_iri'])
            graph=inspect_complete_legacy_group(origin=legacy_origin,transport=graph_transport,root=root,graph_mapping=mapping)
            edges={k:v['parent_party_id'] for k,v in party_reference.items() if v['parent_party_id']}
            if set(graph['all_party_ids'])!=set(party_reference) or graph['parent_by_child']!=edges or graph['group_members']!=observed:
                raise SandboxExecutionRejected('Graph and Silver membership or edges disagree.')
        members=graph['group_members'] if graph else observed
        counts=sd.verify_gold_population(path,read=pg_read,parties=party_reference,members=members,allow_empty=True)
        return members,counts,graph
    members,counts,graph=snapshot(parties)
    try:
        decision=dp.enforce_access(assessment=product_assessment,injected_test_reader=injected)
    except dp.ProductGateError as exc:
        raise SandboxExecutionRejected(str(exc)) from exc
    if decision is not None and (decision.get('contract_sha256')!=contract_hash or decision.get('dataset')!=product['dataset'] or decision.get('contract_version')!=product['version'] or decision.get('counts',{}).get('gold_rows')!=counts['all_batch_facility_count']):
        raise SandboxExecutionRejected('Live product quality evidence does not match scoped plan.')
    sql=sd.build_group_sql(fresh,path,len(members))
    expected=counts['facility_counts_by_group_party']
    n=sum(expected.values())
    params=(SANDBOX_BATCH,date.fromisoformat(SANDBOX_DATE),*members,n+1)
    try:
        rows=list(pg_read(sql,params))
    except Exception as exc:
        raise SandboxGoldReadFailed('Scoped Gold read failed; row count unknown.') from exc
    try:
        if len(rows)!=n or any(r.get('borrower_party_id') not in expected for r in rows):
            raise SandboxExecutionRejected('Gold scoped row count or borrower mismatch.')
        observed=Counter(r.get('borrower_party_id') for r in rows)
        if any(observed[p]!=expected[p] for p in members):
            raise SandboxExecutionRejected('Per-party counts changed after preflight.')
        result=_calculate_rows(fresh,rows,allow_empty=True)
        breakdown=[]
        for pid in members:
            sub=[r for r in rows if r['borrower_party_id']==pid]
            calc=_calculate_rows(fresh,sub,allow_empty=True)
            breakdown.append({'party_id':pid,'legal_name':parties[pid]['name'],'facility_count':len(sub),'measure_value':calc['value'],'unit':calc['unit']})
        after_parties=sd.read_party_reference(path,read=pg_read)
        after_members,after_counts,after_graph=snapshot(after_parties)
        if after_parties!=parties or after_members!=members or after_counts!=counts or after_graph!=graph:
            raise SandboxExecutionRejected('Observed reference or facility counts changed during calculation.')
        if dp.load_registry()['contract_sha256']!=contract_hash or sd.load_semantic_catalogue()['sha256']!=path['catalogue_sha256']:
            raise SandboxExecutionRejected('Governance metadata changed during execution.')
    except (ValueError,KeyError,TypeError,RuntimeError) as exc:
        raise SandboxGoldReadFailed('Scoped result rejected after read: '+str(exc),rows_read=len(rows)) from exc
    edges=[{'child':p,'parent':parties[p]['parent_party_id']} for p in members if p!=root and parties[p]['parent_party_id']] if scope=='OBSERVED_GROUP' else []
    fp=hashlib.sha256(json.dumps([fresh['plan_sha256'],path['plan_sha256'],contract_hash,sql,list(map(str,params)),edges],sort_keys=True).encode()).hexdigest()
    return {'status':'SANDBOX_GROUP_EXECUTED' if scope=='OBSERVED_GROUP' else 'SANDBOX_ENTITY_EXECUTED',
            'source':'FLUREE_V4_SEMANTICS_POSTGRES_SCOPED_READ_ONLY','root_id':root,'scope':scope,
            'entity_resolution':resolution,'batch_id':SANDBOX_BATCH,'as_of_date':SANDBOX_DATE,
            'selected_measure_iri':fresh['selected_measure_iri'],'source_ontology_ledger':fresh['source_ledger'],
            'source_relationship_ledger':'bank/cib' if graph_used else path['source_dataset'],
            'relationship_method':('LEGACY_FLUREE_GRAPH' if graph_used else 'SILVER_RELATIONAL_METADATA' if scope=='OBSERVED_GROUP' else 'ENTITY_ONLY_NO_HIERARCHY_TRAVERSAL'),
            'knowledge_graph_used_for_relationships':graph_used,'discovered_join_plan':path,'schema_evidence':schema,
            'live_semantic_crosswalk_evidence':crosswalk,'measure_definition_and_field_evidence':fresh['gold_bindings'],
            'data_product_access_evidence':decision,**measure_evidence(fresh,product),
            'plan_sha256':fp,'controlled_read':{'sql_template':sql,'parameter_values':list(map(str,params)),'dataset':fresh['gold_dataset']},'result':result,'postgres_rows_read':len(rows),'entity_breakdown':breakdown,
            'facility_evidence':[{'party_id':r['borrower_party_id'],'facility_id':r['facility_id'],
                                  'inputs':{b['gold_column']:str(r[b['gold_column']]) if r[b['gold_column']] is not None else None for b in fresh['gold_bindings']}} for r in rows],
            'relationship_evidence':edges,'gold_borrower_counts_reconciled':True,'post_read_observed_counts_rechecked':True,
            'fluree_silver_membership_agree':True if graph_used else None,'group_scope_observed':scope=='OBSERVED_GROUP',
            'group_scope_legally_certified':False,'group_scope_effective_dated':False,'production_agent_authorised':False,
            'postgres_modified':False,'not_atomic_cross_system_snapshot':True,
            'warning':'Synthetic observed hierarchy; not legally certified or effective dated.' if scope=='OBSERVED_GROUP' else 'Single synthetic legal entity; subsidiaries excluded.'}
