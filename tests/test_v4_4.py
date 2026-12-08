"""v4.4 architecture contracts; no Gemini, network or database dependencies."""
import ast
from pathlib import Path
from banklab_poc import agent, postgres as pg, fibo_ledger
from scripts import migrate_fibo_only_v4_4 as migration

ROOT=Path(__file__).resolve().parents[1]


def test_v44_four_independent_switches():
    flags=agent.Switches(metadata=True,semantics=True,graph=True,ontology=False)
    names=agent.permitted_names(flags)
    assert 'get_group_members' in names
    assert 'query_governed_metric' in names
    assert 'resolve_fibo_context' not in names
    flags=agent.Switches(metadata=True,semantics=False,graph=True,ontology=True)
    names=agent.permitted_names(flags)
    assert 'get_group_members' in names
    assert 'query_governed_metric' not in names
    assert 'resolve_fibo_context' in names
    flags=agent.Switches(metadata=False,semantics=True,graph=False,ontology=True)
    names=agent.permitted_names(flags)
    assert 'query_governed_metric' in names
    assert 'get_group_members' not in names
    assert 'resolve_fibo_context' not in names


def test_group_tool_comes_from_postgres_not_fluree(monkeypatch):
    calls=[]
    def fake_sql(root):
        calls.append(root)
        return {'source':'PostgreSQL silver.dim_counterparty','root_party_id':root,'party_ids':[root]}
    monkeypatch.setattr(agent.pg,'group_members',fake_sql)
    monkeypatch.setattr(agent.fluree,'group_members',lambda *_: (_ for _ in ()).throw(AssertionError('Fluree must NOT provide hierarchy')))
    result=agent.execute_tool('get_group_members',{'root_party_id':'CP-0020'},agent.Switches())
    assert result['source'].startswith('PostgreSQL')
    assert calls==['CP-0020']


def test_recursive_hierarchy_is_bounded_and_uses_actual_column(monkeypatch):
    seen=[]
    def fake_read(query, params):
        seen.append((query,params))
        return [dict(party_id='CP-0020',legal_name='Root',parent_party_id=None,depth=0,path=['CP-0020']),
                dict(party_id='CP-0039',legal_name='Child',parent_party_id='CP-0020',depth=1,path=['CP-0020','CP-0039']),
                dict(party_id='CP-0044',legal_name='Grandchild',parent_party_id='CP-0039',depth=2,path=['CP-0020','CP-0039','CP-0044'])]
    monkeypatch.setattr(pg,'_read',fake_read)
    result=pg.group_members('cp-0020')
    assert result['party_ids']==['CP-0020','CP-0039','CP-0044']
    assert result['relationship_evidence'][1]['depth']==2
    assert result['scope_verified'] is False
    assert 'WITH RECURSIVE' in seen[0][0]
    assert 'is_subsidiary_of' in seen[0][0]
    assert seen[0][1]==('CP-0020',20,301)


def test_group_invalid_input_never_queries(monkeypatch):
    monkeypatch.setattr(pg,'_read',lambda *_: (_ for _ in ()).throw(AssertionError('no DB call')))
    assert 'error' in pg.group_members('CP-0020;DROP TABLE silver.dim_counterparty')


def test_ontology_fluree_query_has_no_party_predicate(monkeypatch):
    seen=[]
    def fake_post(select, where, limit):
        seen.append(where)
        return [['https://spec.edmcouncil.org/fibo/ontology/FBC/DebtAndEquities/Debt/Borrower','Borrower','owl:Class']]
    monkeypatch.setattr(fibo_ledger.fluree,'_post_legacy',fake_post)
    x=fibo_ledger.term_rows(10)
    assert x[0]['label']=='Borrower'
    assert all('party/' not in str(w) for w in seen)


def test_marketplace_has_new_title_and_demo_source():
    txt=(ROOT/'app_poc.py').read_text()
    assert "'Fluree - FIBO Ledger'" in txt
    assert 'What is our total committed exposure to Williams and Sons Group' in txt
    assert "C · Discovery-first (new)" in txt
    assert 'ontology = st.toggle' in txt


def test_migration_dry_run_never_writes(monkeypatch,tmp_path):
    manifest=tmp_path/'fibo_slice.json'
    manifest.write_text('{"terms":[{"iri":"urn:test","label":"Test","kind":"owl:Class","definition":"","source":"test.rdf"}],"edges":[{"source":"x","relation":"p","target":"y"}],"mappings":[],"release":"test"}')
    monkeypatch.setattr(migration.importer,'post',lambda *_a,**_kw: (_ for _ in ()).throw(AssertionError('cannot write')))
    migration.main(['--manifest',str(manifest)])


def test_migration_does_not_allow_original_ledger(monkeypatch,tmp_path):
    import pytest
    manifest=tmp_path/'fibo_slice.json'
    manifest.write_text('{}')
    with pytest.raises(SystemExit):
        migration.main(['--manifest',str(manifest),'--target','bank/cib'])


def test_group_metric_requires_fresh_and_exact_postgres_hierarchy():
    flags=agent.Switches(metadata=True,semantics=True,graph=True,ontology=True)
    q='What is group committed exposure of CP-0020 including subsidiaries?'
    args={'metric_name':'committed_exposure','entity_ids':['CP-0020','CP-0039']}
    no_proof=agent.authorize_exposure_args('query_governed_metric',args,q,flags,{'CP-0020'})
    assert 'FRESH_GROUP_EVIDENCE_REQUIRED' in no_proof['error']
    incomplete=agent.authorize_exposure_args('query_governed_metric',args,q,flags,
                                              {'CP-0020','CP-0039','CP-0044'},
                                              {'CP-0020','CP-0039','CP-0044'})
    assert 'GROUP_ENTITY_LIST_MISMATCH' in incomplete['error']
    valid=agent.authorize_exposure_args('query_governed_metric',
                                       {'metric_name':'committed_exposure','entity_ids':['CP-0044','CP-0039','CP-0020']},
                                       q,flags,{'CP-0020','CP-0039','CP-0044'},
                                       {'CP-0020','CP-0039','CP-0044'})
    assert valid is None
