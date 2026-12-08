"""Isolated, OWL-specific property-inverse proof, never a corporate ownership rule.

The fixture illustrates a schema-level inverse relation between a *synthetic*
Gold dataset and a *synthetic* field, separate from BankLab's live Gold metadata.
"""
from __future__ import annotations

import argparse
import json
from urllib.parse import quote

from .redesign_stage4_fluree import FlureeV4, FlureeNotReady, _values, _preflight_jsonld_ids

OWL_LEDGER = 'banklab-stage4-owl-proof-v053:main'
NS = 'https://banklab.example/demo/owl-proof/'
OWL = 'http://www.w3.org/2002/07/owl#'
DATASET = NS + 'GoldDataset-DEMO-001'
FIELD = NS + 'GoldField-DEMO-001'
FORWARD = NS + 'containsMetadataField'
INVERSE = NS + 'isMetadataFieldOf'


def fixture():
    return {'@context': {'owl': OWL, 'demo': NS},
            '@graph': [
                {'@id': FORWARD, '@type': 'owl:ObjectProperty',
                 'owl:inverseOf': {'@id': INVERSE}},
                {'@id': INVERSE, '@type': 'owl:ObjectProperty'},
                {'@id': DATASET, FORWARD: {'@id': FIELD}},
                {'@id': FIELD, NS+'sampleOnly': True},
            ]}


class OwlProofClient(FlureeV4):
    """Strictly limited to the dedicated OWL fixture ledger."""
    def _ledger_path(self, operation):
        if operation not in ('query', 'insert') or not self.api_path:
            raise ValueError('Unsupported proof operation')
        return self.api_path + '/' + operation + '/' + quote(OWL_LEDGER, safe=':')


def bootstrap_fixture(client):
    doc = fixture()
    _preflight_jsonld_ids(doc, 'owl-specific-fixture')
    client.require_v4()
    genesis = client._request('POST', client.api_path+'/create', {'ledger': OWL_LEDGER})
    receipt = client._request('POST', client._ledger_path('insert'), doc)
    asserted = client.query({'@context': {}, 'select': '?field',
                             'where': {'@id': DATASET, FORWARD: '?field'},
                             'reasoning': 'none'})
    if FIELD not in _values(asserted, '?field'):
        raise FlureeNotReady('The OWL fixture did not read back its asserted relationship')
    return {'created_ledger': OWL_LEDGER, 'genesis': genesis,
            'receipt': receipt, 'asserted_forward_link_verified': True,
            'metadata_only': True, 'corporate_relationship_inferred': False}


def verify_owl_inverse(client):
    # Read back the asserted axiom and forward fact independently of inference.
    inverse_axiom = _values(client.query({'@context':{}, 'select':'?property',
                 'where':{'@id':FORWARD, OWL+'inverseOf':'?property'},'reasoning':'none'}),'?property')
    forward_assertion = _values(client.query({'@context':{}, 'select':'?field',
                 'where':{'@id':DATASET, FORWARD:'?field'},'reasoning':'none'}),'?field')
    values = {}
    for mode in ('none','rdfs','owl2rl'):
        doc = {'@context':{}, 'select':'?dataset',
               'where':{'@id':FIELD, INVERSE:'?dataset'}, 'reasoning':mode}
        values[mode] = _values(client.query(doc),'?dataset')
    valid = (inverse_axiom == [INVERSE] and forward_assertion == [FIELD]
             and DATASET not in values['none']
             and DATASET not in values['rdfs']
             and DATASET in values['owl2rl'])
    return {'source':'ACTUAL_FLUREE_LEDGER_QUERIES', 'ledger':OWL_LEDGER,
            'experiment':'OWL2RL_INVERSE_PROPERTY_INFERENCE',
            'asserted_forward_link': [DATASET,FORWARD,FIELD],
            'asserted_axiom': [FORWARD,OWL+'inverseOf',INVERSE],
            'inferred_reverse_link': [FIELD,INVERSE,DATASET],
            'mode_off':values['none'], 'mode_rdfs':values['rdfs'],
            'mode_owl2rl':values['owl2rl'],
            'validated_owl_specific_inference':valid,
            'evidence_type':'asserted facts and axiom independently queried; no native Fluree proof tree',
            'demonstration_only':True,
            'not_a_verified_business_relationship':True}


def main(argv=None):
    parser=argparse.ArgumentParser(description='Separate OWL-specific isolated Fluree proof')
    actions=parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--preflight',action='store_true')
    actions.add_argument('--bootstrap',action='store_true')
    actions.add_argument('--verify',action='store_true')
    parser.add_argument('--ack-owl-fixture-write',action='store_true')
    parser.add_argument('--url',default='http://127.0.0.1:8091')
    args=parser.parse_args(argv)
    client=OwlProofClient(args.url)
    if args.preflight:
        doc=fixture()
        _preflight_jsonld_ids(doc,'owl-specific-fixture')
        result={'preflight_passed':True,'target_new_ledger':OWL_LEDGER,
                'fixture_nodes':len(doc['@graph']),'fluree_modified':False}
    elif args.bootstrap:
        if not args.ack_owl_fixture_write:
            parser.error('Creating a separate OWL test ledger requires --ack-owl-fixture-write')
        result=bootstrap_fixture(client)
    else:
        result=verify_owl_inverse(client)
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
