"""BankLab Stage 2.4: reviewed Gold -> semantic IRI draft registry.

No fabricated FIBO equivalences, automatic business approvals or Fluree writes.
Every *known* Gold field receives an explicit BankLab-owned semantic IRI;
FIBO candidates are kept separate until their meaning is reviewed. Unknown
new Gold headers are intentionally NOT auto-minted into an ontology.

This is safe to import without Streamlit, PostgreSQL or a running Fluree.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFINITIONS = ROOT / 'reference' / 'redesign_semantic_iris.yaml'
LOCAL_NAMESPACE = 'https://banklab.example/ontology/'
FIBO_PREFIX = 'https://spec.edmcouncil.org/fibo/ontology/'

SEMANTIC_DDL = """
CREATE TABLE IF NOT EXISTS meta.banklab_v2_iri_mappings (
  iri_mapping_id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_assets(asset_id),
  field_id TEXT REFERENCES meta.banklab_v2_catalog_fields(field_id),
  mapping_scope TEXT NOT NULL CHECK (mapping_scope IN ('DATASET','FIELD','RELATIONSHIP')),
  iri_source TEXT NOT NULL CHECK (iri_source IN ('BANKLAB','FIBO')),
  element_type TEXT NOT NULL CHECK (element_type IN ('CLASS','OBJECT_PROPERTY','DATATYPE_PROPERTY','CONCEPT_PATH')),
  target_iri TEXT NOT NULL,
  mapping_relation TEXT NOT NULL CHECK (mapping_relation IN ('LOCAL_DEFINITION','RELATED','BROADER','NARROWER','EXACT','VALUE_OF','UNRESOLVED')),
  label TEXT NOT NULL DEFAULT '',
  definition TEXT NOT NULL DEFAULT '',
  semantic_tier TEXT NOT NULL DEFAULT 'BUSINESS' CHECK (semantic_tier IN ('BUSINESS','DERIVED','TECHNICAL')),
  rationale TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK (status IN ('DRAFT','PROPOSED','IRI_VERIFIED','SEMANTICALLY_APPROVED','UNRESOLVED','REJECTED')),
  ontology_loaded BOOLEAN NOT NULL DEFAULT FALSE,
  ontology_ledger TEXT NOT NULL DEFAULT '',
  verified_at TIMESTAMPTZ,
  verification_note TEXT NOT NULL DEFAULT '',
  approved_by TEXT NOT NULL DEFAULT '',
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS banklab_v2_iri_mappings_natural_key
  ON meta.banklab_v2_iri_mappings (asset_id, (COALESCE(field_id,'')), mapping_scope, target_iri);
CREATE INDEX IF NOT EXISTS banklab_v2_iri_mappings_field_index
  ON meta.banklab_v2_iri_mappings (field_id);
"""


def validate_semantic_iri(iri, source):
    """Only exact official FIBO or explicitly BankLab-synthetic HTTPS namespaces."""
    if not isinstance(iri, str) or not iri or any(c.isspace() for c in iri):
        raise ValueError('Invalid semantic IRI: missing, non-string or whitespace')
    parsed = urlparse(iri)
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('Semantic IRI must be an unambiguous HTTPS resource')
    prefix = LOCAL_NAMESPACE if source == 'BANKLAB' else FIBO_PREFIX if source == 'FIBO' else None
    if not prefix or not iri.startswith(prefix) or len(iri) <= len(prefix):
        raise ValueError('Semantic IRI is not in the expected controlled namespace')
    if '..' in parsed.path or '//' in parsed.path:
        raise ValueError('Unsafe semantic IRI path')
    return iri


def load_definitions(path=DEFINITIONS):
    docs = yaml.safe_load(Path(path).read_text(encoding='utf-8')) or {}
    if docs.get('namespace') != LOCAL_NAMESPACE:
        raise ValueError('Unexpected local ontology namespace')
    if not isinstance(docs.get('asset_terms'), dict) or not isinstance(docs.get('field_terms'), dict):
        raise ValueError('Explicit asset_terms and field_terms are required')
    iri_index = {}
    for scope, keyname in (('DATASET','asset_terms'), ('FIELD','field_terms')):
        for gold_ref, term in docs[keyname].items():
            if not gold_ref.startswith('gold.') or not isinstance(term, dict):
                raise ValueError('Bad Gold reference: ' + str(gold_ref))
            validate_semantic_iri(term.get('iri'), 'BANKLAB')
            element_type = term.get('element_type')
            if element_type != ('CLASS' if scope == 'DATASET' else 'DATATYPE_PROPERTY'):
                raise ValueError('Invalid local ontology element type for ' + gold_ref)
            if term.get('semantic_tier') not in ('BUSINESS','DERIVED','TECHNICAL'):
                raise ValueError('Missing semantic tier: ' + gold_ref)
            if term.get('status') != 'DRAFT' or not term.get('label') or not term.get('definition'):
                raise ValueError('Local terms must be fully described and DRAFT: ' + gold_ref)
            # Reusing an IRI with different definitions is an ontology collision.
            previously = iri_index.get(term['iri'])
            if previously and previously != (term['label'],term['definition'],term['element_type']):
                raise ValueError('Contradictory local term definition: ' + term['iri'])
            iri_index[term['iri']] = (term['label'],term['definition'],term['element_type'])
    return docs


def build_semantic_proposals(discovered_assets, definitions=None, fibo_proposals=None):
    """Draft mappings only for actual Gold assets and actual live column headers.

    No row with an invented column, guessed FIBO IRI or inferred join is emitted.
    """
    defs = load_definitions() if definitions is None else definitions
    if fibo_proposals is None:
        from .redesign_catalog import load_annotations
        fibo_proposals = load_annotations().get('fibo_proposals', [])
    physical = {}
    for asset in discovered_assets:
        if asset['schema_name'] != 'gold':
            raise ValueError('Non-Gold object is not permitted for semantic mapping')
        key = 'gold.'+asset['object_name']
        physical[key] = set(field['column_name'] for field in asset['fields'])
    results = []
    for asset in discovered_assets:
        asset_ref = 'gold.' + asset['object_name']
        term = defs['asset_terms'].get(asset_ref)
        if term:
            results.append(_local_row(asset_ref, None, term))
        for field in asset['fields']:
            col = field['column_name']
            term = defs['field_terms'].get(asset_ref + '.' + col)
            if term:
                results.append(_local_row(asset_ref, col, term))
    for cand in fibo_proposals:
        asset_ref = cand['asset']
        if asset_ref not in physical:
            continue
        col = cand.get('field')
        if col and col not in physical[asset_ref]:
            continue
        validate_semantic_iri(cand['target_iri'], 'FIBO')
        results.append({'asset':asset_ref, 'field':col, 'mapping_scope':cand['mapping_scope'],
                        'iri_source':'FIBO','element_type':cand['fibo_element_type'],
                        'target_iri':cand['target_iri'],'mapping_relation':cand['mapping_relation'],
                        'label':cand['target_iri'].rsplit('/',1)[-1],
                        'definition':'Candidate FIBO relationship; read imported ontology definition for meaning.',
                        'semantic_tier':'BUSINESS','rationale':cand.get('rationale',''),
                        'status':'PROPOSED','ontology_ledger':'bank/fibo'})
    return results


def _local_row(asset_ref, col, term):
    return {'asset':asset_ref, 'field':col,'mapping_scope':'FIELD' if col else 'DATASET',
            'iri_source':'BANKLAB', 'element_type':term['element_type'],
            'target_iri':term['iri'],'mapping_relation':'LOCAL_DEFINITION',
            'label':term['label'],'definition':term['definition'],
            'semantic_tier':term['semantic_tier'],'rationale':term['rationale'],
            'status':'DRAFT','ontology_ledger':''}


def assess_coverage(discovered_assets, proposals):
    by_field = {(p['asset'],p['field']):[] for p in proposals if p['field']}
    for p in proposals:
        if p['field']:
            by_field[(p['asset'],p['field'])].append(p)
    rows=[]
    for asset in discovered_assets:
        name='gold.' + asset['object_name']
        for f in asset['fields']:
            proposals_for=by_field.get((name,f['column_name']),[])
            local=next((p for p in proposals_for if p['iri_source']=='BANKLAB'),None)
            fibo=[p for p in proposals_for if p['iri_source']=='FIBO']
            rows.append({'Gold dataset':name,'Gold column':f['column_name'],
                         'Business definition':f.get('business_definition',''),
                         'Primary IRI':local['target_iri'] if local else '',
                         'Ontology source':'BANKLAB' if local else 'NOT_ASSESSED',
                         'Element type':local['element_type'] if local else '',
                         'Semantic tier':local['semantic_tier'] if local else '',
                         'FIBO candidate IRIs':'; '.join(p['target_iri'] for p in fibo),
                         'Mapping status':'DRAFT — NOT REGISTERED' if local else 'NOT_ASSESSED'})
    return rows


def register_iri_mappings(cur, discovered_assets, bound_ids, fibo_proposals=None):
    """Register Gold-specific draft mappings in the SAME transaction as catalogue sync.

    Approved/verified existing mappings are never overwritten or auto-created.
    Idempotence is enforced by a unique expression index + ON CONFLICT DO NOTHING.
    """
    for stmt in (s.strip() for s in SEMANTIC_DDL.split(';') if s.strip()):
        cur.execute(stmt)
    proposed=build_semantic_proposals(discovered_assets, fibo_proposals=fibo_proposals)
    inserted = 0
    for p in proposed:
        bound = bound_ids.get(p['asset'])
        if not bound:
            continue
        field_id = bound['fields'].get(p['field']) if p['field'] else None
        if p['field'] and not field_id:
            continue
        from uuid import uuid4
        cur.execute('''INSERT INTO meta.banklab_v2_iri_mappings
          (iri_mapping_id,asset_id,field_id,mapping_scope,iri_source,element_type,
           target_iri,mapping_relation,label,definition,semantic_tier,rationale,status,ontology_ledger)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
          ON CONFLICT DO NOTHING''',
          ('IRI-MAP-'+str(uuid4()),bound['asset_id'],field_id,p['mapping_scope'],
           p['iri_source'],p['element_type'],p['target_iri'],p['mapping_relation'],
           p['label'],p['definition'],p['semantic_tier'],p['rationale'],p['status'],p['ontology_ledger']))
        inserted+=max(cur.rowcount,0)
    return {'iris_registered':inserted,
            'local_terms_proposed':sum(p['iri_source']=='BANKLAB' for p in proposed),
            'fibo_candidates_proposed':sum(p['iri_source']=='FIBO' for p in proposed),
            'missing_gold_field_assessments':sum(not bool(r['Primary IRI'])
                for r in assess_coverage(discovered_assets,proposed))}


def registered_iri_mappings():
    from . import postgres as pg
    return pg._read('''SELECT m.iri_mapping_id,m.mapping_scope,m.iri_source,m.element_type,
           m.target_iri,m.mapping_relation,m.label,m.definition,m.semantic_tier,
           m.rationale,m.status,m.ontology_loaded,m.ontology_ledger,m.verified_at,
           m.verification_note,m.approved_by,m.is_active,
           a.asset_id,a.object_name,a.active AS asset_active,
           f.field_id,f.column_name,f.active AS field_active
        FROM meta.banklab_v2_iri_mappings m
        JOIN meta.banklab_v2_catalog_assets a ON m.asset_id=a.asset_id
        LEFT JOIN meta.banklab_v2_catalog_fields f ON m.field_id=f.field_id
        ORDER BY a.object_name,f.ordinal_position,m.iri_source DESC,m.target_iri''')


def export_local_jsonld(definitions=None):
    """Portable OWL/RDFS draft. NOT loaded in Fluree until an explicit Stage 3 import."""
    defs=load_definitions() if definitions is None else definitions
    graph=[{'@id':LOCAL_NAMESPACE, '@type':'owl:Ontology',
            'owl:versionInfo':'0.3.4-draft',
            'rdfs:label':'BankLab Gold local semantic extension',
            'rdfs:comment':'Synthetic, draft concepts for BankLab Gold data; not asserted equivalent to FIBO.'}]
    for asset_ref, term in defs['asset_terms'].items():
        graph.append({'@id':term['iri'], '@type':'owl:Class',
                      'rdfs:label':term['label'],'rdfs:comment':term['definition'],
                      'rdfs:isDefinedBy':{'@id':LOCAL_NAMESPACE.rstrip('/')}})
    for field_ref, term in defs['field_terms'].items():
        asset_ref=field_ref.rsplit('.',1)[0]
        parent=defs['asset_terms'].get(asset_ref)
        if not parent:
            raise ValueError('Cannot export property with missing Gold dataset class: '+field_ref)
        graph.append({'@id':term['iri'], '@type':'owl:DatatypeProperty',
                      'rdfs:label':term['label'],'rdfs:comment':term['definition'],
                      'rdfs:domain':{'@id':parent['iri']},
                      'rdfs:isDefinedBy':{'@id':LOCAL_NAMESPACE.rstrip('/')}})
    return {'@context':{
        'owl':'http://www.w3.org/2002/07/owl#',
        'rdfs':'http://www.w3.org/2000/01/rdf-schema#',
        'xsd':'http://www.w3.org/2001/XMLSchema#'},
        '@graph':graph}


def main(argv=None):
    p=argparse.ArgumentParser(description='BankLab synthetic Gold ontology IRI definitions (read-only)')
    p.add_argument('--export-jsonld',type=Path,help='Write draft BankLab ontology terms as JSON-LD; does not load Fluree')
    a=p.parse_args(argv)
    d=load_definitions()
    print(json.dumps({'local_dataset_class_IRIs':len(d['asset_terms']),
                      'local_gold_column_IRIs':len(d['field_terms']),
                      'status':'DRAFT; requires business approval; not loaded into Fluree'},indent=2))
    if a.export_jsonld:
        dest=a.export_jsonld
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(json.dumps(export_local_jsonld(d),indent=2)+'\n',encoding='utf-8')
        print('Wrote draft JSON-LD:',str(dest))


if __name__=='__main__':
    main()
