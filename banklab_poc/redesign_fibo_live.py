"""Stage 2 read-only exact-IRI check against the dedicated bank/fibo Fluree v1 ledger.

This does not infer ontology alignment, approve mappings or traverse banking instances.
The live check is intentionally explicit and independent of catalogue publishing.
"""
import os
from urllib.parse import quote
import requests
from .config import settings
from .redesign_catalog import validate_iri


def fibo_ledger():
    """Use ontology-only ledger, not legacy bank/cib party graph."""
    ledger=os.getenv('BANKLAB_FIBO_LEDGER', 'bank/fibo').strip('/')
    if not ledger or '..' in ledger or not all(x for x in ledger.split('/')):
        raise ValueError('Invalid BANKLAB_FIBO_LEDGER setting')
    return ledger


def _records(data):
    if isinstance(data,dict):
        data=data.get('data',data.get('results',data))
        if isinstance(data,dict):
            data=data.get('bindings',[])
    if not isinstance(data,list):
        raise ValueError('Fluree returned unexpected query format')
    result=[]
    for row in data:
        if isinstance(row,(list,tuple)) and len(row)>=2:
            result.append({'label':str(row[0]),'kind':str(row[1])})
        elif isinstance(row,dict):
            def scalar(v):
                return v.get('value',v.get('@value',v.get('@id',''))) if isinstance(v,dict) else v
            label=scalar(row.get('label',row.get('?label')))
            kind=scalar(row.get('kind',row.get('?kind')))
            if label is not None and kind is not None:
                result.append({'label':str(label),'kind':str(kind)})
    return result


def verify_iri(exact_iri, session=None):
    """Check existence and stored term kind. Never updates registry/approval state."""
    validate_iri(exact_iri)
    ledger=fibo_ledger()
    if settings.fluree_base.startswith('https://') or settings.fluree_base.startswith('http://'):
        endpoint=settings.fluree_base.rstrip('/')+'/fdb/'+quote(ledger,safe='/')+'/query'
    else:
        raise ValueError('Fluree base URL must start with HTTP(S)')
    headers={'Accept':'application/json','Content-Type':'application/json'}
    if settings.fluree_token:
        headers['Authorization']='Bearer '+settings.fluree_token
    payload={
        'select':['?label','?kind'],
        'where':[['?term','fiboTerm/iri',exact_iri],
                 ['?term','fiboTerm/label','?label'],
                 ['?term','fiboTerm/kind','?kind']],
        'opts':{'limit':10,'prettyPrint':False}
    }
    http=session if session is not None else requests
    response=http.post(endpoint,json=payload,headers=headers,timeout=12)
    response.raise_for_status()
    terms=_records(response.json())
    return {
        'iri':exact_iri,'ledger':ledger,'status':'FOUND_IN_FLUREE' if terms else 'NOT_PRESENT_IN_IMPORTED_SLICE',
        'terms':terms,
        'note':'Read-only exact-IRI lookup of the selected imported FIBO terms. '
               'Presence proves an ontology reference exists in this ledger, NOT that a Gold mapping is semantically approved. '
               'Absence is not proof the concept is absent from complete FIBO.'
    }
