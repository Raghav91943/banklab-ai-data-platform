"""Interactive view of a *live queried* Fluree subgraph, no external JS/network.

This module only renders already-obtained asserted RDF edges. It does not
query Fluree in the browser, fabricate triples, load fixture JSON-LD or write
back to any ledger. The browser inspector displays *read-only* actual triples
from the server-side query snapshot.
"""
from __future__ import annotations

import json

from .redesign_stage4_live_graph import (
    category, display_label, inspection_rows, short_label,
)

COLOR = {
    'Measures': '#0d9868',
    'Gold metadata': '#377cdb',
    'BankLab ontology': '#8457cb',
    'FIBO': '#d97747',
    'Synthetic example': '#c18a23',
    'OWL / RDF blank node': '#8796aa',
    'Other ontology': '#64748b',
}


def _friendly_node_label(iri, index):
    """Short visual labels only; the full Fluree IRI and RDF label remain in inspector."""
    prefix = 'https://banklab.example/catalogue/gold/'
    if iri.startswith(prefix):
        parts = iri[len(prefix):].strip('/').split('/')
        if len(parts) == 1:
            return parts[0].removeprefix('banklab_v2_').replace('_', ' ').title()
        if len(parts) == 2:
            return parts[1]
    return display_label(iri, index)

def interactive_payload(graph, index, asserted_triples, ledger):
    """Keep only actual Fluree queried nodes, relationships and inspector facts."""
    valid = set(graph['nodes'])
    if graph.get('source') != 'LIVE_FLUREE_SUBGRAPH':
        raise ValueError('Interactive graph requires a live Fluree subgraph')
    triples = {(t['subject'], t['predicate'], t['object']) for t in asserted_triples}
    outgoing = []
    for edge in graph['edges']:
        assert edge['subject'] in valid and edge['object'] in valid
        if (edge['subject'], edge['predicate'], edge['object']) not in triples:
            raise ValueError('Refusing to visualise a relationship not returned by live Fluree')
        if not edge['object_is_node']:
            raise ValueError('Literal must not appear as a graph edge')
        outgoing.append({'from': edge['subject'], 'to': edge['object'],
                         'predicate': edge['predicate'], 'label': short_label(edge['predicate'])})
    nodes = []
    details = {}
    for iri in graph['nodes']:
        kind = category(iri)
        nodes.append({'id': iri, 'label': _friendly_node_label(iri, index), 'category': kind,
                      'color': COLOR[kind]})
        # The exact unedited labels / values remain available in inspector.
        details[iri] = inspection_rows(asserted_triples, iri, limit=120)
    return {
        'ledger': str(ledger), 'source': 'LIVE_FLUREE_ASSERTED_RDF_TRIPLES',
        'focus': graph.get('focus'), 'subset': bool(graph.get('is_subset')),
        'nodes': nodes, 'edges': outgoing, 'details': details,
    }


_HTML_HEAD = r'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/>
<style>
:root {color-scheme:light;--ink:#233044;--sub:#5a677b;--stroke:#dee4ed;--bg:#ffffff;--mute:#f3f6fa;}
*{box-sizing:border-box}body{font:13px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;margin:0;color:var(--ink);background:transparent;}
.card{border:1px solid var(--stroke);border-radius:13px;overflow:hidden;background:var(--bg);}
.bar{height:49px;padding:8px 11px;display:flex;align-items:center;gap:8px;border-bottom:1px solid var(--stroke);background:#fbfcfe;}
.title{font-weight:700;white-space:nowrap}.src{font-size:11px;color:var(--sub);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:230px;}
.bar input{flex:1;min-width:120px;border:1px solid #cbd5e1;border-radius:7px;padding:7px 8px;font:inherit;outline:none;}
.bar input:focus{border-color:#2b76cc;box-shadow:0 0 0 2px #b8d9fc70;}
button{border:1px solid #cbd5e1;border-radius:7px;background:white;color:#25364e;cursor:pointer;padding:7px 9px;font:inherit;white-space:nowrap;}
button:hover{background:#f1f5fb}button:focus-visible{outline:2px solid #2e70c0;outline-offset:2px;}
.main{display:grid;grid-template-columns:minmax(0,1fr) 305px;height:610px;}
.viewport{min-width:0;min-height:0;background:radial-gradient(circle at center,#ffffff,#f7faff);position:relative;touch-action:none;overflow:hidden;}
svg{width:100%;height:100%;display:block;touch-action:none;cursor:grab;}svg.dragging{cursor:grabbing;}
.help{position:absolute;bottom:11px;left:12px;right:12px;display:flex;gap:8px;align-items:center;color:#64748b;pointer-events:none;font-size:11px;}
.pill{background:#fff;border:1px solid #e2e8f0;border-radius:999px;padding:5px 9px;}
.panel{border-left:1px solid var(--stroke);background:white;display:flex;flex-direction:column;min-width:0;min-height:0;overflow:hidden;}
.panel-head{padding:14px;border-bottom:1px solid var(--stroke);background:#fbfcfe;}
.overline{font-size:10px;letter-spacing:0.08em;color:#778399;font-weight:700;text-transform:uppercase;}
.node-title{font-size:16px;font-weight:700;overflow-wrap:anywhere;margin:5px 0;}
.kind{display:inline-block;border-radius:999px;padding:4px 7px;color:#344054;background:#edf1f7;font-size:11px;}
.iri{font-size:11px;line-height:1.45;overflow-wrap:anywhere;color:#51647d;margin-top:8px;}
.panel-scroll{overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;padding:12px 14px;flex:1;min-height:0;}
.rel{padding:8px 0;border-bottom:1px solid #edf1f5;}
.rel .p{font-weight:600;font-size:11px;color:#364960;overflow-wrap:anywhere;}
.rel .o{font-size:12px;line-height:1.35;overflow-wrap:anywhere;margin-top:3px;}
.rel .direction{font-size:10px;color:#76859a;margin-bottom:3px;}
.empty{font-size:12px;color:var(--sub);line-height:1.5;}
.panel-actions{padding:9px 13px;border-top:1px solid var(--stroke);display:flex;gap:5px;}
.panel-actions button{font-size:11px;flex:1;padding:7px 3px;}
.legend{display:flex;flex-wrap:wrap;gap:5px;padding:9px 12px;border-top:1px solid var(--stroke);background:#fff;}
.legend .item{font-size:11px;color:#5d6b7d;margin-right:5px;white-space:nowrap;}
.dot{height:9px;width:9px;border-radius:50%;display:inline-block;margin-right:5px;}
svg .edge{fill:none;stroke:#98a7bb;stroke-width:1.25;opacity:.65;}
svg .edge-label{font-size:9px;fill:#65758c;paint-order:stroke;stroke:#f8fafc;stroke-width:3px;stroke-linejoin:round;pointer-events:none;}
svg .node circle{stroke:#ffffff;stroke-width:2;cursor:pointer;}
svg .node text{fill:#233044;stroke:#ffffff;stroke-width:3px;paint-order:stroke;stroke-linejoin:round;font-size:11px;font-weight:600;pointer-events:none;}
svg .node.dim{opacity:.45}svg .edge.dim{opacity:.24}svg .edge-label.dim{opacity:.24}
svg .node.selected circle{stroke:#0b1220;stroke-width:3.5;}
.notice{font-size:11px;color:#68788f;padding:8px 12px;border-top:1px solid var(--stroke);background:#fcfdff;}
@media(max-width:740px){.main{grid-template-columns:1fr;grid-template-rows:410px 260px;height:670px}.panel{border-left:0;border-top:1px solid var(--stroke)}.bar{flex-wrap:wrap;height:auto}.src{display:none}}
</style></head><body>
<div class="card">
 <div class="bar"><span class="title">Fluree graph</span><span id="src" class="src"></span>
  <input id="quick" aria-label="Find displayed graph node" placeholder="Find a node by name or IRI" />
  <button id="reset" title="Fit all visible nodes">Fit graph</button>
  <button id="zoomIn" title="Zoom in">+</button><button id="zoomOut" title="Zoom out">−</button>
  <button id="edgeLabels" title="Toggle names of predicates">Edge labels</button>
 </div>
 <div class="main">
  <div class="viewport"><svg id="svg" viewBox="0 0 1050 565" role="img" aria-label="Interactive graph of asserted Fluree RDF relationships">
    <defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0 0L6 3L0 6Z" fill="#98a7bb"/></marker></defs>
    <g id="world"><g id="edgeLayer"></g><g id="labelLayer"></g><g id="nodeLayer"></g></g>
  </svg><div class="help"><span class="pill">Drag to pan · Scroll to zoom · Click to inspect · Inspector scrolls</span></div></div>
  <aside class="panel" aria-label="Selected Fluree resource">
   <div class="panel-head"><div class="overline">Selected RDF resource</div><div class="node-title" id="nodeName">Select any node</div>
     <span class="kind" id="nodeKind">Read-only live triples</span><div id="nodeIri" class="iri">Select a node to inspect its IRI and asserted relationships.</div></div>
   <div class="panel-scroll" id="facts"><div class="empty">Click any circle to inspect the resource and see its incoming and outgoing RDF facts.</div></div>
   <div class="panel-actions"><button id="neighbors">Focus neighbours</button><button id="showAll">Show all</button><button id="copy">Copy IRI</button></div>
  </aside>
 </div>
 <div id="legend" class="legend"></div>
 <div class="notice" id="note"></div>
</div>
<script>
'use strict';
const DATA = __PAYLOAD__;
const NS = 'http://www.w3.org/2000/svg';
const svg = document.getElementById('svg');
const world = document.getElementById('world');
const edgeLayer = document.getElementById('edgeLayer');
const labelLayer = document.getElementById('labelLayer');
const nodeLayer = document.getElementById('nodeLayer');
const nodes = DATA.nodes.map((n,i)=>({...n,x:Math.cos(i*2.399)*Math.sqrt(i+1)*39,y:Math.sin(i*2.399)*Math.sqrt(i+1)*27,vx:0,vy:0}));
const edges = DATA.edges.map((e,i)=>({...e,index:i}));
const byId = new Map(nodes.map(n=>[n.id,n]));
let selected = DATA.focus && byId.has(DATA.focus) ? DATA.focus : null;
let localFocus = false, panX = 0, panY = 0, zoom = 1, labelsOn = false;
let activeDrag = null, panDrag = null;
function E(tag,attrs={},parent=null){const a=document.createElementNS(NS,tag);Object.entries(attrs).forEach(([k,v])=>a.setAttribute(k,String(v)));if(parent)parent.appendChild(a);return a;}
function nice(iri){return String(iri).split(/[/#]/).pop() || String(iri);}
function relationName(iri){
 const key=nice(iri);
 const names={type:'Is a type of',label:'Name',subClassOf:'Is a subclass of',
  hasField:'Contains field',fieldInDataset:'Belongs to dataset',
  mapsToOntologyTerm:'Maps to ontology term',hasGovernedDefinition:'Has governed definition',
  usesGoldField:'Uses Gold field',dependsOnMeasureIRI:'Depends on measure',
  dependsOnMeasureDefinition:'Depends on definition'};
 return names[key] || key.replace(/([a-z])([A-Z])/g,'$1 $2');
}
function xy(e){const r=svg.getBoundingClientRect();return {x:(e.clientX-r.left)*1050/r.width,y:(e.clientY-r.top)*565/r.height};}
function toWorld(e){const p=xy(e);return {x:(p.x-525-panX)/zoom,y:(p.y-282-panY)/zoom};}
function applyView(){world.setAttribute('transform',`translate(${525+panX} ${282+panY}) scale(${zoom})`);}
function fitGraph(){
 if(!nodes.length){panX=0;panY=0;zoom=1;applyView();return;}
 const visible=visibleSet();const a=nodes.filter(n=>visible.has(n.id));
 if(!a.length)return;
 const minX=Math.min(...a.map(n=>n.x)),maxX=Math.max(...a.map(n=>n.x));
 const minY=Math.min(...a.map(n=>n.y)),maxY=Math.max(...a.map(n=>n.y));
 zoom=Math.min(2.4,900/Math.max(140,maxX-minX+180),475/Math.max(100,maxY-minY+115));
 panX=-((minX+maxX)/2)*zoom;panY=-((minY+maxY)/2)*zoom;
 applyView();
}
const edgeDom=[], nodeDom=[];
for(const edge of edges){const src=byId.get(edge.from),dst=byId.get(edge.to);if(!src||!dst)continue;
 const l=E('line',{class:'edge','marker-end':'url(#arrow)'},edgeLayer);
 const txt=E('text',{class:'edge-label','text-anchor':'middle'},labelLayer);txt.textContent=edge.label;
 edgeDom.push({edge,src,dst,l,txt});}
for(const n of nodes){const group=E('g',{class:'node',tabindex:'0','aria-label':n.label+'; '+n.category},nodeLayer);
 const circ=E('circle',{r:n.id===DATA.focus?19:15,fill:n.color},group);
 const name=E('text',{y:-22,'text-anchor':'middle'},group);name.textContent=n.label.length>27?n.label.slice(0,26)+'…':n.label;
 const tooltip=E('title',{},group);tooltip.textContent=n.id;
 group.addEventListener('pointerdown',e=>{e.stopPropagation(); const p=toWorld(e);activeDrag={id:n.id,dx:n.x-p.x,dy:n.y-p.y,moved:false,px:xy(e).x,py:xy(e).y};svg.setPointerCapture(e.pointerId);});
 group.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();pick(n.id);}});
 nodeDom.push({n,group,circ});}
function visibleSet(){if(!localFocus||!selected)return new Set(nodes.map(n=>n.id));const set=new Set([selected]);for(const e of edges){if(e.from===selected)set.add(e.to);if(e.to===selected)set.add(e.from);}return set;}
function update(){const visible=visibleSet();const nearby=new Set([selected]);for(const e of edges){if(e.from===selected)nearby.add(e.to);if(e.to===selected)nearby.add(e.from);}
 for(const {n,group} of nodeDom){group.setAttribute('transform',`translate(${n.x.toFixed(2)} ${n.y.toFixed(2)})`);
  group.style.display=visible.has(n.id)?'':'none';group.classList.toggle('selected',n.id===selected);
  group.classList.toggle('dim',selected!==null&&!nearby.has(n.id));}
 for(const {edge,src,dst,l,txt} of edgeDom){const show=visible.has(src.id)&&visible.has(dst.id);
  l.style.display=show?'':'none';txt.style.display=show&&labelsOn?'':'none';
  l.setAttribute('x1',src.x);l.setAttribute('y1',src.y);l.setAttribute('x2',dst.x);l.setAttribute('y2',dst.y);
  txt.setAttribute('x',(src.x+dst.x)/2);txt.setAttribute('y',(src.y+dst.y)/2-4);
  const dim=selected!==null&&edge.from!==selected&&edge.to!==selected;
  l.classList.toggle('dim',dim);txt.classList.toggle('dim',dim);}
}
let ticks=0;
function settle(){if(ticks++>110){fitGraph();update();return;}
 if(ticks%15===0)fitGraph();
 for(let i=0;i<nodes.length;i++)for(let j=i+1;j<nodes.length;j++){
  const a=nodes[i],b=nodes[j];let dx=a.x-b.x,dy=a.y-b.y,d=Math.max(18,Math.hypot(dx,dy));
  const rep=1900/(d*d);a.vx+=(dx/d)*rep;a.vy+=(dy/d)*rep;b.vx-=(dx/d)*rep;b.vy-=(dy/d)*rep;}
 for(const e of edges){const a=byId.get(e.from),b=byId.get(e.to);if(!a||!b)continue;
  const dx=b.x-a.x,dy=b.y-a.y,d=Math.max(1,Math.hypot(dx,dy)),f=(d-118)*0.0028;
  a.vx+=dx/d*f;a.vy+=dy/d*f;b.vx-=dx/d*f;b.vy-=dy/d*f;}
 for(const n of nodes){n.vx=n.vx*.77-n.x*.0008;n.vy=n.vy*.77-n.y*.0008;
  if(!activeDrag||activeDrag.id!==n.id){n.x=Math.max(-465,Math.min(465,n.x+n.vx));n.y=Math.max(-232,Math.min(232,n.y+n.vy));}}
 update();requestAnimationFrame(settle);
}
function putText(id,value){document.getElementById(id).textContent=value;}
function pick(id){if(!byId.has(id))return;selected=id;const n=byId.get(id);
 putText('nodeName',n.label);putText('nodeKind',n.category);putText('nodeIri',id);
 const box=document.getElementById('facts');box.replaceChildren();const facts=DATA.details[id]||[];
 if(!facts.length){const no=document.createElement('div');no.className='empty';no.textContent='No asserted facts for this resource within the current live scan.';box.appendChild(no);}
 for(const r of facts.slice(0,75)){
  const line=document.createElement('div');line.className='rel';
  const d=document.createElement('div');d.className='direction';d.textContent=r.Direction+' · '+r['Object kind'];
  const p=document.createElement('div');p.className='p';p.textContent=relationName(r.Predicate);p.title=r.Predicate;
  const o=document.createElement('div');o.className='o';const related=r.Direction==='Incoming'?r.Subject:r.Object;
  o.textContent=nice(related);o.title=related;
  line.append(d,p,o);box.appendChild(line);}
 update();}
const quick=document.getElementById('quick');
quick.addEventListener('input',()=>{const q=quick.value.trim().toLowerCase();if(!q){putText('note',footer);return;}
 const hits=nodes.filter(n=>(n.label+' '+n.id+' '+n.category).toLowerCase().includes(q));
 putText('note',hits.length+' matching nodes in this loaded view. Press Enter to select the first match.');
 for(const {n,group} of nodeDom){group.style.opacity=hits.some(h=>h.id===n.id)?'1':'.18';}});
quick.addEventListener('keydown',e=>{if(e.key==='Enter'){const q=quick.value.trim().toLowerCase();const n=nodes.find(n=>(n.label+' '+n.id).toLowerCase().includes(q));if(n){localFocus=false;pick(n.id);panX=-n.x*zoom;panY=-n.y*zoom;applyView();}else putText('note','Not in this bounded view. Use the Streamlit search above to load a different Fluree subgraph.');}});
function resetOpacity(){for(const {group} of nodeDom)group.style.opacity='1';}
document.getElementById('reset').addEventListener('click',()=>{localFocus=false;resetOpacity();fitGraph();update();});
document.getElementById('zoomIn').addEventListener('click',()=>{zoom=Math.min(4,zoom*1.3);applyView();});
document.getElementById('zoomOut').addEventListener('click',()=>{zoom=Math.max(.25,zoom/1.3);applyView();});
document.getElementById('edgeLabels').addEventListener('click',()=>{labelsOn=!labelsOn;update();});
document.getElementById('neighbors').addEventListener('click',()=>{if(selected){localFocus=true;resetOpacity();fitGraph();update();}});
document.getElementById('showAll').addEventListener('click',()=>{localFocus=false;resetOpacity();fitGraph();update();});
document.getElementById('copy').addEventListener('click',()=>{if(!selected)return;
 if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(selected).then(()=>putText('note','Copied resource IRI.')).catch(()=>putText('note','Copy unavailable in this browser; select the IRI text above.'));
 else putText('note','Select the IRI text above to copy.');});
svg.addEventListener('pointerdown',e=>{if(activeDrag)return;const p=xy(e);panDrag={x:p.x,y:p.y,px:panX,py:panY};svg.classList.add('dragging');svg.setPointerCapture(e.pointerId);});
svg.addEventListener('pointermove',e=>{if(activeDrag){const n=byId.get(activeDrag.id),p=toWorld(e),point=xy(e);if(Math.hypot(point.x-activeDrag.px,point.y-activeDrag.py)>4)activeDrag.moved=true;if(activeDrag.moved){n.x=p.x+activeDrag.dx;n.y=p.y+activeDrag.dy;update();}return;}
 if(panDrag){const p=xy(e);panX=panDrag.px+p.x-panDrag.x;panY=panDrag.py+p.y-panDrag.y;applyView();}});
svg.addEventListener('pointerup',()=>{if(activeDrag&&!activeDrag.moved)pick(activeDrag.id);activeDrag=null;panDrag=null;svg.classList.remove('dragging');});
svg.addEventListener('pointercancel',()=>{activeDrag=null;panDrag=null;svg.classList.remove('dragging');});
svg.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.25,Math.min(4,zoom*(e.deltaY<0?1.12:.89)));applyView();},{passive:false});
const seen=new Map(nodes.map(n=>[n.category,n.color]));
for(const [cat,color] of seen){const span=document.createElement('span');span.className='item';const dot=document.createElement('i');dot.className='dot';dot.style.background=color;span.append(dot,document.createTextNode(cat));document.getElementById('legend').appendChild(span);}
const footer=`${nodes.length} resources · ${edges.length} asserted links · ${DATA.subset?'bounded subgraph':'all links in selected subgraph'} · reasoning OFF · no browser database writes`;
putText('src',DATA.ledger);putText('note',footer);
fitGraph();update();requestAnimationFrame(settle);if(selected)pick(selected);
</script></body></html>'''


def interactive_html(graph, index, asserted_triples, ledger):
    payload = interactive_payload(graph, index, asserted_triples, ledger)
    # No untrusted RDF strings are interpolated into executable HTML. Escape
    # JS-terminating characters in the JSON literal; DOM uses textContent.
    data = json.dumps(payload, ensure_ascii=True, separators=(',', ':'))
    data = data.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')
    return _HTML_HEAD.replace('__PAYLOAD__', data)
