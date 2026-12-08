"""BankLab governed data marketplace | run: streamlit run app_poc.py --server.port 8503.

v4.4 reads counterparty group relationships from PostgreSQL and selected
FIBO ontology terms from Fluree. It does not delete legacy party objects.
"""
import json
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from banklab_poc.config import settings
from banklab_poc import postgres as pg, catalog, fluree, fibo_ledger, certified_metrics, quality, discovery
from banklab_poc.agent import Switches, PRESETS, permitted_names, run
from banklab_poc.discovery_agent import run as run_discovery, permitted_names as discovery_permitted_names
from banklab_poc.graph_viz import relationship_graph_html
from banklab_poc.semantic_bridge import MANIFEST, resolve_fibo_context

st.set_page_config(page_title='BankLab | CIB Data Marketplace', page_icon='🏦', layout='wide')
st.markdown('''<style>
.block-container{padding-top:1.25rem;max-width:1500px}
div[data-testid="stMetric"]{border:1px solid rgba(128,139,151,.25);border-radius:12px;padding:12px}
[data-testid="stTabs"] button{font-weight:600}
.marketplace-eyebrow{letter-spacing:.12em;text-transform:uppercase;font-size:.77rem;opacity:.7}
.marketplace-note{padding:.65rem .95rem;border:1px solid rgba(128,139,151,.25);border-radius:10px}
</style>''', unsafe_allow_html=True)

st.title('🏦 BankLab | CIB Data Marketplace')
st.caption('Discover sources → assess quality → understand meaning → explore relationships → consume governed data with AI')

with st.sidebar:
    st.subheader('Agent architecture')
    selected_mode = st.radio('Choose how Gemini finds data',
        ['C · Discovery-first (new)', 'B · Direct governed tools (baseline)'],
        index=0, key='agent_architecture')
    selected_run = run_discovery if selected_mode.startswith('C') else run
    st.caption('C discovers a product and its approved operations. B directly chooses domain-specific tools. Both use the same existing data and controls.')
    st.divider()
    st.subheader('AI experiment controls')
    md = st.toggle('Metadata access', value=True, key='md')
    sem = st.toggle('Governed business measures', value=True, key='sem')
    graph = st.toggle('Relationship context (PostgreSQL)', value=True, key='graph')
    ontology = st.toggle('FIBO ontology (Fluree)', value=True, key='ontology')
    switches = Switches(md, sem, graph, ontology)
    st.caption('The four permissions are independently enforced in Python. FIBO mapping validation requires both Metadata and FIBO ON; group membership requires Relationship ON.')
    with st.expander('Tools available to Gemini'):
        for name in (discovery_permitted_names(switches) if selected_mode.startswith('C') else permitted_names(switches)):
            st.code(name, language=None)
    st.divider()
    st.caption('Read-only app · PostgreSQL = banking facts & relationships · Fluree = ontology reference · No fabricated fallback results')

NAV = ['Data Sources & Quality', 'Metadata & FIBO Mapping',
       'Fluree - FIBO Ledger', 'Gemini AI Agent', 'Data Products']
tabs = st.tabs(NAV)

# -- 1. DATA SOURCES / MEDALLION / DQ ---------------------------------------
with tabs[0]:
    st.subheader('1 · Source-to-product data journey')
    st.caption('Architecture view is illustrative; inspect the live database below for actual schema and row evidence.')
    st.graphviz_chart('''digraph G {
      rankdir=LR; graph [bgcolor="transparent",pad="0.25",nodesep="0.28"];
      node [shape=box,style="rounded,filled",fillcolor="#e4eefb",color="#859eb6",fontname="Arial",fontsize=11];
      source [label="Synthetic CIB sources\\nLoans · Counterparties · FX · Covenants"];
      bronze [label="BRONZE\\nRaw ingestion"];
      silver [label="SILVER\\nStandardised facilities + reference data"];
      dq [label="DQ CONTROLS\\nCompleteness · Uniqueness · FX",fillcolor="#dff1e7"];
      gold [label="GOLD\\nCurated credit-risk views"];
      product [label="DATA PRODUCT\\nGoverned consumption",fillcolor="#e6e1fa"];
      source -> bronze -> silver -> gold -> product;
      silver -> dq [style=dashed,label="read-only diagnostics",fontsize=9];
      dq -> product [style=dashed,label="quality evidence",fontsize=9];
    }''', use_container_width=True)

    st.markdown('#### Inspect live medallion data')
    a, b = st.columns([1,3])
    with a:
        schema = st.selectbox('Layer', ['bronze','silver','gold'], key='layer')
    try:
        available = pg.available_tables(schema)
        if not available:
            st.warning(f'No database tables or views discovered in `{schema}`.')
        else:
            with b:
                selected = st.selectbox('Table / view', [r['table_name'] for r in available], key=f'table_{schema}')
            if st.button('Inspect live table / view', key='inspect'):
                st.session_state['explorer_table'] = f'{schema}.{selected}'
                st.session_state['explorer_rows'] = pg.sample_rows(schema,selected,100)
                st.session_state['explorer_cols'] = pg.column_names(schema,selected)
            if st.session_state.get('explorer_table') == f'{schema}.{selected}':
                st.caption('Live source: `' + st.session_state['explorer_table'] + '` · up to 100 rows')
                st.write('Columns: ' + ', '.join(f'`{x}`' for x in st.session_state['explorer_cols']))
                st.dataframe(pd.DataFrame(st.session_state['explorer_rows']),use_container_width=True,hide_index=True)
            else:
                st.caption('Select a source and click Inspect to read actual PostgreSQL records.')
            with st.expander('Source inventory and estimated row counts'):
                st.caption('Table row counts below are PostgreSQL planner estimates, not exact counts.')
                st.dataframe(pd.DataFrame(pg.table_counts()),use_container_width=True,hide_index=True)
    except Exception as exc:
        st.error(f'PostgreSQL explorer unavailable: {type(exc).__name__}: {exc}')

    st.divider()
    st.markdown('#### PostgreSQL counterparty hierarchy')
    st.caption('Observed `silver.dim_counterparty.is_subsidiary_of` links, not ontology-inferred ownership.')
    pg_root=st.text_input('Counterparty group root',value='CP-0020',key='sql_root')
    if st.button('Traverse PostgreSQL parent relationships',key='sql_hierarchy'):
        try:
            st.session_state['sql_hierarchy_result']=pg.group_members(pg_root)
        except Exception as exc:
            st.error(f'SQL hierarchy lookup failed: {type(exc).__name__}: {exc}')
    if 'sql_hierarchy_result' in st.session_state:
        tree=st.session_state['sql_hierarchy_result']
        if tree.get('error'):st.warning(tree['error'])
        else:
            st.metric('Observed group entities',len(tree['party_ids']))
            st.dataframe(pd.DataFrame(tree['relationship_evidence']),use_container_width=True,hide_index=True)
            with st.expander('Entity names and scope limitations'):
                st.json(tree,expanded=False)

    st.divider()
    st.markdown('#### Data quality — controls executed against Silver')
    st.caption('Metric-engine guards already check duplicate facilities, critical nulls and FX validity. '
               'This marketplace also adds diagnostic checks for borrower references and facility arithmetic. '
               '**No quality result is claimed until you run the live checks.**')
    if st.button('Run live DQ checks (read-only)', key='dq_run', type='primary'):
        try:
            with st.spinner('Checking latest Silver snapshot...'):
                st.session_state['dq_report'] = quality.run_snapshot_checks()
        except Exception as exc:
            st.session_state.pop('dq_report',None)
            st.error(f'DQ run could not complete: {type(exc).__name__}: {exc}')
    report = st.session_state.get('dq_report')
    if not report:
        st.info('No live DQ run in this app session yet. Click Run live DQ checks to see observed PASS/FAIL results.')
    elif report['status'] != 'CHECKED':
        st.warning(report.get('message','No Silver snapshot was available for DQ checks.'))
    else:
        c1,c2,c3,c4 = st.columns(4)
        c1.metric('Snapshot',report['snapshot'])
        c2.metric('Facilities checked',report['facility_rows'])
        c3.metric('Checks passed',report['passed'])
        c4.metric('Checks failed',report['failed'])
        df = pd.DataFrame(report['checks'])
        st.dataframe(df[['control','result','observed','category','interpretation']],use_container_width=True,hide_index=True)
        if report['failed']:
            st.error('One or more POC checks failed. Review findings before using dependent measures.')
        else:
            st.success('All executed POC checks passed for this snapshot. This is not regulatory certification.')
        st.caption(report['disclaimer'])
        st.download_button('Export DQ evidence (CSV)',df.to_csv(index=False).encode('utf-8'),
                           file_name='banklab_dq_live_checks.csv',mime='text/csv')
    with st.expander('What is not yet verified by these checks?'):
        st.markdown('These checks do **not** establish source-system reconciliation, authoritative group hierarchy completeness, '
                    'historical SLA adherence, BCBS 239 compliance, or Great Expectations execution. '
                    'The data-product YAML contains historical quality declarations, which are not substituted for a live check.')

# -- 2. METADATA / SEMANTICS / FIBO -----------------------------------------
with tabs[1]:
    st.subheader('2 · Metadata, business meaning & FIBO mappings')
    st.caption('One discovery workflow: find internal attributes → inspect governed measures → validate declared FIBO mappings.')
    mtab1, mtab2, mtab3 = st.tabs(['Data dictionary & lineage','Governed measures','FIBO mapping & validation'])
    with mtab1:
        try:
            names = catalog.meta_tables()
            st.caption('Live metadata tables in PostgreSQL `meta` schema: ' + (', '.join(names) or '(none found)'))
            if names:
                chosen = st.selectbox('Metadata collection',names,key='meta_choice')
                if st.button('Load metadata records',key='load_meta'):
                    st.session_state['meta_display']=(chosen,pg.sample_rows('meta',chosen,200))
                value=st.session_state.get('meta_display')
                if value and value[0]==chosen:
                    st.dataframe(pd.DataFrame(value[1]),use_container_width=True,hide_index=True)
            else:
                st.warning('No metadata collections found; check PostgreSQL connection/schema.')
        except Exception as exc:
            st.warning(f'PostgreSQL metadata unavailable: {type(exc).__name__}: {exc}')
        docs = catalog.yaml_documents()
        st.markdown('**Source YAML catalogue**')
        if docs:
            name = st.selectbox('Inspect source YAML',list(docs),key='yaml_choice')
            st.json(docs[name],expanded=False)
        else:
            st.warning('No supported YAML files found in the configured source directory or bundled references.')
    with mtab2:
        st.markdown('**Approved-formula declarations in `metrics.yaml`**')
        definitions=certified_metrics.metric_config()
        if 'error' in definitions:
            st.warning(definitions['error'])
        else:
            metrics_rows=[{'metric_key':key,'business_name':entry.get('business_name'),
                           'description':entry.get('description'), 'FIBO_reference_declared':entry.get('fibo_alignment'),
                           'formula':entry.get('aggregation_sql')}
                          for key,entry in definitions.items() if isinstance(entry,dict)]
            st.dataframe(pd.DataFrame(metrics_rows),use_container_width=True,hide_index=True)
            st.caption('Python executes these allowed formulas; approval labels in the YAML have not been independently certified.')
    with mtab3:
        st.markdown('**Internal metadata → FIBO declaration → checked official IRI → Fluree ontology evidence**')
        if MANIFEST.exists():
            try:
                audit=json.loads(MANIFEST.read_text(encoding='utf-8'))
                mappings=audit.get('mappings',[])
                cols=st.columns(3)
                cols[0].metric('Audited mapping declarations',len(mappings))
                cols[1].metric('Verified exact IRIs',sum(m.get('status')=='VERIFIED_EXACT_IRI' for m in mappings))
                cols[2].metric('Unresolved or other',sum(m.get('status')!='VERIFIED_EXACT_IRI' for m in mappings))
                with st.expander('Inspect prepared mapping audit'):
                    st.dataframe(pd.DataFrame([{'metadata_source':m.get('source'),
                                               'FIBO_reference':m.get('declared_fibo'),
                                               'status':m.get('status'),
                                               'resolved_IRI':m.get('resolved_iri')} for m in mappings]),
                                 use_container_width=True,hide_index=True)
            except Exception as exc:
                st.warning(f'Cannot read FIBO mapping audit: {type(exc).__name__}: {exc}')
        else:
            st.warning('FIBO audit not prepared at `ontology/build/fibo_slice.json`; no ontology mapping is verified by this page.')
        if st.button('Load declared FIBO references from live metadata',key='load_fibo_map'):
            try:
                st.session_state['fibo_map']=catalog.fibo_mappings()
            except Exception as exc:
                st.error(f'Cannot read mapping declarations: {exc}')
        if 'fibo_map' in st.session_state:
            refs=st.session_state['fibo_map']
            st.dataframe(pd.DataFrame([{'source':r.get('source'),'field':str(r.get('record',{}).get('table_name') or '')+'.'+str(r.get('record',{}).get('column_name') or ''),
                                       'mapping_attribute':r['attribute'],'declared_reference':r['fibo_reference']}
                                      for r in refs]),use_container_width=True,hide_index=True)
            st.caption('These are declarations, not proof of equivalence to the ontology.')
        lookup=st.text_input('Inspect one field or metric against FIBO',value='currency',key='fibo_lookup')
        if st.button('Validate and retrieve ontology evidence',key='resolve_fibo'):
            try:
                st.session_state['fibo_context'] = resolve_fibo_context(lookup)
            except Exception as exc:
                st.error(f'FIBO lookup failed: {type(exc).__name__}: {exc}')
        if 'fibo_context' in st.session_state:
            st.json(st.session_state['fibo_context'],expanded=False)
        st.caption('Only exact verified IRIs found in Fluree are operationally linked. No OWL inference is performed.')

# -- 3. FLUREE / ONTOLOGY-ONLY ---------------------------------------------
with tabs[2]:
    st.subheader('3 · Fluree - FIBO Ledger')
    st.caption('Explore official FIBO concepts and direct ontology axioms. Counterparty facts and parent links are read from PostgreSQL, not from this ledger.')
    st.markdown(f'**Configured ledger:** `{settings.fluree_ledger}`')
    if settings.fluree_api != 'legacy':
        st.warning('v4.4 FIBO importer and current ontology lookup use the legacy Fluree /fdb API. The modern API requires a separate adapter.')
    if settings.fluree_ledger == 'bank/cib':
        st.warning('This is your existing mixed ledger: historical party objects are still stored here. To use an ontology-only physical ledger, run the separate safe migration and set `BANKLAB_FLUREE_LEDGER=bank/fibo` in `.env`. No data was deleted.')
    if st.button('Inspect live FIBO ledger',key='fibo_ledger_inspect_button'):
        try:
            st.session_state['fibo_ledger_status']=fibo_ledger.status()
            st.session_state['fibo_ledger_terms']=fibo_ledger.term_rows(200)
            st.session_state.pop('fibo_ledger_error',None)
        except Exception as exc:
            st.session_state['fibo_ledger_error']=f'{type(exc).__name__}: {exc}'
            st.session_state.pop('fibo_ledger_status',None)
    if st.session_state.get('fibo_ledger_error'):
        st.error('FIBO ledger unavailable: '+st.session_state['fibo_ledger_error'])
    summary=st.session_state.get('fibo_ledger_status')
    if summary:
        k1,k2,k3=st.columns(3)
        k1.metric('Imported FIBO terms',summary['term_records'])
        k2.metric('Direct axioms',summary['axiom_records'])
        k3.metric('Verified mapping records',summary['verified_mapping_records'])
        if summary.get('limit_warning'):st.warning('Query limit reached; counts may be incomplete.')
        st.caption(summary['note'])
        terms=st.session_state.get('fibo_ledger_terms',[])
        if terms:
            st.markdown('#### Imported financial concepts')
            search=st.text_input('Filter imported FIBO terms',value='',key='fibo_term_filter')
            filtered=[r for r in terms if search.lower() in (r['iri']+' '+r['label']+' '+r['kind']).lower()]
            st.dataframe(pd.DataFrame(filtered),use_container_width=True,hide_index=True)
    st.divider()
    st.markdown('#### Explore an ontology term')
    term_iri=st.text_input('Exact FIBO IRI',
        value='https://spec.edmcouncil.org/fibo/ontology/FBC/DebtAndEquities/Debt/Borrower',
        key='fibo_exact_iri')
    if st.button('Retrieve definition and direct axioms',key='fibo_term_query'):
        try:
            st.session_state['fibo_term_detail']=fibo_ledger.term_detail(term_iri)
        except Exception as exc:
            st.error(f'FIBO term lookup failed: {type(exc).__name__}: {exc}')
    if 'fibo_term_detail' in st.session_state:
        st.json(st.session_state['fibo_term_detail'],expanded=True)
    st.divider()
    st.markdown('#### Formal ontology relationships')
    st.caption('These are FIBO class/property relationships (TBox), not CP-xxxx parent/subsidiary facts (ABox).')
    if st.button('Load 150 ontology axioms',key='fibo_axioms'):
        try:
            st.session_state['fibo_axiom_rows']=fibo_ledger.axiom_rows(150)
        except Exception as exc:
            st.error(f'Ontology axiom lookup failed: {type(exc).__name__}: {exc}')
    if 'fibo_axiom_rows' in st.session_state:
        arows=st.session_state['fibo_axiom_rows']
        if arows:
            short=lambda iri:str(iri).rstrip('/').split('/')[-1]
            evidence=[{'source':short(r['subject']), 'target':short(r['object']),
                       'relationship':r['predicate'],
                       'evidence':f"{r['subject']} → {r['object']}"} for r in arows]
            if len(evidence)>80:
                st.caption('The visual displays the first 80 direct axioms for readability; table below includes the full returned set.')
            html=relationship_graph_html(evidence,max_edges=80)
            if html:components.html(html,height=630,scrolling=True)
            st.dataframe(pd.DataFrame(arows),use_container_width=True,hide_index=True)
        else:
            st.warning('No ontology axioms returned. Verify the selected FIBO ledger import.')

# -- 4. GEMINI / COMPARISON --------------------------------------------------
with tabs[3]:
    st.subheader('4 · Gemini Agent | governed credit-exposure questions')
    st.caption('Gemini chooses permitted tools. Python enforces the switches. Each question runs in a fresh session.')
    st.markdown(f'**Architecture:** {selected_mode} · **Identity:** simulated credit analyst; not production SSO/IAM')
    st.markdown(f'**Effective access:** Metadata **{"ON" if md else "OFF"}** · '
                f'Measures **{"ON" if sem else "OFF"}** · Relationships **{"ON" if graph else "OFF"}** · FIBO **{"ON" if ontology else "OFF"}**')
    demo_question=("What is our total committed exposure to Williams and Sons Group, "
                   "including all its subsidiaries, as of 30 September 2026? "
                   "Please explain how you arrived at the figure and any limitations.")
    ask_tab, architect_tab, compare_tab = st.tabs(['Ask Gemini','Compare B versus C','Compare context configurations'])
    with ask_tab:
        question=st.text_area('Ask about counterparties or credit exposure',value=demo_question,
                              height=140,key='agent_question')
        if st.button('Ask Gemini',type='primary',key='ask_gemini'):
            try:
                with st.spinner('Gemini is reasoning using the selected permitted tools...'):
                    st.session_state['single_result']={**selected_run(question,switches), 'agent_mode':selected_mode}
            except Exception as exc:
                st.error(f'Agent call failed: {exc}')
        result=st.session_state.get('single_result')
        if result:
            st.markdown('#### Response')
            st.caption('Agent used: '+str(result.get('agent_mode','unknown'))+' · Run status: '+str(result.get('status','unknown')))
            st.markdown(result['answer'])
            if result.get('discovered_products') is not None:
                st.caption('Discovered products: '+(', '.join(result['discovered_products']) or '(none)')+
                           ' · Inspected contracts: '+(', '.join(result.get('inspected_products', [])) or '(none)'))
            if result.get('group_scope_status')=='GROUP_SCOPE_UNVERIFIED_RELATIONSHIPS_DISABLED':
                st.warning('Relationship access was disabled: group scope was NOT verified. Entity-only results are not group totals.')
            if result.get('status')=='PARTIAL_MODEL_ANSWER':
                st.info('Tool-call budget or repetition guard reached. Verify evidence before accepting conclusions.')
            c1,c2,c3=st.columns(3)
            c1.metric('Elapsed',f"{result['elapsed_s']:.2f}s")
            c2.metric('Input tokens',result['input_tokens'])
            c3.metric('Output tokens',result['output_tokens'])
            with st.expander('Evidence and full tool trace',expanded=True):
                st.json(result['trace'],expanded=False)
            st.caption(f"Configuration of this saved answer: {result['switches']}")
    with architect_tab:
        st.caption('Experimental A/B: same business question, same context switches, different agent tool-discovery architecture. Uses two Gemini API runs.')
        arch_q=st.text_area('Question for both agents', value=demo_question, key='architecture_q', height=100)
        if st.button('Run B and C (uses Gemini API)',key='run_architecture_comparison'):
            results=[]
            for label, runner in [('B · Direct tools',run), ('C · Discovery-first',run_discovery)]:
                try:
                    with st.spinner(f'Running {label}...'):
                        case=runner(arch_q,switches)
                    results.append({'case':label,**case})
                except Exception as exc:
                    results.append({'case':label,'answer':f'ERROR: {type(exc).__name__}',
                                    'trace':[], 'input_tokens':0,'output_tokens':0,'elapsed_s':0,'status':'ERROR'})
            st.session_state['architecture_comparison']=results
        for case in st.session_state.get('architecture_comparison',[]):
            with st.expander(case['case'],expanded=True):
                st.caption(f"Status: {case.get('status')} · Elapsed: {case['elapsed_s']}s · "
                           f"Input tokens: {case['input_tokens']} · Tool calls: {len(case['trace'])}")
                st.markdown(case['answer'])
                st.json(case['trace'],expanded=False)
        st.caption('Neither approach is intrinsically more accurate. Assess both against the independent £679.35M benchmark and tool evidence.')
    with compare_tab:
        st.caption('Controlled comparison is experimental evidence, not automatically an accuracy assessment.')
        compare_q=st.text_area('Same question for every configuration',value=demo_question,key='compare_q',height=125)
        presets=st.multiselect('Configurations',list(PRESETS),default=list(PRESETS),key='presets')
        if st.button('Run comparison (uses Gemini API)',type='primary',key='run_comparison'):
            outputs=[]
            for label in presets:
                try:
                    with st.spinner(f'Running {label}...'):
                        case=selected_run(compare_q,PRESETS[label])
                    outputs.append({'case':label,**case})
                except Exception as exc:
                    outputs.append({'case':label,'answer':f'ERROR: {exc}','trace':[],
                                    'input_tokens':0,'output_tokens':0,'elapsed_s':0,
                                    'switches':PRESETS[label].__dict__})
            st.session_state['comparison_results']=outputs
        cases=st.session_state.get('comparison_results',[])
        if cases:
            for case in cases:
                with st.expander(case['case'],expanded=True):
                    st.markdown(case['answer'])
                    st.caption(f"Latency: {case['elapsed_s']}s · Input: {case['input_tokens']} · Output: {case['output_tokens']} · Tool calls: {len(case['trace'])}")
                    st.json(case['trace'],expanded=False)
            rows=[{'case':x['case'],'answer':x['answer'],'latency_s':x['elapsed_s'],
                   'input_tokens':x['input_tokens'],'output_tokens':x['output_tokens'],
                   'tools_called':','.join(t.get('tool','') for t in x['trace'])} for x in cases]
            st.download_button('Export comparison CSV',pd.DataFrame(rows).to_csv(index=False).encode('utf-8'),
                               file_name='banklab_context_comparison.csv',mime='text/csv')
            st.warning('Evaluate all results against independent SQL ground truth, entity scope and source evidence.')
        with st.expander('Assessment rubric'):
            st.markdown('Check calculation accuracy, entity coverage, currency treatment, business-definition validity, '
                        'evidence completeness, unsupported conclusions, latency and tokens. '
                        'Repeat 30–50 synthetic questions before reporting performance metrics.')

# -- 5. DATA PRODUCT MARKETPLACE --------------------------------------------
with tabs[4]:
    st.subheader('5 · Discover governed data products')
    st.markdown('#### Discovery-first, agent-readable product registry')
    st.caption('Server-owned contract registry for Approach C. Synthetic single-product POC; catalog search is not production governance.')
    try:
        for pr in discovery.registry().values():
            with st.expander(pr['name']+' · '+pr['product_id'],expanded=True):
                st.write(pr.get('description',''))
                st.caption('Owner: '+pr.get('owner','Not declared')+' · Trust: '+pr.get('trust','Not declared'))
                st.dataframe(pd.DataFrame([{'operation':o['operation'], 'purpose':o['description'],
                    'permissions':', '.join(o.get('requires',[])) or 'none',
                    'parameters':', '.join(o.get('parameters',[]))} for o in pr['operations']]),
                    use_container_width=True,hide_index=True)
                st.caption('The agent can only discover this contract through the generic discovery API; execution is validated server-side.')
    except Exception as exc:
        st.warning('Discovery registry unavailable: '+type(exc).__name__)
    st.caption('Marketplace-style product catalogue based on the source-defined contract; not a provisioned enterprise marketplace.')
    docs=catalog.yaml_documents()
    product=docs.get('dataproduct.yaml')
    if not product:
        st.warning('Data product contract not found. Set BANKLAB_SOURCE_DIR or add dataproduct.yaml to the project.')
    elif not isinstance(product,dict) or 'parse_error' in product:
        st.error('Data product contract is not readable: '+str(product.get('parse_error','Invalid YAML document')))
    else:
        info=product.get('data_product',{})
        st.markdown(f"### {info.get('name','Unnamed data product')}")
        st.caption('Product ID: '+str(info.get('product_id','Unknown'))+' · Version '+str(info.get('version','Unknown')))
        c1,c2,c3=st.columns(3)
        c1.metric('Domain',info.get('domain','Unknown'))
        c2.metric('Data classification',info.get('classification','Unknown'))
        c3.metric('Owner',info.get('owner','Unknown'))
        st.markdown('#### Discover · Trust · Consume')
        p1,p2,p3=st.columns(3)
        with p1:
            st.markdown('**Discover**')
            st.write('Curated CIB lending and credit-risk data with defined sources, metric definitions, lineage and party IDs.')
            st.caption('Underlying datasets can be inspected in Data Sources & Quality.')
        with p2:
            st.markdown('**Trust**')
            st.write('Inspect metric guardrails, read-only DQ results and declared stewardship before interpreting figures.')
            st.caption('The contract’s quality claims have not been independently attested.')
        with p3:
            st.markdown('**Consume**')
            st.write('Interfaces include SQL, the FIBO semantic ledger and governed agent requests; legal-entity relationships come from PostgreSQL.')
            st.caption('This POC demonstrates access, not end-user provisioning or approval workflows.')
        st.divider()
        left,right=st.columns(2)
        with left:
            st.markdown('**Contract ownership and classification**')
            st.json({key:info.get(key) for key in ('product_id','owner','classification','regulatory_scope')},expanded=False)
            st.markdown('**Declared interfaces**')
            st.json(info.get('interfaces',{}),expanded=False)
            old_graph=(info.get('interfaces',{}) or {}).get('semantic_knowledge_graph',{})
            if old_graph and (old_graph.get('ledger') != settings.fluree_ledger or
                              settings.fluree_ledger == 'bank/fibo'):
                st.warning('Source product contract still declares legacy Fluree instance-graph interface '
                           f'`{old_graph.get("ledger", "unknown")}`. In v4.4 the agent uses PostgreSQL '
                           f'for group relationships and `{settings.fluree_ledger}` for FIBO. '
                           'The source YAML has not been overwritten; reconcile its interface contract before presenting as current.')
        with right:
            st.markdown('**Declared service levels**')
            st.json(info.get('slas',{}),expanded=False)
            st.markdown('**Historical quality claim (not independently verified)**')
            st.json(info.get('quality_attestation',{}),expanded=False)
            st.warning('A YAML claim such as CERTIFIED_PASS is not proof that checks ran today, '
                       'or that the product is independently certified under BCBS 239.')
        st.download_button('Export data product contract (JSON)',
                           data=json.dumps(product,indent=2,default=str).encode('utf-8'),
                           file_name='banklab_data_product_contract.json',mime='application/json')
        st.caption('Synthetic BankLab sources and demonstration contract; not a real bank data-product publication.')
