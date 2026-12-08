"""Offline integration using actual query builders and synthetic source doubles.
No network/live database is claimed. DQ decision comes from the real checker.
"""
from datetime import date
from decimal import Decimal
import copy
import pytest
from banklab_poc import redesign_stage3_measures as s3
from banklab_poc import redesign_stage4_graph as g
from banklab_poc import redesign_stage4_fluree as f
from banklab_poc import redesign_stage4_execution as s4
from banklab_poc import redesign_stage5_agent as a
from banklab_poc import redesign_stage5_experiment as exp
from banklab_poc import redesign_stage6_data_products as dp
from banklab_poc import redesign_stage8_scoped_execution as scoped
from banklab_poc import redesign_stage8_lineage as lineage
from test_stage4_fluree_discovery_v050 import fake_catalogue, FakeQueryClient
from test_stage5_group_verification_v065 import _schema_fixture, transport, IDS, PARENTS

NAMES=['Williams and Sons Group PLC','Frazier Inc Ltd','Harrell LLC Ltd','Brown Valdez and Lucas Ltd','Hancock Inc Ltd','Daniels Adkins and Brown Ltd','Sandoval Cunningham Ltd','Other Bank Ltd']
COUNTS=[2,3,6,2,5,4,0,9]
CAT=fake_catalogue()
ids_by_col={x['column_name']:x['field_id'] for x in CAT['fields'] if x['asset_id']==next(y['asset_id'] for y in CAT['assets'] if y['object_name']=='banklab_v2_credit_facilities')}
BATCH=dp.BATCH; DAY=dp.AS_OF_DATE
M=s3.load_registry()['measures']

class Live(FakeQueryClient):
    def query(self, doc):
        w=doc['where']
        if w.get('@type')==self.r['taxonomy']['root_class_iri']:
            assert doc['reasoning']=='rdfs'
            return [m['measure_iri'] for m in self.r['measures']]
        if w.get(a.RDFS+'label')=='?x':
            return [m['name'] for m in self.r['measures'] if m['measure_iri']==w.get('@id')]
        if w.get(g.META+'stableGoldFieldId')=='?x':
            return [ids_by_col[w['@id'].rsplit('/',1)[-1]]]
        return super().query(doc)

class Router:
    def __init__(self, measure, scope='GROUP'):
        self.measure=measure;self.scope=scope
    def propose(self,q):
        return dict(intent='EXECUTE_GOVERNED_QUERY',tool='preview_financial_plan',search_text='',measure_name=self.measure,scope=self.scope,as_of_date=DAY,group_name='',reason='test route')

class Reader:
    def __init__(self):
        self.calls=[]; self.rows=[]
        for j,(pid,n) in enumerate(zip(IDS,COUNTS)):
            for i in range(n):
                self.rows.append(dict(batch_id=BATCH,as_of_date=date.fromisoformat(DAY),facility_id=f'FAC-{j}-{i}',borrower_party_id=pid,commitment_gbp=Decimal('100'),drawn_gbp=Decimal('40'),margin_bps=Decimal(100+j)))
    def __call__(self,sql,params):
        self.calls.append((sql,params))
        schema=_schema_fixture(sql,params)
        if schema is not None:return schema
        if 'FROM silver.dim_counterparty' in sql:
            return [dict(party_id=p,legal_name=n,is_subsidiary_of=PARENTS.get(p)) for p,n in zip(IDS,NAMES)]
        if 'GROUP BY borrower_party_id' in sql:
            return [dict(borrower_party_id=p,facility_count=n,unique_facility_count=n) for p,n in zip(IDS,COUNTS) if n]
        if sql.startswith('SELECT COUNT(*) AS total_facilities'):
            return [dict(total_facilities=len(self.rows),unique_facilities=len(self.rows))]
        assert sql.startswith('SELECT ') and 'FROM gold.banklab_v2_credit_facilities' in sql
        assert ';' not in sql and '--' not in sql
        if ' IN (' in sql:
            return [r.copy() for r in self.rows if r['borrower_party_id'] in params[2:-1]]
        return [r.copy() for r in self.rows]


def quality(reader):
    n=len(reader.rows)
    return dp.evaluate_access(read=lambda *_:[dict(total_rows=n,unique_facilities=n,required_field_failures=0,invalid_amount_failures=0,failed_rows=0)],list_batches=lambda:[dict(batch_id=BATCH,bronze_count=n+1,silver_count=n,quarantined_count=1,excluded_duplicate_count=0)],gold_count=lambda _:n)


def query(measure,scope='ENTITY',name=NAMES[0]):
    suffix='excluding its subsidiaries' if scope=='ENTITY' else 'including all subsidiaries'
    if scope=='FULL_BATCH':return f'What is {measure} for the full reporting batch as of {DAY}?'
    return f'What is {measure} for legal entity {name}, {suffix}, as of {DAY}?'

@pytest.mark.parametrize('i,scope,expected',[(0,'ENTITY','200.00'),(1,'ENTITY','80.00'),(2,'ENTITY','120.00'),(3,'ENTITY','2'),(4,'ENTITY','100.00'),(0,'OBSERVED_GROUP','2200.00'),(1,'OBSERVED_GROUP','880.00'),(2,'OBSERVED_GROUP','1320.00'),(3,'OBSERVED_GROUP','22'),(4,'OBSERVED_GROUP','102.77'),(0,'FULL_BATCH','3100.00'),(1,'FULL_BATCH','1240.00'),(2,'FULL_BATCH','1860.00'),(3,'FULL_BATCH','31'),(4,'FULL_BATCH','104.00')])
def test_agent_actual_router_discovery_plan_execution(i,scope,expected,monkeypatch):
    reader=Reader();decision=quality(reader);assert decision['status']=='ALLOW_SANDBOX'
    # Test fixture reader supplied explicitly; inject actual independent DQ assessment.
    monkeypatch.setattr(dp,'enforce_access',lambda **kw:decision)
    out=exp.run_capability_experiment(query(M[i]['name'],scope),Router(M[i]['name'],'FULL_BATCH' if scope=='FULL_BATCH' else 'GROUP'),Live(),capabilities=exp.Capabilities(knowledge_graph=False),sandbox_enabled=True,group_enabled=True,operator_submitted=True,catalog=CAT,pg_read=reader)
    assert out['status'] in lineage.EXECUTED,out['answer']
    assert out['evidence']['result']['value']==expected
    assert out['evidence']['production_agent_authorised'] is False
    stages=lineage.build_lineage(out)
    assert any(x['title']=='Data Product · quality and access' and x['status']=='Passed' for x in stages)
    assert any(x['title']=='FIBO ontology mappings' and x['status']=='Not evidenced' for x in stages)
    assert lineage.format_result(out['evidence']['result']).endswith('facilities') if i==3 else True
    if scope=='ENTITY':
        assert out['evidence']['entity_resolution']['party_id']=='CP-0020'
        assert out['evidence']['relationship_evidence']==[]
    if scope=='OBSERVED_GROUP':assert len(out['evidence']['relationship_evidence'])==6


def test_graph_on_count_matches_relational(monkeypatch):
    read=Reader();decision=quality(read)
    client=Live();plan=s4.build_governed_plan(client,M[3]['measure_iri'],BATCH,DAY,catalog=CAT)
    q=query('number of credit facilities','OBSERVED_GROUP')
    common=dict(operator_ack=True,feature_enabled=True,catalog=CAT,pg_read=read,product_assessment=lambda:decision)
    cfg=scoped.execute_scoped(client,plan,q,relationship_mode='GRAPH',graph_transport=transport,**common)
    off=scoped.execute_scoped(client,plan,q,relationship_mode='RELATIONAL',**common)
    assert cfg['result']==off['result'] and cfg['result']['value']=='22'
    assert cfg['knowledge_graph_used_for_relationships'] is True
    assert off['knowledge_graph_used_for_relationships'] is False
    assert cfg['fluree_silver_membership_agree'] is True


def test_entity_other_than_original_root_and_zero_count():
    read=Reader();client=Live();plan=s4.build_governed_plan(client,M[3]['measure_iri'],BATCH,DAY,catalog=CAT)
    for name,expected in [(NAMES[1],'3'),(NAMES[6],'0')]:
        r=scoped.execute_scoped(client,plan,query('number of credit facilities','ENTITY',name),operator_ack=True,feature_enabled=True,catalog=CAT,pg_read=read,relationship_mode='GRAPH',product_assessment=lambda:quality(read))
        assert r['result']['value']==expected
        assert r['knowledge_graph_used_for_relationships'] is False

@pytest.mark.parametrize('q',[query('number of credit facilities','ENTITY','Unknown Ltd'),query('number of credit facilities','ENTITY',NAMES[0]+' and '+NAMES[1]),query('number of credit facilities','ENTITY',NAMES[0]+' (CP-0039)'),query('Drawn Exposure GBP','ENTITY'),query('Facility Count','ENTITY').replace(DAY,'2026-09-29'),query('Facility Count','OBSERVED_GROUP').replace('all subsidiaries','direct subsidiaries')])
def test_ambiguous_wrong_measure_date_or_scope_never_reads_financial_detail(q):
    read=Reader();client=Live();plan=s4.build_governed_plan(client,M[3]['measure_iri'],BATCH,DAY,catalog=CAT)
    with pytest.raises((ValueError,RuntimeError)):
        scoped.execute_scoped(client,plan,q,operator_ack=True,feature_enabled=True,catalog=CAT,pg_read=read,relationship_mode='RELATIONAL',product_assessment=lambda:quality(read))
    assert not any(' IN (' in sql for sql,_ in read.calls)


def test_denied_dq_and_consent_do_not_read_financial_detail():
    read=Reader();client=Live();plan=s4.build_governed_plan(client,M[3]['measure_iri'],BATCH,DAY,catalog=CAT)
    for flags in (dict(operator_ack=False,feature_enabled=True),dict(operator_ack=True,feature_enabled=True)):
        with pytest.raises(ValueError):
            scoped.execute_scoped(client,plan,query('Facility Count'),catalog=CAT,pg_read=read,relationship_mode='RELATIONAL',product_assessment=lambda:{'status':'DENY'},**flags)
    assert not any(' IN (' in sql for sql,_ in read.calls)


def test_lineage_no_fake_fibo_or_gold_on_block():
    stages=lineage.build_lineage({'status':'BLOCKED','answer':'Denied','fluree_queries':[{'where':{'@id':'https://spec.edmcouncil.org/fibo/unknown'}}],'postgres_rows_read':0})
    assert next(x for x in stages if x['title']=='FIBO ontology mappings')['status']=='Not evidenced'
    assert next(x for x in stages if x['title']=='PostgreSQL Gold · financial detail')['status']=='Not run'
    assert lineage.format_result({'value':'2','unit':'facilities'})=='2 facilities'
    assert lineage.format_result({'value':'1.23','unit':'basis points'})=='1.23 basis points'


def test_natural_count_question_and_lineage_exactly_as_requested(monkeypatch):
    read=Reader();decision=quality(read)
    monkeypatch.setattr(dp,'enforce_access',lambda **kwargs:decision)
    out=exp.run_capability_experiment('What is the total number of credit facilities for legal entity Williams and Sons Group PLC, excluding its subsidiaries, as of 30 September 2026?',Router('Facility Count'),Live(),capabilities=exp.Capabilities(knowledge_graph=False),sandbox_enabled=True,group_enabled=True,operator_submitted=True,catalog=CAT,pg_read=read)
    assert out['status']=='SANDBOX_ENTITY_EXECUTED',out['answer']
    assert out['evidence']['result']['value']=='2'
    assert out['evidence']['entity_resolution']['method']=='EXACT_LEGAL_NAME_RESOLVED_FROM_SILVER'
    assert out['evidence']['measure_definition_and_field_evidence'][0]['gold_column']=='facility_id'
    assert out['evidence']['data_product_access_evidence']['quality_status']=='PASS'
    assert out['evidence']['controlled_read']['parameter_values'][2]=='CP-0020'


def test_sixth_authorised_measure_without_python_discovery_changes(tmp_path,monkeypatch):
    import json
    from pathlib import Path
    original=s3.load_registry
    registry=copy.deepcopy(original())
    extra=copy.deepcopy(registry['measures'][3])
    extra.update(measure_id='M06',name='Borrower Count',measure_iri='https://banklab.example/measure/borrower-count',concept_class_iri='https://banklab.example/ontology/measures/BorrowerCount',definition_iri='https://banklab.example/measure-definition/M06/v1',business_definition='Count distinct borrower identifiers.',formula_display='COUNT(DISTINCT borrower_party_id)',formula={'op':'COUNT_DISTINCT','field_iri':'https://banklab.example/ontology/credit/hasBorrowerPartyIdentifier'},unit='borrowers',question_aliases=[])
    registry['measures'].append(extra)
    regfile=tmp_path/'measures.json';regfile.write_text(json.dumps(registry))
    assert len(original(path=regfile)['measures'])==6
    monkeypatch.setattr(s3,'load_registry',lambda *args,**kw: original(path=regfile))
    raw=json.loads(dp.REGISTRY.read_text());raw['products'][0]['measure_ids'].append('M06')
    productfile=tmp_path/'products.json';productfile.write_text(json.dumps(raw));monkeypatch.setattr(dp,'REGISTRY',productfile)
    read=Reader();decision=quality(read)
    monkeypatch.setattr(dp,'enforce_access',lambda **kw:decision)
    out=exp.run_capability_experiment(query('Borrower Count','OBSERVED_GROUP'),Router('Borrower Count'),Live(),capabilities=exp.Capabilities(knowledge_graph=False),sandbox_enabled=True,group_enabled=True,operator_submitted=True,catalog=CAT,pg_read=read)
    assert out['status']=='SANDBOX_GROUP_EXECUTED',out['answer']
    assert out['evidence']['result']['value']=='6' # 7 group members, 6 with facilities
    assert out['evidence']['selected_measure_iri']==extra['measure_iri']


def test_margin_with_no_facilities_is_not_fabricated_zero():
    read=Reader();client=Live();plan=s4.build_governed_plan(client,M[4]['measure_iri'],BATCH,DAY,catalog=CAT)
    r=scoped.execute_scoped(client,plan,query(M[4]['name'],'ENTITY',NAMES[6]),operator_ack=True,feature_enabled=True,catalog=CAT,pg_read=read,relationship_mode='RELATIONAL',product_assessment=lambda:quality(read))
    assert r['result']['value'] is None
    assert r['postgres_rows_read']==0
