"""BankLab Stage 2: live Gold schema discovery and governed catalogue registration.

No agent-specific SQL, production source writes or implied approvals. This module
reads all visible Gold objects; --apply writes ONLY meta.banklab_v2_catalog_*.
Every field gets a durable generated ID on first publication. A physical rename
requires an explicitly reviewed rebind; silently guessing renames is forbidden.
"""
import argparse
import json
import uuid
from pathlib import Path
from urllib.parse import urlparse

import yaml
from psycopg import connect
from psycopg.rows import dict_row

from . import postgres as pg
from .config import settings

ROOT = Path(__file__).resolve().parent.parent
ANNOTATIONS = ROOT / 'reference' / 'redesign_gold_annotations.yaml'

GOLD_SCHEMA_SQL = """
SELECT t.table_schema AS schema_name, t.table_name AS object_name,
       t.table_type AS object_kind, c.column_name, c.ordinal_position,
       c.data_type, c.udt_name,
       (c.is_nullable = 'YES') AS is_nullable
FROM information_schema.tables t
JOIN information_schema.columns c ON c.table_schema=t.table_schema
 AND c.table_name=t.table_name
WHERE t.table_schema='gold' AND t.table_type IN ('BASE TABLE', 'VIEW')
ORDER BY t.table_name, c.ordinal_position
"""

CATALOG_DDL = """
CREATE SCHEMA IF NOT EXISTS meta;
CREATE TABLE IF NOT EXISTS meta.banklab_v2_catalog_assets (
  asset_id TEXT PRIMARY KEY,
  schema_name TEXT NOT NULL DEFAULT 'gold' CHECK (schema_name='gold'),
  object_name TEXT NOT NULL,
  object_kind TEXT NOT NULL,
  business_name TEXT NOT NULL DEFAULT '',
  business_definition TEXT NOT NULL DEFAULT '',
  business_grain TEXT NOT NULL DEFAULT '',
  proposed_owner TEXT NOT NULL DEFAULT '',
  data_classification TEXT NOT NULL DEFAULT 'UNCLASSIFIED',
  lineage_note TEXT NOT NULL DEFAULT '',
  governance_status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (governance_status IN ('DRAFT','IN_REVIEW','APPROVED','REJECTED')),
  active BOOLEAN NOT NULL DEFAULT TRUE,
  first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(schema_name,object_name)
);
CREATE TABLE IF NOT EXISTS meta.banklab_v2_catalog_fields (
  field_id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_assets(asset_id),
  column_name TEXT NOT NULL,
  ordinal_position INTEGER NOT NULL,
  data_type TEXT NOT NULL,
  udt_name TEXT NOT NULL,
  nullable BOOLEAN NOT NULL,
  business_name TEXT NOT NULL DEFAULT '',
  business_definition TEXT NOT NULL DEFAULT '',
  semantic_role TEXT NOT NULL DEFAULT '',
  key_role TEXT NOT NULL DEFAULT '',
  dq_rule_refs TEXT NOT NULL DEFAULT '',
  lineage_note TEXT NOT NULL DEFAULT '',
  governance_status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (governance_status IN ('DRAFT','IN_REVIEW','APPROVED','REJECTED')),
  active BOOLEAN NOT NULL DEFAULT TRUE,
  first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(asset_id,column_name)
);
CREATE INDEX IF NOT EXISTS banklab_v2_catalog_fields_asset_idx
  ON meta.banklab_v2_catalog_fields (asset_id);
CREATE TABLE IF NOT EXISTS meta.banklab_v2_fibo_mappings (
  mapping_id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_assets(asset_id),
  field_id TEXT REFERENCES meta.banklab_v2_catalog_fields(field_id),
  mapping_scope TEXT NOT NULL CHECK (mapping_scope IN ('DATASET','FIELD','RELATIONSHIP')),
  concept_role TEXT NOT NULL DEFAULT '',
  fibo_element_type TEXT NOT NULL CHECK (fibo_element_type IN ('CLASS','OBJECT_PROPERTY','DATATYPE_PROPERTY','CONCEPT_PATH')),
  target_iri TEXT NOT NULL,
  mapping_relation TEXT NOT NULL CHECK (mapping_relation IN ('EXACT','RELATED','BROADER','NARROWER','VALUE_OF','UNRESOLVED')),
  status TEXT NOT NULL DEFAULT 'PROPOSED' CHECK (status IN ('PROPOSED','IRI_VERIFIED','SEMANTICALLY_APPROVED','UNRESOLVED','REJECTED')),
  rationale TEXT NOT NULL DEFAULT '',
  ontology_ledger TEXT NOT NULL DEFAULT 'bank/fibo',
  verification_note TEXT NOT NULL DEFAULT '',
  verifier TEXT NOT NULL DEFAULT '',
  verified_at TIMESTAMPTZ,
  approved_by TEXT NOT NULL DEFAULT '',
  UNIQUE(asset_id, field_id, mapping_scope, target_iri, concept_role)
);
CREATE TABLE IF NOT EXISTS meta.banklab_v2_catalog_rebindings (
  change_id TEXT PRIMARY KEY,
  field_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_fields(field_id),
  old_column_name TEXT NOT NULL,
  new_column_name TEXT NOT NULL,
  reason TEXT NOT NULL,
  requested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS meta.banklab_v2_gold_relationships (
  relationship_id TEXT PRIMARY KEY,
  source_asset_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_assets(asset_id),
  source_field_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_fields(field_id),
  target_asset_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_assets(asset_id),
  target_field_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_fields(field_id),
  relationship_type TEXT NOT NULL,
  cardinality TEXT NOT NULL,
  governance_status TEXT NOT NULL DEFAULT 'PROPOSED' CHECK (governance_status IN ('PROPOSED','APPROVED','REJECTED')),
  rationale TEXT NOT NULL DEFAULT ''
);
"""


def load_annotations(path=ANNOTATIONS):
    data = yaml.safe_load(Path(path).read_text(encoding='utf-8')) or {}
    if not isinstance(data.get('gold_assets', {}), dict):
        raise ValueError('gold_assets in annotation file must be a mapping')
    if not isinstance(data.get('fibo_proposals', []), list):
        raise ValueError('fibo_proposals must be a list')
    return data


def discover_gold_schema(rows=None):
    """Enumerate EVERY accessible Gold asset/column; never assume field headers."""
    raw = pg._read(GOLD_SCHEMA_SQL) if rows is None else rows
    assets = {}
    for r in raw:
        if r['schema_name'] != 'gold':
            raise ValueError('Only Gold data is eligible for this catalogue')
        name = r['object_name']
        if not name or not r['column_name']:
            raise ValueError('Catalogue discovery returned an unnamed object or column')
        obj = assets.setdefault(name, {
            'schema_name': 'gold', 'object_name': name,
            'object_kind': r['object_kind'], 'fields': []
        })
        if obj['object_kind'] != r['object_kind']:
            raise ValueError('Inconsistent Gold asset object kind')
        obj['fields'].append({
            'column_name': r['column_name'], 'ordinal_position': int(r['ordinal_position']),
            'data_type': r['data_type'], 'udt_name': r['udt_name'],
            'nullable': bool(r['is_nullable'])
        })
    for obj in assets.values():
        obj['fields'].sort(key=lambda f: f['ordinal_position'])
        names = [f['column_name'] for f in obj['fields']]
        if len(names) != len(set(names)):
            raise ValueError('Duplicate column names in Gold discovery')
    return [assets[key] for key in sorted(assets)]


def enriched_preview(assets, annotations=None):
    """Pure structured preview; draft descriptions remain distinct from approval."""
    notes = annotations if annotations is not None else load_annotations()
    all_notes = notes.get('gold_assets', {})
    out = []
    for asset in assets:
        key = 'gold.' + asset['object_name']
        curated = all_notes.get(key) or {}
        result = {**asset, 'business_name': curated.get('business_name',''),
                  'business_definition': curated.get('business_definition',''),
                  'business_grain': curated.get('business_grain',''),
                  'proposed_owner': curated.get('proposed_owner',''),
                  'data_classification': curated.get('data_classification','UNCLASSIFIED'),
                  'lineage_note': curated.get('lineage_note',''),
                  'governance_status': 'DRAFT', 'metadata_origin': 'CURATED_DRAFT' if curated else 'TECHNICAL_ONLY'}
        result['fields'] = [
            {**field,
             **{k: (curated.get('fields',{}).get(field['column_name'],{}).get(k) or '')
                for k in ('business_name','business_definition','semantic_role','key_role','dq_rule_refs','lineage_note')},
             'governance_status':'DRAFT',
             'metadata_origin':'CURATED_DRAFT' if field['column_name'] in curated.get('fields',{}) else 'TECHNICAL_ONLY'}
            for field in asset['fields']
        ]
        out.append(result)
    return out


def _new_id(prefix):
    return prefix + '-' + str(uuid.uuid4())


def _connect():
    if not settings.pg_dsn:
        raise RuntimeError('BANKLAB_PG_DSN is required to register Stage 2 metadata')
    return connect(settings.pg_dsn, autocommit=False, connect_timeout=5, row_factory=dict_row)


def _ensure_stage1_present(assets):
    # Require the real Stage 1 Gold view, not a plausible fabricated schema.
    if not any(a['object_name']=='banklab_v2_credit_facilities' for a in assets):
        raise RuntimeError('Stage 1 Gold view not found. Publish Stage 1 first; no catalogue changes made.')


def register_gold_catalog(assets=None, annotations=None):
    """Explicit --apply only. Preserve IDs/descriptions; mark vanished headers inactive.

    Reuse existing stable refs by (Gold asset, column). A physical rename is NOT
    inferred: it requires manual review and rebind before agent use.
    """
    discovered = discover_gold_schema() if assets is None else assets
    _ensure_stage1_present(discovered)
    docs = enriched_preview(discovered, annotations)
    notes = load_annotations() if annotations is None else annotations
    applied = {'assets_added':0,'fields_added':0,'fields_marked_inactive':0,
               'assets_marked_inactive':0,'fibo_proposals_added':0,'visible_gold_assets':len(discovered),
               'visible_gold_fields':sum(len(a['fields']) for a in discovered)}
    bound_ids = {}
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('lock_timeout', %s, true)", ('5000ms',))
            cur.execute("SELECT set_config('statement_timeout', %s, true)", ('15000ms',))
            for statement in [s.strip() for s in CATALOG_DDL.split(';') if s.strip()]:
                cur.execute(statement)
            cur.execute('SELECT asset_id,schema_name,object_name FROM meta.banklab_v2_catalog_assets')
            old_assets = {(r['schema_name'],r['object_name']):r['asset_id'] for r in cur.fetchall()}
            cur.execute('SELECT field_id,asset_id,column_name FROM meta.banklab_v2_catalog_fields')
            old_fields = {(r['asset_id'],r['column_name']):r['field_id'] for r in cur.fetchall()}
            current_asset_ids=set()
            current_field_ids=set()
            for obj in docs:
                key=('gold',obj['object_name'])
                asset_id = old_assets.get(key)
                if asset_id is None:
                    asset_id=_new_id('GOLD-DS')
                    cur.execute('''INSERT INTO meta.banklab_v2_catalog_assets
                      (asset_id,schema_name,object_name,object_kind,business_name,business_definition,
                       business_grain,proposed_owner,data_classification,lineage_note)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                      (asset_id,'gold',obj['object_name'],obj['object_kind'],obj['business_name'],
                       obj['business_definition'],obj['business_grain'],obj['proposed_owner'],
                       obj['data_classification'],obj['lineage_note']))
                    applied['assets_added']+=1
                else:
                    cur.execute('''UPDATE meta.banklab_v2_catalog_assets SET active=TRUE,last_seen=now(),
                            object_kind=%s,
                            business_name=CASE WHEN governance_status='DRAFT' THEN
                              COALESCE(NULLIF(%s,''),business_name) ELSE business_name END,
                            business_definition=CASE WHEN governance_status='DRAFT' THEN
                              COALESCE(NULLIF(%s,''),business_definition) ELSE business_definition END,
                            business_grain=CASE WHEN governance_status='DRAFT' THEN
                              COALESCE(NULLIF(%s,''),business_grain) ELSE business_grain END,
                            proposed_owner=CASE WHEN governance_status='DRAFT' THEN
                              COALESCE(NULLIF(%s,''),proposed_owner) ELSE proposed_owner END,
                            lineage_note=CASE WHEN governance_status='DRAFT' THEN
                              COALESCE(NULLIF(%s,''),lineage_note) ELSE lineage_note END,
                            data_classification=CASE WHEN governance_status='DRAFT' THEN
                              COALESCE(NULLIF(%s,''),data_classification) ELSE data_classification END
                            WHERE asset_id=%s''',(obj['object_kind'],obj['business_name'],
                                obj['business_definition'],obj['business_grain'],
                                obj['proposed_owner'],obj['lineage_note'],
                                obj['data_classification'],asset_id))
                current_asset_ids.add(asset_id)
                bound_ids['gold.'+obj['object_name']] = {'asset_id':asset_id,'fields':{}}
                for field in obj['fields']:
                    key=(asset_id,field['column_name'])
                    field_id=old_fields.get(key)
                    if field_id is None:
                        field_id=_new_id('GOLD-ATTR')
                        cur.execute('''INSERT INTO meta.banklab_v2_catalog_fields
                          (field_id,asset_id,column_name,ordinal_position,data_type,udt_name,nullable,
                           business_name,business_definition,semantic_role,key_role,dq_rule_refs,lineage_note)
                          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                          (field_id,asset_id,field['column_name'],field['ordinal_position'],field['data_type'],
                           field['udt_name'],field['nullable'],field['business_name'],field['business_definition'],
                           field['semantic_role'],field['key_role'],field['dq_rule_refs'],field['lineage_note']))
                        applied['fields_added']+=1
                    else:
                        cur.execute('''UPDATE meta.banklab_v2_catalog_fields SET active=TRUE,last_seen=now(),
                          ordinal_position=%s,data_type=%s,udt_name=%s,nullable=%s,
                          business_name=CASE WHEN governance_status='DRAFT' THEN
                            COALESCE(NULLIF(%s,''),business_name) ELSE business_name END,
                          business_definition=CASE WHEN governance_status='DRAFT' THEN
                            COALESCE(NULLIF(%s,''),business_definition) ELSE business_definition END,
                          semantic_role=CASE WHEN governance_status='DRAFT' THEN
                            COALESCE(NULLIF(%s,''),semantic_role) ELSE semantic_role END,
                          key_role=CASE WHEN governance_status='DRAFT' THEN
                            COALESCE(NULLIF(%s,''),key_role) ELSE key_role END,
                          dq_rule_refs=CASE WHEN governance_status='DRAFT' THEN
                            COALESCE(NULLIF(%s,''),dq_rule_refs) ELSE dq_rule_refs END,
                          lineage_note=CASE WHEN governance_status='DRAFT' THEN
                            COALESCE(NULLIF(%s,''),lineage_note) ELSE lineage_note END
                          WHERE field_id=%s''',(field['ordinal_position'],field['data_type'],
                                field['udt_name'],field['nullable'],field['business_name'],
                                field['business_definition'],field['semantic_role'],field['key_role'],
                                field['dq_rule_refs'],field['lineage_note'],field_id))
                    current_field_ids.add(field_id)
                    bound_ids['gold.'+obj['object_name']]['fields'][field['column_name']]=field_id
            if current_asset_ids:
                cur.execute('''UPDATE meta.banklab_v2_catalog_assets SET active=FALSE
                      WHERE active=TRUE AND NOT (asset_id = ANY(%s))''', (list(current_asset_ids),))
                applied['assets_marked_inactive']=cur.rowcount
            if current_field_ids:
                cur.execute('''UPDATE meta.banklab_v2_catalog_fields SET active=FALSE
                      WHERE active=TRUE AND NOT (field_id = ANY(%s))''', (list(current_field_ids),))
                applied['fields_marked_inactive']=cur.rowcount
            for proposal in notes.get('fibo_proposals',[]):
                asset_key=('gold',proposal['asset'].replace('gold.','',1))
                aid = old_assets.get(asset_key)
                if aid is None:
                    # Newly inserted asset (old lookup was collected before inserts).
                    cur.execute('''SELECT asset_id FROM meta.banklab_v2_catalog_assets
                                   WHERE schema_name=%s AND object_name=%s''',asset_key)
                    item=cur.fetchone()
                    aid=item['asset_id'] if item else None
                if aid is None or aid not in current_asset_ids:
                    continue
                target_field = proposal.get('field')
                fid = None
                if target_field:
                    cur.execute('''SELECT field_id FROM meta.banklab_v2_catalog_fields
                                   WHERE asset_id=%s AND column_name=%s AND active=TRUE''',(aid,target_field))
                    item=cur.fetchone()
                    if not item:
                        continue
                    fid=item['field_id']
                iri=proposal['target_iri']
                validate_iri(iri)
                cur.execute('''SELECT mapping_id FROM meta.banklab_v2_fibo_mappings
                   WHERE asset_id=%s AND field_id IS NOT DISTINCT FROM %s
                   AND mapping_scope=%s AND target_iri=%s AND concept_role=%s''',
                   (aid,fid,proposal['mapping_scope'],iri,proposal.get('concept_role','')))
                if cur.fetchone():
                    continue
                cur.execute('''INSERT INTO meta.banklab_v2_fibo_mappings
                  (mapping_id,asset_id,field_id,mapping_scope,concept_role,fibo_element_type,
                   target_iri,mapping_relation,rationale)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                  (_new_id('FIBO-MAP'),aid,fid,proposal['mapping_scope'],proposal.get('concept_role',''),
                   proposal['fibo_element_type'],iri,proposal['mapping_relation'],proposal.get('rationale','')))
                applied['fibo_proposals_added']+=1
            # Stage 2.4: register separate, explicit local IRIs and optional
            # FIBO candidates against the stable Gold IDs just published.
            # Same transaction, so a failure cannot leave half a catalogue.
            from .redesign_iri import register_iri_mappings
            applied.update(register_iri_mappings(cur, discovered, bound_ids,
                                                notes.get('fibo_proposals', [])))
    return applied


def verify_registered_mapping_iris():
    """Explicitly refresh technical IRI existence; NEVER semantically approve.

    Fluree is consulted before the registry transaction. Any Fluree outage stops
    the batch without manufacturing successful ontology evidence.
    """
    from .redesign_fibo_live import verify_iri
    candidates=pg._read('''SELECT m.mapping_id,m.target_iri,m.fibo_element_type
       FROM meta.banklab_v2_fibo_mappings m
       JOIN meta.banklab_v2_catalog_assets a ON a.asset_id=m.asset_id
       LEFT JOIN meta.banklab_v2_catalog_fields f ON f.field_id=m.field_id
       WHERE a.active=TRUE AND (f.field_id IS NULL OR f.active=TRUE)
         AND m.status IN ('PROPOSED','IRI_VERIFIED','UNRESOLVED')
       ORDER BY m.mapping_id''')
    results=[]
    for m in candidates:
        evidence=verify_iri(m['target_iri'])
        exists=evidence['status']=='FOUND_IN_FLUREE'
        kinds=[str(t['kind']).lower().replace('_','').replace(' ','') for t in evidence['terms']]
        expected=m['fibo_element_type'].lower().replace('_','')
        matches=any(expected in k for k in kinds)
        status='IRI_VERIFIED' if exists and matches else 'UNRESOLVED'
        note=('Exact IRI found with matching declared ontology element type'
              if status=='IRI_VERIFIED' else
              'IRI not found in selected slice or its element type differs from proposal')
        results.append({'mapping_id':m['mapping_id'],'status':status,
                        'note':note,'ledger':evidence['ledger']})
    with _connect() as conn:
        with conn.cursor() as cur:
            for r in results:
                cur.execute('''UPDATE meta.banklab_v2_fibo_mappings
                    SET status=%s, verification_note=%s, ontology_ledger=%s,
                    verifier='LIVE_FLUREE_EXACT_IRI', verified_at=now()
                    WHERE mapping_id=%s AND status IN ('PROPOSED','IRI_VERIFIED','UNRESOLVED')''',
                    (r['status'],r['note'],r['ledger'],r['mapping_id']))
    return results


def rebind_gold_field(field_id, to_column, reason, discovered=None):
    """Explicit reviewed physical rename: retain stable ID, reset approval state."""
    if not field_id.startswith('GOLD-ATTR-') or len(field_id)>100:
        raise ValueError('Invalid stable field ID')
    if not to_column or len(to_column)>128:
        raise ValueError('Specify a new physical Gold column')
    if len(reason.strip())<12:
        raise ValueError('Supply a meaningful reason for the rename')
    assets = discover_gold_schema() if discovered is None else discovered
    by_name = {a['object_name']:a for a in assets}
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute('''SELECT f.field_id, f.asset_id, f.column_name, f.data_type, f.udt_name,
                          a.object_name FROM meta.banklab_v2_catalog_fields f
                          JOIN meta.banklab_v2_catalog_assets a ON f.asset_id=a.asset_id
                          WHERE f.field_id=%s FOR UPDATE''',(field_id,))
            old=cur.fetchone()
            if not old:
                raise ValueError('Unknown catalogue field ID')
            asset=by_name.get(old['object_name'])
            if not asset:
                raise ValueError('Gold asset no longer present: cannot rebind')
            physical={f['column_name']:f for f in asset['fields']}
            if old['column_name'] in physical:
                raise ValueError('Old physical column still exists. This is not a rename.')
            if to_column not in physical:
                raise ValueError('New Gold physical column does not exist')
            new=physical[to_column]
            if (new['data_type'],new['udt_name'])!=(old['data_type'],old['udt_name']):
                raise ValueError('Physical type changed: manual semantic review needed')
            cur.execute('''SELECT field_id FROM meta.banklab_v2_catalog_fields
                WHERE asset_id=%s AND column_name=%s''',(old['asset_id'],to_column))
            if cur.fetchone():
                raise ValueError('New field already registered; reconcile duplicate catalogue records manually')
            cur.execute('''UPDATE meta.banklab_v2_catalog_fields SET column_name=%s,
                ordinal_position=%s,nullable=%s,governance_status='DRAFT',active=TRUE,last_seen=now()
                WHERE field_id=%s''',(to_column,new['ordinal_position'],new['nullable'],field_id))
            cur.execute('''UPDATE meta.banklab_v2_fibo_mappings
                SET status='PROPOSED',approved_by='',verification_note='Rebind requires semantic review',
                verified_at=NULL,verifier='' WHERE field_id=%s AND status != 'REJECTED' ''',(field_id,))
            cur.execute('''INSERT INTO meta.banklab_v2_catalog_rebindings
                (change_id,field_id,old_column_name,new_column_name,reason)
                VALUES (%s,%s,%s,%s,%s)''',(_new_id('GOLD-CHANGE'),field_id,old['column_name'],to_column,reason.strip()))
            return {'field_id':field_id,'old_column':old['column_name'],
                    'new_column':to_column,'status':'DRAFT_REVIEW_REQUIRED'}


def registered_catalog():
    assets=pg._read('''SELECT asset_id,schema_name,object_name,object_kind,business_name,
       business_definition,business_grain,proposed_owner,data_classification,lineage_note,governance_status,active
       FROM meta.banklab_v2_catalog_assets ORDER BY object_name''')
    fields=pg._read('''SELECT f.field_id,f.asset_id,f.column_name,f.ordinal_position,
       f.data_type,f.udt_name,f.nullable,f.business_name,f.business_definition,
       f.semantic_role,f.key_role,f.dq_rule_refs,f.lineage_note,f.governance_status,f.active
       FROM meta.banklab_v2_catalog_fields f
       ORDER BY f.asset_id,f.ordinal_position''')
    return {'assets':assets,'fields':fields}


def registered_mappings():
    return pg._read('''SELECT m.mapping_id,m.mapping_scope,m.concept_role,m.fibo_element_type,
        m.target_iri,m.mapping_relation,m.status,m.rationale,m.ontology_ledger,
        m.verification_note,m.verifier,m.verified_at,m.approved_by,
        a.asset_id,a.object_name,f.field_id,f.column_name
        FROM meta.banklab_v2_fibo_mappings m
        JOIN meta.banklab_v2_catalog_assets a ON a.asset_id=m.asset_id
        LEFT JOIN meta.banklab_v2_catalog_fields f ON f.field_id=m.field_id
        ORDER BY a.object_name,f.ordinal_position,m.mapping_id''')


def registered_relationships():
    return pg._read('''SELECT r.relationship_id,r.relationship_type,r.cardinality,r.governance_status,
        r.rationale,r.source_asset_id,r.source_field_id,r.target_asset_id,r.target_field_id
        FROM meta.banklab_v2_gold_relationships r ORDER BY r.relationship_id''')


def validate_iri(iri):
    parsed=urlparse(str(iri))
    if parsed.scheme != 'https' or parsed.netloc != 'spec.edmcouncil.org' or not parsed.path.startswith('/fibo/ontology/'):
        raise ValueError('Expected exact official FIBO HTTPS ontology IRI; no guessing allowed')
    if any(c.isspace() for c in iri):
        raise ValueError('IRI contains whitespace')
    return iri


def ontology_fallback(mapping=None, metadata=None, ontology_available=False):
    """Policy prototype for future agent: no mapping does not block approved metadata."""
    m=mapping or {}
    b=metadata or {}
    if m.get('status') == 'REJECTED':
        return 'BLOCK_INVALID_MAPPING'
    if m.get('status') == 'SEMANTICALLY_APPROVED' and ontology_available:
        return 'METADATA_AND_FIBO'
    if b.get('governance_status') == 'APPROVED' and b.get('business_definition'):
        return 'APPROVED_METADATA_ONLY'
    return 'NEEDS_GOVERNANCE_REVIEW'


def run_cli(args=None):
    parser=argparse.ArgumentParser(description='BankLab Stage 2 Gold catalogue synchronisation')
    parser.add_argument('--apply',action='store_true',help='Register discovered Gold data in isolated meta tables')
    parser.add_argument('--verify-mappings',action='store_true',help='Check proposed FIBO IRIs live and record only IRI existence/type')
    parser.add_argument('--rebind-field',help='Stable ID of Gold column that was explicitly renamed')
    parser.add_argument('--to-column',help='New physical Gold column name, from PostgreSQL schema')
    parser.add_argument('--reason',default='',help='Reason for preserving ID across a Gold physical rename')
    options=parser.parse_args(args)
    if options.verify_mappings:
        if options.apply or options.rebind_field:
            parser.error('--verify-mappings cannot be combined with --apply or --rebind-field')
        print(json.dumps(verify_registered_mapping_iris(),indent=2))
        return
    assets=discover_gold_schema()
    if options.rebind_field:
        if options.apply:
            parser.error('--rebind-field and --apply are separate operations')
        print(json.dumps(rebind_gold_field(options.rebind_field,options.to_column or '',options.reason,assets),indent=2))
        return
    preview=enriched_preview(assets)
    print(json.dumps({'mode':'APPLY' if options.apply else 'PREVIEW_ONLY',
                      'gold_assets':[{'name':a['object_name'],'kind':a['object_kind'],
                                      'columns':len(a['fields']),
                                      'annotation_status':a['metadata_origin']} for a in preview],
                      'column_count':sum(len(a['fields']) for a in preview)},indent=2))
    if options.apply:
        print(json.dumps(register_gold_catalog(assets=assets),indent=2))
    else:
        print('Read-only preview. Use --apply to register DRAFT metadata. No business approvals are granted.')


if __name__=='__main__':
    run_cli()
