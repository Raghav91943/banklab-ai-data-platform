"""Render Fluree-sourced typed edges (no synthetic graph nodes)."""
import html
from pyvis.network import Network


def relationship_graph_html(edges, max_edges=250):
    net=Network(height='620px',width='100%',bgcolor='#101a2b',
                font_color='#f4f6fa',directed=True,cdn_resources='in_line')
    net.barnes_hut()
    nodes=set()
    def typ(node):
        if node.startswith('CP-'):return 'Counterparty'
        if node.startswith('FAC-'):return 'Facility'
        if node.startswith('COV-'):return 'Covenant'
        return 'Entity'
    colours={'Counterparty':'#78B6EC','Facility':'#E8B768','Covenant':'#B99BED','Entity':'#A0B4CB'}
    labels={'parent':'subsidiary of','borrower':'borrower','lender':'lender','covenant':'covenant on'}
    for e in edges[:max_edges]:
        a,b=str(e['source']),str(e['target'])
        for n in (a,b):
            if n not in nodes:
                nodes.add(n)
                net.add_node(n,label=n,title=html.escape(typ(n)+' '+n),
                             color=colours[typ(n)],shape='dot',size=18)
        rel=e['relationship']
        net.add_edge(a,b,title=html.escape(str(e.get('evidence',e.get('predicate','')))),
                     label=labels.get(rel,rel),arrows='to',
                     color='#5DD4A6' if rel=='parent' else '#AAB7D3')
    return net.generate_html(notebook=False) if net.edges else None

# Avoid breaking an older integration importing the previous function.
def graph_html(triples, max_edges=250, show_all=False):
    from .fluree import _edges_from_triples
    edges=_edges_from_triples(triples)
    if not show_all: edges=[e for e in edges if e['relationship']=='parent']
    return relationship_graph_html(edges,max_edges=max_edges)
