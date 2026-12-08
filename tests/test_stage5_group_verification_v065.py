"""Isolated verifications. No live DB, no financial reads, no graph writes."""
from datetime import date
import pytest
from banklab_poc import redesign_stage5_group_verification as v
from banklab_poc.redesign_stage5_group_preflight import GroupPreflightError

IDS=['CP-0020','CP-0039','CP-0044','CP-0066','CP-0075','CP-0081','CP-0087','CP-0011']
PARENTS={id_:'CP-0020' for id_ in IDS[1:7]}
SILVER=[{'party_id':x,'legal_name':'Name '+x,'is_subsidiary_of':PARENTS.get(x)} for x in IDS]


def transport(_url, query):
    assert _url.endswith('/fdb/bank/cib/query')
    assert query['opts']=={'limit':v.MAX_PARTIES+1}
    select=query['select']
    if select=='?partyId': return IDS
    if select==['?childId','?parent']:
        return [[x, '351843720888339'] for x in PARENTS]
    if select==['?childId','?parentId']:
        return [[x,par] for x,par in PARENTS.items()]
    raise AssertionError('unexpected query')




def _schema_fixture(sql,params):
    if 'FROM information_schema.columns' not in sql:
        return None
    schema,table,limit=params
    assert limit==101
    if schema=='silver':
        assert table=='dim_counterparty'
        fields=['party_id','legal_name','is_subsidiary_of']
    elif schema=='gold':
        assert table=='banklab_v2_credit_facilities'
        fields=['batch_id','as_of_date','facility_id','borrower_party_id','commitment_gbp','drawn_gbp','margin_bps']
    else: raise AssertionError('Unexpected introspection source')
    return [{'column_name':f,'data_type':('date' if f=='as_of_date' else 'numeric' if f in ('commitment_gbp','drawn_gbp','margin_bps') else 'text'),'is_nullable':'YES'} for f in fields]


def silver_reader(sql, params):
    schema=_schema_fixture(sql,params)
    if schema is not None:return schema
    assert 'FROM silver.dim_counterparty' in sql
    assert params==(v.MAX_PARTIES+1,)
    return SILVER


def gold_reader(sql, params):
    schema=_schema_fixture(sql,params)
    if schema is not None:return schema
    assert 'commitment_' not in sql and 'drawn_' not in sql and 'margin_' not in sql
    assert params[:2]==(v.BATCH,date(2026,9,30))
    if 'GROUP BY borrower_party_id' in sql:
        assert params[2]==v.MAX_PARTIES+1
        return [
            {'borrower_party_id':'CP-0020','facility_count':10,'unique_facility_count':10},
            {'borrower_party_id':'CP-0039','facility_count':3,'unique_facility_count':3},
            {'borrower_party_id':'CP-0044','facility_count':2,'unique_facility_count':2},
            {'borrower_party_id':'CP-0066','facility_count':3,'unique_facility_count':3},
            {'borrower_party_id':'CP-0075','facility_count':2,'unique_facility_count':2},
            {'borrower_party_id':'CP-0081','facility_count':2,'unique_facility_count':2},
            {'borrower_party_id':'CP-0011','facility_count':9,'unique_facility_count':9},
        ]
    if sql.startswith('SELECT COUNT(*) AS total_facilities'):
        assert len(params)==2
        return [{'total_facilities':31,'unique_facilities':31}]
    raise AssertionError('unexpected SQL')


def test_graph_gets_parent_from_join_not_internal_id():
    graph=v.inspect_complete_legacy_group(transport=transport)
    assert graph['parent_by_child']['CP-0039']=='CP-0020'
    assert graph['party_count']==8
    assert graph['parent_relationships_resolved']==6
    assert graph['group_members']==sorted(IDS[:7])
    assert graph['effective_dated_ownership_verified'] is False
    assert graph['financial_execution_authorised'] is False


def test_silver_full_relation_comparison():
    graph=v.inspect_complete_legacy_group(transport=transport)
    out=v.verify_silver_agreement(graph,read=silver_reader)
    assert out['graph_and_silver_edges_agree']
    assert out['not_certified_legal_ownership']


def test_gold_joins_count_not_amounts():
    out=v.verify_gold_borrower_joins(sorted(IDS[:7]),IDS,read=gold_reader)
    assert out['group_facility_count']==22
    assert out['all_batch_facility_count']==31
    assert out['facility_counts_by_group_party']['CP-0087']==0
    assert out['financial_amount_columns_read'] is False


def test_end_to_end_read_only_evidence_stays_unapproved():
    report=v.run_group_verification(graph_transport=transport,silver_read=silver_reader,gold_read=gold_reader)
    assert report['status']=='OBSERVED_JOIN_VERIFIED_NOT_AUTHORISED'
    assert report['gold_join_counts']['group_facility_count']==22
    assert report['group_execution_authorised'] is False
    assert report['financial_query_executed'] is False
    assert report['production_execution_authorised'] is False
    assert 'parent_by_child' not in report['legacy_fluree']


def test_graph_join_fails_when_raw_edge_unresolved():
    def missing(url,q):
        result=transport(url,q)
        if q['select']==['?childId','?parentId']: return result[:-1]
        return result
    with pytest.raises(GroupPreflightError,match='dangling'):
        v.inspect_complete_legacy_group(transport=missing)


def test_graph_rejects_duplicate_parent():
    def dup(url,q):
        result=transport(url,q)
        if q['select']==['?childId','?parentId']: return result+result[:1]
        if q['select']==['?childId','?parent']: return result+result[:1]
        return result
    with pytest.raises(GroupPreflightError,match='Duplicated'):
        v.inspect_complete_legacy_group(transport=dup)


def test_graph_rejects_unapproved_endpoint():
    with pytest.raises(GroupPreflightError,match='local'):
        v.inspect_complete_legacy_group(origin='https://evil.example',transport=transport)


def test_graph_rejects_missing_root():
    def missing(url,q):
        result=transport(url,q)
        if q['select']=='?partyId': return [i for i in result if i!='CP-0020']
        return result
    with pytest.raises(GroupPreflightError,match='Root'):
        v.inspect_complete_legacy_group(transport=missing)


def test_graph_rejects_cycle():
    def loop(url,q):
        result=transport(url,q)
        if q['select']=='?partyId': return result
        if q['select']==['?childId','?parent']: return result+[['CP-0020','351843720888339']]
        return result+[['CP-0020','CP-0039']]
    with pytest.raises(GroupPreflightError,match='Cycle'):
        v.inspect_complete_legacy_group(transport=loop)


def test_graph_rejects_truncation():
    def overflow(url,q):
        if q['select']=='?partyId': return ['CP-%04d' % i for i in range(v.MAX_PARTIES+1)]
        return transport(url,q)
    with pytest.raises(GroupPreflightError,match='exceeds'):
        v.inspect_complete_legacy_group(transport=overflow)


def test_silver_parity_fails_closed():
    graph=v.inspect_complete_legacy_group(transport=transport)
    def changed(sql,params):
        schema=_schema_fixture(sql,params)
        if schema is not None:return schema
        r=[dict(x) for x in SILVER]
        r[1]['is_subsidiary_of']='CP-0011'
        return r
    with pytest.raises(GroupPreflightError,match='disagree'):
        v.verify_silver_agreement(graph,read=changed)


def test_gold_duplicate_within_borrower_rejected():
    def duplicated(sql,params):
        r=gold_reader(sql,params)
        if 'GROUP BY' in sql:
            r[0]['unique_facility_count']=9
        return r
    with pytest.raises(GroupPreflightError,match='duplicated'):
        v.verify_gold_borrower_joins(IDS[:7],IDS,read=duplicated)


def test_gold_duplicate_across_borrowers_rejected():
    def duplicated(sql,params):
        r=gold_reader(sql,params)
        if 'SELECT COUNT(*)' in sql: return [{'total_facilities':31,'unique_facilities':30}]
        return r
    with pytest.raises(GroupPreflightError,match='duplicated'):
        v.verify_gold_borrower_joins(IDS[:7],IDS,read=duplicated)


def test_gold_unknown_borrower_rejected():
    def unknown(sql,params):
        r=gold_reader(sql,params)
        if 'GROUP BY' in sql: r[0]['borrower_party_id']='CP-9999'
        return r
    with pytest.raises(GroupPreflightError,match='Unknown'):
        v.verify_gold_borrower_joins(IDS[:7],IDS,read=unknown)


def test_wrong_date_fails_before_gold_read():
    with pytest.raises(GroupPreflightError,match='snapshot'):
        v.verify_gold_borrower_joins(IDS[:7],IDS,read=lambda *_:pytest.fail('no read'),as_of_date='2026-09-29')


def test_source_failure_returns_blocked_never_execution():
    report=v.run_group_verification(graph_transport=lambda *_:[],silver_read=silver_reader,
                                    gold_read=lambda *_:pytest.fail('No Gold'))
    assert report['status']=='BLOCKED'
    assert not report['group_execution_authorised']
