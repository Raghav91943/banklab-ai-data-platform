"""Acceptance: the Stage 2 mapping UI now uses the FIBO-first semantic model."""
from pathlib import Path
from banklab_poc import redesign_ontology_explorer as ont


def test_stage2_mapping_has_one_row_per_gold_column():
    rows=ont.mapping_rows()
    assert len(rows)==22
    assert len({(r['dataset'],r['column']) for r in rows})==22
    assert all(r['definition'] for r in rows)


def test_new_gold_columns_stay_unmapped_until_defined():
    assets=[{'asset_id':'a','object_name':'banklab_v2_credit_facilities'}]
    fields=[{'asset_id':'a','column_name':r['column']} for r in ont.mapping_rows()
            if r['dataset']=='gold.banklab_v2_credit_facilities']
    fields.append({'asset_id':'a','column_name':'unseen_column'})
    assert ('gold.banklab_v2_credit_facilities','unseen_column') in ont.catalogue_delta(assets,fields)['extra']


def test_stage2_has_only_two_ontology_sections():
    code=(Path(__file__).resolve().parents[1]/'banklab_poc'/'redesign_tab2.py').read_text()
    assert "'1 · Metadata → IRI Mapping'" in code
    assert "'2 · Ontology Explorer'" in code
    assert 'Legacy PostgreSQL IRI registration' not in code
    assert 'stage2_reconciliation_csv' not in code


def test_ontology_evidence_not_same_as_fluree_deployment():
    term=next(x for x in ont.term_rows() if x['name']=='hasLegalName')
    assert term['source']=='FIBO'
    assert term['domain'] is None
    code=(Path(__file__).resolve().parents[1]/'banklab_poc'/'redesign_tab2.py').read_text()
    assert 'does not imply they are loaded or inferred in Fluree' in code
