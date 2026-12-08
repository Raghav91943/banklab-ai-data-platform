"""Stage 4: semantic-discovery graph assembled from canonical Stage 2/3 contracts.

There are deliberately NO PostgreSQL or Fluree writes in this module. The
result is an explicit test-ledger candidate, never an execution authorisation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import redesign_stage3_measures as s3

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / 'reference'
OUT_DIR = REFERENCE / 'stage4_fluree'
TBOX_FILE = REFERENCE / 'stage3_handoff' / 'stage3_banklab_local_tbox_TEST_ONLY.jsonld'
FIBO_EVIDENCE_FILE = REFERENCE / 'stage2_fibo_first_ontology_v31.json'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
OWL = 'http://www.w3.org/2002/07/owl#'
XSD = 'http://www.w3.org/2001/XMLSchema#'
META = 'https://banklab.example/ontology/metadata/'
MEAS = 'https://banklab.example/ontology/measures/'
DEMO = 'https://banklab.example/demo/instance/'
FIBO_RELEASE = 'master_2026Q3'
CONTEXT = {'rdf': RDF, 'rdfs': RDFS, 'owl': OWL, 'xsd': XSD, 'meta': META, 'meas': MEAS}


def _get_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _iri(iri):
    return {'@id': iri}


def _catalogue_iri(dataset):
    return 'https://banklab.example/catalogue/gold/' + dataset.split('.', 1)[1]


def _field_iri(dataset, column):
    return _catalogue_iri(dataset) + '/' + quote(column, safe='')


def build_metadata_graph(bound_contract=None):
    """Include all Gold assets/fields: references are NOT physical SQL assertions.

    For conditional FIBO targets, mapsToOntologyTerm is descriptive; no
    owl:equivalentProperty or class-as-predicate assertions are emitted.
    """
    stage2 = s3._canonical_fields(bound_contract)
    nodes = [
        {'@id': META + 'GoldDataset', '@type': 'owl:Class'},
        {'@id': META + 'GoldField', '@type': 'owl:Class',
         'rdfs:subClassOf': _iri(MEAS + 'GoldFieldReference')},
        {'@id': META + 'hasField', '@type': 'owl:ObjectProperty',
         'rdfs:domain': _iri(META + 'GoldDataset'), 'rdfs:range': _iri(META + 'GoldField')},
        {'@id': META + 'mapsToOntologyTerm', '@type': 'owl:ObjectProperty'},
        {'@id': META + 'fieldInDataset', '@type': 'owl:ObjectProperty',
         'rdfs:domain': _iri(META + 'GoldField'), 'rdfs:range': _iri(META + 'GoldDataset')},
    ]
    by_dataset = {}
    for f in stage2['fields']:
        ds, col = f['gold_dataset'], f['gold_column']
        by_dataset.setdefault(ds, []).append(_iri(_field_iri(ds, col)))
        n = {'@id': _field_iri(ds, col), '@type': META + 'GoldField',
             'rdfs:label': ds + '.' + col,
             META + 'fieldInDataset': _iri(_catalogue_iri(ds)),
             META + 'businessDefinition': f['business_definition'],
             META + 'physicalDataset': ds, META + 'physicalColumn': col,
             META + 'sourceContract': stage2['contract_id'],
             META + 'mappingMechanism': f['projection_mechanism'],
             META + 'agentExecutionAuthorized': False}
        if f['ontology_iri']:
            n[META + 'mapsToOntologyTerm'] = _iri(f['ontology_iri'])
            n[META + 'ontologySource'] = f['ontology_source']
            n[META + 'mappingStatus'] = 'REFERENCE_ONLY_NOT_SEMANTICALLY_APPROVED'
        else:
            n[META + 'mappingStatus'] = 'TECHNICAL_METADATA_ONLY'
        if f.get('gold_asset_id') and f.get('gold_field_id'):
            n[META + 'stableGoldAssetId'] = f['gold_asset_id']
            n[META + 'stableGoldFieldId'] = f['gold_field_id']
        nodes.append(n)
    for dataset, fields in sorted(by_dataset.items()):
        nodes.append({'@id': _catalogue_iri(dataset), '@type': META+'GoldDataset',
                      'rdfs:label': dataset, META+'physicalDataset': dataset,
                      META+'hasField': fields})
    return {'@context': CONTEXT, '@graph': sorted(nodes, key=lambda x:x['@id'])}



def build_relationship_descriptors():
    """Expose join and ownership caveats WITHOUT creating executable graph edges.

    Three missing Gold counterparts are genuine discovery blockers; the
    currency aggregate is lineage, not a borrower or facility object edge.
    """
    source=_get_json(FIBO_EVIDENCE_FILE)
    descriptors=[]
    for i,r in enumerate(source['Physical Relationships']):
        status=r['Status']
        n={'@id':META+'relationship/'+str(i+1),
           '@type':META+'RelationshipDescriptor',
           'rdfs:label':r['Business relationship'],
           META+'sourceGoldDataset':r['Gold source'],
           META+'targetGoldDataset':r['Gold target'],
           META+'relationshipStatus':status,
           META+'joinEvidence':r['Join / binding evidence'],
           META+'relationshipMeaning':r['Meaning / safeguard'],
           META+'traversalPermitted':False}
        proposal=r['Proposed object property'].strip()
        if proposal:
            # An ontology relationship must have a genuine IRI.  The source
            # explicitly uses `NONE: ...` to state that the currency aggregate
            # is LINEAGE, not a borrower/facility object-property edge.
            # Treat that as a plain literal, never a compact IRI.
            parsed=urlsplit(proposal)
            if parsed.scheme in ('http','https') and parsed.netloc:
                n[META+'proposedObjectProperty']=_iri(proposal)
            elif proposal.startswith('NONE:'):
                n[META+'proposedObjectPropertyNote']=proposal
            else:
                raise ValueError('Invalid source ontology object-property IRI: '+proposal)
        descriptors.append(n)
    return {'@context':CONTEXT,'@graph':[
        {'@id':META+'RelationshipDescriptor','@type':'owl:Class'},
        {'@id':META+'proposedObjectProperty','@type':'owl:ObjectProperty'},
        *descriptors]}


def build_abox_fixture():
    """Only a synthetic snapshot identity; financial amounts stay in PostgreSQL.

    This is NOT a FIBO CreditFacility nor a certified corporate-group link.
    """
    t = 'https://banklab.example/ontology/credit/'
    return {'@context': CONTEXT,
            '@graph': [
                {'@id': DEMO+'FAC-DEMO-001',
                 '@type': t+'CreditFacilityExposureSnapshot',
                 'rdfs:label': 'Synthetic facility exposure snapshot — demonstration only',
                 META+'sourceFixture': 'SYNTHETIC_TEST_INSTANCE_NO_FINANCIAL_FACTS'},
            ]}


def _uniq_merge(*documents):
    nodes={}
    for doc in documents:
        for n in doc['@graph']:
            iri=n['@id']
            if iri in nodes:
                previous=nodes[iri]
                for key, value in n.items():
                    if key=='@id':continue
                    if key in previous and previous[key] != value:
                        if key=='@type':
                            old=previous[key] if isinstance(previous[key], list) else [previous[key]]
                            new=value if isinstance(value,list) else [value]
                            combined=[]
                            for item in old+new:
                                if item not in combined:combined.append(item)
                            previous[key]=combined
                        elif key=='rdfs:label':
                            # Reuse the canonical Stage 3 label, not two competing labels.
                            continue
                        else:
                            raise ValueError('Conflicting RDF assertion for '+iri+': '+key)
                    else:previous[key]=value
            else:nodes[iri]=dict(n)
    return {'@context': CONTEXT, '@graph': sorted(nodes.values(),key=lambda x:x['@id'])}



def add_exact_measure_iri_dependencies(measures_doc, registry):
    """Expose the exact M01/M02 IRIs alongside historical definition links."""
    by_iri={node['@id']:node for node in measures_doc['@graph']}
    prop=MEAS+'dependsOnMeasureIRI'
    if prop not in by_iri:
        n={'@id':prop,'@type':'owl:ObjectProperty',
           'rdfs:domain':_iri(MEAS+'GovernedMeasureDefinition'),
           'rdfs:range':_iri(registry['taxonomy']['root_class_iri'])}
        measures_doc['@graph'].append(n)
    for m in registry['measures']:
        refs=s3._measure_references(m['formula'])
        if refs:
            by_iri[m['definition_iri']][prop]=[_iri(ref) for ref in refs]
    return measures_doc


def fibo_source_inventory():
    source=_get_json(FIBO_EVIDENCE_FILE)
    return [{'name': e['Name'], 'iri': e['IRI'],
             'type': e['Element type'], 'pinned_source_url': e['Pinned official source URL'],
             'evidence': e['Verified asserted hierarchy'],
             'restrictions': e['Verified range / restrictions']}
            for e in source['FIBO Evidence']]


def build_fibo_selective_slice(source_dir):
    """Extract selected, source-backed term axioms from explicitly supplied pinned RDF/XML.

    Deliberately does not auto-follow imports: cannot claim complete FIBO OWL
    closure. Blank-node restrictions attached to target terms are traversed.
    """
    try:
        from rdflib import Graph, URIRef, BNode
    except ImportError as e:
        raise RuntimeError('rdflib required for source-backed FIBO slicing') from e
    directory=Path(source_dir)
    expected = ['FND/Accounting/CurrencyAmount.rdf', 'FND/Relations/Relations.rdf',
                'FND/DatesAndTimes/FinancialDates.rdf', 'FBC/DebtAndEquities/Debt.rdf']
    merged = Graph()
    manifests = []
    for relative in expected:
        p=directory/relative
        if not p.is_file():raise FileNotFoundError('FIBO source module missing: '+str(p))
        part=Graph()
        part.parse(str(p),format='xml')
        merged+=part
        manifests.append({'relative_path':relative,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),
                          'triple_count':len(part), 'release_expected':FIBO_RELEASE})
    wanted={URIRef(e['iri']) for e in fibo_source_inventory()}
    # Include all five direct FIBO mapping targets, plus any FIBO range classes.
    for f in s3._canonical_fields()['fields']:
        if f['ontology_iri'] and f['ontology_iri'].startswith('https://spec.edmcouncil.org/fibo/'):
            wanted.add(URIRef(f['ontology_iri']))
    missing=[str(term) for term in wanted if not any(True for _ in merged.predicate_objects(term))]
    if missing:raise ValueError('Missing declared FIBO source term(s): '+', '.join(sorted(missing)))
    selected=Graph()
    queued=list(wanted)
    seen=set()
    while queued:
        subject=queued.pop()
        if subject in seen:continue
        seen.add(subject)
        for predicate, obj in merged.predicate_objects(subject):
            selected.add((subject,predicate,obj))
            if isinstance(obj,BNode):queued.append(obj)
    # Keep exact extracted source axioms; no invented FIBO hierarchy or cardinality.
    output=json.loads(selected.serialize(format='json-ld', context=CONTEXT, indent=2))
    if isinstance(output,list):output={'@context':CONTEXT,'@graph':output}
    if '@graph' not in output:output={'@context':CONTEXT,'@graph':[output]}
    return output, {'pinned_release':FIBO_RELEASE, 'source_modules':manifests,
                    'selected_term_count':len(wanted),'extracted_triples':len(selected),
                    'import_closure_verified':False,
                    'note':'Term-level subset only: inherited FIBO/OMG Commons imports are not included.'}


def prepare(*, output_dir=OUT_DIR, verify_live=False, catalog=None, fibo_dir=None):
    """Prepare local candidate data; does not transact into Fluree."""
    r=s3.load_registry()
    bound=None
    if verify_live:
        _,bound=s3.validate_live_catalogue(r,catalog=catalog)
    tbox=_get_json(TBOX_FILE)
    measures=add_exact_measure_iri_dependencies(s3.stage4_semantic_export(r,bound_stage2=bound),r)
    metadata=build_metadata_graph(bound)
    abox=build_abox_fixture()
    docs={'stage4_banklab_tbox_TEST_ONLY.jsonld':tbox,
          'stage4_metadata_and_measures_TEST_ONLY.jsonld':_uniq_merge(metadata,measures,build_relationship_descriptors()),
          'stage4_abox_fixture_TEST_ONLY.jsonld':abox}
    fibo_manifest=None
    if fibo_dir:
        fibo, fibo_manifest=build_fibo_selective_slice(fibo_dir)
        docs['stage4_fibo_selective_TEST_ONLY.jsonld']=fibo
    out=Path(output_dir)
    out.mkdir(parents=True,exist_ok=True)
    checksums={}
    for name,doc in docs.items():
        dest=out/name
        raw=(json.dumps(doc,indent=2,ensure_ascii=False)+'\n').encode()
        dest.write_bytes(raw)
        checksums[name]=hashlib.sha256(raw).hexdigest()
    manifest={'version':'0.5.2','artifact_type':'STAGE4_ISOLATED_TEST_CANDIDATE',
              'source_stage2_contract_id':s3._canonical_fields()['contract_id'],
              'source_stage3_registry_id':r['registry_id'],
              'gold_fields':22,'measures':5,'exposure_subclasses':3,
              'stable_gold_ids_verified':bool(bound),
              'fibo_pinned_release':FIBO_RELEASE,
              'fibo_source_term_inventory':fibo_source_inventory(),
              'fibo_selective_source_extracted':bool(fibo_manifest),
              'fibo_import_closure_verified':False,
              'fibo_source_manifest':fibo_manifest,
              'files_sha256':checksums,
              'fluree_loaded':False,'postgres_modified':False,
              'agent_execution_authorized':False,
              'not_included':['Unverified corporate-group ownership','Gold financial values',
                              'Unapproved candidate subPropertyOf axioms',
                              'Rejected or withheld OWL axioms','Executable query approvals']}
    (out/'stage4_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest


def main(argv=None):
    p=argparse.ArgumentParser(description='Build Stage 4 semantic graph from Stage 2/3 contracts (NO writes)')
    p.add_argument('--verify-live-catalogue',action='store_true',help='Read-only PostgreSQL stable-ID validation')
    p.add_argument('--fibo-dir',type=Path,help='Directory with four pinned FIBO source RDF/XML modules')
    p.add_argument('--output-dir',type=Path,default=OUT_DIR)
    args=p.parse_args(argv)
    print(json.dumps(prepare(output_dir=args.output_dir,verify_live=args.verify_live_catalogue,
                             fibo_dir=args.fibo_dir),indent=2))


if __name__=='__main__':main()
