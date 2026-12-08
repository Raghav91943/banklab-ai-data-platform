"""Stage 5 v0.6.6 — opt-in, uncertified observed-group sandbox calculation.

Only synthetic CP-0020 / M01 / pinned 2026-09-30 snapshot is supported.  This
is *not* an effective-dated legal group calculation or production authorisation.
Every invocation rechecks the entire bounded legacy Fluree/Silver relationship
universe and Gold borrower joins before a small parameterised financial read.
No Gemini-authored identifiers, SQL, joins, parent IDs or approval flags are used.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import Decimal

from . import redesign_stage3_measures as s3
from .redesign_stage4_execution import build_governed_plan, _calculate_rows, PlanRejected
from .redesign_stage5_execution import (
    SandboxExecutionRejected, SandboxGoldReadFailed, SANDBOX_BATCH, SANDBOX_DATE,
)
from .redesign_stage5_group_verification import run_group_verification, MAX_PARTIES
from .redesign_stage5_group_preflight import ROOT_ID, PARTY_RE
from .redesign_stage7_semantic_discovery import (build_group_sql, DiscoveryRejected,
    discover_group_join_path, validate_join_schema, validate_live_fluree_crosswalk)
from .redesign_stage5_relational_group import _locate_borrower_semantics

MAX_GROUP_MEMBERS = 100  # narrower than the bounded full-graph enumeration
# The permitted sandbox product is configured separately; this module must not
# select a physical Gold data source for discovery.


def require_observed_group_question(question):
    """Check original user text without trusting Gemini's GROUP classification."""
    if not isinstance(question, str) or len(question) > 1500:
        raise SandboxExecutionRejected('A bounded group question is required.')
    if not re.search(r'\bCP-0020\b', question, re.I):
        raise SandboxExecutionRejected('Group sandbox requires explicit root identifier CP-0020.')
    if {x.upper() for x in re.findall(r'\bCP-\d+\b', question, re.I)} != {ROOT_ID}:
        raise SandboxExecutionRejected('Multiple or other requested counterparty IDs are not supported.')
    if not re.search(r'\bcommitted\b.{0,40}\bexposure\b|\bexposure\b.{0,40}\bcommitted\b',question,re.I):
        raise SandboxExecutionRejected('Only an explicit committed-exposure request is supported.')
    if not re.search(r'\bGBP\b|\bpounds?\b|£',question,re.I):
        raise SandboxExecutionRejected('Specify GBP for the group exposure calculation.')
    if not re.search(r'\bsubsidiar(?:y|ies)\b',question,re.I):
        raise SandboxExecutionRejected('Explicitly request inclusion of subsidiaries.')
    if not re.search(r'\b(?:all|including|include|with|and)\b.{0,100}\bsubsidiar(?:y|ies)\b',question,re.I):
        raise SandboxExecutionRejected('Only an all-subsidiary group scope is supported.')
    if not re.search(r'\b2026-09-30\b|\b30\s+September\s+2026\b|\bSeptember\s+30,?\s+2026\b',question,re.I):
        raise SandboxExecutionRejected('Explicit reporting date 2026-09-30 required.')
    dates = set(re.findall(r'\b20\d{2}-\d{2}-\d{2}\b',question))
    if dates-{SANDBOX_DATE}:
        raise SandboxExecutionRejected('Conflicting reporting dates are not allowed.')
    if re.search(r'\b(drawn|undrawn|margin|average|excluding|exclude|except|only subsidiaries|not including|without subsidiaries|other than)\b',question,re.I):
        raise SandboxExecutionRejected('Unsupported or ambiguous financial measure or population filters.')
    return ROOT_ID


def _require_m01_plan(plan):
    m01=next((x for x in s3.load_registry()['measures'] if x['measure_id']=='M01'), None)
    if m01 is None:
        raise SandboxExecutionRejected('M01 governance definition absent')
    if (not isinstance(plan,dict) or plan.get('selected_measure_iri')!=m01['measure_iri']
        or plan.get('source_ledger')!='banklab-stage4-sandbox-v052:main'
        or plan.get('authorized_for_agent_execution') is not False
        or plan.get('group_scope_verified') is not False
        or plan.get('read_only') is not True
        or plan.get('gold_dataset')!=s3.load_registry()['calculation_scope']['gold_dataset']
        or plan.get('parameter_values')!=[SANDBOX_BATCH,SANDBOX_DATE,s3.MAX_SNAPSHOT_ROWS+1]):
        raise SandboxExecutionRejected('Group sandbox requires a validated non-executable M01 Fluree plan.')
    if not isinstance(plan.get('plan_sha256'),str) or not re.fullmatch(r'[0-9a-f]{64}',plan['plan_sha256']):
        raise SandboxExecutionRejected('Missing or invalid governed Fluree plan fingerprint.')
    bindings = plan.get('gold_bindings')
    if (not isinstance(bindings,list) or len(bindings)!=1
            or bindings[0].get('ontology_iri')!=m01['formula'].get('field_iri')
            or bindings[0].get('gold_dataset') != plan['gold_dataset']):
        raise SandboxExecutionRejected('M01 field is not bound to the live governed ontology input.')
    return m01


def _read_only_group_sql(plan, members, *, group_path):
    """Compile the group SELECT solely from a fresh validated semantic plan/path."""
    try:
        return build_group_sql(plan, group_path, len(members))
    except DiscoveryRejected as err:
        raise SandboxExecutionRejected(str(err)) from err


def _evidence_members(report, relationship_mode='GRAPH'):
    if relationship_mode == 'RELATIONAL':
        if (report.get('status') != 'RELATIONAL_SCOPE_VERIFIED_NOT_AUTHORISED'
            or report.get('graph_traversal_used') is not False
            or report.get('relationship_metadata',{}).get('physical_fields_found_in_live_schema') is not True
            or report.get('relationship_metadata',{}).get('contract_status') != 'POC_REGISTERED_NOT_LEGALLY_CERTIFIED'
            or report.get('relational_hierarchy',{}).get('full_silver_reference_within_bound') is not True
            or report.get('silver_counterparties',{}).get('relational_closure_verified') is not True):
            raise SandboxExecutionRejected('Relational hierarchy source evidence is incomplete.')
        hierarchy=report['relational_hierarchy']
        silver=report['silver_counterparties']
        gold=report['gold_join_counts']
        members=hierarchy['group_members']
        if (report.get('group_execution_authorised') is not False
            or not isinstance(members,list) or not 1<len(members)<=MAX_GROUP_MEMBERS
            or len(set(members))!=len(members) or ROOT_ID not in members
            or any(not isinstance(i,str) or not PARTY_RE.fullmatch(i) for i in members)
            or hierarchy.get('effective_dated_ownership_verified') is not False
            or hierarchy.get('legal_group_certified') is not False
            or silver.get('complete_observed_reference_matched') is not True
            or gold.get('dataset')!=s3.load_registry()['calculation_scope']['gold_dataset'] or gold.get('batch_id')!=SANDBOX_BATCH
            or gold.get('as_of_date')!=SANDBOX_DATE
            or gold.get('every_gold_borrower_in_silver') is not True
            or gold.get('financial_amount_columns_read') is not False
            or type(gold.get('all_batch_facility_count')) is not int
            or gold['all_batch_facility_count']<gold.get('group_facility_count',0)):
            raise SandboxExecutionRejected('Relational scope or Gold evidence is incomplete.')
        counts=gold.get('facility_counts_by_group_party')
        if (not isinstance(counts,dict) or set(counts)!=set(members)
            or any(type(v)!=int or v<0 for v in counts.values())
            or sum(counts.values())!=gold.get('group_facility_count')
            or not 0<sum(counts.values())<=s3.MAX_SNAPSHOT_ROWS
            or {x.get('party_id') for x in silver.get('group_members',[])}!=set(members)):
            raise SandboxExecutionRejected('Relational group or Gold borrower counts did not reconcile.')
        return sorted(members),counts
    if relationship_mode != 'GRAPH':
        raise SandboxExecutionRejected('Unknown hierarchy verification mode.')
    if report.get('status') != 'OBSERVED_JOIN_VERIFIED_NOT_AUTHORISED' or report.get('group_execution_authorised') is not False:
        raise SandboxExecutionRejected('Live group preflight did not pass; financial calculation blocked.')
    graph=report.get('legacy_fluree',{})
    silver=report.get('silver_counterparties',{})
    gold=report.get('gold_join_counts',{})
    members=graph.get('group_members')
    if (not isinstance(members,list) or not 1<len(members)<=MAX_GROUP_MEMBERS
        or len(set(members))!=len(members) or ROOT_ID not in members
        or any(not isinstance(i,str) or not PARTY_RE.fullmatch(i) for i in members)
        or graph.get('ledger')!='bank/cib' or not report.get('relationship_discovery',{}).get('graph_predicate_mapping_id')
        or graph.get('graph_scanned_with_bounded_full_enumeration') is not True
        or graph.get('effective_dated_ownership_verified') is not False
        or graph.get('legal_group_certified') is not False
        or graph.get('financial_execution_authorised') is not False
        or silver.get('graph_and_silver_edges_agree') is not True
        or silver.get('complete_observed_reference_matched') is not True
        or gold.get('dataset')!=s3.load_registry()['calculation_scope']['gold_dataset']
        or gold.get('batch_id')!=SANDBOX_BATCH or gold.get('as_of_date')!=SANDBOX_DATE
        or gold.get('every_gold_borrower_in_silver') is not True
        or gold.get('financial_amount_columns_read') is not False
        or type(gold.get('all_batch_facility_count')) is not int
        or gold['all_batch_facility_count'] < gold.get('group_facility_count',0)):
        raise SandboxExecutionRejected('Observed hierarchy and borrower-join evidence is incomplete.')
    counts=gold.get('facility_counts_by_group_party')
    if (not isinstance(counts,dict) or set(counts)!=set(members)
        or any(type(n)!=int or n<0 for n in counts.values())
        or sum(counts.values()) != gold.get('group_facility_count')
        or not 0<sum(counts.values())<=s3.MAX_SNAPSHOT_ROWS):
        raise SandboxExecutionRejected('Invalid Gold group borrower counts.')
    silver_members=silver.get('group_members',[])
    if (not isinstance(silver_members,list) or
        {x.get('party_id') for x in silver_members} != set(members)):
        raise SandboxExecutionRejected('Silver member identities differ from Fluree.')
    return sorted(members),counts


def execute_observed_group_sandbox(client, original_plan, question, *,
                                  operator_ack=False, feature_enabled=False,
                                  legacy_origin='http://127.0.0.1:8090',
                                  catalog=None, pg_read=None, verifier=None, relationship_mode='GRAPH',
                                  product_assessment=None):
    """Explicit synthetic POC exception, not an approval from the governance registry.

    `verifier` / `pg_read` injected for deterministic offline tests only.
    Existing postgresql reader must use a SELECT-only database role in deployment.
    """
    if feature_enabled is not True or operator_ack is not True:
        raise SandboxExecutionRejected('Group sandbox requires its own enabled switch and per-request consent.')
    require_observed_group_question(question)
    _require_m01_plan(original_plan)
    if relationship_mode not in ('GRAPH', 'RELATIONAL'):
        raise SandboxExecutionRejected('Unknown or unauthorised relationship source.')
    if verifier is None:
        if relationship_mode == 'RELATIONAL':
            from .redesign_stage5_relational_group import run_relational_group_verification
            verifier = run_relational_group_verification
        else:
            verifier = run_group_verification
    injected_reader = pg_read is not None
    if pg_read is None:
        from . import postgres
        pg_read=postgres._read
    # Revalidate both source graph/Gold count snapshot and semantic bindings
    # before allowing ANY monetary column to be read.
    fresh=build_governed_plan(client,original_plan['selected_measure_iri'],SANDBOX_BATCH,SANDBOX_DATE,catalog=catalog)
    _require_m01_plan(fresh)
    if fresh.get('plan_sha256') != original_plan.get('plan_sha256'):
        raise SandboxExecutionRejected('Live Fluree/Gold plan changed; request a new validated plan.')
    verification_kwargs={'gold_read':pg_read,'silver_read':pg_read,'root':ROOT_ID}
    if relationship_mode == 'RELATIONAL':
        verification_kwargs['gold_dataset']=fresh['gold_dataset']
    if relationship_mode == 'GRAPH':
        verification_kwargs['graph_origin']=legacy_origin
    report=verifier(**verification_kwargs)
    members,counts=_evidence_members(report, relationship_mode)
    # Stage4 already checked the complete live Gold catalogue. Still confirm
    # that the extra group key is in the canonical 22-field physical contract.
    _, bound=s3.validate_live_catalogue(s3.load_registry(),catalog=catalog)
    borrower = [f for f in bound['fields'] if f['gold_dataset']==fresh['gold_dataset']
                and f['ontology_iri']==_locate_borrower_semantics(fresh['gold_dataset'])]
    if len(borrower)!=1 or not borrower[0].get('gold_field_id'):
        raise SandboxExecutionRejected('Borrower join key lacks a stable live Gold field ID.')
    borrower_iri=_locate_borrower_semantics(fresh['gold_dataset'])
    try:
        discovered_path=discover_group_join_path(
            gold_dataset=fresh['gold_dataset'], borrower_ontology_iri=borrower_iri)
        validate_join_schema(discovered_path,read=pg_read,require_gold=True,
                             gold_fields=[b['gold_column'] for b in fresh['gold_bindings']])
        live_crosswalk=(validate_live_fluree_crosswalk(
            client,discovered_path,field_contract=s3._canonical_fields())
            if client is not None else {'source':'INJECTED_OFFLINE_TEST_NO_LIVE_FLUREE'})
    except (DiscoveryRejected, ValueError) as err:
        raise SandboxExecutionRejected('Failed live ontology/metadata join discovery: '+str(err)) from None
    if relationship_mode == 'RELATIONAL':
        metadata_path=report['relationship_metadata']['validated_discovery_path']
        if metadata_path['plan_sha256']!=discovered_path['plan_sha256']:
            raise SandboxExecutionRejected('Discovered relationship changed during validation')
    sql=_read_only_group_sql(fresh,members,group_path=discovered_path)
    # Assert the product's live DQ and publication contract before any scoped
    # monetary SELECT; the same decision applies to graph ON and graph OFF.
    from .redesign_stage6_data_products import enforce_access, ProductGateError
    try:
        data_product_decision=enforce_access(
            assessment=product_assessment, injected_test_reader=injected_reader)
    except ProductGateError as err:
        raise SandboxExecutionRejected(str(err)) from None
    params=(SANDBOX_BATCH,date.fromisoformat(SANDBOX_DATE),*members,sum(counts.values())+1)
    relationship = (report['legacy_fluree'] if relationship_mode == 'GRAPH'
                    else report['relational_hierarchy'])
    plan_fp=hashlib.sha256(json.dumps({'fluree_plan_sha256':fresh['plan_sha256'],
        'root':ROOT_ID,'members':members,'mode':relationship_mode,
        'relationship_contract_sha256':discovered_path['catalogue_sha256'],
        'group_edges':relationship['group_edges'],
        'sql':sql, 'params':[SANDBOX_BATCH,SANDBOX_DATE,*members,params[-1]]},sort_keys=True).encode()).hexdigest()
    try:
        rows=list(pg_read(sql,params))
    except Exception as err:
        raise SandboxGoldReadFailed('Group Gold read failed; financial row count unknown.') from err
    try:
        if len(rows)!=sum(counts.values()):
            raise SandboxExecutionRejected('Gold group row count changed after source verification.')
        seen=set()
        by_party={m:[] for m in members}
        for row in rows:
            if not isinstance(row,dict):
                raise SandboxExecutionRejected('Malformed Gold facility row.')
            pid=row.get('borrower_party_id')
            fid=row.get('facility_id')
            if pid not in by_party or not fid or fid in seen:
                raise SandboxExecutionRejected('Gold borrower outside group or duplicate facility ID.')
            if row.get('batch_id')!=SANDBOX_BATCH or str(row.get('as_of_date'))!=SANDBOX_DATE:
                raise SandboxExecutionRejected('Gold row snapshot changed or mismatched.')
            seen.add(fid)
            by_party[pid].append(row)
        if {pid:len(group_rows) for pid,group_rows in by_party.items()}!=counts:
            raise SandboxExecutionRejected('Gold per-entity facility counts changed.')
        scoped_plan=dict(fresh,population='OBSERVED_UNCERTIFIED_GROUP_CP-0020',
                         group_scope_verified=False,group_scope_observed=True)
        calculation=_calculate_rows(scoped_plan,rows)
        financial_col=fresh['gold_bindings'][0]['gold_column']
        facility_evidence=[]
        entity_evidence=[]
        parties={m['party_id']:m['name'] for m in report['silver_counterparties']['group_members']}
        for pid in members:
            entries=by_party[pid]
            total=sum((s3._decimal(r[financial_col]) for r in entries),Decimal('0'))
            total=total.quantize(Decimal('0.01'))
            entity_evidence.append({'party_id':pid,'legal_name':parties[pid],
                                    'facility_count':len(entries),'committed_gbp':str(total)})
            for r in entries:
                amount=s3._decimal(r[financial_col]).quantize(Decimal('0.01'))
                if amount<0:
                    raise SandboxExecutionRejected('Negative group facility commitment is unsupported.')
                facility_evidence.append({'party_id':pid,'facility_id':str(r['facility_id']),
                                          'committed_gbp':str(amount)})
        if sum((Decimal(x['committed_gbp']) for x in entity_evidence),Decimal('0'))!=Decimal(calculation['value']):
            raise SandboxExecutionRejected('Group entity subtotal does not reconcile to governed M01 total.')
        # Check the *same observed memberships* and borrower counts after the
        # financial read; still not an atomic graph + SQL transaction.
        after=verifier(**verification_kwargs)
        after_members,after_counts=_evidence_members(after,relationship_mode)
        after_rel=(after['legacy_fluree'] if relationship_mode=='GRAPH'
                   else after['relational_hierarchy'])
        if (after_members!=members or after_counts!=counts or
            after_rel['group_edges']!=relationship['group_edges'] or
            (after.get('relationship_metadata') or {}).get('contract_sha256') !=
            (report.get('relationship_metadata') or {}).get('contract_sha256') or
            after['gold_join_counts']['all_batch_facility_count']!=report['gold_join_counts']['all_batch_facility_count']):
            raise SandboxExecutionRejected('Observed sources changed during group calculation.')
    except (PlanRejected,SandboxExecutionRejected,TypeError,ValueError,KeyError) as err:
        raise SandboxGoldReadFailed('Group calculation rejected after Gold read: '+str(err),rows_read=len(rows)) from err
    return {'status':'SANDBOX_GROUP_EXECUTED',
            'source':('FLUREE_V2_GRAPH_AND_V4_SEMANTICS_POSTGRES_GOLD_READ_ONLY'
                      if relationship_mode=='GRAPH' else
                      'FLUREE_V4_SEMANTICS_POSTGRES_SILVER_HIERARCHY_AND_GOLD_READ_ONLY'),
            'execution_context':'EXPLICIT_OPERATOR_CONSENT_SYNTHETIC_UNCERTIFIED_GROUP_ONLY',
            'root_id':ROOT_ID,'batch_id':SANDBOX_BATCH,'as_of_date':SANDBOX_DATE,
            'selected_measure_iri':fresh['selected_measure_iri'],
            'data_product_access_evidence':data_product_decision,
            'measure_definition_and_field_evidence':fresh['gold_bindings'],
            'borrower_field_id':borrower[0]['gold_field_id'],
            'source_ontology_ledger':fresh['source_ledger'],
            'source_relationship_ledger':('bank/cib' if relationship_mode=='GRAPH'
                                          else discovered_path['source_dataset']),
            'relationship_method':('LEGACY_FLUREE_GRAPH' if relationship_mode=='GRAPH'
                                   else 'SILVER_RELATIONAL_METADATA'),
            'knowledge_graph_used_for_relationships':relationship_mode=='GRAPH',
            'relationship_metadata_evidence':report.get('relationship_metadata'),
            'discovered_join_plan':discovered_path,
            'live_semantic_crosswalk_evidence':live_crosswalk,
            'plan_sha256':plan_fp,'result':calculation,'postgres_rows_read':len(rows),
            'entity_breakdown':entity_evidence,
            'facility_evidence':facility_evidence,
            'relationship_evidence':relationship['group_edges'],
            'fluree_silver_membership_agree':(True if relationship_mode=='GRAPH' else None),
            'gold_borrower_counts_reconciled':True,
            'post_read_observed_counts_rechecked':True,
            'group_scope_observed':True, 'group_scope_legally_certified':False,
            'group_scope_effective_dated':False,'production_agent_authorised':False,
            'governance_registry_unchanged':True,'postgres_modified':False,
            'not_atomic_cross_system_snapshot':True,
            'warning':('UNVERIFIED LEGAL GROUP AS OF DATE: historical ownership/effective dates '
                       'are not certified. This is an observed hierarchy on synthetic data, '
                       'not an authoritative group risk/exposure report.'),
            'restrictions':('CP-0020, M01 committed GBP, full observed descendant closure, '
                            'pinned synthetic batch 2026-09-30 only. No group certification.')}
