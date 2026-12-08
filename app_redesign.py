"""BankLab redesign — Medallion, FIBO-first metadata and governed measures.

Stages 1–4 and Stage 5A/B read-only governed agent routing are available.
Baseline BankLab v4.5.1 remains unchanged; no agent financial execution is authorised.
"""
from datetime import date, datetime
from decimal import Decimal

import pandas as pd
import streamlit as st

from banklab_poc.redesign_medallion import DQ_RULES
from banklab_poc import redesign_explorer as explorer

st.set_page_config(page_title='BankLab — Semantic Discovery Redesign', page_icon='🏦', layout='wide')
st.title('BankLab · Dynamic Semantic Discovery')
st.caption('Medallion, metadata, governed measures and Fluree semantic discovery. The existing BankLab v4.5.1 app remains unchanged.')

names = ['1 · Medallion & Data Quality', '2 · Metadata & FIBO Mapping',
         '3 · Business Measures & Semantics', '4 · Fluree — Ontology & Reasoning',
         '5 · Data Products & Contracts', '6 · Dynamic AI Agent']
tabs = st.tabs(names)


def as_view(rows):
    """Display-compatible dataframe; retain real source values, no fabricated records."""
    frame = pd.DataFrame(rows)
    for column in frame.columns:
        frame[column] = frame[column].map(
            lambda v: str(v) if isinstance(v, (Decimal, date, datetime)) else v
        )
    return frame


def as_json_value(value):
    if isinstance(value, (Decimal, date, datetime)):
        return str(value)
    if isinstance(value, dict):
        return {k: as_json_value(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [as_json_value(v) for v in value]
    return value


with tabs[0]:
    st.header('Medallion & Data Quality')
    st.info('**What:** Bronze stores the received raw records, Silver applies quality controls and publishes validated records, '
            'and Gold makes those records business-ready.  '
            '**Why:** A consumer should be able to see exactly what was fixed or rejected, not just a green DQ score.  '
            '**How BankLab uses it:** Inspect all three layers below, then trace the SAME source record across them.')
    st.warning('**Demonstration provenance:** Our Bronze layer replays existing synthetic Silver facility records '
               'and deliberately injects known faults. It is not original upstream source ingestion. '
               'All three data views read the separate BankLab v2 demonstration objects in PostgreSQL.')

    s1, s2, s3 = st.columns(3)
    with s1:
        st.markdown('### 🥉 Bronze · Raw')
        st.caption('Received as-is: good records, duplicates, bad currencies and invalid references all remain visible.')
    with s2:
        st.markdown('### 🥈 Silver · Validated')
        st.caption('Accepted or safely corrected records; invalid rows have explicit rejection evidence.')
    with s3:
        st.markdown('### 🥇 Gold · Business-ready')
        st.caption('Curated facility-level data enriched with borrower details and GBP values, plus aggregates.')

    st.divider()
    st.subheader('Live data across the three layers')
    st.caption('All tables below come from PostgreSQL, not examples. They become available after the '
               'explicit `python -m banklab_poc.redesign_medallion --apply` step.')
    if st.button('↻ Refresh PostgreSQL evidence', key='stage1_refresh'):
        st.rerun()

    try:
        batches = explorer.list_batches()
        if not batches:
            st.warning('No Stage 1 batch has been published. Run the preview, then `--apply` in Terminal. '
                       'Until then there are no Bronze/Silver/Gold demo records to display.')
            st.code('python -m banklab_poc.redesign_medallion\n'
                    'python -m banklab_poc.redesign_medallion --apply', language='bash')
        else:
            batch_lookup = {str(b['batch_id']): b for b in batches}
            batch_id = st.selectbox('Data batch / reporting snapshot', list(batch_lookup), key='stage1_batch')
            batch = batch_lookup[batch_id]
            bronze_rows = explorer.layer_rows('bronze', batch_id)
            silver_rows = explorer.layer_rows('silver', batch_id)
            gold_rows = explorer.layer_rows('gold', batch_id)
            gold_n = explorer.gold_count(batch_id)
            outcomes = explorer.dq_outcomes(batch_id)
            gold_summary = explorer.gold_currency_summary(batch_id)

            c1,c2,c3,c4,c5,c6 = st.columns(6)
            c1.metric('🥉 Bronze records', batch['bronze_count'])
            c2.metric('🥈 Silver records', batch['silver_count'])
            c3.metric('🥇 Gold facilities', gold_n)
            c4.metric('Corrections', batch['corrected_count'])
            c5.metric('Duplicates excluded', batch['excluded_duplicate_count'])
            c6.metric('Quarantined', batch['quarantined_count'])

            reconciled = (batch['bronze_count'] == batch['silver_count'] +
                          batch['excluded_duplicate_count'] + batch['quarantined_count'])
            gold_matches = (gold_n == batch['silver_count'])
            if reconciled and gold_matches:
                st.success('Reconciled: Bronze = Silver + duplicates excluded + quarantined; '
                           'Gold detailed facilities = Silver accepted records.')
            else:
                st.error('Reconciliation failed. Do not use this batch for business decisions.')

            st.markdown('#### Three layers — actual data at a glance')
            st.caption('These previews show records from the SAME selected PostgreSQL batch, '
                       'not separate sample datasets. Open the sub-tabs below to inspect every displayed record.')
            preview_bronze, preview_silver, preview_gold = st.columns(3)
            with preview_bronze:
                st.markdown('**🥉 Bronze — received**')
                b = as_view(bronze_rows)
                cols = ['source_record_id', 'facility_id', 'currency', 'commitment_amount', 'dq_outcome']
                st.dataframe(b[[c for c in cols if c in b]].head(6), hide_index=True, use_container_width=True)
            with preview_silver:
                st.markdown('**🥈 Silver — accepted**')
                s = as_view(silver_rows)
                cols = ['source_record_id', 'facility_id', 'currency', 'commitment_amount', 'corrected']
                st.dataframe(s[[c for c in cols if c in s]].head(6), hide_index=True, use_container_width=True)
            with preview_gold:
                st.markdown('**🥇 Gold — enriched**')
                g = as_view(gold_rows)
                cols = ['source_record_id', 'facility_id', 'borrower_name', 'commitment_gbp']
                st.dataframe(g[[c for c in cols if c in g]].head(6), hide_index=True, use_container_width=True)

            view_tabs = st.tabs(['🥉 Bronze — Actual raw records', '🥈 Silver — Actual validated records',
                                '🥇 Gold — Actual curated data', '🔎 Follow one record', '🛡️ DQ rules & outcomes'])

            with view_tabs[0]:
                st.markdown('#### Bronze: all available raw records in this batch')
                st.write('These rows deliberately contain errors. No data is cleaned or removed in Bronze.')
                issues_only = st.checkbox('Show only deliberately defective Bronze rows', value=False, key='bronze_issues_only')
                frame = as_view(bronze_rows)
                if issues_only and not frame.empty:
                    frame = frame[frame['injected_issue'].notna()]
                st.dataframe(frame, use_container_width=True, hide_index=True)
                st.caption('`injected_issue` identifies the deliberately inserted error; `dq_outcome` and `dq_rule_ids` '
                           'show the subsequent Silver processing decision. All original Bronze values are retained.')
                if len(bronze_rows) < batch['bronze_count']:
                    st.warning('Table view limited to the first %s rows. Batch count reflects all rows.' % explorer.MAX_DISPLAY_ROWS)

            with view_tabs[1]:
                st.markdown('#### Silver: all accepted and corrected facility records')
                st.write('A corrected record keeps its original source_record_id. Quarantined and duplicate-excluded records '
                         'do **not** enter Silver; their reasons remain in the DQ audit.')
                corrected_only = st.checkbox('Show corrected Silver records only', value=False, key='silver_corrected_only')
                frame = as_view(silver_rows)
                if corrected_only and not frame.empty:
                    frame = frame[frame['corrected'] == True]  # noqa: E712
                st.dataframe(frame, use_container_width=True, hide_index=True)
                st.caption('Compare `bronze_currency` with `currency`. The DQ01 correction from lower-case '
                           'to standard ISO casing is clearly visible.')
                if len(silver_rows) < batch['silver_count']:
                    st.warning('Table view limited to the first %s rows.' % explorer.MAX_DISPLAY_ROWS)

            with view_tabs[2]:
                st.markdown('#### Gold: business-ready facility dataset')
                st.write('Gold preserves facility-level detail and adds borrower attributes and GBP-translated measures. '
                         'It is not just an aggregation.')
                st.dataframe(as_view(gold_rows), use_container_width=True, hide_index=True)
                if len(gold_rows) < gold_n:
                    st.warning('Detailed view limited to the first %s rows.' % explorer.MAX_DISPLAY_ROWS)
                st.markdown('#### Gold: exposure aggregated by currency')
                st.dataframe(as_view(gold_summary), use_container_width=True, hide_index=True)
                if gold_summary:
                    frame = as_view(gold_summary).copy()
                    frame['total_commitment_gbp'] = pd.to_numeric(frame['total_commitment_gbp'], errors='coerce')
                    st.bar_chart(frame.set_index('currency')['total_commitment_gbp'])
                st.caption('The chart compares GBP-converted commitments. Original-currency sums '
                           'should never be compared or added without conversion.')

            with view_tabs[3]:
                st.markdown('#### Record lineage: Bronze → Silver → Gold')
                st.write('Choose any Bronze source record, including an invalid one, and inspect its exact path.')
                row_lookup = {str(r['source_record_id']): r for r in outcomes}
                options = list(row_lookup)
                if options:
                    default_issue = next((x for x in options if row_lookup[x].get('injected_issue')), options[0])
                    choice = st.selectbox('Source record ID', options,
                                          index=options.index(default_issue), key='stage1_trace_record',
                                          format_func=lambda x: '%s · %s · %s' %
                                          (x, row_lookup[x].get('injected_issue') or 'no injected issue',
                                           row_lookup[x]['outcome']))
                    journey = explorer.record_journey(batch_id, choice)
                    outcome = row_lookup[choice]
                    st.write('**DQ decision:** %s' % outcome['outcome'])
                    st.caption(outcome['reason'])
                    bronze_col, silver_col, gold_col = st.columns(3)
                    with bronze_col:
                        st.markdown('**🥉 Bronze — original**')
                        st.json(as_json_value(journey['bronze']))
                    with silver_col:
                        st.markdown('**🥈 Silver — after DQ**')
                        if journey['silver']:
                            st.json(as_json_value(journey['silver']))
                        else:
                            st.warning('Not published: duplicate excluded or record quarantined.')
                    with gold_col:
                        st.markdown('**🥇 Gold — curated**')
                        if journey['gold']:
                            st.json(as_json_value(journey['gold']))
                        else:
                            st.warning('Not published because record did not pass Silver.')
                    st.markdown('**Applied DQ rules and evidence**')
                    if journey['events']:
                        st.dataframe(as_view(journey['events']), hide_index=True, use_container_width=True)
                    else:
                        st.success('No DQ defects detected on this record.')

            with view_tabs[4]:
                st.markdown('#### Quality controls actually applied to the batch')
                st.dataframe(pd.DataFrame([{'Rule ID': rid, 'Control': name, 'Treatment': action}
                    for rid,name,action in DQ_RULES]), hide_index=True, use_container_width=True)
                st.markdown('#### Live DQ issues by rule')
                st.dataframe(as_view(explorer.dq_rule_counts(batch_id)), hide_index=True, use_container_width=True)
                st.markdown('#### Full Bronze row decisions')
                st.dataframe(as_view(outcomes), hide_index=True, use_container_width=True)
                st.caption('Every Bronze source_record_id has one decision. Corrections remain traceable; '
                           'quarantines and excluded duplicates remain visible as evidence, not silently discarded.')
    except Exception as exc:
        st.error('PostgreSQL medallion data could not be loaded. Run `--apply` if the demo tables do not exist, '
                 'and check database connectivity.\n\n%s: %s' % (type(exc).__name__, exc))

with tabs[1]:
    from banklab_poc.redesign_tab2 import render as render_tab2
    render_tab2()

with tabs[2]:
    from banklab_poc.redesign_stage3_tab import render as render_stage3
    render_stage3()

with tabs[3]:
    from banklab_poc.redesign_stage4_tab import render as render_stage4
    render_stage4()

with tabs[4]:
    from banklab_poc.redesign_stage6_tab import render as render_stage6
    render_stage6()

with tabs[5]:
    from banklab_poc.redesign_stage5_tab import render as render_stage5
    render_stage5()
