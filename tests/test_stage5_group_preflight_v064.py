"""Offline tests for stage 5 group discovery preflight; never queries a database."""
import pytest
from banklab_poc import redesign_stage5_group_preflight as g

SILVER = [
    {'party_id':'CP-0020','legal_name':'Williams and Sons Group PLC','is_subsidiary_of':None},
    {'party_id':'CP-0039','legal_name':'Subsidiary A','is_subsidiary_of':'CP-0020'},
    {'party_id':'CP-0044','legal_name':'Subsidiary B','is_subsidiary_of':'CP-0039'},
    {'party_id':'CP-9000','legal_name':'Unrelated','is_subsidiary_of':None},
]


def read_silver(sql, params):
    assert sql.startswith('SELECT party_id, legal_name, is_subsidiary_of')
    assert 'silver.dim_counterparty' in sql
    assert params==(g.MAX_PARTIES+1,)
    return SILVER


def test_silver_detects_indirect_child_without_hardcoded_ids():
    out = g.probe_silver_counterparties(read=read_silver)
    assert [p['party_id'] for p in out['observed_group_members']] == [
        'CP-0020', 'CP-0039', 'CP-0044']
    assert out['group_exposure_authorised'] is False
    assert out['certified_legal_group'] is False
    assert out['no_gold_financial_rows_read'] is True


def test_duplicate_party_blocks():
    with pytest.raises(g.GroupPreflightError,match='Duplicate'):
        g.probe_silver_counterparties(read=lambda *a:SILVER+[SILVER[0]])


def test_missing_root_blocks():
    with pytest.raises(g.GroupPreflightError,match='root'):
        g.probe_silver_counterparties(read=lambda *a:SILVER[1:])


def test_cycles_anywhere_block():
    rows=[dict(x) for x in SILVER]
    rows[0]['is_subsidiary_of']='CP-0044'
    with pytest.raises(g.GroupPreflightError,match='Cycle'):
        g.probe_silver_counterparties(read=lambda *a:rows)


def test_dangling_parent_blocks():
    rows=[dict(x) for x in SILVER]
    rows[1]['is_subsidiary_of']='CP-0100'
    with pytest.raises(g.GroupPreflightError,match='missing'):
        g.probe_silver_counterparties(read=lambda *a:rows)


def test_illegal_parent_id_blocks():
    rows=[dict(x) for x in SILVER]
    rows[1]['is_subsidiary_of']='CP-X'
    with pytest.raises(g.GroupPreflightError,match='Invalid Silver parent'):
        g.probe_silver_counterparties(read=lambda *a:rows)


def test_graph_probe_fixed_query_local_endpoint_and_never_writes():
    requests=[]
    def transport(path,query):
        requests.append((path,query))
        return [['n1','counterparty/party_id','CP-0020'],
                ['n2','counterparty/is_subsidiary_of','n1'],
                ['n2','counterparty/party_id','CP-0039']]
    out=g.probe_legacy_graph(transport=transport)
    assert out['root_seen_in_sample']
    assert 'counterparty/is_subsidiary_of' in out['predicate_frequencies_in_sample']
    assert out['membership_authorised'] is False
    assert requests[0][0]=='http://127.0.0.1:8090/fdb/bank/cib/query'
    assert requests[0][1]=={'select':['?s','?p','?o'],
        'where':[['?s','?p','?o']], 'opts':{'limit':g.MAX_GRAPH+1,'prettyPrint':False}}


def test_graph_truncation_cannot_pass_membership():
    out=g.probe_legacy_graph(max_triples=1,transport=lambda *a:[
        ['n1','p','CP-0020'],['n2','p','CP-0039']])
    assert out['sample_truncated']
    assert out['membership_authorised'] is False
    assert out['party_ids_seen_in_sample']==['CP-0020']


@pytest.mark.parametrize('url', ['https://127.0.0.1:8090','http://example.com:8090',
                                  'http://127.0.0.1:8090/fdb/bank/cib',
                                  'http://user:pass@127.0.0.1:8090'])
def test_nonlocal_or_unsafe_origin_blocked(url):
    with pytest.raises(g.GroupPreflightError):
        g.probe_legacy_graph(url,transport=lambda *a:[])


def test_unexpected_graph_shape_fails_closed():
    with pytest.raises(g.GroupPreflightError):
        g.probe_legacy_graph(transport=lambda *a:{'not-a-result':'data'})


def test_preflight_never_claims_authorisation_even_if_both_sources_present():
    out=g.run_preflight(graph_transport=lambda *a:[['n','counterparty/party_id','CP-0020']],
                        silver_read=read_silver)
    assert out['group_execution_authorised'] is False
    assert out['gold_rows_read']==0
    assert out['legacy_fluree']['root_seen_in_sample']
    assert out['silver_counterparties']['observed_group_member_count']==3


def test_error_in_graph_does_not_erase_silver_evidence():
    out=g.run_preflight(graph_transport=lambda *a:{'oops':'wrong'},silver_read=read_silver)
    assert out['legacy_fluree']['status']=='UNAVAILABLE_OR_INCOMPATIBLE'
    assert out['silver_counterparties']['observed_group_member_count']==3


def test_error_in_silver_does_not_erase_graph_evidence():
    out=g.run_preflight(graph_transport=lambda *a:[],silver_read=lambda *a:(_ for _ in ()).throw(
        RuntimeError('db offline')))
    assert out['silver_counterparties']['status']=='UNAVAILABLE_OR_INCOMPATIBLE'
    assert out['legacy_fluree']['query_status']=='READ_ONLY_SAMPLE_OBTAINED'
