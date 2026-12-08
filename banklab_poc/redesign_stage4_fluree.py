"""Constrained Fluree v4 HTTP integration for isolated BankLab Stage 4.

Requires a v4-compatible discovery endpoint. Old fluree/ledger:latest is NOT
assumed compatible with OWL2RL query syntax. The existing bank/cib ledger is
never addressed. All discovery calls are read-only, all write calls require a
separate explicit CLI acknowledgement, and NO Gold SQL is executed here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, quote
from urllib.request import Request, urlopen

from .redesign_stage4_graph import (OUT_DIR, RDF, RDFS, MEAS, META, CONTEXT, DEMO,
                                    _field_iri, _get_json)
from . import redesign_stage3_measures as s3

LEDGER = 'banklab-stage4-sandbox-v052:main'
DEFAULT_URL = 'http://127.0.0.1:8090'
MAX_RESPONSE_BYTES = 2_000_000


class FlureeNotReady(RuntimeError):
    pass


def _preflight_jsonld_ids(doc, filename):
    """Fail closed on malformed JSON-LD IRI references BEFORE ledger creation.

    A value wrapped in ``{'@id': ...}`` becomes an RDF node reference, never
    free-form prose.  Reject compact IRIs whose prefixes are not declared,
    including the `NONE: ...` source annotation that broke v0.5.0.
    """
    if not isinstance(doc, dict) or not isinstance(doc.get('@context'), dict):
        raise FlureeNotReady('Missing JSON-LD @context: '+filename)
    context=doc['@context']
    if not isinstance(doc.get('@graph'),list) or not doc['@graph']:
        raise FlureeNotReady('Empty JSON-LD @graph: '+filename)
    nodes_checked=0
    def check(node,where):
        nonlocal nodes_checked
        if isinstance(node,list):
            for i,value in enumerate(node):
                check(value,where+'['+str(i)+']')
        elif isinstance(node,dict):
            if '@id' in node:
                iri=node['@id']
                if not isinstance(iri,str) or not iri or any(c.isspace() for c in iri):
                    raise FlureeNotReady('Invalid JSON-LD @id in '+filename+' at '+where+': '+repr(iri))
                # Full HTTP(S) IRIs, blank nodes, and explicitly declared CURIEs.
                parsed=urlsplit(iri)
                is_http=(parsed.scheme in ('https','http') and bool(parsed.netloc))
                is_blank=iri.startswith('_:') and len(iri)>2
                prefix=iri.split(':',1)[0] if ':' in iri else ''
                is_curie=(prefix in context and isinstance(context[prefix],str)
                          and context[prefix].startswith(('http://','https://')))
                if not (is_http or is_blank or is_curie):
                    raise FlureeNotReady('Unresolved JSON-LD @id in '+filename+' at '+where+': '+repr(iri))
                nodes_checked+=1
            if '@type' in node:
                types = node['@type'] if isinstance(node['@type'],list) else [node['@type']]
                if not types or any(not isinstance(t,str) or not t.strip() for t in types):
                    raise FlureeNotReady('Invalid JSON-LD @type in '+filename+' at '+where+
                                         ': must be an IRI string or an array of IRI strings')
                for typename in types:
                    parsed=urlsplit(typename)
                    is_http=parsed.scheme in ('https','http') and bool(parsed.netloc)
                    prefix=typename.split(':',1)[0] if ':' in typename else ''
                    is_curie=(prefix in context and isinstance(context[prefix],str)
                              and context[prefix].startswith(('http://','https://')))
                    if not (is_http or is_curie):
                        raise FlureeNotReady('Unresolved JSON-LD @type in '+filename+' at '+where+': '+repr(typename))
            for k,v in node.items():
                check(v,where+'.'+k)
    check(doc,'document')
    return nodes_checked


def _local_url(url):
    parsed=urlsplit(url)
    if parsed.scheme != 'http' or parsed.hostname not in ('localhost','127.0.0.1','::1'):
        raise ValueError('Stage 4 permits only local HTTP Fluree endpoints')
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/'):
        raise ValueError('Supply the local Fluree server origin only')
    return url.rstrip('/')


class FlureeV4:
    def __init__(self, origin=DEFAULT_URL, timeout=8):
        self.origin=_local_url(origin)
        self.timeout=timeout
        self.api_path=None

    def _request(self, method, path, body=None):
        if not path.startswith('/') or '//' in path:
            raise ValueError('Unsafe API path')
        headers={'Accept':'application/json'}
        payload=None
        if body is not None:
            headers['Content-Type']='application/json'
            payload=json.dumps(body).encode('utf-8')
        req=Request(self.origin+path, data=payload, headers=headers, method=method)
        try:
            with urlopen(req,timeout=self.timeout) as response:
                data=response.read(MAX_RESPONSE_BYTES+1)
                if len(data)>MAX_RESPONSE_BYTES:raise FlureeNotReady('Fluree response too large')
                return json.loads(data.decode('utf-8')) if data else {}
        except HTTPError as e:
            detail=e.read(512).decode('utf-8',errors='replace')
            raise FlureeNotReady('HTTP %s at %s: %s'%(e.code,path,detail)) from e
        except (URLError, TimeoutError, OSError) as e:
            raise FlureeNotReady('Cannot reach local Fluree at %s: %s'%(self.origin,e)) from e

    def probe(self):
        """Read-only and deliberately strict. Never infer version from a Docker tag."""
        try:
            info=self._request('GET','/.well-known/fluree.json')
        except FlureeNotReady as e:
            return {'compatible':False,'version_family':'UNDETERMINED_OR_LEGACY',
                    'origin':self.origin,'reason':str(e),
                    'next_step':'Check docker inspect for bank_fluree. Older fluree/ledger images are not presumed v4.'}
        path=info.get('api_base_url') if isinstance(info,dict) else None
        if isinstance(path,str) and path.startswith('/v1/fluree') and '..' not in path:
            self.api_path=path.rstrip('/')
            return {'compatible':True,'version_family':'V4_COMPATIBLE_ENDPOINTS',
                    'origin':self.origin,'api_base_url':self.api_path,
                    'auth':info.get('auth',{}),
                    'note':'API contract detected; reasoning still requires an actual OFF/ON test.'}
        return {'compatible':False,'version_family':'UNDETERMINED_OR_LEGACY',
                'origin':self.origin,'discovery_response':info,
                'reason':'The advertised v4 API base URL was not present'}

    def require_v4(self):
        result=self.probe()
        if not result['compatible']:
            raise FlureeNotReady(result.get('reason','No compatible Fluree v4 API'))
        return result

    def _ledger_path(self, operation):
        if operation not in ('query','insert'):
            raise ValueError('Unsupported operation')
        return self.api_path+'/'+operation+'/'+quote(LEDGER, safe=':')

    def query(self, document):
        self.require_v4()
        return self._request('POST',self._ledger_path('query'),document)

    def payloads(self, directory=OUT_DIR):
        """Read-only local integrity + JSON-LD IRI preflight for all four documents."""
        src=Path(directory)
        manifest=_get_json(src/'stage4_manifest.json')
        if not manifest['stable_gold_ids_verified']:
            raise FlureeNotReady('All 22 live Gold IDs must resolve before loading')
        if not manifest['fibo_selective_source_extracted']:
            raise FlureeNotReady('Pinned source-backed selective FIBO RDF slice is required')
        expected=['stage4_fibo_selective_TEST_ONLY.jsonld',
                  'stage4_banklab_tbox_TEST_ONLY.jsonld',
                  'stage4_metadata_and_measures_TEST_ONLY.jsonld',
                  'stage4_abox_fixture_TEST_ONLY.jsonld']
        docs=[]
        for name in expected:
            raw=(src/name).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=manifest['files_sha256'].get(name):
                raise FlureeNotReady('Manifest integrity check failed for '+name)
            doc=json.loads(raw)
            _preflight_jsonld_ids(doc,name)
            docs.append(doc)
        return expected,docs

    def bootstrap_isolated(self, directory=OUT_DIR):
        """Create only a brand-new fixed-name sandbox, after full local preflight."""
        expected,docs=self.payloads(directory)
        self.require_v4()
        # All four JSON-LD documents are validated before any server write.
        # The v0.5.2 sandbox name is new, leaving previous ledgers untouched.  Server refuses existing ledgers.
        genesis=self._request('POST',self.api_path+'/create',{'ledger':LEDGER})
        commits=[]
        for name, doc in zip(expected,docs):
            receipt=self._request('POST',self._ledger_path('insert'),doc)
            commits.append({'file':name,'receipt':receipt})
        # Never treat accepted HTTP inserts as proof that RDF class assertions persisted.
        from . import redesign_stage3_measures as _s3
        r=_s3.load_registry()
        required = [
            ('synthetic facility', DEMO+'FAC-DEMO-001',
             'https://banklab.example/ontology/credit/CreditFacilityExposureSnapshot'),
            ('first governed measure', r['measures'][0]['measure_iri'],
             r['measures'][0]['concept_class_iri']),
        ]
        checks=[]
        for label, subject, expected_type in required:
            q={'@context':{},'select':'?type',
               'where':{'@id':subject,'@type':'?type'},'reasoning':'none'}
            got=_values(self.query(q),'?type')
            if expected_type not in got:
                raise FlureeNotReady('Fluree accepted inserts but asserted type readback failed for '+
                     label+' ('+subject+'). Expected '+expected_type+'; actual '+repr(got)+
                     '. Preserve this ledger for diagnosis and do not claim bootstrap success.')
            checks.append({'resource':label,'asserted_type_readback':True})
        return {'created_ledger':LEDGER,'genesis':genesis,'commits':commits,
                'validated_assertions':checks,
                'warning':'Isolated test data only; FIBO import closure remains unverified.'}


def _values(response,variable):
    """Extract one-column Fluree JSON-LD or SPARQL-results JSON bindings.

    Refuse ambiguous response formats instead of inventing IRIs.
    """
    if isinstance(response,dict) and 'result' in response:
        response=response['result']
    if isinstance(response,dict) and 'results' in response and 'bindings' in response['results']:
        rows=response['results']['bindings']
        vals=[]
        for row in rows:
            v=row.get(variable.lstrip('?'))
            if not isinstance(v,dict) or 'value' not in v:
                raise FlureeNotReady('Unrecognised SPARQL binding')
            vals.append(v['value'])
        return vals
    if not isinstance(response,list):
        raise FlureeNotReady('Unexpected Fluree query result format')
    def as_value(v):
        if isinstance(v,str):return v
        if isinstance(v,dict) and isinstance(v.get('@id'),str):return v['@id']
        if isinstance(v,dict) and isinstance(v.get('@value'),str):return v['@value']
        raise FlureeNotReady('Unrecognised Fluree variable binding: '+str(v)[:120])
    out=[]
    for row in response:
        if isinstance(row,list) and len(row)==1:out.append(as_value(row[0]))
        elif isinstance(row,dict) and (variable in row or variable.lstrip('?') in row):
            out.append(as_value(row.get(variable,row.get(variable.lstrip('?')))))
        else:out.append(as_value(row))
    return out


def select_iri(client, subject=None, predicate=None, object_class=None, reasoning='none'):
    if object_class:
        where={'@id':'?x','@type':object_class}
    elif subject and predicate:
        where={'@id':subject,predicate:'?x'}
    else:raise ValueError('Query must specify type or subject/predicate')
    doc={'@context':{},'select':['?x'],'where':where,'reasoning':reasoning}
    values=_values(client.query(doc),'?x')
    if len(values)!=len(set(values)):
        values=sorted(set(values))
    return values


def reasoning_experiment(client):
    """Require actual live Fluree responses; never claim success from fixtures."""
    r=s3.load_registry()
    exposure=r['taxonomy']['exposure_class_iri']
    expected={m['measure_iri'] for m in r['measures'] if m['parent_class_iri']==exposure}
    off=select_iri(client,object_class=exposure,reasoning='none')
    on_rdfs=select_iri(client,object_class=exposure,reasoning='rdfs')
    on_owl=select_iri(client,object_class=exposure,reasoning='owl2rl')
    snap='https://banklab.example/ontology/credit/GoldReportingRecord'
    facility_off=select_iri(client,object_class=snap,reasoning='none')
    facility_on=select_iri(client,object_class=snap,reasoning='owl2rl')
    newly_inferred=sorted(set(on_owl)-set(off))
    evidence=[{'inferred_triple':[iri,RDF+'type',exposure],
               'asserted_triple':[iri,RDF+'type',next(m['concept_class_iri'] for m in r['measures'] if m['measure_iri']==iri)],
               'supporting_axiom':[next(m['concept_class_iri'] for m in r['measures'] if m['measure_iri']==iri),
                                   RDFS+'subClassOf',exposure],
               'explanation_source':'Stage 3 canonical ontology; reconstructed, not a Fluree native proof trace'}
              for iri in newly_inferred if iri in expected]
    return {'source':'ACTUAL_FLUREE_LEDGER_QUERY', 'ledger':LEDGER,
            'mode_off':off,'mode_rdfs':on_rdfs,'mode_owl2rl':on_owl,
            'newly_inferred':newly_inferred,
            'facility_snapshot_off':facility_off,'facility_snapshot_owl2rl':facility_on,
            'validated_three_exposure_inferences':expected.issubset(newly_inferred),
            'validated_facility_snapshot_inference':DEMO+'FAC-DEMO-001' in set(facility_on)-set(facility_off),
            'evidence':evidence,
            'note':'Inferred is defined by ON minus OFF in this ledger; OWL proof trees are not returned.'}


def semantic_discovery(client, parent_class=None):
    """Fluree returns semantic paths. Local registry only verifies, never selects."""
    r=s3.load_registry()
    parent=parent_class or r['taxonomy']['exposure_class_iri']
    if parent not in {r['taxonomy']['exposure_class_iri'], r['taxonomy']['root_class_iri']}:
        raise ValueError('Unknown governed measure discovery root')
    candidates=select_iri(client,object_class=parent,reasoning='rdfs')
    by_iri={m['measure_iri']:m for m in r['measures']}
    if not candidates:raise FlureeNotReady('Fluree returned no governed measures')
    result=[]
    for iri in candidates:
        if iri not in by_iri:
            raise FlureeNotReady('Fluree exposed unknown measure IRI: '+iri)
        m=by_iri[iri]
        defs=select_iri(client,subject=iri,predicate=MEAS+'hasGovernedDefinition')
        if defs != [m['definition_iri']]:
            raise FlureeNotReady('Measure/definition IRI mismatch for '+iri)
        definition=defs[0]
        field_refs=select_iri(client,subject=definition,predicate=MEAS+'usesGoldField')
        dependencies=select_iri(client,subject=definition,predicate=MEAS+'dependsOnMeasure')
        exact_dependencies=select_iri(client,subject=definition,predicate=MEAS+'dependsOnMeasureIRI')
        expected_deps={x['definition_iri'] for x in r['measures']
                       if x['measure_iri'] in s3._measure_references(m['formula'])}
        if set(dependencies)!=expected_deps or set(exact_dependencies)!=set(s3._measure_references(m['formula'])):
            raise FlureeNotReady('Measure dependency mismatch for '+iri)
        expected_fields=s3._field_references(m['formula'])
        mapped_fields=[]
        for field_node in field_refs:
            source=select_iri(client,subject=field_node,predicate=META+'mapsToOntologyTerm')
            datasets=select_iri(client,subject=field_node,predicate=META+'fieldInDataset')
            phys=select_iri(client,subject=field_node,predicate=META+'physicalColumn')
            ids=select_iri(client,subject=field_node,predicate=META+'stableGoldFieldId')
            if len(source)!=1 or len(datasets)!=1 or len(phys)!=1 or len(ids)!=1:
                raise FlureeNotReady('Unresolved Gold physical binding: '+field_node)
            if source[0] not in expected_fields:
                raise FlureeNotReady('Fluree returned a noncanonical field ontology IRI')
            mapped_fields.append({'fluree_field_node':field_node,'gold_dataset_iri':datasets[0],
                                  'gold_column':phys[0],'ontology_iri':source[0],
                                  'stable_gold_field_id':ids[0]})
        if len(mapped_fields)!=len(expected_fields):
            raise FlureeNotReady('Incomplete Gold-field discovery for '+iri)
        result.append({'measure_iri':iri,'measure_definition_iri':definition,
                       'measure_class_iri':m['concept_class_iri'],
                       'discovered_gold_fields':mapped_fields,
                       'dependent_measure_definition_iris':dependencies,
                       'dependent_measure_iris':exact_dependencies,
                       'requires_batch_and_as_of_date':True,
                       'authorized_for_agent_execution':False,
                       'execution_blocker':'Governed approval and query-plan authorisation not established; discovery only'})
    return {'source':'FLUREE_LIVE_SEMANTIC_QUERIES', 'ledger':LEDGER,
            'business_concept_iri':parent,'discovered_measures':result,
            'safe_to_execute':False,'postgres_modified':False}


def main(argv=None):
    p=argparse.ArgumentParser(description='Stage 4 isolated Fluree validation and discovery')
    actions=p.add_mutually_exclusive_group(required=True)
    actions.add_argument('--probe',action='store_true',help='Read-only API/version check')
    actions.add_argument('--preflight-payloads',action='store_true',
                         help='Check all local JSON-LD payloads and hashes without writing or contacting Fluree')
    actions.add_argument('--bootstrap-isolated-test-ledger',action='store_true',
                         help='Explicitly CREATE and load a brand-new isolated ledger')
    actions.add_argument('--reasoning',action='store_true',help='Read-only live OFF/RDFS/OWL2RL comparison')
    actions.add_argument('--discover-exposure',action='store_true',help='Read-only Fluree-led Gold field discovery')
    p.add_argument('--ack-isolated-test-write',action='store_true',help='Required only for --bootstrap-isolated-test-ledger')
    p.add_argument('--url',default=os.getenv('BANKLAB_STAGE4_FLUREE_URL',DEFAULT_URL))
    p.add_argument('--candidate-dir',type=Path,default=OUT_DIR)
    a=p.parse_args(argv)
    client=FlureeV4(a.url)
    if a.probe: result=client.probe()
    elif a.preflight_payloads:
        names,docs=client.payloads(a.candidate_dir)
        result={'preflight_passed':True,'target_new_ledger':LEDGER,
                'validated_files':names,'graph_nodes':[len(d['@graph']) for d in docs],
                'fluree_modified':False,'postgres_modified':False,
                'note':'Local structural IRI validation only; live Fluree acceptance not guaranteed.'}
    elif a.bootstrap_isolated_test_ledger:
        if not a.ack_isolated_test_write:
            p.error('Sandbox creation requires --ack-isolated-test-write')
        result=client.bootstrap_isolated(a.candidate_dir)
    elif a.reasoning:result=reasoning_experiment(client)
    else:result=semantic_discovery(client)
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
