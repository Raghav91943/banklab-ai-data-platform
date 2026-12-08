"""Read-only, *live* Fluree RDF graph explorer for BankLab Stage 4.

No graph contents are loaded from local JSON-LD fixtures. Every displayed RDF
triple comes from the configured v4 ledger with reasoning explicitly disabled.
The bounded scan is intentionally labelled as a preview, not a full export.
"""
from __future__ import annotations

from collections import defaultdict

from .redesign_stage4_fluree import FlureeNotReady, LEDGER

RDF_TYPE = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#type'
RDFS_LABEL = 'http://www.w3.org/2000/01/rdf-schema#label'
RDFS_SUBCLASS = 'http://www.w3.org/2000/01/rdf-schema#subClassOf'
OWL_NS = 'http://www.w3.org/2002/07/owl#'
# Built-in ontology vocabulary resources are technical display scaffolding.
# Filter endpoints only: rdfs:subClassOf, owl:equivalentClass and rdf:type
# between domain resources remain legitimate asserted relationships.
TECHNICAL_NAMESPACES = (
    OWL_NS,
    'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
    'http://www.w3.org/2000/01/rdf-schema#',
    'http://www.w3.org/2001/XMLSchema#',
)


def is_technical_resource(iri):
    return iri.startswith('_:') or any(
        iri.startswith(ns) or iri.startswith(ns.replace('http:', 'https:', 1))
        for ns in TECHNICAL_NAMESPACES)


def display_triples(triples, show_technical=True):
    """Presentation filter only. Keep asserted domain links and literal facts."""
    if show_technical:
        return triples
    return [t for t in triples if not is_technical_resource(t['subject'])
            and not (t['object_is_node'] and is_technical_resource(t['object']))]


MAX_ROWS = 3000
PAGE_SIZE = 250
MAX_VISIBLE_NODES = 65
MAX_VISIBLE_EDGES = 100


def iri_like(value):
    return (isinstance(value, str) and
            (value.startswith(('https://', 'http://')) or value.startswith('_:')))


def rdf_value(value):
    """Return (lexical value, is_resource); don't invent links for RDF literals."""
    if isinstance(value, dict):
        if '@id' in value:
            return str(value['@id']), True
        if '@value' in value:
            return str(value['@value']), False
        return str(value), False
    if isinstance(value, bool):
        return str(value).lower(), False
    if value is None:
        return '', False
    if isinstance(value, str):
        # Fluree's flat variable SELECT yields IRIs as plain strings. Typed
        # literals arrive as @value structures. This is the only ambiguity:
        # an untyped string containing a URL could be a literal, so restrict
        # to known resource-valued semantics for full confidence in edges.
        return value, iri_like(value)
    return str(value), False


def parse_triples(response):
    if not isinstance(response, list):
        raise FlureeNotReady('Unexpected Fluree triple-query response (not a row array)')
    parsed=[]
    for row in response:
        if not isinstance(row, (list, tuple)) or len(row)!=3:
            raise FlureeNotReady('Unexpected Fluree triple row shape')
        subject, predicate, obj=row
        s,_=rdf_value(subject)
        p,_=rdf_value(predicate)
        o,edge=rdf_value(obj)
        if not iri_like(s) or not iri_like(p):
            raise FlureeNotReady('Malformed subject or predicate in live Fluree response')
        parsed.append({'subject':s,'predicate':p,'object':o,'object_is_node':bool(edge)})
    return parsed


def live_graph_scan(client, max_rows=MAX_ROWS, page_size=PAGE_SIZE):
    """Read-only bounded scan of asserted RDF triples; no inference, no writes."""
    if not (0<max_rows<=MAX_ROWS and 0<page_size<=PAGE_SIZE):
        raise ValueError('Graph scan exceeds safe preview limits')
    triples=[]
    offset=0
    # Fetch one extra row to prove truncation when at the bound.
    while len(triples)<max_rows+1:
        take=min(page_size,max_rows+1-len(triples))
        q={'@context':{},'select':['?s','?p','?o'],
           'where':{'@id':'?s','?p':'?o'},'reasoning':'none',
           'limit':take,'offset':offset}
        batch=parse_triples(client.query(q))
        triples.extend(batch)
        offset+=len(batch)
        if len(batch)<take:
            break
    truncated=len(triples)>max_rows
    triples=triples[:max_rows]
    # Graph data is not manufactured: every retained triple is a live answer.
    return {'ledger':LEDGER,'source':'LIVE_FLUREE_ASSERTED_RDF_TRIPLES',
            'triples':triples,'triple_count':len(triples),
            'truncated':truncated,'max_scan_rows':max_rows}


def short_label(iri):
    if iri.startswith('_:'):
        return 'Blank node'
    part=iri.rsplit('#',1)[-1].rstrip('/').rsplit('/',1)[-1]
    return part if part and len(part)<=38 else (part[:35]+'…' if part else iri[:36])


def category(iri):
    if iri.startswith('_:'):
        return 'OWL / RDF blank node'
    if iri.startswith('https://spec.edmcouncil.org/fibo/'):
        return 'FIBO'
    if iri.startswith('https://banklab.example/measure/') or iri.startswith('https://banklab.example/measure-definition/'):
        return 'Measures'
    if iri.startswith('https://banklab.example/catalogue/gold/'):
        return 'Gold metadata'
    if iri.startswith('https://banklab.example/ontology/'):
        return 'BankLab ontology'
    if iri.startswith('https://banklab.example/demo/'):
        return 'Synthetic example'
    return 'Other ontology'


def node_index(triples, include_blank=False):
    """Index source RDF nodes, reference targets and labels from live triples."""
    nodes=set()
    labels={}
    types=defaultdict(set)
    for t in triples:
        s=t['subject']
        if include_blank or not s.startswith('_:'):
            nodes.add(s)
        if t['object_is_node'] and (include_blank or not t['object'].startswith('_:')):
            nodes.add(t['object'])
        if t['predicate']==RDFS_LABEL and not t['object_is_node'] and s not in labels:
            labels[s]=t['object']
        if t['predicate']==RDF_TYPE and t['object_is_node']:
            types[s].add(t['object'])
    return {'nodes':nodes,'labels':labels,'types':types}


def display_label(iri, index):
    name=index['labels'].get(iri,short_label(iri))
    return name if len(name)<=40 else name[:37]+'…'


def search_nodes(triples, text='', scope='All', include_blank=False, max_results=150,
                 show_technical=True):
    index=node_index(triples,include_blank=include_blank)
    query=text.strip().casefold()
    results=[]
    for iri in index['nodes']:
        if not show_technical and is_technical_resource(iri):
            continue
        if scope!='All' and category(iri)!=scope:
            continue
        haystack=(iri+' '+display_label(iri,index)+' '+' '.join(index['types'].get(iri,()))).casefold()
        if query and query not in haystack:
            continue
        results.append(iri)
    results.sort(key=lambda x:(category(x),display_label(x,index).casefold(),x))
    return results[:max_results],len(results)


def _rdf_edges(triples, include_blank=False):
    return [t for t in triples if t['object_is_node'] and
            (include_blank or (not t['subject'].startswith('_:') and
                                   not t['object'].startswith('_:')))]


def choose_graph(triples, focus=None, hops=1, include_blank=False,
                 max_nodes=MAX_VISIBLE_NODES, max_edges=MAX_VISIBLE_EDGES,
                 show_technical=True):
    """Return a small, honest subgraph of live asserted edges only."""
    if hops not in (1,2):
        raise ValueError('Only 1-hop or 2-hop exploration is supported')
    if focus and not show_technical and is_technical_resource(focus):
        raise ValueError('Technical focus is hidden in business view')
    edges=_rdf_edges(display_triples(triples, show_technical), include_blank=include_blank)
    if focus:
        selected={focus}
        frontier={focus}
        for _ in range(hops):
            adjacent={e['object'] for e in edges if e['subject'] in frontier}
            adjacent.update(e['subject'] for e in edges if e['object'] in frontier)
            # Prioritise deterministic and meaningful first-hop context.
            new=set(sorted(adjacent-selected)[:max_nodes])
            selected.update(new)
            frontier=new
        edges=[e for e in edges if e['subject'] in selected and e['object'] in selected]
        # Prefer direct links for a focus; then supporting relationships.
        edges.sort(key=lambda e:(e['subject']!=focus and e['object']!=focus,
                                  e['predicate'],e['subject'],e['object']))
    else:
        # Overview emphasises the graph's domain nodes, not anonymous OWL
        # restriction scaffolding, while every drawn edge is still asserted.
        preferred={'Measures','Gold metadata','BankLab ontology'}
        edges.sort(key=lambda e: (category(e['subject']) not in preferred,
                                  category(e['object']) not in preferred,
                                  'usesGoldField' not in e['predicate'] and
                                  'hasGovernedDefinition' not in e['predicate'],
                                  e['subject'],e['predicate']))
    retained=[]
    nodes=set([focus]) if focus else set()
    for e in edges:
        if len(retained)>=max_edges:break
        endpoints={e['subject'],e['object']}
        if len(nodes|endpoints)>max_nodes:continue
        retained.append(e)
        nodes.update(endpoints)
    return {'nodes':sorted(nodes),'edges':retained,'focus':focus,
            'is_subset':len(retained)<len(edges), 'source':'LIVE_FLUREE_SUBGRAPH'}



def category_graph(triples, scope, include_blank=False,
                   max_nodes=120, max_edges=220, show_technical=True):
    """Display all discovered resources in one selected category, when within limits.

    Include asserted edges connecting those resources, plus their direct semantic
    neighbours (for example GoldField -> mapsToOntologyTerm). Never create
    edges that Fluree did not return. Report truncation explicitly.
    """
    if scope not in ('All', 'Measures', 'Gold metadata', 'BankLab ontology',
                     'FIBO', 'Synthetic example', 'Other ontology'):
        raise ValueError('Unknown graph category')
    if max_nodes < 1 or max_edges < 1:
        raise ValueError('Invalid graph size cap')
    idx = node_index(triples, include_blank=include_blank)
    scoped = sorted((n for n in idx['nodes']
                     if (show_technical or not is_technical_resource(n))
                     and (scope == 'All' or category(n) == scope)),
                    key=lambda iri: (category(iri), display_label(iri, idx).casefold(), iri))
    primary = scoped[:max_nodes]
    primary_set = set(primary)
    all_edges = _rdf_edges(display_triples(triples, show_technical), include_blank=include_blank)
    # The first group connects datasets to their fields, as well as fields to
    # their ontology terms. Outbound context comes next. None are invented.
    def rank(e):
        predicate = short_label(e['predicate'])
        if predicate == 'hasField': priority = 0
        elif predicate == 'mapsToOntologyTerm': priority = 1
        elif predicate == 'fieldInDataset': priority = 2
        elif predicate in ('usesGoldField', 'hasGovernedDefinition', 'dependsOnMeasureIRI'): priority = 3
        elif e['predicate'] == RDF_TYPE: priority = 5
        else: priority = 4
        internal = e['subject'] in primary_set and e['object'] in primary_set
        return (not internal, priority, e['subject'], e['predicate'], e['object'])
    candidates = sorted((e for e in all_edges
                         if e['subject'] in primary_set or e['object'] in primary_set), key=rank)
    retained = []
    nodes = set(primary)
    for edge in candidates:
        if len(retained) >= max_edges:
            break
        endpoints = {edge['subject'], edge['object']}
        if len(nodes | endpoints) > max_nodes:
            continue
        retained.append(edge)
        nodes.update(endpoints)
    return {'nodes': sorted(nodes), 'edges': retained, 'focus': None,
            'is_subset': len(primary) < len(scoped) or len(retained) < len(candidates),
            'scope': scope, 'scope_resources_found': len(scoped),
            'scope_resources_shown': sum(iri in nodes for iri in scoped),
            'source': 'LIVE_FLUREE_SUBGRAPH'}

def graphviz_dot(graph, index):
    import json
    q=lambda x:json.dumps(str(x),ensure_ascii=True)
    colors={'Measures':'#DCFCE7','Gold metadata':'#DBEAFE',
            'BankLab ontology':'#F3E8FF','FIBO':'#FEE2E2',
            'Synthetic example':'#FEF3C7','OWL / RDF blank node':'#E5E7EB',
            'Other ontology':'#F1F5F9'}
    lines=['digraph banklab {','graph [rankdir=LR, bgcolor="transparent", overlap=false, nodesep=0.28, ranksep=0.8];',
           'node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10, color="#94A3B8", fontcolor="#0F172A"];',
           'edge [color="#64748B", fontname="Helvetica", fontsize=9, arrowsize=0.6];']
    for iri in graph['nodes']:
        color=colors[category(iri)]
        style='bold,rounded,filled' if iri==graph['focus'] else 'rounded,filled'
        lines.append(f'{q(iri)} [label={q(display_label(iri,index))}, fillcolor={q(color)}, style={q(style)}];')
    for edge in graph['edges']:
        lines.append(f'{q(edge["subject"])} -> {q(edge["object"])} '
                     f'[label={q(short_label(edge["predicate"]))}];')
    lines.append('}')
    return '\n'.join(lines)


def echarts_spec(graph, index):
    categories=['Measures','Gold metadata','BankLab ontology','FIBO',
                'Synthetic example','OWL / RDF blank node','Other ontology']
    colors=['#3A8D5D','#3B82F6','#8555C7','#D96868','#CC9339','#94A3B8','#64748B']
    names={c:i for i,c in enumerate(categories)}
    data=[{'id':iri,'name':display_label(iri,index),'category':names[category(iri)],
           'symbolSize':30 if iri==graph['focus'] else 21,
           'value':iri,'draggable':True} for iri in graph['nodes']]
    links=[{'source':e['subject'],'target':e['object'],
            'value':short_label(e['predicate']),'predicate_iri':e['predicate']}
           for e in graph['edges']]
    return {
        'tooltip':{'trigger':'item'},
        'legend':{'top':0,'data':categories},
        'animationDuration':300,
        'series':[{'id':'banklab-live','type':'graph','layout':'force',
                   'roam':True,'draggable':True,'selectedMode':'single',
                   'force':{'repulsion':205,'edgeLength':105,'gravity':0.15},
                   'data':data,'links':links,
                   'categories':[{'name':c,'itemStyle':{'color':colors[i]}}
                                 for i,c in enumerate(categories)],
                   'label':{'show':True,'position':'right','fontSize':10},
                   'edgeLabel':{'show':True,'position':'middle','fontSize':9,
                                'formatter':'{c}'},
                   'lineStyle':{'opacity':0.5,'curveness':0.1,'width':1.2},
                   'emphasis':{'focus':'adjacency','lineStyle':{'width':2}}}]
    }


def inspection_rows(triples, iri, limit=200):
    """Both directions and RDF literals for the selected IRI."""
    rows=[]
    for t in triples:
        if t['subject']==iri or (t['object_is_node'] and t['object']==iri):
            rows.append({'Direction':'Outgoing' if t['subject']==iri else 'Incoming',
                         'Subject':t['subject'],'Predicate':t['predicate'],
                         'Object':t['object'],
                         'Object kind':'Resource' if t['object_is_node'] else 'Literal'})
            if len(rows)>=limit:break
    return rows


def exact_iri_neighbours(client, iri, limit=150):
    """Live server-side IRI lookup; useful beyond bounded overview scan."""
    if not iri_like(iri) or iri.startswith('_:') or any(ch.isspace() for ch in iri):
        raise ValueError('Enter a complete HTTP(S) RDF resource IRI')
    if limit<1 or limit>200:
        raise ValueError('Unsafe graph lookup limit')
    outgoing=client.query({'@context':{},'select':['?p','?o'],
                           'where':{'@id':iri,'?p':'?o'},
                           'reasoning':'none','limit':limit})
    incoming=client.query({'@context':{},'select':['?s','?p'],
                           'where':{'@id':'?s','?p':{'@id':iri}},
                           'reasoning':'none','limit':limit})
    if not isinstance(outgoing,list) or not isinstance(incoming,list):
        raise FlureeNotReady('Unexpected IRI lookup response')
    triples=parse_triples([[iri,r[0],r[1]] for r in outgoing]+[
                          [r[0],r[1],iri] for r in incoming])
    # Deduplicate when the same RDF fact is retrieved twice.
    seen=set(); unique=[]
    for t in triples:
        sig=(t['subject'],t['predicate'],t['object'])
        if sig not in seen:
            seen.add(sig);unique.append(t)
    return unique
