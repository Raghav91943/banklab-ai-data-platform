"""Clean Stage 2 Gold catalogue, FIBO-first mapping and ontology explorer.

All semantic detail is read from the reviewed v3.1 source model; the interface
never presents legacy PostgreSQL IRI bindings as the ontology model. Read only.
"""
import csv
import io

import pandas as pd
import streamlit as st

from . import redesign_catalog as cat
from . import redesign_ontology_explorer as onto


def _frame(rows):
    return pd.DataFrame(rows or [])


def _present(value, fallback='Not declared in the source definition'):
    return value if value not in ('', None) else fallback


def _csv_export(rows):
    if not rows:
        return ''
    handle=io.StringIO()
    writer=csv.DictWriter(handle,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return handle.getvalue()


def _fact_line(label,value):
    st.markdown('**'+label+':** '+_present(value,'—'))


def _triplet(domain, property_name, range_name):
    c1,c2,c3=st.columns([1.15,1,1.15])
    with c1:
        st.caption('DOMAIN · SUBJECT CLASS')
        st.markdown('**'+onto.short_name(domain)+'**' if domain else '*Not declared*')
    with c2:
        st.caption('PROPERTY')
        st.markdown('**'+property_name+'**')
    with c3:
        st.caption('RANGE · CLASS / DATATYPE')
        st.markdown('**'+onto.short_name(range_name)+'**' if range_name else '*Not declared*')


def _catalogue_view(assets,fields,catalog_ready,error):
    st.subheader('Gold Metadata Catalogue')
    st.write('Discover Gold datasets, understand their business definitions and trace their columns to data-quality rules and upstream lineage.')
    if not catalog_ready:
        st.error('The Gold catalogue could not be loaded: '+error)
        try:
            live=cat.enriched_preview(cat.discover_gold_schema())
        except Exception as exc:
            st.error('Live Gold schema is unavailable: '+str(exc)[:180]);return
        records=[]
        for a in live:
            for f in a['fields']:
                records.append({'Gold dataset':'gold.'+a['object_name'],
                                'Column':f['column_name'],
                                'PostgreSQL type':f['data_type'],
                                'Business name':f['business_name'],
                                'Business definition':f['business_definition']})
        if records:st.dataframe(_frame(records),use_container_width=True,hide_index=True)
        return
    if not assets:
        st.info('No Gold datasets are registered in the catalogue.')
        return
    described=sum(bool(f.get('business_definition')) for f in fields)
    c1,c2,c3=st.columns(3)
    c1.metric('Gold datasets',len(assets))
    c2.metric('Gold columns',len(fields))
    c3.metric('Columns with definitions',described)
    rows=[{'Gold dataset':'gold.'+a['object_name'],
           'Object type':a['object_kind'], 'Business name':a['business_name'],
           'Grain':a['business_grain'],
           'Business definition':a['business_definition']}
          for a in assets]
    st.markdown('#### Dataset catalogue')
    st.dataframe(_frame(rows),use_container_width=True,hide_index=True)
    labels={a['asset_id']:'gold.'+a['object_name'] for a in assets}
    aid=st.selectbox('Inspect a Gold dataset',list(labels),format_func=lambda x:labels[x],key='stage2_asset')
    current=next(a for a in assets if a['asset_id']==aid)
    st.write(current['business_definition'] or 'No business definition supplied.')
    st.caption('Grain: '+_present(current['business_grain'],'Not documented')+
               ' · Classification: '+_present(current['data_classification'],'Not recorded'))
    these=[f for f in fields if f['asset_id']==aid]
    st.markdown('#### Column dictionary')
    st.dataframe(_frame([{'Column':f['column_name'], 'SQL type':f['data_type'],
                         'Business name':f['business_name'], 'Business definition':f['business_definition'],
                         'Semantic role':f['semantic_role'],'Key role':f['key_role']}
                        for f in these]),use_container_width=True,hide_index=True)
    if these:
        ids={f['field_id']:f for f in these}
        selected=st.selectbox('Inspect a column',list(ids),
                format_func=lambda fid:ids[fid]['column_name'],key='stage2_field')
        f=ids[selected]
        st.markdown('**'+(f['business_name'] or f['column_name'])+'**')
        st.write(f['business_definition'] or 'Only technical metadata is available for this field.')
        _fact_line('Data-quality controls',f['dq_rule_refs'])
        _fact_line('Lineage',f['lineage_note'] or current['lineage_note'])
    with st.expander('View actual Gold records'):
        st.caption('Read-only sample from PostgreSQL.')
        if st.checkbox('Load sample records',key='stage2_load_gold_sample'):
            try:
                from .postgres import sample_rows
                st.dataframe(_frame(sample_rows('gold',current['object_name'],limit=8)),
                             use_container_width=True,hide_index=True)
            except Exception as exc:
                st.error('Could not load Gold sample: '+str(exc)[:160])
    try:
        rels=cat.registered_relationships()
        published=[r for r in rels if r.get('governance_status')=='APPROVED']
    except Exception:
        published=[]
    if published:
        st.markdown('#### Governed join paths')
        st.dataframe(_frame(published),use_container_width=True,hide_index=True)
    else:
        st.caption('No governed Gold-to-Gold join path is available in the current catalogue.')


def _display_mapping(row):
    st.markdown('#### '+row['dataset']+' · '+row['column'])
    st.write(row['definition'])
    if row['source']=='METADATA':
        st.caption('Technical metadata · retained in the data catalogue without a financial ontology assertion.')
        return
    st.code(row['iri'],language='text')
    _fact_line('Ontology source', 'FIBO' if row['source']=='FIBO' else 'BankLab')
    _fact_line('Element type',row['element_type'].replace('_',' ').title())
    _triplet(row['domain'],row['term'],row['range'])
    if row['source']=='FIBO':
        st.caption('The domain and range above reflect only declarations confirmed in the pinned FIBO source; '
                   'the intended RDF subject is not substituted for an OWL domain.')
    _fact_line('Mapped RDF subject',row['subject'])
    _fact_line('Mapping mechanism',row['mechanism'].replace('_',' ').lower())
    if row['restriction']:
        _fact_line('Source axioms and restrictions',row['restriction'])
    elif row['source']=='BANKLAB':
        st.caption('No OWL cardinality restriction is declared on this local property.')
    if row['hierarchy']:
        label='FIBO hierarchy evidence' if row['source']=='FIBO' else 'Related FIBO superproperty (not asserted)'
        _fact_line(label,row['hierarchy'])
    if row['related_fibo_iri']:
        _fact_line('Related FIBO concept (not equivalent)',row['related_fibo_iri'])
    st.markdown('**Usage notes**')
    st.write(row['model_note'])
    with st.expander('Data contract and quality requirements'):
        st.write(row['dq_rule'])
        if row['dq_reference']:
            st.caption('Related quality controls: '+row['dq_reference'])
        st.caption('These constraints are separate from OWL domain/range and do not run as OWL validation.')
    if row['fibo_source_url']:
        st.caption('Pinned FIBO RDF source: '+row['fibo_source_url'])


def _mapping_view(assets,fields,catalog_ready):
    st.subheader('Metadata → IRI Mapping')
    st.write('Gold fields are linked to FIBO properties where their semantics fit, and to BankLab properties for domain-specific meanings. Technical lineage keys remain metadata.')
    rows=onto.mapping_rows()
    summary=onto.model_summary()
    m1,m2,m3,m4=st.columns(4)
    m1.metric('Gold fields',summary['gold_fields'])
    m2.metric('FIBO mappings',summary['fibo_mappings'])
    m3.metric('BankLab properties',summary['banklab_mappings'])
    m4.metric('Technical metadata',summary['metadata_only'])
    datasets=sorted({r['dataset'] for r in rows})
    dsel=st.selectbox('Dataset',['All datasets']+datasets,key='stage2_map_dataset')
    ssel=st.selectbox('Ontology source',['All sources','FIBO','BankLab','Technical metadata'],key='stage2_map_source')
    selected=[r for r in rows if (dsel=='All datasets' or r['dataset']==dsel) and
             (ssel=='All sources' or (r['source']=='METADATA' if ssel=='Technical metadata' else r['source']==ssel.upper()))]
    table=[{'Gold dataset':r['dataset'],'Column':r['column'],'Business definition':r['definition'],
            'Ontology source':('Technical metadata' if r['source']=='METADATA' else r['source']),
            'Term':r['term'],'IRI':r['iri'] or '—',
            'Element type':r['element_type'].replace('_',' ').title() if r['source']!='METADATA' else '—',
            'Domain':r['domain'] or '—', 'Range':r['range'] or '—',
            'OWL restrictions / evidence':r['restriction'] or '—'} for r in selected]
    st.dataframe(_frame(table),use_container_width=True,hide_index=True)
    if catalog_ready:
        delta=onto.catalogue_delta(assets,fields)
        if delta['missing'] or delta['extra']:
            st.warning('The live Gold schema differs from this semantic reference. No new mappings have been inferred.')
            if delta['missing']:st.write('Absent from live catalogue:',delta['missing'])
            if delta['extra']:st.write('Additional Gold fields without a mapped definition:',delta['extra'])
    if selected:
        indexed={r['dataset']+' · '+r['column']:r for r in selected}
        choice=st.selectbox('Inspect field mapping',list(indexed),key='stage2_map_field')
        _display_mapping(indexed[choice])
    export=[{'Gold dataset':r['dataset'],'Gold column':r['column'],
             'Business definition':r['definition'], 'Ontology source':r['source'],
             'Element type':r['element_type'], 'Ontology IRI':r['iri'] or '',
             'Domain':r['domain'] or '', 'Range':r['range'] or '', 'RDF subject':r['subject'] or '',
             'Mapping mechanism':r['mechanism'] or ''} for r in rows]
    st.download_button('Export metadata-to-IRI mapping (CSV)',_csv_export(export),
        file_name='banklab_metadata_ontology_mapping.csv',mime='text/csv',
        key='stage2_mapping_export')


def _explorer_view():
    st.subheader('Ontology Explorer')
    st.write('Explore ontology classes and properties, their definitions, hierarchies, domain and range, and the Gold fields they describe.')
    terms=onto.term_rows()
    c1,c2=st.columns(2)
    with c1:
        src=st.selectbox('Ontology',['All ontologies','FIBO','BankLab'],key='stage2_ontology_source')
    with c2:
        kind=st.selectbox('Element type',['All types','Class','Object property','Datatype property'],key='stage2_ontology_kind')
    filtered=[t for t in terms if (src=='All ontologies' or t['source']==src) and
              (kind=='All types' or t['type']==kind)]
    if not filtered:
        st.info('No terms match these filters.');return
    index={t['iri']:t for t in filtered}
    choice=st.selectbox('Ontology term',list(index),
        format_func=lambda iri:index[iri]['source']+' · '+index[iri]['name']+' ('+index[iri]['type']+')',
        key='stage2_term_inspect')
    t=onto.term_details(choice)
    st.markdown('#### '+t['name'])
    st.caption(t['source']+' · '+t['type'])
    st.code(t['iri'],language='text')
    if t['definition']:
        st.write(t['definition'])
    if t['type'] in ('Object property','Datatype property'):
        _triplet(t['domain'],t['name'],t['range'])
        if t['source']=='FIBO':
            st.caption('Only direct domain/range statements supported by the pinned FIBO evidence are shown.')
    if t['superclass']:
        _fact_line('Subclass of',t['superclass'])
    if t.get('hierarchy_evidence'):
        _fact_line('FIBO hierarchy',t['hierarchy_evidence'])
    if t['evidence']:
        _fact_line('FIBO restrictions / range evidence',t['evidence'])
    if t.get('candidate_superproperty'):
        _fact_line('Possible superproperty (not asserted)',t['candidate_superproperty'])
    if t['constraint_note']:
        st.caption(t['constraint_note'])
    if t['structural_axioms']:
        st.markdown('##### OWL / RDFS declarations')
        st.dataframe(_frame(t['structural_axioms']),use_container_width=True,hide_index=True)
    if t['linked_gold_fields']:
        st.markdown('##### Referenced by Gold metadata')
        st.dataframe(_frame(t['linked_gold_fields']),use_container_width=True,hide_index=True)
    if t['not_asserted'] or t['excluded']:
        with st.expander('Other modelling considerations'):
            if t['not_asserted']:
                st.markdown('**Not asserted as ontology facts**')
                st.dataframe(_frame(t['not_asserted']),use_container_width=True,hide_index=True)
            if t['excluded']:
                st.markdown('**Excluded assertions**')
                st.dataframe(_frame(t['excluded']),use_container_width=True,hide_index=True)
    if t['source_url']:
        st.caption('Pinned FIBO source: '+t['source_url'])
    st.caption('This explorer displays source ontology definitions. It does not imply they are loaded or inferred in Fluree.')


def render():
    st.header('Metadata & Ontology')
    st.write('Understand which Gold data is available and how its meaning connects to a financial ontology. Bronze and Silver remain the lineage and data-quality evidence.')
    metatab,ontotab=st.tabs(['2A · Gold Metadata Catalogue','2B · Metadata ↔ Ontology IRI Mapping'])
    try:
        registered=cat.registered_catalog()
        assets=[a for a in registered['assets'] if a.get('active',True)]
        fields=[f for f in registered['fields'] if f.get('active',True)]
        ready=True;error=''
    except Exception as exc:
        ready=False;assets=[];fields=[];error=f'{type(exc).__name__}: {str(exc)[:180]}'
    with metatab:
        _catalogue_view(assets,fields,ready,error)
    with ontotab:
        st.caption('Financial Industry Business Ontology (FIBO) + BankLab local extensions. '
                   'The semantic reference is read-only and does not change PostgreSQL or Fluree.')
        first,second=st.tabs(['1 · Metadata → IRI Mapping','2 · Ontology Explorer'])
        try:
            with first:_mapping_view(assets,fields,ready)
            with second:_explorer_view()
        except (ValueError,KeyError,OSError) as exc:
            st.error('Ontology reference could not be loaded: '+str(exc)[:240])
