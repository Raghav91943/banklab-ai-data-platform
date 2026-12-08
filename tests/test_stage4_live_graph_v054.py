"""Pure tests for the live Fluree graph display: never claim a fixture is live."""
import pytest
from banklab_poc import redesign_stage4_live_graph as g
from banklab_poc.redesign_stage4_fluree import FlureeNotReady, LEDGER

M='https://banklab.example/measure/committed-exposure-gbp'
D='https://banklab.example/measure-definition/M01/v1'
G='https://banklab.example/catalogue/gold/banklab_v2_credit_facilities/commitment_gbp'
C='https://banklab.example/ontology/measures/CommittedExposure'
P='https://banklab.example/ontology/measures/hasGovernedDefinition'
FIELD='https://banklab.example/ontology/measures/usesGoldField'
FIBO='https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CurrencyAmount/Currency'
ROWS=[
    [M,g.RDF_TYPE,C],
    [M,P,D],
    [M,g.RDFS_LABEL,'Committed Exposure GBP'],
    [D,FIELD,G],
    [G,g.RDFS_LABEL,'commitment_gbp'],
    [G,g.RDF_TYPE,'https://banklab.example/ontology/metadata/GoldField'],
    [FIBO,g.RDF_TYPE,g.OWL_NS+'Class'],
]


class FakeFluree:
    def __init__(self, rows=ROWS):
        self.rows=rows
        self.queries=[]
    def query(self,doc):
        self.queries.append(doc)
        assert doc['reasoning']=='none'
        where=doc['where']
        if where=={'@id':'?s','?p':'?o'}:
            offset=doc.get('offset',0)
            return self.rows[offset:offset+doc['limit']]
        if '?p' in where and where['@id'] != '?s':
            return [[r[1],r[2]] for r in self.rows if r[0]==where['@id']]
        if where.get('@id')=='?s':
            return [[r[0],r[1]] for r in self.rows if r[2]==where['?p']['@id']]
        raise AssertionError('Unexpected Fluree query: '+str(doc))


def test_paged_scan_uses_actual_query_results_not_local_source_files():
    client=FakeFluree()
    got=g.live_graph_scan(client,max_rows=20,page_size=3)
    assert got['source']=='LIVE_FLUREE_ASSERTED_RDF_TRIPLES'
    assert got['ledger']==LEDGER
    assert got['triple_count']==7
    assert got['truncated'] is False
    assert len(client.queries)==3
    assert all(q['reasoning']=='none' for q in client.queries)
    assert all(q['where']=={'@id':'?s','?p':'?o'} for q in client.queries)


def test_scan_hard_limit_and_truncation_message_is_truthful():
    got=g.live_graph_scan(FakeFluree(),max_rows=3,page_size=2)
    assert got['truncated'] is True
    assert got['triple_count']==3
    with pytest.raises(ValueError):g.live_graph_scan(FakeFluree(),max_rows=3001)


def test_url_literals_are_not_graph_edges_when_typed_as_values():
    parsed=g.parse_triples([[M,P,{'@value':'https://banklab.example/not-a-resource'}]])
    assert not parsed[0]['object_is_node']
    assert g._rdf_edges(parsed)==[]
    assert not g.rdf_value({'@value':'some literal'})[1]
    assert g.rdf_value({'@id':D})==(D,True)


def test_malformed_fluree_rows_fail_closed():
    with pytest.raises(FlureeNotReady):g.parse_triples({'rows':ROWS})
    with pytest.raises(FlureeNotReady):g.parse_triples([[M,P]])
    with pytest.raises(FlureeNotReady):g.parse_triples([['not an IRI',P,D]])


def test_search_matches_labels_IRI_and_scopes():
    triples=g.parse_triples(ROWS)
    assert M in g.search_nodes(triples,'committed exposure')[0]
    assert G in g.search_nodes(triples,'commitment_gbp')[0]
    assert M in g.search_nodes(triples,'committed',scope='Measures')[0]
    assert G not in g.search_nodes(triples,'commitment_gbp',scope='Measures')[0]
    assert FIBO in g.search_nodes(triples,'Currency',scope='FIBO')[0]


def test_live_graph_has_real_edges_and_focus_neighbours():
    triples=g.parse_triples(ROWS)
    graph=g.choose_graph(triples,focus=M,hops=2)
    assert all(x in graph['nodes'] for x in (M,D,G))
    assert any(x['predicate']==FIELD for x in graph['edges'])
    assert all(e in triples for e in graph['edges'])
    assert all(e['object_is_node'] for e in graph['edges'])
    assert g.choose_graph(triples,focus=M,hops=1)['source']=='LIVE_FLUREE_SUBGRAPH'


def test_overview_is_bounded_and_never_fabricates_edges():
    triples=g.parse_triples(ROWS)
    sub=g.choose_graph(triples,focus=None,max_nodes=2,max_edges=1)
    assert len(sub['nodes'])<=2
    assert len(sub['edges'])<=1
    assert all(x in triples for x in sub['edges'])


def test_inspector_shows_literals_incoming_and_outgoing():
    triples=g.parse_triples(ROWS)
    rows=g.inspection_rows(triples,M)
    assert len(rows)==3
    assert any(x['Object kind']=='Literal' for x in rows)
    assert any(x['Predicate']==P for x in rows)
    got=g.inspection_rows(triples,D)
    assert any(x['Direction']=='Incoming' for x in got)
    assert any(x['Direction']=='Outgoing' for x in got)


def test_exact_iri_search_uses_server_side_outgoing_and_incoming_queries():
    client=FakeFluree()
    rows=g.exact_iri_neighbours(client,D)
    assert any(x['subject']==M and x['object']==D for x in rows)
    assert any(x['subject']==D and x['object']==G for x in rows)
    assert len(client.queries)==2
    assert client.queries[0]['where']['@id']==D
    assert client.queries[1]['where']['?p']=={'@id':D}
    with pytest.raises(ValueError):g.exact_iri_neighbours(client,'DROP TABLE')


def test_renderer_does_not_invent_financial_information_or_links():
    triples=g.parse_triples(ROWS)
    graph=g.choose_graph(triples,focus=M,hops=2)
    dot=g.graphviz_dot(graph,g.node_index(triples))
    spec=g.echarts_spec(graph,g.node_index(triples))
    assert 'committed-exposure-gbp' in dot
    assert 'usesGoldField' in dot
    assert len(spec['series'][0]['links'])==len(graph['edges'])
    assert spec['series'][0]['selectedMode']=='single'
    assert spec['series'][0]['roam'] is True
    assert spec['series'][0]['draggable'] is True


def test_anonymous_owl_nodes_hidden_by_default_but_available():
    blank='_:fdb-test'
    triples=g.parse_triples([[blank,g.RDF_TYPE,g.OWL_NS+'Restriction'],
                             [blank,g.OWL_NS+'onClass',FIBO]])
    assert blank not in g.node_index(triples)['nodes']
    assert blank in g.node_index(triples,include_blank=True)['nodes']
    assert g.choose_graph(triples,focus=blank,include_blank=True)['nodes']
