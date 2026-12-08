"""Graph OFF: dynamic ontology-linked metadata discovery and bounded Silver join.

No source table, parent column or Gold borrower column is selected in Python.
The metadata/ontology path is read fresh, must agree with the Stage 2 Gold
semantic mapping and live SQL schemas, and must have exactly one valid path.
No legacy Fluree relationship calls, financial amounts or approval decisions.
"""
from __future__ import annotations

from . import redesign_stage3_measures as s3
from .redesign_stage5_group_preflight import ROOT_ID, GroupPreflightError
from .redesign_stage5_group_verification import DATE, BATCH
from .redesign_stage7_semantic_discovery import (
    DiscoveryRejected, load_semantic_catalogue, discover_group_join_path,
    validate_join_schema, query_observed_parties, verify_gold_population,
)


def _locate_borrower_semantics(gold_dataset, catalogue_path=None):
    """Find a registered ontology-linked borrower edge that the Gold mapping supports."""
    metadata = load_semantic_catalogue(catalogue_path)
    gold_fields = s3._canonical_fields()['fields']
    known = {(f['gold_dataset'], f['ontology_iri'], f['gold_column'])
             for f in gold_fields if f.get('ontology_source')=='BANKLAB'}
    candidates=[]
    for edge in metadata['catalogue']['relationships']:
        if (edge['relationship_kind']=='BORROWER_REFERENCE'
            and edge['source_dataset']==gold_dataset
            and (gold_dataset,edge['local_ontology_iri'],edge['source_field']) in known):
            candidates.append(edge['local_ontology_iri'])
    if len(candidates)!=1:
        raise DiscoveryRejected('No unique borrower relation supported by governed Gold semantics')
    return candidates[0]


def run_relational_group_verification(*, silver_read=None, gold_read=None, root=ROOT_ID,
                                       gold_dataset=None, metadata_path=None):
    report={'stage':'5D_RELATIONAL_GROUP_SOURCE_VERIFICATION',
            'status':'BLOCKED','root_id':root,'as_of_date':DATE,
            'group_execution_authorised':False,'production_execution_authorised':False,
            'financial_amount_columns_read':False,'financial_query_executed':False,
            'graph_traversal_used':False}
    try:
        # The pinned scope is a sandbox permission, not a metadata discovery input.
        if root!=ROOT_ID:
            raise DiscoveryRejected('Requested group is outside local sandbox authorisation')
        if silver_read is None or gold_read is None:
            from . import postgres
            silver_read=silver_read or postgres._read
            gold_read=gold_read or postgres._read
        if gold_dataset is None:
            # Only a default for standalone diagnostic; real execution supplies
            # the Fluree-discovered measure's Gold dataset.
            registry=s3.load_registry()
            gold_dataset=registry['calculation_scope']['gold_dataset']
        borrower_iri=_locate_borrower_semantics(gold_dataset,metadata_path)
        path=discover_group_join_path(gold_dataset=gold_dataset,
                borrower_ontology_iri=borrower_iri,catalogue_path=metadata_path)
        schema=validate_join_schema(path,read=silver_read,require_gold=False)
        gold_schema=validate_join_schema(path,read=gold_read,require_gold=True)
        parties,members=query_observed_parties(path,read=silver_read,root=root)
        gold=verify_gold_population(path,read=gold_read,parties=parties,members=members,
                                    batch_id=BATCH,as_of_date=DATE)
        edges=sorted(({'child':p,'parent':parties[p]['parent_party_id']}
                      for p in members if parties[p]['parent_party_id']),key=lambda x:x['child'])
        report.update({
          'status':'RELATIONAL_SCOPE_VERIFIED_NOT_AUTHORISED',
          'relationship_metadata':{
              'source':'SEMANTIC_CATALOGUE_DISCOVERY_AND_LIVE_POSTGRES_SCHEMA',
              'contract_status':'POC_REGISTERED_NOT_LEGALLY_CERTIFIED',
              'contract_sha256':path['catalogue_sha256'],
              'discovery_plan_sha256':path['plan_sha256'],
              'discovery_method':path['discovery_method'],
              'source_dataset':path['source_dataset'],
              'child_key':path['party_key'],
              'parent_key':path['party_parent_key'],
              'parent_references':path['party_key'],
              'gold_borrower_key':path['gold_borrower_key'],
              'physical_fields_found_in_live_schema':True,
              'no_graph_reference_evidence':True,
              'ontology_iri_parent':path['local_parent_ontology_iri'],
              'ontology_iri_borrower':path['local_borrower_ontology_iri'],
              'semantic_relationship_evidence':path['semantic_relationship_evidence'],
              'schema_evidence':{**schema, **gold_schema},
              'validated_discovery_path':path,
          },
          'relational_hierarchy':{
              'source':'LIVE_POSTGRES_SILVER_REFERENCE_ONLY',
              'root_id':root,'party_count':len(parties),
              'parent_relationships_resolved':sum(bool(p['parent_party_id']) for p in parties.values()),
              'group_members':members,'group_edges':edges,
              'full_silver_reference_within_bound':True,
              'effective_dated_ownership_verified':False,'legal_group_certified':False,
          },
          'silver_counterparties':{
              'source':'LIVE_POSTGRES_SILVER_REFERENCE_READ_ONLY',
              'silver_party_count':len(parties),
              'group_members':[{'party_id':p,'name':parties[p]['name'],
                                'parent_party_id':parties[p]['parent_party_id']} for p in members],
              'relational_closure_verified':True,'complete_observed_reference_matched':True,
              'not_certified_legal_ownership':True,
          },
          'gold_join_counts':gold,
          'blocker':'Observed, not legally certified or effective dated group scope',
        })
    except (GroupPreflightError, RuntimeError, OSError, ImportError, ValueError, TypeError, KeyError) as exc:
        report['blocker']=str(exc)
    return report
