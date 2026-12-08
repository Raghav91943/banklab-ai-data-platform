"""Offline safety checks for the existing-ledger import fix."""
import json
import pytest
from scripts import migrate_fibo_only_v4_4 as m


def manifest(tmp_path):
    file=tmp_path/'fibo_slice.json'
    file.write_text(json.dumps({'terms':[{'iri':'urn:class','label':'Class','kind':'owl:Class','definition':'','source':'file.rdf'}],
                                'edges':[{'source':'urn:a','relation':'rdfs:subClassOf','target':'urn:b'}],
                                'mappings':[], 'release':'test'}))
    return str(file)


def test_preflight_empty_ledger(monkeypatch):
    monkeypatch.setattr(m.importer, 'source_graph_status', lambda base, ledger: {'party_count':7,'parent_edge_count':6})
    monkeypatch.setattr(m.importer, 'existing_schema_names', lambda base, ledger: {'_collection','_predicate'})
    assert m.preflight('http://localhost:8090','bank/fibo')['party_count']==7


def test_preflight_rejects_existing_application_data(monkeypatch):
    monkeypatch.setattr(m.importer, 'source_graph_status', lambda base, ledger: {'party_count':7,'parent_edge_count':6})
    monkeypatch.setattr(m.importer, 'existing_schema_names', lambda base, ledger: {'_collection','fiboTerm'})
    with pytest.raises(RuntimeError, match='Refusing import'):
        m.preflight('http://localhost:8090','bank/fibo')


def test_preflight_rejects_source_as_target():
    with pytest.raises(RuntimeError, match='exactly bank/fibo'):
        m.preflight('http://localhost:8090','bank/cib')


def test_apply_requires_ack(monkeypatch, tmp_path):
    fn=manifest(tmp_path)
    monkeypatch.setattr(m.importer,'post',lambda *a,**k: (_ for _ in ()).throw(AssertionError('never call Fluree')))
    with pytest.raises(SystemExit):
        m.main(['--manifest', fn, '--apply'])


def test_apply_writes_only_to_bank_fibo(monkeypatch,tmp_path):
    fn=manifest(tmp_path)
    calls=[]
    monkeypatch.setattr(m,'preflight',lambda *args: {'party_count':4,'parent_edge_count':3})
    monkeypatch.setattr(m,'verify',lambda *args: calls.append(('verify',args[1])))
    monkeypatch.setattr(m.importer,'source_graph_status',lambda *args: {'party_count':4,'parent_edge_count':3})
    monkeypatch.setattr(m.importer,'post',lambda base,endpoint,body,**kwargs: calls.append(('post',endpoint)))
    m.main(['--manifest',fn,'--apply','--ack-existing-ledger'])
    writes=[url for op,url in calls if op=='post']
    assert writes
    assert all(url=='/fdb/bank/fibo/transact' for url in writes)
    assert all('new-db' not in url for url in writes)


def test_dry_run_performs_no_api_calls(monkeypatch,tmp_path):
    fn=manifest(tmp_path)
    monkeypatch.setattr(m.importer,'post',lambda *a,**k: (_ for _ in ()).throw(AssertionError('cannot call Fluree')))
    monkeypatch.setattr(m.importer,'existing_schema_names',lambda *a: (_ for _ in ()).throw(AssertionError('cannot query Fluree')))
    m.main(['--manifest',fn])
