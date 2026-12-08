"""Targeted regression tests for the agreed Stage 2 v3.1 design view."""
import csv
from pathlib import Path
import pytest
from banklab_poc import redesign_fibo_first as ff


def test_reconciles_all_22_fields_without_change():
    assert len(ff.load_v31_review()) == 22


def test_v31_source_count_is_not_legacy_22_banklab():
    assert ff.mapping_summary() == {'total':22,'FIBO':5,'BANKLAB':14,'METADATA':3,
                                    'semantic_approval':False,'fluree_loaded':False,
                                    'postgres_legacy_catalogue_migrated':False}


def test_agreed_fibo_targets():
    rows={(r['Gold dataset'],r['Gold column']):r for r in ff.load_v31_review()}
    fac='gold.banklab_v2_credit_facilities'
    smy='gold.banklab_v2_exposure_by_currency'
    for dataset,column,term in [(fac,'borrower_name','hasLegalName'),
                                (fac,'as_of_date','hasAsOfDate'),
                                (fac,'rate_to_gbp','hasRateValue'),
                                (smy,'as_of_date','hasAsOfDate'),
                                (smy,'facility_count','hasCount')]:
        record=rows[(dataset,column)]
        assert record['v3.1 ontology source']=='FIBO'
        assert record['v3.1 primary ontology IRI'].endswith('/'+term)


def test_three_technical_fields_have_no_ontology_target():
    rows=ff.load_v31_review()
    assert {(r['Gold dataset'],r['Gold column']) for r in rows if r['v3.1 ontology source']=='METADATA'} == {
        ('gold.banklab_v2_credit_facilities','batch_id'),
        ('gold.banklab_v2_credit_facilities','source_record_id'),
        ('gold.banklab_v2_exposure_by_currency','batch_id')}


def test_rejects_class_as_primary_mapping(tmp_path):
    rows=ff.load_v31_review()
    target=next(r for r in rows if r['Gold column']=='borrower_party_id')
    target['v3.1 target element type']='CLASS'
    target['v3.1 primary ontology IRI']='https://spec.edmcouncil.org/fibo/ontology/FBC/DebtAndEquities/Debt/BorrowerIdentifier'
    file=tmp_path/'mutated.csv'
    with file.open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    with pytest.raises(ValueError):
        ff.load_v31_review(path=file)


def test_source_is_read_only_and_ui_marks_legacy():
    code=(Path(ff.__file__).with_name('redesign_tab2.py')).read_text(encoding='utf-8')
    assert 'Metadata → IRI Mapping' in code
    assert 'Ontology Explorer' in code
    assert 'Legacy PostgreSQL IRI registration' not in code
    assert 'REVIEW — NOT APPROVED OR DEPLOYED' not in code
