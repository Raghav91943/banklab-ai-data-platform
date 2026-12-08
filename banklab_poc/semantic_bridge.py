"""Read-only BankLab metadata -> audited FIBO mapping -> configured Fluree FIBO ledger ontology term.

No LLM-generated SPARQL/SQL, no fuzzy term-to-IRI equivalence, no OWL inference.
The audited manifest comes from the pinned official FIBO source checkout.
"""
from __future__ import annotations
import json
from pathlib import Path
from . import fluree, postgres as pg, catalog
from .config import settings

MANIFEST = Path(__file__).resolve().parent.parent / 'ontology' / 'build' / 'fibo_slice.json'


def _term_in_fluree(exact_iri: str):
    """Query only an exact verified IRI; return direct ontology facts from the live ledger."""
    if not exact_iri.startswith(('https://spec.edmcouncil.org/fibo/ontology/', 'http://spec.edmcouncil.org/fibo/ontology/')):
        return {'error': 'Term is not an official FIBO ontology IRI'}
    query=fluree._post_legacy(['?label','?kind','?definition'],
        [['?term','fiboTerm/iri',exact_iri],
         ['?term','fiboTerm/label','?label'],
         ['?term','fiboTerm/kind','?kind'],
         ['?term','fiboTerm/definition','?definition']],10)
    found=fluree._rows(query,['label','kind','definition'])
    if not found: return {'status':'NOT_PRESENT_IN_FLUREE','iri':exact_iri}
    def direct(direction):
        if direction=='outgoing':
            where=[['?subject','fiboTerm/iri',exact_iri],['?axiom','fiboAxiom/subject','?subject'],
                   ['?axiom','fiboAxiom/predicate','?predicate'],['?axiom','fiboAxiom/object','?target'],
                   ['?target','fiboTerm/iri','?other']]
        else:
            where=[['?target','fiboTerm/iri',exact_iri],['?axiom','fiboAxiom/object','?target'],
                   ['?axiom','fiboAxiom/predicate','?predicate'],['?axiom','fiboAxiom/subject','?subject'],
                   ['?subject','fiboTerm/iri','?other']]
        return fluree._rows(fluree._post_legacy(['?predicate','?other'],where,30),['predicate','other'])
    return {'status':'FOUND_IN_FLUREE','iri':exact_iri,**found[0],
            'direct_axioms_outgoing':direct('outgoing'),
            'direct_axioms_incoming':direct('incoming'),
            'note':'Direct imported axioms only. OWL restrictions/reasoning are not implemented.'}


def _metadata_matches(term):
    like=f'%{term}%'
    return pg._read('''SELECT domain_name,table_name,column_name,business_definition,
                        fibo_class,fibo_predicate,is_cde,data_steward
                 FROM meta.data_dictionary
                 WHERE table_name ILIKE %s OR column_name ILIKE %s
                    OR business_definition ILIKE %s LIMIT 20''', (like,like,like))


def resolve_fibo_context(search_term: str):
    q=str(search_term).strip()[:100]
    if len(q)<2:return {'error':'Provide at least two characters.'}
    if not MANIFEST.exists():
        return {'error':'FIBO mapping audit not prepared; run python scripts/fibo_bridge.py prepare. No ontology facts claimed.'}
    data=json.loads(MANIFEST.read_text(encoding='utf8'))
    matches=[]
    key=q.casefold().replace(' ','_')
    for m in data.get('mappings',[]):
        src=m.get('source','')
        if (key in src.casefold().replace(' ','_') or
            key in m.get('declared_fibo','').casefold() or
            (m.get('resolved_iri') and key in m['resolved_iri'].casefold())):
            matches.append(m)
    matches=matches[:15]
    # The original table is used as live provenance; the manifest only validates URI claims.
    try: metadata=_metadata_matches(q)
    except Exception as exc: metadata=[{'error':f'Metadata lookup failed: {type(exc).__name__}'}]
    docs=catalog.yaml_documents()
    metric_matches=[]
    for name, cfg in (docs.get('metrics.yaml') or {}).get('metrics',{}).items():
        if key in name.casefold() or key in cfg.get('business_name','').casefold().replace(' ','_'):
            metric_matches.append({'metric':name,'business_name':cfg.get('business_name'),
                                   'declared_fibo':cfg.get('fibo_alignment'),
                                   'source':'metrics.yaml'})
    if not matches and not metadata and not metric_matches:
        return {'source':f'meta.data_dictionary + metrics.yaml + Fluree {settings.fluree_ledger}',
                'status':'NO_MAPPING_FOUND','search_term':q}
    terms=[]
    for m in matches:
        if m['status']!='VERIFIED_EXACT_IRI':continue
        iri=m.get('resolved_iri')
        if iri and iri not in [t.get('iri') for t in terms]:
            try:
                terms.append(_term_in_fluree(iri))
            except Exception as exc:
                terms.append({'iri':iri,'status':'FLUREE_QUERY_FAILED',
                              'error':f'{type(exc).__name__}: {str(exc)[:180]}'})
    return {'source':f'live meta.data_dictionary + metrics.yaml + audited FIBO source + live Fluree {settings.fluree_ledger}',
            'search_term':q,'metadata_rows':metadata[:10], 'metric_definitions':metric_matches[:8],
            'mapping_audit':matches,'ontology_terms_in_fluree':terms,
            'interpretation_rule':'Only VERIFIED_EXACT_IRI + FOUND_IN_FLUREE counts as an operational ontology link. Fuzzy candidates never imply equivalence.',
            'limitations':'The FIBO subset is not an OWL reasoner. Counterparty parent relationships, facilities and covenants are retrieved from PostgreSQL. No Fluree instance graph is required.'}
