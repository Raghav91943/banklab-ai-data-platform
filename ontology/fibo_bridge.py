"""Import an audited official FIBO TBox subset alongside party nodes in bank/cib.

This imports a curated subset as queryable Fluree v1 *records*; it does NOT
install an OWL reasoner or automatically imply a FIBO type for any party.
Ledger writes always require explicit CLI confirmation and a local backup.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from rdflib import Graph, URIRef
from rdflib.namespace import RDF, RDFS, OWL, SKOS
import requests
import yaml

RELEASE = "master_2026Q2"
OFFICIAL_REPO = "https://github.com/edmcouncil/fibo"
BASE = "http://localhost:8090"
LEDGER = "bank/cib"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "reference" / "fibo_source"
DEFAULT_OUTPUT = ROOT / "ontology" / "build"
FIBO_BASE = "https://spec.edmcouncil.org/fibo/ontology/"
# These are *search terms*, NOT asserted ontology terms or equivalences.
SEEDS = {
    'legalentity', 'legalperson', 'organization', 'corporation', 'company',
    'creditfacility', 'creditagreement', 'loan', 'loanagreement', 'loancontract',
    'borrower', 'lender', 'creditlimit', 'commitment', 'principalbalance',
    'hascreditlimit', 'hasborrower', 'haslender', 'controls', 'iscontrolledby',
    'ownership', 'owns', 'parent', 'obligation', 'contractualcommitment'
}
RELATIONS = {str(RDFS.subClassOf): 'rdfs:subClassOf',
             str(RDFS.subPropertyOf): 'rdfs:subPropertyOf',
             str(RDFS.domain): 'rdfs:domain', str(RDFS.range): 'rdfs:range',
             str(OWL.equivalentClass): 'owl:equivalentClass',
             str(OWL.equivalentProperty): 'owl:equivalentProperty'}
CLASSES = {OWL.Class: 'owl:Class', RDFS.Class: 'rdfs:Class'}
PROPERTIES = {OWL.ObjectProperty: 'owl:ObjectProperty',
              OWL.DatatypeProperty: 'owl:DatatypeProperty', RDF.Property: 'rdf:Property'}


def local_name(uri):
    return re.split(r'[/#]', str(uri))[-1]


def norm(s):
    return re.sub('[^a-z0-9]', '', str(s).lower())


def one_literal(g, subject, predicates):
    for predicate in predicates:
        for obj in g.objects(subject, predicate):
            if hasattr(obj, 'language') and obj.language not in (None, 'en', 'en-US', 'en-GB'):
                continue
            return str(obj)[:2500]
    return ''


def read_mapping_claims(metrics_yaml, pg_dsn=None):
    claims=[]
    if metrics_yaml.exists():
        content=yaml.safe_load(metrics_yaml.read_text(encoding='utf8')) or {}
        for metric, definition in (content.get('metrics') or {}).items():
            iri=definition.get('fibo_alignment')
            if iri:
                claims.append({'source': f'metric:{metric}', 'declared_fibo': str(iri)})
    if pg_dsn:
        try:
            import psycopg
            # psycopg expects regular PostgreSQL DSN, not SQLAlchemy driver notation.
            clean=re.sub(r'^postgresql\+[^:]+:', 'postgresql:', pg_dsn)
            with psycopg.connect(clean,connect_timeout=4) as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT table_name,column_name,fibo_class,fibo_predicate FROM meta.data_dictionary')
                    for table,col,cl,pr in cur.fetchall():
                        for t,val in [('fibo_class',cl),('fibo_predicate',pr)]:
                            if val:
                                claims.append({'source':f'{table}.{col} ({t})','declared_fibo':str(val)})
        except Exception as e:
            print(f'Note: PostgreSQL metadata not loaded ({type(e).__name__}); YAML mappings still checked.')
    return claims


def parse_source(source_root, claims, max_terms=130, max_files=1000):
    if not source_root.exists():
        raise FileNotFoundError(f'FIBO source absent: {source_root}. Run fetch command in README.')
    paths=[]
    # Target a reusable ontology slice instead of importing all FIBO/Owl restrictions.
    for area in ('BE','FBC','FND','LOAN'):
        paths.extend(sorted((source_root / area).rglob('*.rdf')))
    if not paths:
        raise FileNotFoundError('No official .rdf files found under FIBO BE/FBC/FND/LOAN.')
    if len(paths)>max_files:
        raise RuntimeError(f'Too many ontology files ({len(paths)}), max={max_files}; set --max-files explicitly.')
    all_terms={}; all_edges=set(); ns={}; skipped=[]
    for i,path in enumerate(paths,1):
        graph=Graph()
        try:
            graph.parse(str(path),format='xml')
        except Exception as e:
            skipped.append(f'{path.relative_to(source_root)}: {type(e).__name__}: {str(e)[:100]}')
            continue
        for prefix,namespace in graph.namespaces():
            if prefix and str(namespace).startswith(FIBO_BASE): ns[str(prefix)]=str(namespace)
        for subject,typ in graph.subject_objects(RDF.type):
            if not isinstance(subject,URIRef) or not str(subject).startswith(FIBO_BASE):continue
            kind=CLASSES.get(typ) or PROPERTIES.get(typ)
            if not kind:continue
            iri=str(subject)
            record=all_terms.setdefault(iri,{'iri':iri,'kind':kind,'label':'','definition':'','source':''})
            if not record['source']:
                record['source']=str(path.relative_to(source_root))
                record['label']=one_literal(graph,subject,(RDFS.label,SKOS.prefLabel)) or local_name(iri)
                record['definition']=one_literal(graph,subject,(SKOS.definition,RDFS.comment))
        for rel,pred in RELATIONS.items():
            for s,o in graph.subject_objects(URIRef(rel)):
                if isinstance(s,URIRef) and isinstance(o,URIRef) and str(s).startswith(FIBO_BASE):
                    all_edges.add((str(s),pred,str(o)))
        graph.close()
    if not all_terms:
        raise RuntimeError('No FIBO class/property declarations found. Check repository checkout.')
    declared=[]
    for claim in claims:
        raw=claim['declared_fibo'].strip()
        if raw.startswith(('https://','http://')): target=raw
        elif ':' in raw:
            p,local=raw.split(':',1)
            target=ns.get(p, '')+local if p in ns else None
        else:target=None
        matches=[t for t in all_terms if norm(local_name(t))==norm(raw.split(':')[-1])]
        status='VERIFIED_EXACT_IRI' if target in all_terms else 'UNRESOLVED'
        declared.append({**claim,'resolved_iri':target if status=='VERIFIED_EXACT_IRI' else None,
                         'status':status,'possible_candidates':sorted(matches)[:6]})
    ranking=[]
    resolved={m['resolved_iri'] for m in declared if m['resolved_iri']}
    for iri,t in all_terms.items():
        local=norm(local_name(iri)); label=norm(t['label'])
        score=100 if iri in resolved else 0
        if local in SEEDS: score+=60
        elif any(s in local for s in ('borrower','lender','creditfacility','legalentity','loanagreement','ownership','control','commitment')): score+=20
        if label in SEEDS:score+=10
        if score:ranking.append((score,iri))
    ranking.sort(key=lambda x:(-x[0],x[1]))
    selected={iri for _,iri in ranking[:max_terms]}
    # Add a bounded one-hop formal ontology neighborhood, still only verified terms.
    for s,p,o in sorted(all_edges):
        if len(selected)>=max_terms+35:break
        if s in selected and o in all_terms:selected.add(o)
    terms=[all_terms[iri] for iri in sorted(selected)]
    edges=[{'source':s,'relation':p,'target':o} for s,p,o in sorted(all_edges)
           if s in selected and o in selected]
    return {'release':RELEASE,'source_repo':OFFICIAL_REPO, 'files_scanned':len(paths),
            'files_with_errors':skipped,'all_ontology_terms_found':len(all_terms),
            'terms':terms,'edges':edges,'mappings':declared,
            'note':'Targeted declared OWL classes, properties and *direct* axioms only; not OWL import closure or reasoner.'}


def save_build(data, output):
    output.mkdir(parents=True, exist_ok=True)
    payload=json.dumps(data,indent=2,ensure_ascii=False)
    (output/'fibo_slice.json').write_text(payload,encoding='utf8')
    print('Prepared:',output/'fibo_slice.json')
    print(f"Scanned {data['files_scanned']} RDF/XML modules; selected {len(data['terms'])} terms and {len(data['edges'])} direct formal edges")
    statuses={s:sum(x['status']==s for x in data['mappings']) for s in ('VERIFIED_EXACT_IRI','UNRESOLVED')}
    print('Mapping audit:',statuses,'(unresolved requires a real ontology review)')


def post(base,endpoint,payload, timeout=35):
    r=requests.post(f'{base.rstrip("/")}{endpoint}',json=payload,
                    headers={'Content-Type':'application/json','Accept':'application/json'},timeout=timeout)
    if not r.ok:raise RuntimeError(f'Fluree HTTP {r.status_code} at {endpoint}: {r.text[:700]}')
    try:return r.json()
    except ValueError:return r.text


def ledger_query(base, ledger, select, where, limit=5000):
    return post(base,f'/fdb/{ledger}/query',{'select':select,'where':where,
                'opts':{'limit':limit}},timeout=40)


def source_graph_status(base, ledger):
    """Read existing party records and parent edges before touching the ledger."""
    parties = ledger_query(base,ledger,['?id'],[['?s','party/partyId','?id']],5000)
    if not isinstance(parties,list) or not parties:
        raise RuntimeError('Existing bank/cib parties could not be read; import refused.')
    edges = ledger_query(base,ledger,['?child','?parent'],[['?child','party/parent','?parent']],5000)
    if not isinstance(edges,list):
        raise RuntimeError('Could not establish baseline party/parent relationships.')
    if len(parties)>=5000 or len(edges)>=5000:
        raise RuntimeError('Baseline bounded query reached cap; expand audit before importing.')
    return {'party_count':len(parties),'parent_edge_count':len(edges)}


def existing_schema_names(base, ledger):
    records=ledger_query(base,ledger,['?name'],[['?p','_predicate/name','?name']],5000)
    if not isinstance(records,list):
        raise RuntimeError('Cannot inspect existing Fluree v1 schema safely.')
    names=[]
    for r in records:
        if isinstance(r,(list,tuple)) and r: names.append(str(r[0]))
        elif isinstance(r,dict):names.append(str(r.get('name',r.get('?name',''))))
    if len(records)>=5000:
        raise RuntimeError('Predicate schema query truncated; cannot safely detect collisions.')
    collections=ledger_query(base,ledger,['?name'],[['?c','_collection/name','?name']],5000)
    if not isinstance(collections,list) or len(collections)>=5000:
        raise RuntimeError('Collection schema could not be safely inspected.')
    for row in collections:
        if isinstance(row,(list,tuple)) and row: names.append(str(row[0]))
        elif isinstance(row,dict): names.append(str(row.get('name',row.get('?name',''))))
    return set(names)

def schema():
    # Fluree v1 schema: collections + predicates registered before data.
    collections=[{'_id':'_collection','name':name} for name in ('fiboTerm','fiboAxiom','fiboMap')]
    fields={
        'fiboTerm/iri':('string',True),'fiboTerm/label':('string',False),
        'fiboTerm/kind':('string',False),'fiboTerm/definition':('string',False),
        'fiboTerm/sourceFile':('string',False),'fiboTerm/release':('string',False),
        'fiboAxiom/key':('string',True),'fiboAxiom/subject':('ref',False),
        'fiboAxiom/predicate':('string',False),'fiboAxiom/object':('ref',False),
        'fiboMap/key':('string',True),'fiboMap/physical':('string',False),
        'fiboMap/target':('ref',False),'fiboMap/release':('string',False)
    }
    preds=[]
    for name,(typ,unique) in fields.items():
        obj={'_id':'_predicate','name':name,'type':typ}
        if unique: obj.update({'unique':True,'upsert':True})
        preds.append(obj)
    return collections+preds


def chunked(items, max_items=70):
    for ix in range(0,len(items),max_items):yield items[ix:ix+max_items]


def rows_for_import(data):
    # No fabricated ontology links: every axiom uses real RDF URIs from source.
    terms=[];axioms=[];maps=[]
    for i,t in enumerate(data['terms']):
        terms.append({'_id':f'fiboTerm$temp{i}', 'iri':t['iri'],'label':t['label'],
                      'kind':t['kind'],'definition':t['definition'] or '',
                      'sourceFile':t['source'],'release':data['release']})
    for i,a in enumerate(data['edges']):
        key=hashlib.sha256(f"{a['source']}|{a['relation']}|{a['target']}".encode()).hexdigest()
        axioms.append({'_id':f'fiboAxiom$temp{i}','key':key,
                       'subject':['fiboTerm/iri',a['source']],
                       'predicate':a['relation'],
                       'object':['fiboTerm/iri',a['target']]})
    k=0
    for m in data['mappings']:
        if m['status']!='VERIFIED_EXACT_IRI':continue
        key=hashlib.sha256((m['source']+'|'+m['resolved_iri']).encode()).hexdigest()
        maps.append({'_id':f'fiboMap$temp{k}','key':key,'physical':m['source'],
                     'target':['fiboTerm/iri',m['resolved_iri']],'release':data['release']})
        k+=1
    return terms,axioms,maps


def import_build(base,ledger,data, apply=False, acknowledged=False):
    """Add ontology-only namespaced collections to existing bank/cib, never delete.

    Not atomic across batches: on failure stop and inspect state, do not rerun.
    """
    if ledger != 'bank/cib':
        raise ValueError('This version intentionally targets the existing bank/cib ledger only.')
    terms, axioms, maps = rows_for_import(data)
    print(f'PLAN for EXISTING {ledger}: {len(terms)} FIBO term nodes, {len(axioms)} direct axioms, {len(maps)} VERIFIED mappings.')
    print('Facility and covenant records in PostgreSQL are not copied or modified.')
    print('Only ontology collections named fiboTerm, fiboAxiom and fiboMap will be added.')
    print('OWL reasoning and automatic class inference are NOT activated.')
    if not apply:
        print('DRY RUN ONLY. No Fluree changes. Review the mapping audit first.')
        return
    if not acknowledged:
        raise ValueError('bank/cib import refused: back up the Fluree volume and pass --ack-existing-ledger.')
    # Require unambiguous access to original live graph and review schema conflicts.
    before=source_graph_status(base,ledger)
    names=existing_schema_names(base,ledger)
    expected={item['name'] for item in schema()}
    collisions=sorted(expected & names)
    if collisions:
        raise RuntimeError('FIBO schema already exists/partly imported; no automatic rewrite. Collisions: '+str(collisions[:12]))
    # Querying unknown predicate may return an error: schema preflight is the guard.
    print('Pre-import live counterparties:',before)
    print('Creating namespaced FIBO collections and predicates...')
    post(base,f'/fdb/{ledger}/transact',schema())
    for label,rows in [('terms',terms),('axioms',axioms),('verified mappings',maps)]:
        for ix, block in enumerate(chunked(rows)):
            post(base,f'/fdb/{ledger}/transact',block,timeout=45)
        print('Imported',label,len(rows))
    verify_build(base,ledger,data)
    after=source_graph_status(base,ledger)
    if after != before:
        raise RuntimeError(f'WARNING: party graph baseline changed during import: before={before}, after={after}')
    print('Existing party graph preserved:',after)

def verify_build(base,ledger,data):
    pairs=[('terms','fiboTerm/iri',len(data['terms'])),
           ('axioms','fiboAxiom/key',len(data['edges'])),
           ('verified mappings','fiboMap/key',sum(m['status']=='VERIFIED_EXACT_IRI' for m in data['mappings']))]
    for label,predicate,expected in pairs:
        result=ledger_query(base,ledger,['?value'],[['?s',predicate,'?value']],max(expected+20,25))
        actual=len(result) if isinstance(result,list) else -1
        print(f'{label}: Fluree={actual}, prepared={expected}')
        if actual!=expected: raise RuntimeError(f'FAILED verification for {label}')
    print('Verified direct ontology slice in Fluree. OWL inference is NOT enabled.')


def main(argv=None):
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','import','verify'))
    parser.add_argument('--source',type=Path,default=DEFAULT_SOURCE)
    parser.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--metrics',type=Path,default=ROOT.parent/'metrics.yaml')
    parser.add_argument('--max-terms',type=int,default=130)
    parser.add_argument('--max-files',type=int,default=1000)
    parser.add_argument('--base',default=os.environ.get('BANKLAB_FLUREE_BASE',BASE))
    parser.add_argument('--ledger',default=LEDGER)
    parser.add_argument('--apply',action='store_true',help='Write namespaced ontology data into bank/cib.')
    parser.add_argument('--ack-existing-ledger',action='store_true',help='Confirmed a backup and accept existing-ledger ontology transaction risk.')
    args=parser.parse_args(argv)
    if args.action=='prepare':
        claims=read_mapping_claims(args.metrics,os.getenv('BANKLAB_PG_DSN'))
        data=parse_source(args.source,claims,args.max_terms,args.max_files)
        save_build(data,args.output)
        return
    f=args.output/'fibo_slice.json'
    if not f.exists():raise FileNotFoundError('Run prepare first: no fibo_slice.json found.')
    data=json.loads(f.read_text(encoding='utf8'))
    if args.action=='import':import_build(args.base,args.ledger,data,args.apply,args.ack_existing_ledger)
    else:verify_build(args.base,args.ledger,data)

if __name__=='__main__':
    try:main()
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}',file=sys.stderr)
        sys.exit(1)
