"""Read-only FIBO-first Stage 2 semantic model, sourced from the agreed v3.1 workbook.

This module describes terms and mapping prerequisites. It does not approve a
mapping, register PostgreSQL IRIs, assert RDF, or inspect Fluree at runtime.
"""
from __future__ import annotations

import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'reference' / 'stage2_fibo_first_ontology_v31.json'
LOCAL_PREFIX = 'https://banklab.example/ontology/'
FIBO_PREFIX = 'https://spec.edmcouncil.org/fibo/ontology/'

# Ranges in the supplied workbook's pinned FIBO evidence, not invented
# domain/range axioms. The other inspected FIBO definitions lack direct ranges.
FIBO_DECLARED_RANGES = {
    FIBO_PREFIX + 'FND/Accounting/CurrencyAmount/hasAmount': 'xsd:decimal',
    FIBO_PREFIX + 'FND/Accounting/CurrencyAmount/hasRateValue': 'xsd:decimal',
    FIBO_PREFIX + 'FND/DatesAndTimes/FinancialDates/hasCount': 'xsd:positiveInteger',
    FIBO_PREFIX + 'FND/Accounting/CurrencyAmount/hasCurrency':
        FIBO_PREFIX + 'FND/Accounting/CurrencyAmount/Currency',
}


def short_name(iri):
    return (iri or '').rsplit('/', 1)[-1] if iri else '—'


@lru_cache(maxsize=1)
def source_model():
    with SOURCE.open('r', encoding='utf-8') as f:
        model = json.load(f)
    mappings = model['Gold Column Mappings']
    local_terms = model['BankLab Ontology']
    evidence = model['FIBO Evidence']
    keys = [(x['Gold dataset'], x['Gold column']) for x in mappings]
    if len(mappings) != 22 or len(set(keys)) != 22:
        raise ValueError('Ontology reference must contain the 22 distinct Gold fields')
    if Counter(x['Ontology source'] for x in mappings) != {'FIBO': 5, 'BANKLAB': 14, 'METADATA': 3}:
        raise ValueError('FIBO-first source distribution has changed')
    terms = {t['IRI']: t for t in local_terms}
    if len(terms) != len(local_terms) or len(local_terms) != 20:
        raise ValueError('Local ontology term register must contain 20 distinct terms')
    checked = {t['IRI']: t for t in evidence}
    if len(checked) != len(evidence) or len(evidence) != 9:
        raise ValueError('FIBO evidence must contain nine distinct source terms')
    for row in mappings:
        iri = row['Ontology target IRI']
        source = row['Ontology source']
        element_type = row['Target element type']
        if source == 'METADATA':
            if iri is not None or element_type != 'NONE':
                raise ValueError('A technical metadata key must not become an ontology predicate')
        elif source == 'BANKLAB':
            if not (iri or '').startswith(LOCAL_PREFIX) or iri not in terms:
                raise ValueError('Unknown local ontology property for '+str(keys))
            if terms[iri]['Element type'] != 'owl:DatatypeProperty':
                raise ValueError('Gold literal mapped to a non-datatype local term')
        elif source == 'FIBO':
            if not (iri or '').startswith(FIBO_PREFIX) or iri not in checked:
                raise ValueError('Unknown or not source-checked FIBO mapping')
            if element_type == 'CLASS':
                raise ValueError('Cannot bind a Gold literal directly to an OWL class')
            if checked[iri]['Element type'] != ('owl:ObjectProperty' if element_type == 'OBJECT_PROPERTY' else 'owl:DatatypeProperty'):
                raise ValueError('FIBO property kind does not match mapping')
        else:
            raise ValueError('Unexpected ontology source')
    # Prevent accidental promotion of review choices into installed axioms.
    if any(a['Disposition'] not in {'PROPOSED_FOR_REVIEW', 'CANDIDATE_NOT_ASSERTED', 'EXPLICITLY_REJECTED'}
           for a in model['Proposed OWL Axioms']):
        raise ValueError('Unexpected disposition in source axiom register')
    return model


def model_summary():
    m = source_model()
    counts = Counter(r['Ontology source'] for r in m['Gold Column Mappings'])
    local_kinds = Counter(r['Element type'] for r in m['BankLab Ontology'])
    return {'gold_fields':22, 'fibo_mappings':counts['FIBO'],
            'banklab_mappings':counts['BANKLAB'], 'metadata_only':counts['METADATA'],
            'local_classes':local_kinds['CLASS'],
            'local_object_properties':local_kinds['owl:ObjectProperty'],
            'local_datatype_properties':local_kinds['owl:DatatypeProperty'],
            'fibo_source_terms':len(m['FIBO Evidence'])}


def mapping_rows():
    """One row per agreed Gold field. Domain/range are *actual* OWL declarations.

    The mapped RDF subject or transformation note is shown separately: a
    suggested subject is NOT automatically rdfs:domain.
    """
    m = source_model()
    locals_by_iri = {r['IRI']:r for r in m['BankLab Ontology']}
    fibos_by_iri = {r['IRI']:r for r in m['FIBO Evidence']}
    validations = {(r['Gold dataset'],r['Gold column']):r for r in m['Validation Rules']}
    out = []
    for r in m['Gold Column Mappings']:
        source, iri = r['Ontology source'],r['Ontology target IRI']
        term = locals_by_iri.get(iri) if source == 'BANKLAB' else fibos_by_iri.get(iri)
        dtype = r['Target element type']
        if source == 'BANKLAB':
            domain, rng = term['rdfs:domain'],term['rdfs:range']
            hierarchy = term['Candidate rdfs:subPropertyOf']
            restriction = None
        elif source == 'FIBO':
            # The source evidence does not declare global domains for these mappings.
            domain, rng = None, FIBO_DECLARED_RANGES.get(iri)
            hierarchy = term['Verified asserted hierarchy']
            restriction = term['Verified range / restrictions']
        else:
            domain = rng = hierarchy = restriction = None
        out.append({
            'dataset':r['Gold dataset'], 'column':r['Gold column'],
            'definition':r['Business definition'], 'source':source,
            'iri':iri, 'term':short_name(iri), 'element_type':dtype,
            'domain':domain, 'range':rng, 'subject':r['RDF subject or node'],
            'mechanism':r['Mapping mechanism'],
            'model_note':r['Semantic / modelling caveat'],
            'restriction':restriction, 'hierarchy':hierarchy,
            'related_fibo_iri':r['Secondary FIBO context IRI'],
            'dq_rule':validations[(r['Gold dataset'],r['Gold column'])]['Proposed SHACL / DQ rule'],
            'dq_reference':validations[(r['Gold dataset'],r['Gold column'])]['Existing DQ references'],
            'fibo_source_url':(term.get('Pinned official source URL') if source == 'FIBO' else None),
        })
    return out


def catalogue_delta(assets, fields):
    """Only report a schema difference; never infer new ontological equivalence."""
    expected={(r['dataset'],r['column']) for r in mapping_rows()}
    names={a['asset_id']:'gold.'+a['object_name'] for a in assets if a.get('active',True)}
    actual={(names[f['asset_id']],f['column_name']) for f in fields
            if f.get('active',True) and f['asset_id'] in names and
            names[f['asset_id']] in {x[0] for x in expected}}
    return {'missing':sorted(expected-actual), 'extra':sorted(actual-expected)}


def term_rows():
    m=source_model()
    terms=[]
    for r in m['BankLab Ontology']:
        terms.append({'iri':r['IRI'],'name':r['Name'], 'source':'BankLab',
            'type':_kind(r['Element type']), 'definition':r['Definition / applicability'],
            'domain':r['rdfs:domain'],'range':r['rdfs:range'],
            'superclass':r['rdfs:subClassOf'],
            'candidate_superproperty':r['Candidate rdfs:subPropertyOf'],
            'evidence':None, 'source_url':None, 'constraint_note':r['Constraint note']})
    for r in m['FIBO Evidence']:
        terms.append({'iri':r['IRI'],'name':r['Name'], 'source':'FIBO',
            'type':_kind(r['Element type']), 'definition':None,
            'domain':None, 'range':FIBO_DECLARED_RANGES.get(r['IRI']),
            'superclass':None, 'candidate_superproperty':None,
            'evidence':r['Verified range / restrictions'],
            'hierarchy_evidence':r['Verified asserted hierarchy'],
            'source_url':r['Pinned official source URL'],
            'constraint_note':r['Implementation caution']})
    return sorted(terms,key=lambda r:(r['source']!='FIBO',r['type'],r['name']))


def _kind(text):
    if text == 'CLASS' or text == 'owl:Class': return 'Class'
    if text == 'owl:ObjectProperty': return 'Object property'
    if text == 'owl:DatatypeProperty': return 'Datatype property'
    raise ValueError('Unexpected element type: '+str(text))


def term_details(iri):
    terms={t['iri']:t for t in term_rows()}
    if iri not in terms: raise KeyError(iri)
    term=dict(terms[iri])
    axioms = [a for a in source_model()['Proposed OWL Axioms'] if a['Subject IRI']==iri]
    term['structural_axioms']=[{'predicate':a['OWL/RDFS predicate'],
                'object':a['Object IRI or datatype'], 'meaning':a['Meaning / justification']}
             for a in axioms if a['Disposition']=='PROPOSED_FOR_REVIEW']
    term['not_asserted']=[{'predicate':a['OWL/RDFS predicate'],
                'object':a['Object IRI or datatype'], 'meaning':a['Meaning / justification']}
             for a in axioms if a['Disposition']=='CANDIDATE_NOT_ASSERTED']
    term['excluded']=[{'predicate':a['OWL/RDFS predicate'],
                'object':a['Object IRI or datatype'], 'meaning':a['Meaning / justification']}
             for a in axioms if a['Disposition']=='EXPLICITLY_REJECTED']
    linked=[]
    for r in mapping_rows():
        if r['iri']==iri or r['related_fibo_iri']==iri:
            linked.append({'dataset':r['dataset'],'column':r['column'],
                           'link_type':'Direct mapping' if r['iri']==iri else 'Related ontology context'})
        elif r['domain']==iri:
            linked.append({'dataset':r['dataset'],'column':r['column'],
                           'link_type':'Domain class of mapped property'})
    for r in source_model()['Physical Relationships']:
        if r['Proposed object property']==iri:
            linked.append({'dataset':r['Gold source'],'column':r['Source Gold field'],
                           'link_type':'Conceptual object link; no published Gold target'})
    term['linked_gold_fields']=linked
    return term
