"""BankLab ontology browser: verified pinned FIBO subset, live Fluree reads."""
import json
from pathlib import Path

import requests
import streamlit as st
import pandas as pd
import streamlit.components.v1 as components
from pyvis.network import Network

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'ontology' / 'build' / 'fibo_slice.json'

st.set_page_config(page_title='BankLab | FIBO Ontology', page_icon='🧩', layout='wide')
st.title('🧩 FIBO Ontology — Terms & Mapping')
st.caption('Ontology terms and actual party hierarchy in ONE legacy Fluree bank/cib ledger. Only a selected OWL TBox subset is loaded; no inference engine.')

if not DATA.exists():
    st.warning('No ontology slice prepared. See FIBO_SETUP.md, run `python scripts/fibo_bridge.py prepare`.')
    st.stop()

manifest=json.loads(DATA.read_text(encoding='utf8'))
st.info(f"Source: EDM Council official FIBO {manifest['release']} · selected {len(manifest['terms'])} ontology terms, {len(manifest['edges'])} direct axioms")

base = st.text_input('Fluree URL', value='http://localhost:8090')
ledger = st.text_input('Ontology ledger', value='bank/cib')

def query(select,where,limit=600):
    if ledger!='bank/cib':raise ValueError('This project edition targets the bank/cib ledger.')
    resp=requests.post(f'{base.rstrip("/")}/fdb/{ledger.strip("/")}/query',
                      json={'select':select,'where':where,'opts':{'limit':limit}},timeout=15)
    resp.raise_for_status()
    return resp.json()

def rows(data,keys):
    if not isinstance(data,list): return []
    out=[]
    for row in data:
        if isinstance(row,(tuple,list)) and len(row)>=len(keys): out.append(dict(zip(keys,row)))
        elif isinstance(row,dict):out.append({k:row.get(k,row.get('?'+k)) for k in keys})
    return out

live=False
try:
    terms=rows(query(['?iri','?label','?kind'],[
        ['?t','fiboTerm/iri','?iri'],['?t','fiboTerm/label','?label'],
        ['?t','fiboTerm/kind','?kind']],1000),['iri','label','kind'])
    edges=rows(query(['?source','?pred','?target'],[
        ['?axiom','fiboAxiom/subject','?s'],['?axiom','fiboAxiom/predicate','?pred'],
        ['?axiom','fiboAxiom/object','?o'],['?s','fiboTerm/iri','?source'],
        ['?o','fiboTerm/iri','?target']],1000),['source','pred','target'])
    live=bool(terms)
    if not live:
        st.warning('The ledger responded, but no FIBO terms were returned; displaying the offline audit only.')
        terms=manifest['terms']
        edges=[{'source':e['source'],'pred':e['relation'],'target':e['target']} for e in manifest['edges']]
except Exception as exc:
    st.error(f'No confirmed live ontology ledger connection: {type(exc).__name__}: {exc}')
    st.caption('Showing prepared OFFLINE ontology slice below; this is not proof of Fluree import.')
    terms=manifest['terms']
    edges=[{'source':e['source'],'pred':e['relation'],'target':e['target']} for e in manifest['edges']]

col1,col2,col3=st.columns(3)
col1.metric('Ontology terms',len(terms))
col2.metric('Direct axiom edges',len(edges))
col3.metric('Source declared mappings',len(manifest['mappings']))
st.caption('LIVE FIBO subset in bank/cib' if live and terms else 'PREVIEW ONLY — no verified FIBO ontology import')

tab1,tab2,tab3=st.tabs(['Ontology concepts','OWL relationship graph','Metadata → FIBO mapping audit'])
with tab1:
    query_term=st.text_input('Find ontology term',value='loan')
    filtered=[r for r in terms if query_term.lower() in str(r.get('iri','')).lower() or query_term.lower() in str(r.get('label','')).lower()]
    st.dataframe(pd.DataFrame(filtered[:300]),use_container_width=True,hide_index=True)
with tab2:
    st.caption('Edges are direct rdfs:subClassOf, rdfs:domain/range and similar axioms from the pinned release. No OWL restrictions or inference are depicted.')
    values=[r.get('iri') for r in terms]
    selected=st.selectbox('Focus concept',values,index=0 if values else None)
    if selected:
        neighborhood=[e for e in edges if e['source']==selected or e['target']==selected]
        neighbor_nodes={selected}
        for e in neighborhood:neighbor_nodes.update((e['source'],e['target']))
        net=Network(height='510px', width='100%', directed=True, notebook=False,cdn_resources='in_line')
        for uri in neighbor_nodes:
            match=next((x for x in terms if x.get('iri')==uri),{})
            net.add_node(uri,label=match.get('label',uri.split('/')[-1])[:48],title=uri)
        for e in neighborhood:net.add_edge(e['source'],e['target'],title=e['pred'],label=e['pred'].split(':')[-1])
        components.html(net.generate_html(),height=540,scrolling=True)
        st.write(f'{len(neighborhood)} direct axiom edges connected to the selected concept.')
with tab3:
    df=pd.DataFrame(manifest['mappings'])
    st.dataframe(df,use_container_width=True,hide_index=True)
    st.warning('UNRESOLVED is intentional. Similar names do not establish ontology equivalence. Mapping status reflects audited source IRIs; verify live Fluree separately.')

st.divider()
st.subheader('Operational semantic bridge — metadata → mapping audit → ontology in bank/cib')
st.caption('This lookup is the same read-only adapter that Gemini can use when all three capability switches are enabled.')
term=st.text_input('Field or governed measure to resolve',value='committed_exposure',key='fibo_term_lookup')
if st.button('Resolve using live sources',key='fibo_live_resolve'):
    try:
        from banklab_poc.semantic_bridge import resolve_fibo_context
        result=resolve_fibo_context(term)
        st.json(result,expanded=True)
        st.info('A mapping is operational only if it is VERIFIED_EXACT_IRI and the term is FOUND_IN_FLUREE.')
    except Exception as exc:
        st.error(f'Semantic bridge query failed: {type(exc).__name__}: {str(exc)[:250]}')
