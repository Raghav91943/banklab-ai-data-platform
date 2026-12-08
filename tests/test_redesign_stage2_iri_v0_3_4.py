"""Stage 2.4 semantic IRI design tests; no live DB, Fluree, or LLM needed."""
from pathlib import Path

import pytest

from banklab_poc import redesign_iri as iri
from banklab_poc import redesign_catalog as cat
from test_redesign_stage2_gold_metadata import schema_rows


def gold_assets():
    return cat.enriched_preview(cat.discover_gold_schema(schema_rows()))


def test_22_existing_gold_fields_have_explicit_local_iris_and_2_dataset_classes():
    g=gold_assets()
    rows=iri.build_semantic_proposals(g)
    locals_=[r for r in rows if r['iri_source']=='BANKLAB']
    assert len(locals_)==24
    assert len([r for r in locals_ if r['mapping_scope']=='DATASET'])==2
    assert len([r for r in locals_ if r['mapping_scope']=='FIELD'])==22
    assert len([r for r in rows if r['iri_source']=='FIBO'])==3
    assert len({r['target_iri'] for r in locals_})==24
    assert all(r['status']=='DRAFT' for r in locals_)
    assert all(r['status']=='PROPOSED' and r['mapping_relation']=='RELATED'
               for r in rows if r['iri_source']=='FIBO')
    assert all(iri.validate_semantic_iri(r['target_iri'],r['iri_source']) for r in rows)


def test_gold_column_coverage_one_row_per_live_header_with_primary_and_separate_fibo_candidate():
    g=gold_assets()
    rows=iri.assess_coverage(g,iri.build_semantic_proposals(g))
    assert len(rows)==22
    assert all(r['Primary IRI'] and r['Ontology source']=='BANKLAB' for r in rows)
    commitment=next(r for r in rows if r['Gold column']=='commitment_amount')
    assert 'hasContractualCommitmentAmount' in commitment['Primary IRI']
    assert 'hasMonetaryAmount' in commitment['FIBO candidate IRIs']
    assert commitment['Mapping status']=='DRAFT — NOT REGISTERED'
    other=next(r for r in rows if r['Gold column']=='facility_id')
    assert other['FIBO candidate IRIs']==''
    assert 'hasFacilityIdentifier' in other['Primary IRI']


def test_identifier_and_numeric_field_are_not_false_object_properties():
    g=gold_assets()
    rows=iri.build_semantic_proposals(g)
    for col in ('commitment_amount','borrower_party_id','observed_parent_party_id',
                'source_record_id'):
        local=next(r for r in rows if r['field']==col and r['iri_source']=='BANKLAB')
        assert local['element_type']=='DATATYPE_PROPERTY'
        assert local['mapping_relation']=='LOCAL_DEFINITION'
    borrower=next(r for r in rows if r['field']=='borrower_party_id' and r['iri_source']=='BANKLAB')
    assert 'not an OWL object-property' in borrower['rationale']


def test_unseen_gold_field_is_not_minted_from_name_or_approved():
    g=gold_assets()
    g[0]['fields'].append({'column_name':'mysterious_financial_value','data_type':'numeric',
                           'business_definition':'','semantic_role':'','ordinal_position':17})
    rows=iri.build_semantic_proposals(g)
    coverage=iri.assess_coverage(g,rows)
    unknown=next(r for r in coverage if r['Gold column']=='mysterious_financial_value')
    assert unknown['Ontology source']=='NOT_ASSESSED'
    assert unknown['Primary IRI']==''
    assert unknown['Mapping status']=='NOT_ASSESSED'


def test_no_fibo_candidate_does_not_block_local_iri():
    g=gold_assets()
    rows=iri.build_semantic_proposals(g,fibo_proposals=[])
    assert len(rows)==24
    assert all(p['iri_source']=='BANKLAB' for p in rows)


def test_fibo_mappings_must_use_exact_official_namespace_and_not_be_claimed_approved():
    g=gold_assets()
    malformed=[{'asset':'gold.banklab_v2_credit_facilities','field':'commitment_amount',
                 'mapping_scope':'FIELD','fibo_element_type':'OBJECT_PROPERTY',
                 'target_iri':'https://banklab.example/ontology/not-real-fibo',
                 'mapping_relation':'EXACT'}]
    with pytest.raises(ValueError,match='controlled namespace'):
        iri.build_semantic_proposals(g,fibo_proposals=malformed)


@pytest.mark.parametrize('s,source',[
    ('http://banklab.example/ontology/credit/Thing','BANKLAB'),
    ('https://other.example/ontology/Thing','BANKLAB'),
    ('https://banklab.example/ontology/','BANKLAB'),
    ('https://banklab.example/ontology/credit/Thing?evil=1','BANKLAB'),
    ('https://banklab.example/ontology/has invalid whitespace','BANKLAB'),
    ('https://spec.edmcouncil.org/fibo/ontology/FND/Thing','BANKLAB'),
    ('https://banklab.example/ontology/Thing','FIBO'),
])
def test_reject_invalid_iri_source_or_syntax(s,source):
    with pytest.raises(ValueError):
        iri.validate_semantic_iri(s,source)


def test_jsonld_contains_exactly_2_classes_22_properties_and_no_fibo_axiom_guesses():
    graph=iri.export_local_jsonld()['@graph']
    assert len(graph)==25
    assert sum(n['@type']=='owl:Ontology' for n in graph)==1
    assert sum(n['@type']=='owl:Class' for n in graph)==2
    assert sum(n['@type']=='owl:DatatypeProperty' for n in graph)==22
    assert all(n['@id'].startswith(iri.LOCAL_NAMESPACE) for n in graph)
    assert all('owl:equivalentProperty' not in n and 'owl:equivalentClass' not in n for n in graph)
    assert all('rdfs:domain' in n for n in graph if n['@type']=='owl:DatatypeProperty')
    jsonld=Path(iri.ROOT/'reference'/'banklab_gold_local_ontology.jsonld')
    assert jsonld.exists()


def test_iri_sql_is_isolated_to_meta_and_does_not_approve_or_rewrite_gold():
    sql=iri.SEMANTIC_DDL.upper()
    assert 'META.BANKLAB_V2_IRI_MAPPINGS' in sql
    assert 'FIELD_ID TEXT REFERENCES META.BANKLAB_V2_CATALOG_FIELDS' in sql
    assert 'UPDATE GOLD.' not in sql and 'DROP ' not in sql
    source=Path(iri.__file__).read_text()
    assert 'ON CONFLICT DO NOTHING' in source
    assert "'status':'DRAFT'" in source
    assert "'status':'PROPOSED'" in source
    assert 'SET status=\'SEMANTICALLY_APPROVED\'' not in source


def test_ui_explains_local_iris_and_both_sources_with_download():
    ui=(iri.ROOT/'banklab_poc'/'redesign_tab2.py').read_text()
    assert 'Metadata ↔ Ontology IRI Mapping' in ui
    assert 'BankLab' in ui and 'FIBO' in ui
    assert 'Metadata → IRI Mapping' in ui
    assert 'Export metadata-to-IRI mapping (CSV)' in ui
    assert 'Ontology Explorer' in ui


def test_registration_uses_bound_stable_ids_and_does_not_call_real_postgres():
    g=gold_assets()
    bound={}
    for i,a in enumerate(g,1):
        ref='gold.'+a['object_name']
        bound[ref]={'asset_id':'DS-'+str(i),'fields':{
            f['column_name']:'F-'+str(i)+'-'+str(j) for j,f in enumerate(a['fields'],1)}}

    class FakeCursor:
        rowcount=0
        def __init__(self): self.statements=[];self.rows=[];self.keys=set()
        def execute(self,q,params=None):
            self.statements.append((q,params))
            self.rowcount=0
            if q.lstrip().upper().startswith('INSERT INTO META.BANKLAB_V2_IRI_MAPPINGS'):
                key=(params[1],params[2],params[3],params[6])
                if key not in self.keys:
                    self.keys.add(key);self.rows.append(params);self.rowcount=1

    db=FakeCursor()
    first=iri.register_iri_mappings(db,g,bound)
    assert first['iris_registered']==27
    assert first['missing_gold_field_assessments']==0
    assert first['local_terms_proposed']==24
    assert first['fibo_candidates_proposed']==3
    second=iri.register_iri_mappings(db,g,bound)
    assert second['iris_registered']==0
    assert len(db.rows)==27
    assert all(p[12] in ('DRAFT','PROPOSED') for p in db.rows)
    assert all(p[2] is None or p[2].startswith('F-') for p in db.rows)
