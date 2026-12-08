"""Stage 2 → Stage 3 semantic handoff (read-only; no Fluree/database writes).

The ONE semantic source is reference/stage2_fibo_first_ontology_v31.json,
extracted from the agreed FIBO-first v3.1 workbook. Outputs are generated
snapshots, NOT alternate mapping authorities. Existing PostgreSQL v0.3.4
registrations remain unchanged and must not override the v3.1 design.
"""
from __future__ import annotations

import argparse
import json
import hashlib
from collections import Counter
from pathlib import Path

from . import redesign_ontology_explorer as model

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / 'reference'
OUT = ROOT / 'reference' / 'stage3_handoff'
LOCAL = 'https://banklab.example/ontology/'
FIBO = 'https://spec.edmcouncil.org/fibo/ontology/'
XSD = 'http://www.w3.org/2001/XMLSchema#'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
OWL = 'http://www.w3.org/2002/07/owl#'
SUPPORTED_PREDICATES = {'rdfs:subClassOf', 'rdfs:domain', 'rdfs:range'}


def _iri(token):
    """Expand only known, explicitly declared type IRIs."""
    if not isinstance(token, str):
        raise ValueError('An OWL object must be an IRI/datatype string')
    if token.startswith('https://') or token.startswith('http://'):
        return token
    if token.startswith('xsd:') and token[4:] in {'string', 'decimal', 'positiveInteger', 'date'}:
        return XSD + token[4:]
    raise ValueError('Unresolved/unsupported ontology token: ' + str(token))


def canonical_contract():
    """22 FIBO-first definitions, without pretending they are approved SQL bindings."""
    src = model.source_model()
    mappings = model.mapping_rows()
    if len(mappings) != 22:
        raise ValueError('Expected 22 Gold mappings')
    rows=[]
    for r in mappings:
        source=r['source']
        f = {
            'gold_dataset': r['dataset'], 'gold_column': r['column'],
            'business_definition': r['definition'],
            'ontology_source': source, 'ontology_iri': r['iri'],
            'element_type': r['element_type'],
            'declared_domain': r['domain'], 'declared_range': r['range'],
            'subject_requirement': r['subject'],
            'projection_mechanism': r['mechanism'],
            'semantic_caveat': r['model_note'],
            'secondary_fibo_context_iri': r['related_fibo_iri'],
            'gold_asset_id': None, 'gold_field_id': None,
            'binding_state': 'UNRESOLVED_UNTIL_READ_ONLY_CATALOGUE_CHECK',
            'safe_for_agent_discovery': False,
            'authorized_for_agent_execution': False,
        }
        if source == 'METADATA':
            if f['ontology_iri'] is not None or f['element_type'] != 'NONE':
                raise ValueError('Metadata fields cannot have semantic triples')
        elif not f['ontology_iri']:
            raise ValueError('Mapped field missing ontology IRI')
        if source == 'FIBO' and r['mechanism'] not in {
            'DIRECT_ON_ENTITY_AFTER_RESOLUTION', 'DIRECT_ON_FX_QUOTE_AFTER_RESOLUTION',
            'OBJECT_LINK_REQUIRES_DATE_NODE', 'DIRECT_LITERAL'}:
            raise ValueError('Unsupported FIBO mapping mechanism: '+str(r['mechanism']))
        rows.append(f)
    if Counter(r['ontology_source'] for r in rows) != {'FIBO':5,'BANKLAB':14,'METADATA':3}:
        raise ValueError('Unexpected FIBO-first distribution')
    return {
        'contract_id':'banklab-stage2-fibo-first-v3.1',
        'semantics_source':'reference/stage2_fibo_first_ontology_v31.json',
        'semantics_source_sha256':hashlib.sha256(model.SOURCE.read_bytes()).hexdigest(),
        'status':'DESIGN_SPECIFICATION_NOT_APPROVED_FOR_EXECUTION',
        'postgres_legacy_iri_bindings_are_not_primary':True,
        'field_count':len(rows),
        'fields':rows,
        'relationship_consumption':'Only explicitly governed and resolved join paths may be traversed',
    }


def resolve_live_catalogue(canonical, assets, fields, registered_iris=None):
    """Resolve stable catalogue IDs, fail closed on absent/duplicated IDs.

    Accepts rows returned by redesign_catalog.registered_catalog() and optionally
    redesign_iri.registered_iri_mappings(). Does NOT write to PostgreSQL. The
    separate registry discrepancy is explicitly surfaced, never silently migrated.
    """
    a_by_name={}
    for a in assets:
        if a.get('schema_name','gold')!='gold' or not a.get('active',True): continue
        key='gold.'+a['object_name']
        a_by_name.setdefault(key,[]).append(a)
    f_by_key={}
    for f in fields:
        if not f.get('active',True): continue
        f_by_key.setdefault((f['asset_id'],f['column_name']),[]).append(f)
    by_key={}
    for r in registered_iris or []:
        if r.get('is_active',True) and r.get('mapping_scope')=='FIELD':
            by_key.setdefault((r['asset_id'],r['field_id']),[]).append(r)
    output=json.loads(json.dumps(canonical))
    issues=[]
    for r in output['fields']:
        ak=a_by_name.get(r['gold_dataset'],[])
        if len(ak)!=1 or not ak[0].get('asset_id'):
            issues.append({'dataset':r['gold_dataset'],'column':r['gold_column'],
                           'reason':'MISSING_OR_DUPLICATE_ACTIVE_GOLD_ASSET'});continue
        a=ak[0]
        fs=f_by_key.get((a['asset_id'],r['gold_column']),[])
        if len(fs)!=1 or not fs[0].get('field_id'):
            issues.append({'dataset':r['gold_dataset'],'column':r['gold_column'],
                           'reason':'MISSING_OR_DUPLICATE_ACTIVE_GOLD_FIELD'});continue
        f=fs[0]
        r['gold_asset_id'],r['gold_field_id']=a['asset_id'],f['field_id']
        r['binding_state']='IDENTITY_RESOLVED_SEMANTICS_NOT_APPROVED'
        r['safe_for_agent_discovery']=True
        registered=by_key.get((a['asset_id'],f['field_id']),[])
        if registered_iris is not None:
            active_targets=[q.get('target_iri') for q in registered]
            r['postgres_active_iri_targets']=active_targets
            r['canonical_target_in_postgres']=(r['ontology_iri'] in active_targets) if r['ontology_iri'] else False
            if r['ontology_iri'] and not r['canonical_target_in_postgres']:
                r['registry_alignment']='CANONICAL_TARGET_NOT_CURRENTLY_REGISTERED'
            elif not r['ontology_iri'] and active_targets:
                r['registry_alignment']='TECHNICAL_METADATA_HAS_LEGACY_REGISTRATION'
            else:
                r['registry_alignment']='NO_CONFLICT_OBSERVED'
    # Catch additional columns in the two scoped datasets, if any.
    relevant = {r['gold_dataset'] for r in output['fields']}
    asset_names = {a['asset_id']:'gold.'+a['object_name'] for ls in a_by_name.values() for a in ls if a.get('asset_id')}
    seen={(r['gold_dataset'],r['gold_column']) for r in output['fields']}
    for f in fields:
        key=(asset_names.get(f.get('asset_id')),f.get('column_name'))
        if f.get('active',True) and key[0] in relevant and key not in seen:
            issues.append({'dataset':key[0],'column':key[1], 'reason':'UNASSESSED_ACTIVE_GOLD_FIELD'})
    output['live_catalogue_check']={
        'resolved_field_count':sum(x['gold_field_id'] is not None for x in output['fields']),
        'issues':issues,
        'all_22_ids_resolved':not issues and all(x['gold_field_id'] for x in output['fields']),
        'all_fields_resolved':not issues and all(x['gold_field_id'] for x in output['fields']),
        'semantic_approvals_granted':False,
        'postgres_registry_migrated':False,
    }
    if issues:
        for r in output['fields']: r['safe_for_agent_discovery']=False
    return output


def test_tbox():
    """Emit only local named classes/properties + 34 explicitly selected axioms.

    Excludes eight withheld candidates and four rejected statements. FIBO is
    an external dependency, not silently recreated here. Test-only candidate:
    installed Fluree import profile/closure not yet verified.
    """
    data=model.source_model()
    terms={r['IRI']:r for r in data['BankLab Ontology']}
    axioms=data['Proposed OWL Axioms']
    graph=[]
    for iri,t in terms.items():
        kind=t['Element type']
        if kind=='CLASS': kind='owl:Class'
        if kind not in {'owl:Class','owl:ObjectProperty','owl:DatatypeProperty'}:
            raise ValueError('Invalid local term class '+kind)
        graph.append({'@id':iri, '@type':kind,
                      'rdfs:label':t['Name'],
                      'rdfs:comment':t['Definition / applicability']})
    counts=Counter(r['Disposition'] for r in axioms)
    if counts != {'PROPOSED_FOR_REVIEW':34,'CANDIDATE_NOT_ASSERTED':8,'EXPLICITLY_REJECTED':4}:
        raise ValueError('Axiom source has changed: manual re-review required')
    for row in axioms:
        if row['Disposition'] != 'PROPOSED_FOR_REVIEW': continue
        p=row['OWL/RDFS predicate']
        s=row['Subject IRI']
        o=row['Object IRI or datatype']
        if p not in SUPPORTED_PREDICATES or s not in terms:
            raise ValueError('Unsupported selected axiom: '+str(row))
        node=next(x for x in graph if x['@id']==s)
        if p in node: raise ValueError('Duplicate selected axiom: '+s+' '+p)
        node[p]={'@id':_iri(o)}
    # Ensure no source-verified external FIBO axioms or speculative equivalence.
    for node in graph:
        forbidden={'owl:equivalentProperty','owl:equivalentClass','owl:inverseOf',
                   'rdfs:subPropertyOf','owl:TransitiveProperty','owl:someValuesFrom'}
        if forbidden.intersection(node):
            raise ValueError('Withheld reasoning axiom unexpectedly present')
    dependencies=sorted({_iri(r['Object IRI or datatype']) for r in axioms
                         if r['Disposition']=='PROPOSED_FOR_REVIEW'
                         and r['OWL/RDFS predicate']=='rdfs:range'
                         and str(r['Object IRI or datatype']).startswith(FIBO)})
    result={'@context':{'owl':OWL,'rdfs':RDFS,'xsd':XSD}, '@graph':graph}
    mapped_fibo=[{'dataset':r['Gold dataset'], 'column':r['Gold column'],
                  'iri':r['Ontology target IRI'],
                  'projection_mechanism':r['Mapping mechanism'],
                  'source_url':r['Primary source URL']}
                 for r in data['Gold Column Mappings'] if r['Ontology source']=='FIBO']
    fibo_inventory=[{'iri':r['IRI'],'name':r['Name'],'source_url':r['Pinned official source URL']}
                    for r in data['FIBO Evidence']]
    manifest={
        'artifact_type':'STAGE3_TEST_CANDIDATE_NOT_DEPLOYED',
        'source':'reference/stage2_fibo_first_ontology_v31.json',
        'source_sha256':hashlib.sha256(model.SOURCE.read_bytes()).hexdigest(),
        'local_term_count':len(graph),
        'selected_axiom_count':counts['PROPOSED_FOR_REVIEW'],
        'withheld_axioms':counts['CANDIDATE_NOT_ASSERTED'],
        'rejected_axioms':counts['EXPLICITLY_REJECTED'],
        'fibo_iri_dependencies':dependencies,
        'five_mapped_fibo_property_references':mapped_fibo,
        'fibo_source_evidence_inventory':fibo_inventory,
        'fibo_schema_loaded_into_test_ledger':False,
        'fibo_version_from_source':'master_2026Q3',
        'required_before_fluree_load':[
            'Inspect installed Fluree version/reasoning configuration',
            'Verify FIBO dependency modules and imported Commons ontology closure',
            'Use isolated test ledger; compare same query with reasoning disabled/enabled',
            'Review selected BankLab class/property axioms for intended inference',
            'Do not assert observed-parent transitivity or FIBO equivalence',
        ],
        'not_included':['FIBO source modules','Gold financial facts','instance data','SHACL validation rules','candidate/rejected axioms'],
    }
    return result,manifest


def reasoning_spec():
    """An experiment contract, NOT a claim of Fluree results or proof trace."""
    c='https://banklab.example/ontology/credit/'
    test_id='https://banklab.example/test/facility-snapshot-001'
    fixture={'@context':{'rdf':'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
                         'banklab':c},
             '@graph':[{'@id':test_id,'@type':c+'CreditFacilityExposureSnapshot'}]}
    spec={
        'experiment_id':'BL-REASONING-CLASS-001',
        'state':'NOT_EXECUTED',
        'dataset':'isolated_synthetic_test_ABox',
        'requires_fluree_version_probe':True,
        'asserted_fact':{'subject':test_id,'predicate':'rdf:type','object':c+'CreditFacilityExposureSnapshot'},
        'selected_axiom':{'subject':c+'CreditFacilityExposureSnapshot','predicate':'rdfs:subClassOf','object':c+'GoldReportingRecord'},
        'expected_inferred_fact':{'subject':test_id,'predicate':'rdf:type','object':c+'GoldReportingRecord'},
        'negative_assertion_check':'Do not store the expected inferred triple in ABox',
        'control_design':{'same_ledger_and_identity':True,
                          'reasoning_off':'version-specific setting to be verified; v4.2 documented mode none',
                          'reasoning_on':'version-specific setting to be verified; v4.2 documented mode rdfs',
                          'must_observe_new_result_with_reasoning':True},
        'evidence_record_schema':{
            'experiment_id':'string','timestamp_utc':'ISO8601','ledger_identity':'string',
            'fluree_version':'string','query_shape':'JSON object','reasoning_setting':'string',
            'policy_identity':'string','query_result':'JSON result', 'raw_response_hash':'sha256',
            'asserted_fact_verified':'boolean','inferred_fact_absent_when_off':'boolean',
            'inferred_fact_present_when_on':'boolean','supporting_axiom_queried':'boolean',
            'source_axiom_iri':'string','gold_reference_ids':'array of asset_id + field_id',
            'latency_ms':'number','diagnostics':'string',
        },
        'interpretation':'A changed query result is evidence consistent with inference; verify the class axiom separately. It is not a Fluree-native proof trace.',
        'security_check':'Test policy identity and derived-fact visibility; reasoning may expose newly inferred statements. No sensitive data in the fixture.',
        'further_trials':[
            'OWL type inference from rdfs:domain using a separate local object-property assertion, after version verification',
            'Query superclass/subproperty hierarchies and compare against no-reasoning mode',
            'Agent discovery difference on identical Gold question sets, using only approved mapping paths',
        ],
        'financial_calculation_boundary':'PostgreSQL Gold only; no exposure aggregation in Fluree',
    }
    return fixture,spec


def package_files(out=OUT):
    dest=Path(out)
    dest.mkdir(parents=True,exist_ok=True)
    contract=canonical_contract()
    tbox,manifest=test_tbox()
    fixture,spec=reasoning_spec()
    names={
        'stage2_canonical_semantic_contract.json':contract,
        'stage3_banklab_local_tbox_TEST_ONLY.jsonld':tbox,
        'stage3_tbox_manifest.json':manifest,
        'stage3_reasoning_fixture_TEST_ONLY.jsonld':fixture,
        'stage3_reasoning_evidence_spec.json':spec,
    }
    for filename,obj in names.items():
        (dest/filename).write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return {'files':list(names),'gold_fields':contract['field_count'],
            'tbox_local_terms':manifest['local_term_count'],
            'selected_axioms':manifest['selected_axiom_count']}


def main(argv=None):
    parser=argparse.ArgumentParser(description='Stage 2 canonical semantic and Stage 3 reasoning handoff')
    parser.add_argument('--output-dir',type=Path,default=OUT)
    parser.add_argument('--verify-live-catalogue',action='store_true',
        help='Read live stable PostgreSQL asset/field IDs; does not update mappings')
    opts=parser.parse_args(argv)
    report=package_files(opts.output_dir)
    if opts.verify_live_catalogue:
        from . import redesign_catalog as cat
        from . import redesign_iri as reg
        catalogue=cat.registered_catalog()
        existing=reg.registered_iri_mappings()
        bound=resolve_live_catalogue(canonical_contract(),catalogue['assets'],catalogue['fields'],existing)
        (opts.output_dir/'stage2_live_catalogue_binding_READ_ONLY.json').write_text(
            json.dumps(bound,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        report['live_catalogue']=bound['live_catalogue_check']
        report['legacy_mismatch_count']=sum(1 for x in bound['fields']
            if x.get('registry_alignment') in {'CANONICAL_TARGET_NOT_CURRENTLY_REGISTERED',
                                                'TECHNICAL_METADATA_HAS_LEGACY_REGISTRATION'})
        if not report['live_catalogue']['all_22_ids_resolved']:
            raise SystemExit('Live catalogue IDs incomplete; no agent-use binding allowed')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
