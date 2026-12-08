"""Review-only representation of the user's agreed FIBO-first Stage 2 v3.1 workbook.

No PostgreSQL reads or writes, no Fluree connections, and no RDF assertions.
The v0.3.4 local-IRI column is an audit/compatibility identifier, never the
primary ontology target in this v3.1 design review.
"""
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / 'reference' / 'stage2_v3_1_FIBO_FIRST_CANONICAL_REVIEW.csv'
LEGACY = ROOT / 'reference' / 'stage2_v0_3_5_compatibility_crosswalk.csv'
EXPECTED = {'FIBO': 5, 'BANKLAB': 14, 'METADATA': 3}
PRIMARY = 'v3.1 primary ontology IRI'
SOURCE = 'v3.1 ontology source'
FIELD_TYPE = 'v3.1 target element type'
LEGACY_COLUMN = 'v0.3.4 live registered local IRI — compatibility ONLY'


def _read_csv(path):
    with Path(path).open('r', encoding='utf-8', newline='') as handle:
        return list(csv.DictReader(handle))


def load_v31_review(path=CANONICAL, legacy_path=LEGACY):
    """Fail closed if v3.1 review fields, ontology types or compatibility IDs drift."""
    rows = _read_csv(path)
    old = _read_csv(legacy_path)
    legacy_by_key = {(r['Gold dataset'], r['Gold column']): r['v0.3.4 stable local IRI'] for r in old}
    if len(rows) != 22 or len(old) != 22 or len(legacy_by_key) != 22:
        raise ValueError('Expected exactly 22 unique reviewed Gold fields and 22 legacy compatibility bindings')
    keys = [(r['Gold dataset'], r['Gold column']) for r in rows]
    if set(keys) != set(legacy_by_key) or len(keys) != len(set(keys)):
        raise ValueError('FIBO-first review does not cover the exact 22 existing Gold fields')
    counts = Counter(r[SOURCE] for r in rows)
    if dict(counts) != EXPECTED:
        raise ValueError('Incorrect v3.1 ontology target mix; expected 5 FIBO, 14 BankLab, 3 metadata')
    for r in rows:
        key = (r['Gold dataset'], r['Gold column'])
        if r[LEGACY_COLUMN] != legacy_by_key[key]:
            raise ValueError('Legacy PostgreSQL IRI does not match existing crosswalk: ' + str(key))
        if r['Implementation status'] != 'REVIEW_ONLY_NOT_REGISTERED':
            raise ValueError('v3.1 ontology mapping may not be automatically registered: ' + str(key))
        src, iri, kind = r[SOURCE], r[PRIMARY], r[FIELD_TYPE]
        if src == 'METADATA':
            if iri or kind != 'NONE' or r['v3.1 review status'] != 'NO_ONTOLOGY_REQUIRED':
                raise ValueError('Metadata-only field must not have a primary ontology predicate: ' + str(key))
        else:
            if not iri.startswith('https://') or kind == 'CLASS':
                raise ValueError('Field primary IRI must be a property, never an OWL class: ' + str(key))
            if src == 'FIBO':
                if not iri.startswith('https://spec.edmcouncil.org/fibo/ontology/'):
                    raise ValueError('FIBO field target must be in the FIBO namespace: ' + str(key))
                if r['v3.1 review status'] != 'CONDITIONAL_NOT_APPROVED':
                    raise ValueError('FIBO target is conditional, not approved for assertion: ' + str(key))
            elif src == 'BANKLAB':
                if not iri.startswith('https://banklab.example/ontology/'):
                    raise ValueError('Local target must use BankLab namespace: ' + str(key))
                if r['v3.1 review status'] != 'DRAFT_NOT_APPROVED':
                    raise ValueError('Local target must remain draft: ' + str(key))
    return rows


def mapping_summary(rows=None):
    rows = load_v31_review() if rows is None else rows
    result = Counter(r[SOURCE] for r in rows)
    return {'total':len(rows), **{k:result.get(k,0) for k in ('FIBO','BANKLAB','METADATA')},
            'semantic_approval':False, 'fluree_loaded':False,
            'postgres_legacy_catalogue_migrated':False}


if __name__ == '__main__':
    print(json.dumps(mapping_summary(),indent=2))
