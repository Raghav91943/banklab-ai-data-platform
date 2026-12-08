"""Stage 2 v0.3.5 compatibility checks; no PostgreSQL, Fluree or Streamlit startup."""
import json
from pathlib import Path
import pytest
from banklab_poc import redesign_reconciliation as rec
from banklab_poc import redesign_iri as iri
import yaml


def test_review_is_complete_and_preserves_every_original_iri():
    rows=rec.load_reconciliation()
    assert len(rows)==22
    original=iri.load_definitions()
    for r in rows:
        key=r['Gold dataset']+'.'+r['Gold column']
        assert r['v0.3.4 stable local IRI']==original['field_terms'][key]['iri']
        assert r['Approved for graph assertion?']=='NO'


def test_review_treats_fibo_classes_as_context_not_datatype_predicates():
    rows=rec.load_reconciliation()
    assert all(r['v3.1 proposed kind'] != 'CLASS' for r in rows)
    borrower=next(r for r in rows if r['Gold column']=='borrower_party_id')
    currencies=[r for r in rows if r['Gold column']=='currency']
    assert borrower['v0.3.4 stable local IRI'].endswith('hasBorrowerPartyIdentifier')
    assert all(r['v0.3.4 stable local IRI'] != r['v3.1 FIBO context (not binding)'] for r in currencies)
    assert len({r['v0.3.4 stable local IRI'] for r in currencies})==2


def test_original_registration_and_draft_local_ontology_untouched():
    defs=iri.load_definitions()
    assert len(defs['asset_terms'])==2 and len(defs['field_terms'])==22
    draft=iri.export_local_jsonld(defs)
    terms={x['@id'] for x in draft['@graph']}
    assert all(t['iri'] in terms for t in defs['field_terms'].values())
    assert all(t['iri'] in terms for t in defs['asset_terms'].values())
    assert len(terms)==25  # 1 ontology descriptor + 2 classes + 22 properties
    assert all(not x.get('rdfs:subPropertyOf') for x in draft['@graph'])
    assert all(x['@id'].startswith(iri.LOCAL_NAMESPACE) for x in draft['@graph'])
    props=yaml.safe_load((iri.ROOT/'reference'/'redesign_gold_annotations.yaml').read_text(encoding='utf-8')).get('fibo_proposals',[])
    assert len(props)==3 and all(p['mapping_relation']=='RELATED' for p in props)


def test_summary_and_no_runtime_approval():
    s=rec.reconciliation_summary()
    assert (s['unchanged'],s['proposed_fibo_targets_not_migrated'],
            s['proposed_local_renames_not_migrated'],
            s['technical_metadata_only_reclassification'])==(10,5,4,3)
    assert not s['approved'] and not s['fluree_loaded']
    assert not s['runtime_catalogue_ids_verified']


def test_rejects_iri_replacement_in_review_file(tmp_path):
    data=rec.CROSSWALK.read_text(encoding='utf-8')
    data=data.replace('hasFacilityIdentifier','hasUnexpectedRenamedIdentifier',1)
    bad=tmp_path/'bad.csv';bad.write_text(data,encoding='utf-8')
    with pytest.raises(ValueError,match='stable local IRI'):
        rec.load_reconciliation(bad)


def test_ui_review_is_separate_from_catalogue_registration():
    src=(iri.ROOT/'banklab_poc'/'redesign_tab2.py').read_text(encoding='utf-8')
    assert 'Ontology Explorer' in src
    assert 'stage2_reconciliation_csv' not in src
    assert 'reconcile.load_reconciliation()' not in src
