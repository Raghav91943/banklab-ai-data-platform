"""Read-only exploration of the selected FIBO TBox imported in a Fluree v1 ledger.

No party, facility, covenant or banking-instance lookup occurs here.
The ontology holds direct class/property axioms, not inferred ownership facts.
"""
from . import fluree
from .config import settings


def _query(select, where, limit=200):
    return fluree._rows(fluree._post_legacy(select,where,limit),
                        [x.lstrip('?') for x in select])


def term_rows(limit=150):
    return _query(['?iri','?label','?kind'],
                  [['?term','fiboTerm/iri','?iri'],
                   ['?term','fiboTerm/label','?label'],
                   ['?term','fiboTerm/kind','?kind']],limit)


def axiom_rows(limit=150):
    return _query(['?subject','?predicate','?object'],
                  [['?a','fiboAxiom/subject','?s'],
                   ['?a','fiboAxiom/predicate','?predicate'],
                   ['?a','fiboAxiom/object','?o'],
                   ['?s','fiboTerm/iri','?subject'],
                   ['?o','fiboTerm/iri','?object']],limit)


def status():
    # Queries target whichever FIBO ledger BANKLAB_FLUREE_LEDGER selects.
    # They are informational, never presented as an exhaustive OWL closure.
    terms=term_rows(1000)
    axioms=axiom_rows(1000)
    mappings=_query(['?key'],[['?m','fiboMap/key','?key']],1000)
    # A separate bank/fibo ledger is the only configuration whose contents
    # are intended to be ontology-only; bank/cib remains a mixed legacy ledger.
    return {'ledger':settings.fluree_ledger,'api':settings.fluree_api,
            'term_records':len(terms),'axiom_records':len(axioms),
            'verified_mapping_records':len(mappings),
            'limit_warning':any(len(data)>=1000 for data in (terms,axioms,mappings)),
            'ledger_is_dedicated':settings.fluree_ledger != 'bank/cib',
            'note':'Direct selected FIBO terms/axioms. No OWL inference; imports are not complete FIBO.'}


def term_detail(exact_iri):
    from .semantic_bridge import _term_in_fluree
    return _term_in_fluree(exact_iri)
