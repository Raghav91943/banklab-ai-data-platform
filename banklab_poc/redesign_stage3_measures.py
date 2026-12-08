"""Stage 3: five governed measures, taxonomy and exact Stage 2 IRI references.

Source of truth: reference/stage3_governed_measures.json. No writes to
PostgreSQL or Fluree. Stage 4 receives a candidate semantic export only.
Calculations are evaluated against complete read-only Gold snapshot rows, with
an explicit live-catalogue identity check and safe structured formula syntax.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'reference' / 'stage3_governed_measures.json'
STAGE2_CONTRACT = ROOT / 'reference' / 'stage3_handoff' / 'stage2_canonical_semantic_contract.json'
STAGE4_DIR = ROOT / 'reference' / 'stage4_handoff'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
OWL = 'http://www.w3.org/2002/07/owl#'
XSD = 'http://www.w3.org/2001/XMLSchema#'
SAFE_SQL_NAME = re.compile(r'^[a-z][a-z0-9_]*$')
MAX_SNAPSHOT_ROWS = 50000


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _canonical_fields(stage2=None):
    s = stage2 if stage2 is not None else _read(STAGE2_CONTRACT)
    if (not isinstance(s.get('fields'),list) or not s['fields']
            or s.get('field_count')!=len(s['fields'])
            or len({(f.get('gold_dataset'),f.get('gold_column')) for f in s['fields']})!=len(s['fields'])):
        raise ValueError('Stage 2 canonical field contract is malformed, incomplete or duplicated')
    return s


def _iri_fields(stage2):
    """IRI alone is not a SQL column: require unique source-qualified binding."""
    idx = {}
    for row in stage2['fields']:
        iri = row['ontology_iri']
        if iri:
            idx.setdefault(iri, []).append(row)
    return idx


def _measure_references(node):
    if node['op'] == 'SUBTRACT':
        return [x['measure_iri'] for x in node['inputs']]
    return []


def _field_references(node):
    return [node['field_iri']] if node['op'] != 'SUBTRACT' else []


def load_registry(path=REGISTRY, stage2=None):
    """Validate any governed measure set, source-qualified IRIs and acyclic formulas."""
    r = _read(path)
    s = _canonical_fields(stage2)
    measures = r['measures']
    if not isinstance(measures,list) or not measures or len(measures)>200:
        raise ValueError('Governed measure list missing or exceeds safe bound')
    if any(not isinstance(m,dict) or not m.get('measure_id') for m in measures):
        raise ValueError('Malformed governed measure entry')
    ids=[m['measure_id'] for m in measures]
    if len(set(ids))!=len(ids):
        raise ValueError('Duplicate measure IDs')
    ns = r['ontology_namespace']
    mid = r['measure_namespace']
    byiri = {m['measure_iri']: m for m in measures}
    if (len(byiri)!=len(measures)
            or len({m['concept_class_iri'] for m in measures})!=len(measures)
            or len({m['definition_iri'] for m in measures})!=len(measures)):
        raise ValueError('Measure, class and definition IRIs must be unique')
    if r['taxonomy']['exposure_is_measure'] is not False:
        raise ValueError('Exposure is a parent class, not a governed measure')
    expos=r['taxonomy']['exposure_class_iri']
    root=r['taxonomy']['root_class_iri']
    if any(m['parent_class_iri'] not in (expos,root) for m in measures):
        raise ValueError('Ungoverned parent measure class')
    fields = _iri_fields(s)
    ds = r['calculation_scope']['gold_dataset']
    if not isinstance(ds,str) or not ds.startswith('gold.') or not SAFE_SQL_NAME.fullmatch(ds.split('.',1)[1]):
        raise ValueError('Invalid approved Gold dataset scope')
    required = set(r['calculation_scope']['required_context'])
    if required != {'batch_id','as_of_date'}:
        raise ValueError('Both snapshot and batch filters are mandatory')
    goldcols = {(f['gold_dataset'],f['gold_column']):f for f in s['fields']}
    if not required.issubset({col for dataset,col in goldcols if dataset == ds}):
        raise ValueError('Stage 2 missing mandatory batch/date fields')
    for m in measures:
        if (not m['measure_iri'].startswith(mid) or not m['concept_class_iri'].startswith(ns)
                or not m['definition_iri'].startswith(r['definition_namespace'])):
            raise ValueError('Measure or class IRI outside BankLab namespace')
        if m['governance_status'] != 'DESIGN_NOT_AUTHORISED_FOR_AGENT_EXECUTION':
            raise ValueError('No agent execution approval can be inferred')
        if not m['owner_role'] or not m['version'] or not m['effective_from']:
            raise ValueError('Measure definition missing governance metadata')
        date.fromisoformat(m['effective_from'])
        aliases=m.get('question_aliases',[])
        if not isinstance(aliases,list) or any(not isinstance(x,str) or not x.strip() or len(x)>150 for x in aliases):
            raise ValueError('Invalid governed measure question aliases')
        node=m['formula']
        op=node.get('op')
        if op in ('SUM','COUNT_DISTINCT','AVERAGE_NON_NULL'):
            if set(node) != {'op','field_iri'}:
                raise ValueError('Unexpected field formula syntax')
            refs = fields.get(node['field_iri'],[])
            if len(refs) != 1 or refs[0]['gold_dataset'] != ds or refs[0]['ontology_source'] != 'BANKLAB':
                raise ValueError('Measure field IRI does not uniquely resolve to an approved Stage 2 design target')
            if refs[0]['element_type'] != 'DATATYPE_PROPERTY':
                raise ValueError('A measure input must be a Gold numeric/string datatype property')
            if op in ('SUM','AVERAGE_NON_NULL') and refs[0]['declared_range'] != 'xsd:decimal':
                raise ValueError('Non-numeric measure input')
        elif op == 'SUBTRACT':
            if set(node) != {'op','inputs'} or len(node['inputs']) != 2:
                raise ValueError('Subtraction requires two measure-IRI operands')
            if any(set(x) != {'measure_iri'} or x['measure_iri'] not in byiri for x in node['inputs']):
                raise ValueError('Unknown measure IRI in dependency')
            if any(byiri[x['measure_iri']]['unit'] != m['unit'] for x in node['inputs']):
                raise ValueError('Incompatible measure units')
        else:
            raise ValueError('Unsupported measure formula operation: '+str(op))
    visiting=set(); visited=set()
    def visit(iri):
        if iri in visiting: raise ValueError('Cyclic measure dependency')
        if iri in visited: return
        visiting.add(iri)
        for x in _measure_references(byiri[iri]['formula']): visit(x)
        visiting.remove(iri);visited.add(iri)
    for iri in byiri: visit(iri)
    # Measure-specific formula identity belongs in governed registry/versioned
    # approvals, not an indexed hard-coded special case in the registry loader.
    return r


def measure_table(registry=None, stage2=None):
    r = registry or load_registry(stage2=stage2)
    s = _canonical_fields(stage2)
    fields = _iri_fields(s)
    result=[]
    for m in r['measures']:
        gold=[]
        for iri in _field_references(m['formula']):
            for f in fields[iri]:
                gold.append({'ontology_iri':iri,'gold_dataset':f['gold_dataset'],
                             'gold_column':f['gold_column'],'gold_asset_id':f.get('gold_asset_id'),
                             'gold_field_id':f.get('gold_field_id')})
        result.append({'measure_id':m['measure_id'], 'name':m['name'],
                       'measure_iri':m['measure_iri'], 'class_iri':m['concept_class_iri'],
                       'definition_iri':m['definition_iri'], 'parent_class_iri':m['parent_class_iri'],
                       'formula':m['formula_display'],'formula_tree':m['formula'],
                       'dependent_measure_iris':_measure_references(m['formula']),
                       'gold_inputs':gold, 'unit':m['unit'],'business_definition':m['business_definition'],
                       'owner_role':m['owner_role'],'version':m['version'],
                       'effective_from':m['effective_from'],
                       'authorized_for_agent_execution':False})
    return result


def validate_live_catalogue(registry=None, catalog=None, stage2=None):
    """Resolve physical field IDs LIVE. No IRI registry migration or SQL write."""
    r = registry or load_registry(stage2=stage2)
    if catalog is None:
        from . import redesign_catalog
        catalog=redesign_catalog.registered_catalog()
    from .redesign_stage2_handoff import resolve_live_catalogue
    bound = resolve_live_catalogue(_canonical_fields(stage2),catalog['assets'],catalog['fields'])
    if not bound['live_catalogue_check']['all_fields_resolved']:
        raise ValueError('Cannot use unresolved/duplicate Gold metadata IDs')
    mapped=measure_table(r,bound)
    if any(not x['gold_asset_id'] or not x['gold_field_id'] for m in mapped for x in m['gold_inputs']):
        raise ValueError('Measure input missing a stable Gold field ID')
    return mapped,bound


def _decimal(value):
    if value is None: raise ValueError('A required financial value is NULL')
    if isinstance(value,bool): raise ValueError('Boolean is not a financial value')
    try: v=Decimal(str(value))
    except (InvalidOperation,ValueError): raise ValueError('Invalid decimal in Gold data')
    if not v.is_finite(): raise ValueError('Non-finite Gold value')
    return v


def evaluate_rows(rows, registry=None, stage2=None, *, batch_id, as_of_date):
    """Independent, deterministic reference implementation of exact-IRI formulas.

    Only accepts a single fully selected snapshot. Does not write to PostgreSQL,
    perform entity joins, or assert OWL facts. Empty populations fail closed.
    """
    r = registry or load_registry(stage2=stage2)
    s = _canonical_fields(stage2)
    iri_fields=_iri_fields(s)
    if not batch_id or not as_of_date:raise ValueError('Batch and as-of date required')
    dt = date.fromisoformat(str(as_of_date))
    rows=list(rows)
    if not rows: raise ValueError('No validated Gold facilities for this snapshot')
    if len(rows)>MAX_SNAPSHOT_ROWS: raise ValueError('Snapshot exceeds row limit; refuse partial result')
    seen=set()
    for row in rows:
        if str(row.get('batch_id')) != batch_id or str(row.get('as_of_date')) != str(dt):
            raise ValueError('Mixed batches/dates in measure population')
        fid=row.get('facility_id')
        if not fid or fid in seen: raise ValueError('Missing/duplicate facility ID in snapshot')
        seen.add(fid)
    byiri={m['measure_iri']:m for m in r['measures']}
    cache={}
    def calc(iri):
        if iri in cache: return cache[iri]
        m=byiri[iri]
        node=m['formula']
        if node['op']=='SUBTRACT':
            vals=[calc(x) for x in _measure_references(node)]
            result=vals[0]-vals[1]
            if result<0: raise ValueError('Drawn exceeds committed across selected population')
        else:
            ref=iri_fields[node['field_iri']][0]
            col=ref['gold_column']
            if node['op']=='SUM':
                result=sum((_decimal(row.get(col)) for row in rows), Decimal('0'))
            elif node['op']=='COUNT_DISTINCT':
                values=[row.get(col) for row in rows]
                if any(x is None or x=='' for x in values):raise ValueError('Missing facility identifier')
                result=Decimal(len(set(values)))
            elif node['op']=='AVERAGE_NON_NULL':
                vals=[_decimal(row[col]) for row in rows if row.get(col) is not None]
                result=sum(vals,Decimal('0'))/len(vals) if vals else None
            else: raise ValueError('Unexpected formula op')
        if result is not None:
            quantum=Decimal('1').scaleb(-m['precision'])
            result=result.quantize(quantum,rounding=ROUND_HALF_UP)
        cache[iri]=result
        return result
    results=[]
    for m in r['measures']:
        result=calc(m['measure_iri'])
        results.append({'measure_id':m['measure_id'],'measure_iri':m['measure_iri'],
                        'name':m['name'],'value':str(result) if result is not None else None,
                        'unit':m['unit'],'batch_id':batch_id,'as_of_date':str(dt),
                        'row_count':len(rows), 'formula':m['formula_display'],
                        'authorized_for_agent_execution':False})
    return results


def _safe_identifier(token):
    if not SAFE_SQL_NAME.fullmatch(token): raise ValueError('Unsafe SQL identifier in canonical catalogue')
    return token


def compile_read_only_query(registry=None, stage2=None):
    """The SQL projection is derived from exact Stage 2 IRI inputs, not LLM text."""
    r=registry or load_registry(stage2=stage2)
    s=_canonical_fields(stage2)
    lookup=_iri_fields(s)
    columns={'batch_id','as_of_date','facility_id'}
    for m in r['measures']:
        for iri in _field_references(m['formula']):
            f=lookup[iri][0]
            if f['gold_dataset'] != r['calculation_scope']['gold_dataset']:
                raise ValueError('Cross-Gold joins not authorised')
            columns.add(f['gold_column'])
    ds=r['calculation_scope']['gold_dataset']
    schema,object_name=ds.split('.',1)
    cols=sorted(_safe_identifier(x) for x in columns)
    sql=(f'SELECT {", ".join(cols)} FROM {_safe_identifier(schema)}.{_safe_identifier(object_name)} '
         f'WHERE batch_id=%s AND as_of_date=%s ORDER BY facility_id LIMIT %s')
    return sql,cols


def evaluate_live(batch_id,as_of_date, registry=None, *, catalog=None, pg_read=None):
    """Read-only calculation preview; no approved agent execution implied."""
    r=registry or load_registry()
    validate_live_catalogue(r,catalog=catalog)
    if not re.fullmatch(r'banklab-v2-medallion-[0-9]{4}-[0-9]{2}-[0-9]{2}',batch_id):
        raise ValueError('Invalid batch ID')
    snapshot=date.fromisoformat(str(as_of_date))
    sql,_=compile_read_only_query(r)
    if pg_read is None:
        from . import postgres as pg
        pg_read=pg._read
    rows=pg_read(sql,(batch_id,snapshot,MAX_SNAPSHOT_ROWS+1))
    return evaluate_rows(rows,r,batch_id=batch_id,as_of_date=snapshot)


def _reference_iri(dataset,col):
    _,table=dataset.split('.',1)
    return 'https://banklab.example/catalogue/gold/'+table+'/'+col


def stage4_semantic_export(registry=None, stage2=None, bound_stage2=None):
    """Build only a candidate RDF graph; retain true hierarchy and exact IRI inputs."""
    r=registry or load_registry(stage2=stage2)
    s=_canonical_fields(bound_stage2 if bound_stage2 is not None else stage2)
    fields=_iri_fields(s)
    ns=r['ontology_namespace']
    root=r['taxonomy']['root_class_iri']
    exposure=r['taxonomy']['exposure_class_iri']
    ctx={'rdf':RDF,'rdfs':RDFS,'owl':OWL,'xsd':XSD,
         'banklab':ns,'@vocab':ns}
    graph=[{'@id':root,'@type':'owl:Class','rdfs:label':'Governed Measure Concept'},
           {'@id':exposure,'@type':'owl:Class','rdfs:label':'Exposure',
            'rdfs:subClassOf':{'@id':root}},
           {'@id':ns+'GovernedMeasureDefinition','@type':'owl:Class'},
           {'@id':ns+'GoldFieldReference','@type':'owl:Class'}]
    for prop,domain,range_ in [('hasGovernedDefinition',root,ns+'GovernedMeasureDefinition'),
                               ('usesGoldField',ns+'GovernedMeasureDefinition',ns+'GoldFieldReference'),
                               ('dependsOnMeasure',ns+'GovernedMeasureDefinition',ns+'GovernedMeasureDefinition')]:
        graph.append({'@id':ns+prop,'@type':'owl:ObjectProperty',
                      'rdfs:domain':{'@id':domain},'rdfs:range':{'@id':range_}})
    existing=set(x['@id'] for x in graph)
    for m in r['measures']:
        cls=m['concept_class_iri']
        graph.append({'@id':cls,'@type':'owl:Class','rdfs:label':m['name'],
                      'rdfs:subClassOf':{'@id':m['parent_class_iri']}})
        graph.append({'@id':m['measure_iri'],'@type':cls,
                      'rdfs:label':m['name'],
                      ns+'hasGovernedDefinition':{'@id':m['definition_iri']}})
        define={'@id':m['definition_iri'],'@type':ns+'GovernedMeasureDefinition',
                'rdfs:label':m['name']+' definition',
                'rdfs:comment':m['business_definition']}
        fld_refs=[]
        for field_iri in _field_references(m['formula']):
            f=fields[field_iri][0]
            key=_reference_iri(f['gold_dataset'],f['gold_column'])
            fld_refs.append({'@id':key})
            if key not in existing:
                node={'@id':key,'@type':ns+'GoldFieldReference',
                      'rdfs:label':f['gold_dataset']+'.'+f['gold_column'],
                      'rdfs:seeAlso':{'@id':field_iri},
                      ns+'stage2OntologyIRI':field_iri}
                if f.get('gold_asset_id') and f.get('gold_field_id'):
                    node[ns+'goldAssetId']=f['gold_asset_id']
                    node[ns+'goldFieldId']=f['gold_field_id']
                graph.append(node); existing.add(key)
        if fld_refs:define[ns+'usesGoldField']=fld_refs
        measures=[{'@id':next(x['definition_iri'] for x in r['measures'] if x['measure_iri']==iri)}
                  for iri in _measure_references(m['formula'])]
        if measures:define[ns+'dependsOnMeasure']=measures
        graph.append(define)
    graph.sort(key=lambda x:x['@id'])
    return {'@context':ctx,'@graph':graph}


def publish_candidate(output_dir=STAGE4_DIR, *, verify_live=False, catalog=None):
    """Writes local files only; cannot load Fluree or modify PostgreSQL."""
    r=load_registry()
    bound=None
    if verify_live:
        _,bound=validate_live_catalogue(r,catalog=catalog)
    stage4=stage4_semantic_export(r,bound_stage2=bound)
    output_dir=Path(output_dir)
    output_dir.mkdir(parents=True,exist_ok=True)
    p=output_dir/'stage4_measures_semantic_graph_TEST_ONLY.jsonld'
    p.write_text(json.dumps(stage4,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    contract={'registry_id':r['registry_id'],'registry_version':r['version'],
              'measure_count':len(r['measures']), 'exposure_subclasses':3,
              'standalone_measures':2,'verified_stable_gold_ids':bool(bound),
              'source_stage2_contract_id':_canonical_fields()['contract_id'],
              'live_execution_approved':False,
              'fluree_loaded':False,
              'gold_measure_definitions':measure_table(r,bound),
              'candidate_graph':p.name,
              'note':'Stage 4 candidate export; no Fluree reasoning or measure approval has occurred.'}
    c=output_dir/'stage3_measures_contract.json'
    c.write_text(json.dumps(contract,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return {'measures':5,'exposure_subclasses':3,'independent_measures':2,
            'resolved_gold_field_ids':bool(bound),'candidate_graph_nodes':len(stage4['@graph']),
            'files':[str(p.relative_to(ROOT)),str(c.relative_to(ROOT))] if output_dir==STAGE4_DIR else [str(p),str(c)],
            'postgres_modified':False,'fluree_loaded':False,'agent_execution_authorized':False}


def main(argv=None):
    ap=argparse.ArgumentParser(description='BankLab Stage 3 governed measures / Stage 4 handoff')
    ap.add_argument('--verify-live-catalogue',action='store_true',help='Verify Gold IDs read-only on PostgreSQL')
    ap.add_argument('--evaluate',action='store_true',help='Run snapshot-scoped, read-only measure calculation preview')
    ap.add_argument('--batch-id')
    ap.add_argument('--as-of-date')
    ap.add_argument('--output-dir',type=Path,default=STAGE4_DIR)
    args=ap.parse_args(argv)
    r=load_registry()
    if args.evaluate:
        if not args.batch_id or not args.as_of_date: ap.error('--evaluate requires --batch-id and --as-of-date')
        print(json.dumps({'calculations':evaluate_live(args.batch_id,args.as_of_date,r)},indent=2))
    else:
        print(json.dumps(publish_candidate(args.output_dir,verify_live=args.verify_live_catalogue),indent=2))


if __name__=='__main__':main()
