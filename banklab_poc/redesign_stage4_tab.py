"""Stage 4: one live Fluree graph explorer plus optional discovery/reasoning tests.

All graph drawings come from read-only Fluree queries, NOT local generated
fixtures or hand-crafted illustrative diagrams. No buttons write to databases.
"""
from __future__ import annotations

import os

from .redesign_stage4_fluree import FlureeV4, FlureeNotReady, LEDGER, reasoning_experiment, semantic_discovery
from .redesign_stage4_execution import build_governed_plan, PlanRejected
from .redesign_stage4_owl_lab import OwlProofClient, verify_owl_inverse
from .redesign_stage4_live_graph import (
    live_graph_scan, search_nodes, node_index, category, display_label,
    choose_graph, category_graph, echarts_spec, graphviz_dot, inspection_rows,
    exact_iri_neighbours, MAX_VISIBLE_NODES, MAX_VISIBLE_EDGES,
    display_triples, is_technical_resource,
)
from .redesign_stage4_interactive_graph import interactive_html
from . import redesign_stage3_measures as s3


def _render_graph(st, graph, index, triples=None, ledger=LEDGER):
    if not graph['nodes']:
        st.info('No RDF resource is available in this view. Search for a different node.')
        return None
    # The standard Streamlit Python API does not provide selectable graph
    # nodes on older releases. Render our dependency-free SVG viewer inside a
    # sandboxed iframe; its nodes, links and inspector are LIVE Fluree facts.
    # Older chart fallbacks remain for isolated tests and minimal installations.
    if triples is not None:
        try:
            import streamlit.components.v1 as components
        except ImportError:
            components = None
        if components is not None:
            components.html(interactive_html(graph, index, triples, ledger),
                            height=760, scrolling=False)
            st.caption('Interactive, read-only SVG view. Click nodes to inspect live asserted RDF facts; '
                       'drag, zoom and search inside the graph. To fetch a different subgraph, '
                       'use the Streamlit search and relationship depth controls above.')
            return None
    if hasattr(st,'echarts_chart'):
        event=st.echarts_chart(
            echarts_spec(graph,index),height=560,key='stage4_live_echarts',
            on_select='rerun')
        try:
            for group in event.selection.selected:
                if group.get('data_type') not in ('node','main'):
                    continue
                for i in group.get('data_indices',[]):
                    if isinstance(i,int) and 0<=i<len(graph['nodes']):
                        return graph['nodes'][i]
        except (AttributeError, KeyError, TypeError):
            pass
    else:
        # `alt` was added to st.graphviz_chart after the Streamlit version
        # installed in BankLab; avoid unsupported keyword arguments.
        st.graphviz_chart(graphviz_dot(graph,index),width='stretch')
        st.caption('This Streamlit version uses the Graphviz fallback. Search and select a node above to inspect it. '
                   'A newer Streamlit version also supports draggable, zoomable node selection.')
    return None


def _render_discovery(st, client):
    st.write('**Question:** Which governed Gold data supports an exposure measure?')
    st.caption('Fluree discovers the bindings. Python checks them against the live catalogue and builds a read-only plan.')
    if st.button('Discover Exposure measures',key='stage4_discover'):
        try:
            discovered=semantic_discovery(client)
            summary=[]
            for m in discovered['discovered_measures']:
                summary.append({'Measure':m['measure_iri'].rsplit('/',1)[-1],
                                'Gold attributes':', '.join(x['gold_column'] for x in m['discovered_gold_fields']) or 'Depends on other measures',
                                'Measure dependencies':len(m['dependent_measure_iris']),
                                'Approved for agent execution':m['authorized_for_agent_execution']})
            st.dataframe(summary,hide_index=True,width='stretch')
            st.caption('Discovery only. No agent or group-level execution is approved.')
        except (FlureeNotReady,OSError,ValueError,KeyError) as exc:
            st.error('Discovery could not be validated: '+str(exc))

    registry=s3.load_registry()
    exposure=[m for m in registry['measures'] if m['parent_class_iri']==registry['taxonomy']['exposure_class_iri']]
    choices={m['name']:m['measure_iri'] for m in exposure}
    selected=st.selectbox('Measure to plan',list(choices),key='stage4_plan_measure')
    batch=st.text_input('Reporting batch',value='banklab-v2-medallion-2026-09-30',key='stage4_plan_batch')
    date=st.text_input('As-of date',value='2026-09-30',key='stage4_plan_date')
    if st.button('Discover and validate a Gold query plan',key='stage4_build_plan'):
        try:
            plan=build_governed_plan(client,choices[selected],batch,date)
            st.success('Live Fluree bindings validated against the Gold catalogue.')
            st.code(plan['read_only_sql_template'],language='sql')
            st.json(plan)
            st.warning('Plan only: no SQL was executed, and group ownership remains unverified.')
        except (FlureeNotReady,PlanRejected,OSError,ValueError,KeyError) as exc:
            st.error('Plan unavailable: '+str(exc))


def _render_reasoning(st, client, base):
    st.write('**Question:** What additional facts does Fluree infer when reasoning is enabled?')
    if st.button('Compare reasoning OFF / RDFS / OWL2RL',key='stage4_reasoning'):
        try:
            result=reasoning_experiment(client)
            cols=st.columns(3)
            cols[0].metric('OFF',len(result['mode_off']))
            cols[1].metric('RDFS',len(result['mode_rdfs']))
            cols[2].metric('OWL2RL',len(result['mode_owl2rl']))
            if result['validated_three_exposure_inferences'] and result['validated_facility_snapshot_inference']:
                st.success('Live subclass inference validated.')
            else:
                st.warning('Reasoning test incomplete; do not claim an inference pass.')
            st.dataframe(result['evidence'],width='stretch',hide_index=True)
            st.caption('Supporting evidence reconstructed from asserted axioms; not a native Fluree proof tree.')
        except (FlureeNotReady,OSError,ValueError,KeyError) as exc:
            st.error('Reasoning test unavailable: '+str(exc))
    if st.button('Check OWL inverse-property inference',key='stage4_owl_inverse'):
        try:
            result=verify_owl_inverse(OwlProofClient(base))
            if result['validated_owl_specific_inference']:
                st.success('OWL2RL inferred a reverse metadata relationship that neither OFF nor RDFS returned.')
            else:
                st.warning('OWL-specific inference has not been verified.')
            st.json(result)
        except (FlureeNotReady,OSError,ValueError,KeyError) as exc:
            st.error('OWL experiment unavailable: '+str(exc))
    st.caption('The OWL-specific test uses its separate synthetic proof ledger, not real corporate ownership.')


def render():
    import streamlit as st

    st.header('Fluree · Live Knowledge Graph')
    st.write('**Explore the actual graph inside Fluree.** Search for a business term, click a node, zoom or drag to follow stored links between ontology concepts, measures and Gold metadata.')
    st.caption('Fluree provides meaning and discovery. Financial amounts stay in PostgreSQL Gold. '
               'These sandbox graphs contain no verified group ownership.')

    base=os.getenv('BANKLAB_STAGE4_FLUREE_URL','http://127.0.0.1:8090')
    try:
        client=FlureeV4(base)
    except ValueError as exc:
        st.error(str(exc));return

    top=st.columns([3,2])
    top[0].caption('Live source: '+base+' · '+LEDGER)
    if top[1].button('Load / refresh graph from Fluree',key='stage4_load_graph'):
        try:
            with st.spinner('Reading asserted RDF triples from Fluree…'):
                st.session_state['stage4_live_snapshot']=live_graph_scan(client)
            st.session_state['stage4_graph_base']=base
        except (FlureeNotReady,OSError,ValueError) as exc:
            st.session_state.pop('stage4_live_snapshot',None)
            st.error('Live graph could not be loaded: '+str(exc))

    snapshot=st.session_state.get('stage4_live_snapshot')
    if snapshot and st.session_state.get('stage4_graph_base')!=base:
        snapshot=None
    if not snapshot:
        st.info('Select **Load / refresh graph from Fluree** to see the real ledger. '
                'The display never substitutes an illustration or locally prepared JSON-LD file.')
    else:
        triples=snapshot['triples']
        index=node_index(triples)
        c1,c2,c3=st.columns(3)
        c1.metric('Asserted triples read',snapshot['triple_count'])
        c2.metric('Named RDF resources read',len(index['nodes']))
        c3.metric('Ledger',snapshot.get('ledger',LEDGER).split(':')[0])
        if snapshot['truncated']:
            st.warning('The live scan reached its 3,000-triple safety limit. Search covers only those triples; '
                       'use Exact IRI lookup below to inspect a resource outside the preview.')
        else:
            st.caption('The bounded scan reached the end of the ledger at the time of refresh. '
                       'Reasoning is OFF in this graph: edges are stored, not inferred.')

        st.subheader('Search & Explore')
        show_technical = st.checkbox('Show technical nodes', value=False,
                                     key='stage4_show_technical_nodes')
        st.caption('Technical view · Includes standard OWL/RDF/RDFS/XSD vocabulary nodes.'
                   if show_technical else
                   'Business view · Hides technical ontology vocabulary nodes, while retaining domain concepts and stored semantic relationships. Raw RDF remains available below.')
        visible_nodes = {iri for iri in index['nodes']
                         if show_technical or not is_technical_resource(iri)}
        visual_triples = display_triples(triples, show_technical)
        mode = st.radio('Explore by', ['Individual', 'Category'], horizontal=True,
                        key='stage4_graph_mode')
        selected_iri = None
        scope = None
        if mode == 'Individual':
            found, total = search_nodes(triples, include_blank=False, max_results=3000,
                                        show_technical=show_technical)
            if not found:
                st.info('No named RDF resources found in this live scan.')
            else:
                default = next((i for i, iri in enumerate(found)
                                if iri.endswith('/committed-exposure-gbp')), 0)
                selected_iri = st.selectbox(
                    'Choose a resource', found, index=default,
                    format_func=lambda iri: display_label(iri, index) + ' · ' + category(iri),
                    key='stage4_graph_individual_' + ('technical' if show_technical else 'business'))
                hops = st.radio('Show relationships', [1, 2], horizontal=True,
                                format_func=lambda n: str(n) + (' hop' if n == 1 else ' hops'),
                                key='stage4_graph_hops')
        else:
            scopes = [name for name in ('Gold metadata', 'Measures', 'BankLab ontology',
                       'FIBO', 'Synthetic example', 'Other ontology', 'All')
                      if name == 'All' or any(category(iri) == name for iri in visible_nodes)]
            scope = st.selectbox('Choose a category', scopes,
                                 key='stage4_graph_category_' + ('technical' if show_technical else 'business'))
            st.caption('Shows all matching resources and their stored relationships, '
                       'subject to the visible graph limits.')
        if selected_iri or scope:
            if mode == 'Individual':
                graph = choose_graph(triples, selected_iri, hops=hops,
                                     max_nodes=MAX_VISIBLE_NODES, max_edges=MAX_VISIBLE_EDGES,
                                     show_technical=show_technical)
            else:
                graph = category_graph(triples, scope, show_technical=show_technical)
            st.subheader('Actual Fluree relationships')
            _render_graph(st, graph, index, triples=visual_triples,
                          ledger=snapshot.get('ledger', LEDGER))
            if mode == 'Category':
                st.caption(f"{graph['scope_resources_shown']} of {graph['scope_resources_found']} "
                           f"{scope} resources shown; {len(graph['edges'])} stored RDF relationships displayed.")
            else:
                st.caption(f"{len(graph['nodes'])} resources and {len(graph['edges'])} "
                           'stored RDF relationships displayed around the selected resource.')
            if graph['is_subset']:
                st.info('This is a bounded graph view. Some connections or resources '
                        'may be omitted to keep the visualisation readable.')
            st.caption('Click a node to view its meaning and connections in the right-hand panel. '
                       'Drag the graph to pan and use the Reset view control to fit the nodes.')

        with st.expander('Advanced details · Exact IRI and RDF triples'):
            st.caption('Technical inspection uses the unfiltered live snapshot, regardless of the display toggle. Everyday exploration uses the dropdowns above.')
            exact = st.text_input('Full RDF resource IRI',
                                  value='https://banklab.example/measure/committed-exposure-gbp',
                                  key='stage4_exact_iri')
            if st.button('Find exact IRI', key='stage4_find_exact'):
                try:
                    matching = exact_iri_neighbours(client, exact.strip())
                    if matching:
                        st.dataframe(inspection_rows(matching, exact.strip()),
                                     hide_index=True, width='stretch')
                    else:
                        st.info('No stored RDF facts found for this IRI.')
                except (FlureeNotReady, OSError, ValueError) as exc:
                    st.error('IRI lookup failed: ' + str(exc))
            if st.checkbox('Show raw Fluree triples', value=False, key='stage4_show_raw'):
                st.dataframe([{'Subject': t['subject'], 'Predicate': t['predicate'],
                               'Object': t['object'],
                               'Kind': 'Resource' if t['object_is_node'] else 'Literal'}
                              for t in triples[:500]], hide_index=True, width='stretch')
                st.caption('First 500 returned asserted triples; no inferred facts are mixed in.')

    st.divider()
    with st.expander('Find the Right Data · Fluree-led discovery'):
        _render_discovery(st,client)
    with st.expander('Reasoning in Action · RDFS and OWL'):
        _render_reasoning(st,client,base)
    st.caption('These operator-led tests do not authorise the Gemini agent or corporate group traversal. '
               'The existing bank/cib ledger and PostgreSQL remain unchanged by this page.')
