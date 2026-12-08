"""Offline ontology integrity tests. No Fluree server needed."""
import tempfile
from pathlib import Path

from rdflib import Graph, URIRef, Literal
from rdflib.namespace import RDF, RDFS, OWL, SKOS

from ontology.fibo_bridge import parse_source, schema, rows_for_import, import_build, FIBO_BASE


def make_fixture():
    root=Path(tempfile.mkdtemp())
    folder=root/'FND'/'Organizations'
    folder.mkdir(parents=True)
    a=URIRef(FIBO_BASE+'FND/Organizations/Test/LegalEntity')
    b=URIRef(FIBO_BASE+'FND/Organizations/Test/Organization')
    edge=URIRef(FIBO_BASE+'FND/Organizations/Test/hasBorrower')
    g=Graph()
    for cls,label in [(a,'legal entity'),(b,'organization')]:
        g.add((cls,RDF.type,OWL.Class))
        g.add((cls,RDFS.label,Literal(label)))
    g.add((a,RDFS.subClassOf,b))
    g.add((edge,RDF.type,OWL.ObjectProperty))
    g.add((edge,RDFS.domain,a))
    g.add((edge,RDFS.range,b))
    g.add((edge,SKOS.definition,Literal('Fictitious offline ontology fixture, not from FIBO.')))
    g.serialize(destination=str(folder/'Test.rdf'),format='xml')
    return root,str(a),str(b),str(edge)


def test_real_uri_validation_and_explicit_axioms():
    root,a,b,edge=make_fixture()
    claims=[{'source':'column:test','declared_fibo':a},
            {'source':'column:unverified','declared_fibo':'fibo-loan-ln:CommittedAmount'}]
    result=parse_source(root,claims,max_files=20)
    assert len(result['terms'])==3
    assert {'source':a,'relation':'rdfs:subClassOf','target':b} in result['edges']
    assert {'source':edge,'relation':'rdfs:domain','target':a} in result['edges']
    assert result['mappings'][0]['status']=='VERIFIED_EXACT_IRI'
    assert result['mappings'][1]['status']=='UNRESOLVED'
    terms,axioms,mappings=rows_for_import(result)
    assert len(terms)==3 and len(axioms)==3 and len(mappings)==1
    assert all(m['target'][0]=='fiboTerm/iri' for m in mappings)


def test_existing_ledger_requires_backup_acknowledgement():
    root,a,_,_=make_fixture()
    result=parse_source(root,[{'source':'test','declared_fibo':a}])
    try: import_build('http://localhost:8090','bank/cib',result,apply=True)
    except ValueError as exc: assert 'ack-existing-ledger' in str(exc)
    else: assert False
    try: import_build('http://localhost:8090','bank/fibo',result,apply=True,acknowledged=True)
    except ValueError as exc: assert 'bank/cib' in str(exc)
    else: assert False
    assert import_build('http://localhost:8090','bank/cib',result,apply=False) is None

def test_fluree_schema_provides_graph_references():
    names={x.get('name') for x in schema()}
    assert {'fiboTerm','fiboAxiom','fiboMap','fiboTerm/iri','fiboAxiom/subject','fiboAxiom/object','fiboMap/target'} <= names
    assert next(x for x in schema() if x.get('name')=='fiboAxiom/object')['type']=='ref'
