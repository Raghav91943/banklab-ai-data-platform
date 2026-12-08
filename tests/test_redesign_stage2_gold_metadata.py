"""Offline Stage 2 tests: live-schema contracts, semantic boundaries and idempotence.

No PostgreSQL writes, Fluree services or Gemini calls in this test module.
"""
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest

from banklab_poc import redesign_catalog as cat
from banklab_poc import redesign_fibo_live as fibo


def schema_rows():
    result=[]
    names={
      'banklab_v2_credit_facilities':('batch_id','source_record_id','facility_id',
          'borrower_party_id','borrower_name','borrower_sector','observed_parent_party_id',
          'as_of_date','currency','commitment_amount','drawn_amount','undrawn_amount',
          'margin_bps','rate_to_gbp','commitment_gbp','drawn_gbp'),
      'banklab_v2_exposure_by_currency':('batch_id','as_of_date','currency','facility_count',
          'original_currency_commitment','total_commitment_gbp'),
    }
    for name, cols in names.items():
        for i,col in enumerate(cols,1):
            datatype='numeric' if ('amount' in col or 'gbp' in col) else 'text'
            result.append({'schema_name':'gold','object_name':name,'object_kind':'VIEW',
                           'column_name':col,'ordinal_position':i,
                           'data_type':datatype,'udt_name':datatype,'is_nullable':True})
    return result


def test_discovery_reads_every_gold_header_from_actual_schema_not_fixed_list():
    rows=schema_rows()
    rows.append({'schema_name':'gold','object_name':'future_gold_product',
                 'object_kind':'BASE TABLE','column_name':'new_uncatalogued_field',
                 'ordinal_position':1,'data_type':'text','udt_name':'text','is_nullable':False})
    out=cat.discover_gold_schema(rows)
    assert len(out)==3
    assert sum(len(a['fields']) for a in out)==len(rows)
    assert out[-1]['fields'][0]['column_name']=='new_uncatalogued_field'
    assert all(a['schema_name']=='gold' for a in out)


def test_gold_schema_discovery_rejects_non_gold():
    rows=schema_rows()
    rows[0]['schema_name']='silver'
    with pytest.raises(ValueError,match='Only Gold'):
        cat.discover_gold_schema(rows)


def test_all_22_stage1_gold_headers_have_draft_business_descriptions():
    notes=cat.load_annotations()
    assets=cat.enriched_preview(cat.discover_gold_schema(schema_rows()),notes)
    assert len(assets)==2
    assert sum(len(a['fields']) for a in assets)==22
    assert all(a['business_definition'] and a['business_grain'] for a in assets)
    assert all(f['business_definition'] and f['semantic_role'] for a in assets for f in a['fields'])
    assert all(f['governance_status']=='DRAFT' for a in assets for f in a['fields'])
    assert all(a['governance_status']=='DRAFT' for a in assets)


def test_unseen_gold_field_is_catalogued_as_technical_only_draft():
    rows=schema_rows()
    rows.append({'schema_name':'gold','object_name':'banklab_v2_credit_facilities',
                 'object_kind':'VIEW','column_name':'renamed_field',
                 'ordinal_position':17,'data_type':'numeric','udt_name':'numeric','is_nullable':True})
    assets=cat.enriched_preview(cat.discover_gold_schema(rows))
    f=next(f for f in assets[0]['fields'] if f['column_name']=='renamed_field')
    assert f['metadata_origin']=='TECHNICAL_ONLY'
    assert not f['business_definition']
    assert f['governance_status']=='DRAFT'


def test_fibo_candidates_not_claimed_verified_or_equivalent():
    props=cat.load_annotations()['fibo_proposals']
    assert len(props)>=1
    assert all(p['mapping_relation']=='RELATED' for p in props)
    assert all(p['fibo_element_type']=='OBJECT_PROPERTY' for p in props)
    assert all(cat.validate_iri(p['target_iri']) for p in props)
    assert all('not' in p['rationale'].lower() or 'pending' in p['rationale'].lower() for p in props)


def test_iri_must_be_exact_official_https():
    assert cat.validate_iri('https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/hasMonetaryAmount')
    for bad in ['http://spec.edmcouncil.org/fibo/ontology/Thing',
                'https://example.org/fibo/ontology/Thing',
                'https://spec.edmcouncil.org/other/Thing',
                'https://spec.edmcouncil.org/fibo/ontology/Space here']:
        with pytest.raises(ValueError):
            cat.validate_iri(bad)


def test_fallback_is_approval_aware_and_refuses_invalid_mapping():
    metadata={'governance_status':'APPROVED','business_definition':'Facility status is the current state'}
    assert cat.ontology_fallback(None,metadata)== 'APPROVED_METADATA_ONLY'
    assert cat.ontology_fallback({'status':'IRI_VERIFIED'},metadata,True)=='APPROVED_METADATA_ONLY'
    assert cat.ontology_fallback({'status':'SEMANTICALLY_APPROVED'},metadata,True)=='METADATA_AND_FIBO'
    assert cat.ontology_fallback({'status':'REJECTED'},metadata,True)=='BLOCK_INVALID_MAPPING'
    assert cat.ontology_fallback({}, {'governance_status':'DRAFT'})=='NEEDS_GOVERNANCE_REVIEW'


def test_no_gold_view_or_existing_silver_mutations_in_stage2_ddl():
    statements=cat.CATALOG_DDL.upper()
    assert 'META.BANKLAB_V2_CATALOG_ASSETS' in statements
    assert 'META.BANKLAB_V2_FIBO_MAPPINGS' in statements
    assert 'CREATE OR REPLACE VIEW GOLD.' not in statements
    assert 'UPDATE SILVER.' not in statements
    assert 'DROP ' not in statements
    assert 'DELETE ' not in statements


def test_stage1_is_required_for_registration():
    with pytest.raises(RuntimeError, match='Stage 1 Gold'):
        cat._ensure_stage1_present([{'object_name':'some_other_gold_view'}])


def test_exact_fluree_lookup_is_read_only_and_keeps_approval_separate(monkeypatch):
    monkeypatch.setattr(fibo.settings.__class__, 'fluree_base', 'http://localhost:8090',raising=False)
    iri='https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/hasMonetaryAmount'
    http=Mock()
    response=Mock()
    response.json.return_value=[['has monetary amount','owl:ObjectProperty']]
    http.post.return_value=response
    found=fibo.verify_iri(iri,session=http)
    assert found['status']=='FOUND_IN_FLUREE'
    assert found['ledger']=='bank/fibo'
    assert 'NOT' in found['note']
    args,kwargs=http.post.call_args
    assert '/fdb/bank/fibo/query' in args[0]
    assert kwargs['json']['where'][0][-1]==iri
    assert kwargs['json']['opts']['limit']<=10
    assert kwargs['timeout']>0


def test_fluree_absence_not_sufficient_to_disprove_fibo_term():
    iri='https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/hasMonetaryAmount'
    http=Mock()
    http.post.return_value.json.return_value=[]
    result=fibo.verify_iri(iri,session=http)
    assert result['status']=='NOT_PRESENT_IN_IMPORTED_SLICE'
    assert 'not proof' in result['note'].lower()


def test_registry_sql_has_stable_ids_not_column_name_as_foreign_key():
    ddl=cat.CATALOG_DDL
    assert 'field_id TEXT PRIMARY KEY' in ddl
    assert 'asset_id TEXT NOT NULL REFERENCES meta.banklab_v2_catalog_assets(asset_id)' in ddl
    assert 'field_id TEXT REFERENCES meta.banklab_v2_catalog_fields(field_id)' in ddl
    assert 'UNIQUE(asset_id,column_name)' in ddl
    assert 'governance_status' in ddl
    assert 'meta.banklab_v2_catalog_rebindings' in ddl


def test_stage2_ui_has_two_subtabs_and_plain_english_explanation():
    ui=Path(cat.ROOT/'banklab_poc'/'redesign_tab2.py').read_text()
    assert '2A · Gold Metadata Catalogue' in ui
    assert '2B · Metadata ↔ Ontology IRI Mapping' in ui
    assert 'Ontology Explorer' in ui
    assert 'Datatype property' in ui
    assert 'IRI' in ui
    assert 'Data contract and quality requirements' in ui


def test_stage2_overlay_keeps_stage1_three_visible_layers():
    app=Path(cat.ROOT/'app_redesign.py').read_text()
    assert 'Bronze — Actual raw records' in app
    assert 'Silver — Actual validated records' in app
    assert 'Gold — Actual curated data' in app
    assert 'from banklab_poc.redesign_tab2 import render' in app


class FakeCursor:
    def __init__(self,db):
        self.db=db
        self.result=[]
        self.rowcount=0
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def execute(self, sql, params=None):
        q=' '.join(sql.lower().split())
        self.result=[]
        self.rowcount=0
        if q.startswith('select asset_id,schema_name,object_name'):
            self.result=list(self.db.assets.values())
        elif q.startswith('select field_id,asset_id,column_name'):
            self.result=list(self.db.fields.values())
        elif q.startswith('select asset_id from meta.banklab_v2_catalog_assets'):
            self.result=[a for a in self.db.assets.values() if a['schema_name']==params[0] and a['object_name']==params[1]]
        elif q.startswith('select field_id from meta.banklab_v2_catalog_fields'):
            self.result=[f for f in self.db.fields.values() if f['asset_id']==params[0] and f['column_name']==params[1]]
        elif q.startswith('select mapping_id from meta.banklab_v2_fibo_mappings'):
            self.result=[m for m in self.db.mappings.values() if m['asset_id']==params[0] and m['field_id']==params[1] and m['mapping_scope']==params[2] and m['target_iri']==params[3] and m['concept_role']==params[4]]
        elif q.startswith('insert into meta.banklab_v2_catalog_assets'):
            self.db.assets[params[0]]={'asset_id':params[0],'schema_name':params[1],'object_name':params[2]}
        elif q.startswith('insert into meta.banklab_v2_catalog_fields'):
            self.db.fields[params[0]]={'field_id':params[0],'asset_id':params[1],'column_name':params[2]}
        elif q.startswith('insert into meta.banklab_v2_fibo_mappings'):
            self.db.mappings[params[0]]={'mapping_id':params[0],'asset_id':params[1],
                    'field_id':params[2],'mapping_scope':params[3], 'concept_role':params[4],
                    'target_iri':params[6]}
        elif q.startswith('update meta.banklab_v2_catalog_assets set active=false') or q.startswith('update meta.banklab_v2_catalog_fields set active=false'):
            self.rowcount=0
    def fetchall(self):return self.result
    def fetchone(self):return self.result[0] if self.result else None


class FakeDB:
    def __init__(self):
        self.assets={}
        self.fields={}
        self.mappings={}
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def cursor(self):return FakeCursor(self)


def test_registry_sync_idempotent_and_preserves_same_stable_ids(monkeypatch):
    db=FakeDB()
    monkeypatch.setattr(cat,'_connect',lambda:db)
    assets=cat.discover_gold_schema(schema_rows())
    first=cat.register_gold_catalog(assets=assets)
    ids1={f['column_name']:f['field_id'] for f in db.fields.values()
          if f['asset_id']==next(a['asset_id'] for a in db.assets.values() if a['object_name']=='banklab_v2_credit_facilities')}
    second=cat.register_gold_catalog(assets=assets)
    ids2={f['column_name']:f['field_id'] for f in db.fields.values()
          if f['asset_id']==next(a['asset_id'] for a in db.assets.values() if a['object_name']=='banklab_v2_credit_facilities')}
    assert first['assets_added']==2 and first['fields_added']==22 and first['fibo_proposals_added']==3
    assert second['assets_added']==0 and second['fields_added']==0 and second['fibo_proposals_added']==0
    assert ids1==ids2
    assert len(db.mappings)==3

def test_mapping_verification_marks_exact_kind_only_not_semantic_approval(monkeypatch):
    from banklab_poc import redesign_fibo_live
    db=FakeDB()
    seen=[]
    monkeypatch.setattr(cat.pg,'_read',lambda q:[
        {'mapping_id':'MAP-1','target_iri':'https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/hasMonetaryAmount','fibo_element_type':'OBJECT_PROPERTY'},
        {'mapping_id':'MAP-2','target_iri':'https://spec.edmcouncil.org/fibo/ontology/FBC/DebtAndEquities/Debt/hasBorrower','fibo_element_type':'CLASS'}
    ])
    monkeypatch.setattr(redesign_fibo_live,'verify_iri',lambda iri:{
        'status':'FOUND_IN_FLUREE','ledger':'bank/fibo',
        'terms':[{'kind':'owl:ObjectProperty','label':'term'}]})
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*a):return False
        def execute(self,query,params):seen.append((query,params))
    class Conn:
        def __enter__(self):return self
        def __exit__(self,*a):return False
        def cursor(self):return Cursor()
    monkeypatch.setattr(cat,'_connect',lambda:Conn())
    result=cat.verify_registered_mapping_iris()
    assert [r['status'] for r in result]==['IRI_VERIFIED','UNRESOLVED']
    assert len(seen)==2
    assert all('SEMANTICALLY_APPROVED' not in q.upper() for q,_ in seen)


def test_mapping_fluree_error_prevents_partial_persistence(monkeypatch):
    from banklab_poc import redesign_fibo_live
    monkeypatch.setattr(cat.pg,'_read',lambda q:[{
        'mapping_id':'MAP-X','target_iri':'https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/hasMonetaryAmount',
        'fibo_element_type':'OBJECT_PROPERTY'}])
    monkeypatch.setattr(redesign_fibo_live,'verify_iri',lambda iri: (_ for _ in ()).throw(ConnectionError('Fluree down')))
    monkeypatch.setattr(cat,'_connect',lambda: (_ for _ in ()).throw(AssertionError('DB must not be opened')))
    with pytest.raises(ConnectionError,match='Fluree down'):
        cat.verify_registered_mapping_iris()
