"""Stage 5 v0.6.2 class explanations: all graph evidence live; zero SQL."""
import copy
import pytest

from banklab_poc import redesign_stage5_agent as a
from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage5_ontology_enrichment as e
from banklab_poc.redesign_stage4_graph import META, MEAS, _field_iri


class Router:
    def propose(self, question):
        return dict(intent='EXPLORE_KNOWLEDGE', tool='explore_ontology',
                    search_text='Committed Exposure', measure_name='', scope='UNKNOWN',
                    as_of_date='', group_name='', reason='Ontology meaning')


class Graph:
    def __init__(self, *, corrupt=False, missing_measure=False, proposed=False):
        self.docs = []
        self.registry = s3.load_registry()
        self.m = self.registry['measures'][0]
        self.field = next(x for x in s3._canonical_fields()['fields']
                          if x['ontology_iri'] == self.m['formula']['field_iri'])
        self.field_node = _field_iri(self.field['gold_dataset'], self.field['gold_column'])
        self.corrupt, self.missing_measure, self.proposed = corrupt, missing_measure, proposed

    def query(self, doc):
        self.docs.append(doc)
        where = doc.get('where', {})
        subject, pred = where.get('@id'), None
        if where.get('@type') == a.OWL+'Class':
            return [self.registry['taxonomy']['exposure_class_iri'], self.m['concept_class_iri']]
        if where.get('@type') in (a.RDFS+'Class', a.OWL+'ObjectProperty', a.OWL+'DatatypeProperty'):
            return []
        if where.get('@type') == self.m['concept_class_iri']:
            return [] if self.missing_measure else [self.m['measure_iri']]
        for k, v in where.items():
            if k != '@id' and v == '?x':
                pred = k
        valmap = {
            (self.m['concept_class_iri'], a.RDFS+'label'): ['Committed Exposure GBP'],
            (self.m['concept_class_iri'], a.RDFS+'subClassOf'): [self.m['parent_class_iri']],
            (self.m['concept_class_iri'], a.SKOS+'definition'): [e.PROPOSED_TEXT['CommittedExposure']] if self.proposed else [],
            (self.m['concept_class_iri'], META+'definitionStatus'): ['PROPOSED_NOT_APPROVED'] if self.proposed else [],
            (self.m['measure_iri'], MEAS+'hasGovernedDefinition'): [self.m['definition_iri']],
            (self.m['definition_iri'], a.RDFS+'comment'): ['wrong definition'] if self.corrupt else [self.m['business_definition']],
            (self.m['definition_iri'], MEAS+'usesGoldField'): [self.field_node],
            (self.m['definition_iri'], MEAS+'dependsOnMeasureIRI'): [],
            (self.field_node, META+'physicalColumn'): [self.field['gold_column']],
            (self.field_node, META+'mapsToOntologyTerm'): [self.field['ontology_iri']],
        }
        return valmap.get((subject, pred), [])


def test_live_class_to_measure_to_gold_uses_canonical_v1_wording():
    graph = Graph()
    response = a.run_agent('What is Committed Exposure in our ontology?', Router(), graph)
    assert response['status'] == 'FOUND'
    evidence = response['evidence']['matches'][0]
    assert evidence['definition'] is None
    assert evidence['definition_status'] == 'NOT_STORED'
    assert evidence['linked_governed_measures'][0]['measure_iri'] == graph.m['measure_iri']
    assert evidence['linked_governed_measures'][0]['business_definition'] == graph.m['business_definition']
    assert evidence['linked_governed_measures'][0]['gold_fields'][0]['gold_column'] == 'commitment_gbp'
    assert 'No standalone class definition' in response['answer']
    assert graph.m['business_definition'] in response['answer']
    assert response['postgres_rows_read'] == 0
    assert all(d.get('reasoning') == 'none' for d in graph.docs)


def test_staged_draft_definition_is_explicitly_not_approved():
    graph = Graph(proposed=True)
    response = a.run_agent('What is Committed Exposure in our ontology?', Router(), graph)
    assert response['status'] == 'FOUND'
    assert response['evidence']['matches'][0]['definition_status'] == 'PROPOSED_NOT_APPROVED'
    assert 'Proposed, not approved:' in response['answer']
    assert 'M01' in response['answer']
    assert response['postgres_rows_read'] == 0


def test_missing_graph_links_are_not_invented_from_local_registry():
    response = a.run_agent('What is Committed Exposure in our ontology?', Router(), Graph(missing_measure=True))
    assert response['status'] == 'PARTIAL'
    assert response['evidence']['matches'][0]['linked_governed_measures'] == []
    assert 'No class definition or linked governed measure' in response['answer']


def test_tampered_live_definition_blocks_explanation():
    response = a.run_agent('What is Committed Exposure in our ontology?', Router(), Graph(corrupt=True))
    assert response['status'] == 'BLOCKED'
    assert 'differs' in response['answer']
    assert response['postgres_rows_read'] == 0


def test_draft_doc_keeps_general_class_text_separate_from_approved_measure_definition():
    doc = e.candidate_document()
    r = s3.load_registry()
    assert len(doc['@graph']) == 6
    for n in doc['@graph']:
        assert n[META+'definitionStatus'] == 'PROPOSED_NOT_APPROVED'
        assert n[META+'definitionSourceRegistry'] == r['registry_id']+'@'+r['version']
        assert 'GBP' not in n[e.SKOS+'definition']
        assert 'rdfs:comment' not in n
        assert '@type' not in n
        assert n[META+'sourceMeasureDefinitions']
    assert not any(n['@id'].endswith('GovernedMeasureConcept') for n in doc['@graph'])


class PatchClient:
    def __init__(self, *, stored=False):
        self.nodes = {n['@id']: n for n in e.candidate_document()['@graph']}
        self.stored=stored
        self.writes=[]

    def query(self, doc):
        w=doc['where']
        iri=w['@id']
        pred=next(k for k,v in w.items() if k!='@id')
        if pred == a.RDFS+'subClassOf':
            return ['https://banklab.example/ontology/measures/Exposure']
        if self.stored and pred in (e.SKOS+'definition', META+'definitionStatus'):
            return [self.nodes[iri][pred]]
        return []

    def _ledger_path(self, op):
        assert op == 'insert'
        return '/v1/fluree/insert/banklab-stage4-sandbox-v052:main'

    def _request(self, method, path, body):
        assert method=='POST' and path.endswith('banklab-stage4-sandbox-v052:main')
        assert len(body['@graph']) == 6
        self.writes.append(body)
        self.stored=True
        return {'ledger_id':'banklab-stage4-sandbox-v052:main', 't':5}


def test_preflight_and_explicit_ack_required_for_sandbox_write():
    client=PatchClient()
    preview=e.run(client)
    assert preview['class_definitions'] == 6
    assert preview['fluree_modified'] is False
    assert client.writes == []
    with pytest.raises(e.EnrichmentRejected):
        e.run(client,apply=True)
    with pytest.raises(e.EnrichmentRejected):
        e.run(client,ack=True)
    receipt=e.run(client,apply=True,ack=True)
    assert receipt['fluree_modified'] is True and receipt['readback_verified'] is True
    assert len(client.writes) == 1
    again=e.run(client,apply=True,ack=True)
    assert again['already_staged'] is True
    assert len(client.writes) == 1


def test_graph_definition_conflict_fails_without_writes():
    client=PatchClient(stored=True)
    client.nodes[next(iter(client.nodes))][e.SKOS+'definition']='conflicting'
    with pytest.raises(e.EnrichmentRejected,match='different definition'):
        e.run(client,apply=True,ack=True)
    assert not client.writes
