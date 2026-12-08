"""Stage 6 Data Products: read-only catalogue, contract and live DQ decisions."""
from __future__ import annotations

import json
from .redesign_stage6_data_products import CREDIT_ID, load_registry, evaluate_access


def render():
    import streamlit as st

    st.header('Data Products & Contracts')
    st.write('Find trusted data, understand its business contract and inspect whether the '
             'current reporting batch meets the controls required for governed AI consumption.')
    st.caption('The product contract is the **access policy**; live data-quality observations are its '
               '**evidence**. The agent cannot waive a failed critical rule. This is a synthetic '
               'sandbox with production-style controls, not a production-authorised publication.')
    try:
        registry = load_registry()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        st.error('The data product registry is unavailable or invalid: ' + str(exc)[:170])
        return
    products = registry['products']
    by_name = {p['name']: p for p in products}
    catalogue, controls = st.tabs(['Data Product Catalogue', 'Data Contracts & Quality'])
    with catalogue:
        c1, c2, c3 = st.columns(3)
        c1.metric('Registered products', len(products))
        c2.metric('Sandbox agent products', len([p for p in products if p['access'] == 'LOCAL_OPERATOR_ENABLED_READ_ONLY_SANDBOX']))
        c3.metric('Catalogue-only products', len([p for p in products if p['lifecycle'] == 'CATALOGUE_ONLY']))
        st.dataframe([{
            'Product': p['name'], 'Version': p['version'], 'Domain': p['business_domain'],
            'Consumption': p['access'].replace('_',' ').title(), 'Owner role': p['owner_role'],
            'Dataset': p['dataset'], 'Lifecycle': p['lifecycle']}
            for p in products], hide_index=True, use_container_width=True)
        st.markdown('#### Why package Gold as data products?')
        st.write('A data product exposes a stable business meaning, grain, owned contract, '
                 'lineage, quality expectations and a controlled read-only interface. '
                 'Consumers cannot infer authorisation merely because a dataset exists.')
    with controls:
        name = st.selectbox('Select data product', list(by_name), key='stage6_product_selected')
        product = by_name[name]
        top1, top2, top3 = st.columns(3)
        top1.metric('Version', product['version'])
        top2.metric('Lifecycle', product['lifecycle'].replace('_', ' ').title())
        top3.metric('Access', 'Sandbox reads' if product['product_id'] == CREDIT_ID else 'Catalogue only')
        st.markdown('#### Business contract')
        st.write(product['description'])
        st.dataframe([{'Attribute': 'Dataset', 'Value': product['dataset']},
                      {'Attribute': 'Grain', 'Value': product['grain']},
                      {'Attribute': 'Primary key', 'Value': ' + '.join(product['primary_key'])},
                      {'Attribute': 'Business owner role', 'Value': product['owner_role']},
                      {'Attribute': 'Steward role', 'Value': product['steward_role']},
                      {'Attribute': 'Consumer', 'Value': product['consumer']},
                      {'Attribute': 'Allowed measures', 'Value': ', '.join(product['measure_ids']) or 'None'},
                      {'Attribute': 'Batch', 'Value': product['batch_id']},
                      {'Attribute': 'Reporting as-of date', 'Value': product['as_of_date']},
                      {'Attribute': 'Published source columns', 'Value': ', '.join(product['minimum_columns'])}],
                     hide_index=True, use_container_width=True)
        col1, col2 = st.columns(2)
        with col1:
            st.markdown('**Lineage**')
            for source in product['lineage']:
                st.write('• ' + source)
        with col2:
            st.markdown('**Consumer obligations**')
            for item in product['limitations']:
                st.write('• ' + item)
        st.markdown('#### Quality, freshness & access readiness')
        policy = product['quality_policy']
        if product['product_id'] == CREDIT_ID:
            st.caption('Gold DQ pass rate is calculated from **live required-field and amount-validity checks**. '
                       'It is not an upstream Bronze ingestion pass rate. Duplicate IDs and '
                       'batch reconciliation are independent zero-tolerance controls.')
            p1, p2, p3 = st.columns(3)
            p1.metric('Minimum Gold rule pass rate', str(policy['min_gold_rule_pass_rate_pct']) + '%')
            p2.metric('Critical DQ failures allowed', policy['critical_rule_failures_allowed'])
            p3.metric('Freshness basis', 'Pinned snapshot')
            if st.button('Check live product readiness', key='stage6_live_product_readiness'):
                with st.spinner('Verifying the published Medallion batch and Gold DQ rules…'):
                    st.session_state['stage6_last_quality_decision'] = evaluate_access()
            decision = st.session_state.get('stage6_last_quality_decision')
            if decision:
                if decision.get('status') == 'ALLOW_SANDBOX':
                    st.success('Eligible for constrained read-only sandbox use. All critical controls passed.')
                else:
                    st.error('Data product access denied. The agent must not execute financial reads.')
                if decision.get('counts'):
                    m1, m2, m3, m4 = st.columns(4)
                    m1.metric('Gold DQ rule pass rate', str(decision.get('quality_rule_pass_rate_pct')) + '%')
                    m2.metric('Gold facilities', decision['counts']['gold_rows'])
                    m3.metric('Quarantined upstream', decision['counts']['quarantined'])
                    m4.metric('Gold failed rows', decision['counts']['failed_rows'])
                    st.dataframe([{'Control': k.replace('_',' ').title(), 'Pass': bool(v)}
                                  for k,v in decision.get('critical_checks',{}).items()],
                                 hide_index=True, use_container_width=True)
                with st.expander('Full quality evidence and policy decision'):
                    st.json(decision)
            else:
                st.info('Run a live readiness check to assess this product. No DQ pass score is '
                        'assumed from the static product definition.')
        else:
            st.info('This product is discoverable but is not authorised for AI financial execution. '
                    'Its independent quality/refresh assessment has not been implemented; '
                    'no green quality status is inferred.')
        with st.expander('Machine-readable product contract'):
            st.json(product)
            st.download_button('Export product contract (JSON)',
                               json.dumps(product, indent=2),
                               file_name=product['product_id']+'.json',
                               mime='application/json', key='stage6_contract_export')
        st.caption('Contract registry fingerprint: ' + registry['contract_sha256'][:24] + '… · '
                   'Role ownership shown as an accountable role, not an actual appointed person.')
