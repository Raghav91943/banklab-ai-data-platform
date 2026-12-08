"""Stage 2 acceptance tests; stdlib only, no PostgreSQL, Streamlit or Fluree."""
import csv
from collections import Counter
from pathlib import Path

import pytest

from banklab_poc import redesign_ontology_explorer as ont


def test_exact_fibo_first_22_mappings_from_agreed_workbook():
    rows=ont.mapping_rows()
    assert len(rows)==22
    assert len({(r['dataset'],r['column']) for r in rows})==22
    assert Counter(r['source'] for r in rows)=={'FIBO':5,'BANKLAB':14,'METADATA':3}
    assert all(r['element_type']!='CLASS' for r in rows if r['iri'])
    assert sum(not r['iri'] for r in rows)==3
    assert all(r['iri'] is None for r in rows if r['source']=='METADATA')


def test_no_synthetic_domain_range_for_fibo():
    rows={(r['dataset'],r['column']):r for r in ont.mapping_rows()}
    fac='gold.banklab_v2_credit_facilities'
    currency='gold.banklab_v2_exposure_by_currency'
    assert rows[(fac,'borrower_name')]['iri'].endswith('/hasLegalName')
    assert rows[(fac,'borrower_name')]['domain'] is None
    assert rows[(fac,'borrower_name')]['range'] is None
    assert rows[(fac,'as_of_date')]['element_type']=='OBJECT_PROPERTY'
    assert rows[(fac,'as_of_date')]['range'] is None  # not xsd:date
    assert rows[(fac,'rate_to_gbp')]['range']=='xsd:decimal'
    assert rows[(currency,'facility_count')]['range']=='xsd:positiveInteger'
    assert rows[(currency,'as_of_date')]['iri']==rows[(fac,'as_of_date')]['iri']


def test_local_mapping_properties_have_real_domain_and_range():
    rows=[r for r in ont.mapping_rows() if r['source']=='BANKLAB']
    assert len(rows)==14
    assert all(r['domain'] and r['range'] for r in rows)
    assert all(r['element_type']=='DATATYPE_PROPERTY' for r in rows)
    borrower=next(r for r in rows if r['column']=='borrower_party_id')
    assert borrower['iri'].endswith('/hasBorrowerPartyIdentifier')
    assert borrower['range']=='xsd:string'
    currency=[r for r in rows if r['column']=='currency']
    assert len(currency)==2 and currency[0]['iri']==currency[1]['iri']
    assert all(r['domain'].endswith('/GoldReportingRecord') for r in currency)
    assert next(r for r in rows if r['column']=='commitment_amount')['range']=='xsd:decimal'


def test_explorer_contains_source_ontology_and_axioms():
    summary=ont.model_summary()
    assert (summary['local_classes'],summary['local_object_properties'],
            summary['local_datatype_properties'],summary['fibo_source_terms'])==(4,3,13,9)
    terms=ont.term_rows()
    assert len(terms)==29
    obj=next(t for t in terms if t['name']=='hasBorrowerCounterparty')
    assert obj['type']=='Object property'
    assert obj['domain'].endswith('CreditFacilityExposureSnapshot')
    assert obj['range'].endswith('CounterpartyReference')
    assert ont.term_details(obj['iri'])['linked_gold_fields']
    commitment=next(t for t in terms if t['name']=='hasContractualCommitmentAmount')
    facts=ont.term_details(commitment['iri'])
    assert {a['predicate'] for a in facts['structural_axioms']}=={'rdfs:domain','rdfs:range'}
    assert any(a['predicate']=='rdfs:subPropertyOf' for a in facts['not_asserted'])
    assert not any(a['predicate']=='rdfs:subPropertyOf' for a in facts['structural_axioms'])


def test_fibo_exchange_rate_restrictions_are_visible_but_not_invented():
    rate=next(t for t in ont.term_rows() if t['name']=='ExchangeRate')
    detail=ont.term_details(rate['iri'])
    assert detail['type']=='Class'
    assert detail['domain'] is None
    assert 'hasBaseCurrency' in detail['evidence']
    assert 'hasDealtCurrency' in detail['evidence']
    assert 'hasRateValue' in detail['evidence']


def test_parent_ownership_not_inferred():
    term=next(t for t in ont.term_rows() if t['name']=='hasObservedParentCounterparty')
    detail=ont.term_details(term['iri'])
    assert not any(a['object']=='owl:TransitiveProperty' for a in detail['structural_axioms'])
    assert any(a['object']=='owl:TransitiveProperty' for a in detail['excluded'])


def test_live_discovery_never_auto_maps_new_gold_field():
    a=[{'asset_id':'ID1','object_name':'banklab_v2_credit_facilities','active':True}]
    fields=[{'asset_id':'ID1','column_name':r['column'],'active':True}
            for r in ont.mapping_rows() if r['dataset']=='gold.banklab_v2_credit_facilities']
    fields.append({'asset_id':'ID1','column_name':'new_column','active':True})
    delta=ont.catalogue_delta(a,fields)
    assert delta['extra']==[('gold.banklab_v2_credit_facilities','new_column')]
    assert len(delta['missing'])==6


def test_clean_ui_has_two_sections_and_no_legacy_review_panels():
    code=Path(ont.__file__).with_name('redesign_tab2.py').read_text(encoding='utf-8')
    assert "'1 · Metadata → IRI Mapping'" in code
    assert "'2 · Ontology Explorer'" in code
    assert "'Domain'" in code and "'Range'" in code
    assert 'Check exact IRI in Fluree' not in code
    for bad in ['Historical implementation evidence','Legacy PostgreSQL IRI registration',
                'v0.3.4','v0.3.5','Review status','YAML PROPOSAL',
                'not yet loaded into Fluree','--apply','Export draft BankLab ontology']:
        assert bad not in code
    assert 'redesign_iri' not in code
    assert 'redesign_reconciliation' not in code


def test_reference_source_has_no_database_mutation_or_agent_semantic_promotion():
    code=Path(ont.__file__).read_text()
    for forbidden in ['INSERT INTO','UPDATE meta.','DELETE FROM','DROP TABLE','fibo.verify_iri','SEMANTICALLY_APPROVED']:
        assert forbidden not in code
    ref=ont.source_model()
    assert len(ref['Proposed OWL Axioms'])==46
    assert all(a['Disposition']!='DEPLOYED' for a in ref['Proposed OWL Axioms'])
