"""Stage 3 read-only measure ontology and governed measure registry UI."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from . import redesign_stage3_measures as measures


def _small_iri(iri):
    return iri.rsplit('/',1)[-1]


def ontology_table(registry):
    """Pure, source-derived ontology rows for the Stage 3 table and inspector."""
    taxonomy = registry['taxonomy']
    ns = registry['ontology_namespace']
    root_iri = taxonomy['root_class_iri']
    exposure_iri = taxonomy['exposure_class_iri']
    rows = [{
        'Class': 'Exposure', 'Parent': 'GovernedMeasureConcept',
        'Relationship': 'rdfs:subClassOf', 'Classification': 'Business concept', 'Class IRI': exposure_iri,
        'Parent IRI': root_iri, 'Measure': '—', 'Measure IRI': '',
        'Definition': 'Parent business concept for specialised exposure measures. Not itself a governed measure.',
    }]
    for m in registry['measures']:
        parent_iri = m['parent_class_iri']
        rows.append({
            'Class': m['name'],
            'Parent': 'Exposure' if parent_iri == exposure_iri else 'GovernedMeasureConcept',
            'Relationship': 'rdfs:subClassOf',
            'Classification': 'Exposure measure' if parent_iri == exposure_iri else 'Independent measure',
            'Class IRI': m['concept_class_iri'], 'Parent IRI': parent_iri,
            'Measure': m['measure_id'], 'Measure IRI': m['measure_iri'],
            'Definition': m['business_definition'],
        })
    if len(rows) != len(registry['measures'])+1 or len({r['Class IRI'] for r in rows}) != len(rows):
        raise ValueError('Duplicate/missing measure ontology class')
    return rows


def ontology_hierarchy_html(registry):
    """Dependency-free, escaped HTML hierarchy (no Graphviz install required)."""
    from html import escape

    exposure = registry['taxonomy']['exposure_class_iri']
    records = registry['measures']
    exposure_measures = [m for m in records if m['parent_class_iri'] == exposure]
    independent = [m for m in records if m['parent_class_iri'] == registry['taxonomy']['root_class_iri']]
    if len(exposure_measures)+len(independent)!=len(records):
        raise ValueError('Unrecognised measure classification')

    def card(m, extra_class=''):
        label = escape(m['name'])
        mid = escape(m['measure_id'])
        iri = escape(m['concept_class_iri'], quote=True)
        return ('<div class="bl-ont-card '+extra_class+'" title="'+iri+'">'
                '<span class="bl-ont-id">'+mid+'</span>'
                '<span class="bl-ont-label">'+label+'</span></div>')

    children = ''.join('<div class="bl-ont-child">'+card(m)+'</div>' for m in exposure_measures)
    other = ''.join(card(m,'bl-ont-independent') for m in independent)
    return """<style>
    .bl-ont-chart {font-family: inherit; color:inherit; width:100%; padding: 10px 3px 6px;}
    .bl-ont-parent {width: min(320px, 75%); margin: 0 auto; border: 1px solid var(--primary-color, #5478ad);
      background: var(--secondary-background-color, #eff3f8); border-radius: 12px; text-align: center; padding: 14px 10px;}
    .bl-ont-parent strong {display:block; font-size: 1rem;}
    .bl-ont-subtitle {display:block; font-size:.77rem; opacity:.76; padding-top:4px;}
    .bl-ont-stem {height: 22px; width:0; border-left: 2px solid #8e9baa; margin:0 auto;}
    .bl-ont-children {display:grid; grid-template-columns:repeat(auto-fit,minmax(155px,1fr)); gap:12px;
      border-top:2px solid #8e9baa; padding-top:18px; margin:0 8%;}
    .bl-ont-child {position:relative; min-width:0;}
    .bl-ont-child:before {content:'';position:absolute;top:-18px;left:50%;height:18px;border-left:2px solid #8e9baa;}
    .bl-ont-card {border:1px solid #9aa9b8; border-radius:11px; padding:13px 10px; min-height:75px;
      background: var(--secondary-background-color, #f2f4f7); text-align:center; display:flex;
      flex-direction:column; align-items:center; justify-content:center; gap:5px; overflow-wrap:anywhere;}
    .bl-ont-id {font-size:.7rem; letter-spacing:.08em; opacity:.7;}
    .bl-ont-label {font-size:.9rem; font-weight:600; line-height:1.35;}
    .bl-ont-independent-label {margin:26px 0 10px; font-size:.81rem; opacity:.74; text-align:left;}
    .bl-ont-independent-row {display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px;}
    .bl-ont-independent {border-style:dashed;}
    @media(max-width:580px) {
      .bl-ont-children {gap:6px;margin:0 2%;}
      .bl-ont-card {padding:10px 5px;min-height:94px;}
      .bl-ont-label {font-size:.75rem;}
    }
    </style><div class="bl-ont-chart" aria-label="Measure ontology: Exposure has three subclasses; Facility Count and Average Facility Margin are independent measure concepts">
       <div class="bl-ont-parent"><strong>Exposure</strong><span class="bl-ont-subtitle">Parent OWL class · not a measure</span></div>
       <div class="bl-ont-stem"></div>
       <div class="bl-ont-children">""" + children + """</div>
       <div class="bl-ont-independent-label">Independent measures · subclasses of GovernedMeasureConcept</div>
       <div class="bl-ont-independent-row">""" + other + """</div>
    </div>"""


def _taxonomy(registry):
    st.subheader('Measure Ontology')
    st.write('Exposure groups three specialised measure classes. Facility Count and Average Facility Margin '
             'are independent. Subclass relationships describe classification, not calculation dependency.')
    st.markdown(ontology_hierarchy_html(registry), unsafe_allow_html=True)
    st.caption('The hierarchy represents declared ontology relationships prepared for Stage 4; '
               'it does not show a live Fluree inference.')

    st.markdown('#### Ontology details')
    records = ontology_table(registry)
    st.dataframe(pd.DataFrame([{'Ontology class': x['Class'], 'Parent class': x['Parent'],
                               'Classification': x['Classification'], 'Class IRI': x['Class IRI'],
                               'Linked measure': x['Measure']} for x in records]),
                 hide_index=True, width='stretch')

    selected = st.selectbox('Inspect ontology class', range(len(records)),
                            format_func=lambda i: records[i]['Class'], key='stage3_ontology_selected')
    item = records[selected]
    st.markdown('**'+item['Class']+'**')
    st.write(item['Definition'])
    st.markdown('**Class IRI**')
    st.code(item['Class IRI'], language='text')
    st.markdown('**Parent class · `rdfs:subClassOf`**')
    st.code(item['Parent IRI'], language='text')
    if item['Measure IRI']:
        st.markdown('**Linked governed measure IRI**')
        st.code(item['Measure IRI'], language='text')
    else:
        st.caption('Exposure is a taxonomy class, not an additional governed measure.')

def _registry(registry):
    st.subheader('Governed Measure Registry')
    st.write('Five precise measures with their own IRIs, calculation logic and traceable Gold inputs. '
             'The formula references the exact semantic IRI, not an arbitrary SQL column.')
    records=measures.measure_table(registry)
    search = st.text_input('Search governed measures', placeholder='Name, IRI, ID or calculation',
                           key='stage3_registry_search')
    query = search.strip().casefold()
    filtered = [m for m in records if not query or query in ' '.join((
        m['measure_id'], m['name'], m['measure_iri'], m['formula'])).casefold()]
    st.dataframe(pd.DataFrame([{'ID': m['measure_id'], 'Measure': m['name'],
             'Classification': 'Exposure' if m['parent_class_iri'] == registry['taxonomy']['exposure_class_iri'] else 'Independent',
             'Calculation': m['formula'], 'Unit': m['unit'], 'Measure IRI': m['measure_iri']}
             for m in filtered]), hide_index=True, width='stretch')
    if not filtered:
        st.info('No measures match the search. Clear the search to inspect a measure.')
        return
    selected = st.selectbox('Inspect a governed measure', range(len(filtered)),
                format_func=lambda i: filtered[i]['measure_id']+' · '+filtered[i]['name'],
                key='stage3_measure_selected')
    m = filtered[selected]
    st.markdown('#### '+m['name'])
    st.write(m['business_definition'])
    st.markdown('**Measure IRI**')
    st.code(m['measure_iri'],language='text')
    st.markdown('**Ontology class IRI**')
    st.code(m['class_iri'],language='text')
    st.markdown('**Governed definition IRI**')
    st.code(m['definition_iri'],language='text')
    st.markdown('**Calculation**')
    st.code(m['formula'],language='text')
    if m['dependent_measure_iris']:
        st.markdown('**Underlying measures (resolved by exact IRIs)**')
        for iri in m['dependent_measure_iris']:
            other=next(x for x in records if x['measure_iri']==iri)
            st.write(other['measure_id']+' · '+other['name'])
            st.code(iri,language='text')
        st.caption('Dependencies must be evaluated over the same batch, reporting date, currency and facility population.')
    if m['gold_inputs']:
        st.markdown('**Underlying Gold fields**')
        st.dataframe(pd.DataFrame([{'Gold dataset':x['gold_dataset'],'Field':x['gold_column'],
                            'Exact Stage 2 ontology IRI':x['ontology_iri']} for x in m['gold_inputs']]),
                     hide_index=True,width='stretch')
    x,y,z=st.columns(3)
    x.caption('Owner role · '+m['owner_role'])
    y.caption('Version · '+m['version'])
    z.caption('Effective from · '+m['effective_from'])
    with st.expander('Structured calculation and source contract'):
        st.json({'formula':m['formula_tree'],'batch_and_snapshot':registry['calculation_scope']['required_context'],
                 'population_grain':registry['calculation_scope']['reporting_grain'],
                 'duplicate_rule':registry['calculation_scope']['duplicate_policy'],
                 'null_rule':registry['calculation_scope']['null_policy']})
    st.divider()
    st.markdown('#### Calculate from Gold (read-only)')
    st.caption('Explicit demonstration only. Uses the entire selected, validated Gold reporting snapshot; '
               'does not create an approved agent calculation or modify data.')
    try:
        from . import redesign_explorer as explorer
        batches=explorer.list_batches()
        if not batches:
            st.info('No published medallion batches available for this calculation preview.')
            return
        opts={str(x['batch_id']):x for x in batches}
        batch=st.selectbox('Reporting batch',list(opts),key='stage3_batch')
        snap=opts[batch]['source_snapshot_date']
        st.caption('Snapshot date: '+str(snap))
        if st.button('Calculate five measures',key='stage3_calculate'):
            result=measures.evaluate_live(batch,str(snap),registry)
            st.dataframe(pd.DataFrame([{'Measure':x['name'], 'Result':x['value'], 'Unit':x['unit'],
                              'Gold rows':x['row_count']} for x in result]),width='stretch',hide_index=True)
            st.caption('All figures are based on the same batch and snapshot; counts are distinct, and '
                       'null margins are excluded from the average.')
    except Exception as exc:
        st.error('Read-only Gold calculation unavailable: '+type(exc).__name__+': '+str(exc)[:220])


def render():
    st.header('Business Measures & Semantics')
    st.write('The Measure Ontology classifies business concepts; the Governed Measure Registry provides '
             'one precise calculation and one persistent IRI per measure. These linked layers prepare '
             'BankLab for Stage 4 knowledge-graph reasoning.')
    try:
        registry=measures.load_registry()
        summary=measures.measure_table(registry)
    except Exception as exc:
        st.error('Measure registry could not be validated: '+str(exc)[:240]);return
    m1,m2,m3=st.columns(3)
    m1.metric('Governed measures',len(summary))
    m2.metric('Exposure subclasses',sum(x['parent_class_iri']==registry['taxonomy']['exposure_class_iri'] for x in summary))
    m3.metric('Independent measures',sum(x['parent_class_iri']==registry['taxonomy']['root_class_iri'] for x in summary))
    a,b=st.tabs(['3A · Measure Ontology','3B · Governed Measure Registry'])
    with a:_taxonomy(registry)
    with b:_registry(registry)
