"""Execution lineage from observed result/trace only, not a predetermined route."""
from __future__ import annotations
from decimal import Decimal, InvalidOperation

EXECUTED=('SANDBOX_EXECUTED','SANDBOX_ENTITY_EXECUTED','SANDBOX_GROUP_EXECUTED')


def format_result(result):
    value=result.get('value')
    if value is None:
        return 'Not available (no eligible non-null values)' if 'value' in result else 'No result'
    try:
        amount=Decimal(str(value))
        if not amount.is_finite(): return 'Invalid numeric result'
        unit=result.get('unit') or ''
        if unit=='GBP':return f'£{amount:,.2f}'
        return f'{amount:,f} {unit}'.strip()
    except (InvalidOperation,TypeError,ValueError):
        return 'Invalid numeric result'


def build_lineage(output):
    proof=output.get('evidence') or {}
    trace=output.get('trace') or []
    result=proof.get('result') or {}
    bindings=proof.get('measure_definition_and_field_evidence') or proof.get('catalogue_verified_bindings') or proof.get('Gold_bindings') or []
    plan=proof.get('discovered_join_plan') or {}
    crosswalk=proof.get('live_semantic_crosswalk_evidence') or {}
    product=proof.get('data_product_access_evidence') or {}
    scope=proof.get('entity_resolution') or {}
    stages=[]
    def add(title,status,summary,details=None):
        stages.append({'title':title,'status':status,'summary':summary,'details':details or {}})
    intent=next((x for x in trace if x.get('step')=='intent'),None)
    if intent:
        add('Gemini · request routing','Used',str(intent.get('intent',''))+' · '+str(intent.get('measure_name') or intent.get('tool','')),intent)
    queries=output.get('fluree_queries') or []
    definitions=proof.get('governed_measure_definitions') or []
    if definitions or bindings:
        selected=next((m for m in definitions if m.get('measure_iri')==proof.get('selected_measure_iri')),None)
        add('Fluree v4 · governed semantics','Used' if queries else 'Reported',
            (selected['name']+' — '+selected['formula_display'] if selected else str(proof.get('selected_measure') or result.get('name') or 'Verified measure bindings')),
            {'ledger':proof.get('source_ontology_ledger') or proof.get('source_ledger'),'definitions':definitions,'formula_source':'Versioned local governed measure registry; live Fluree measure/definition and field links verified','queries_recorded':len(queries)})
    elif queries:
        add('Fluree v4 · semantic lookup','Attempted' if output.get('status')=='BLOCKED' else 'Queried',f'{len(queries)} read-only queries recorded',{'query_count':len(queries)})
    else:
        add('Fluree v4 · semantic lookup','Not evidenced','No Fluree query was recorded.')
    iris=[b['ontology_iri'] for b in bindings if isinstance(b,dict) and b.get('ontology_iri')]
    iris += [v['verified_live_ontology_iri'] for v in (crosswalk.get('bindings') or {}).values() if isinstance(v,dict) and v.get('verified_live_ontology_iri')]
    iris=sorted(set(iris))
    local=[i for i in iris if i.startswith('https://banklab.example/')]
    # Only field bindings actually verified by the executed/discovered plan count.
    # A FIBO IRI in a query or as a RELATED candidate does not imply its use.
    fibo=[i for i in iris if 'spec.edmcouncil.org/fibo/' in i]
    add('BankLab ontology mappings','Verified' if local else 'Not evidenced',
        ', '.join(i.rsplit('/',1)[-1] for i in local) or 'No local ontology field binding evidenced.',{'verified_iris':local})
    add('FIBO ontology mappings','Direct mapping verified' if fibo else 'Not evidenced',
        ', '.join(i.rsplit('/',1)[-1] for i in fibo) if fibo else 'No direct FIBO input binding in this result. Availability is not usage.',{'verified_iris':fibo,'reasoning_proof_available':False})
    if bindings or plan:
        add('Metadata catalogue · physical bindings','Used',
            ', '.join(sorted({str(b.get('gold_dataset'))+'.'+str(b.get('gold_column')) for b in bindings if b.get('gold_dataset') and b.get('gold_column')})) or 'Relationship mapping retrieved',
            {'measure_field_bindings':bindings,'relationship_path':plan,'live_crosswalk':crosswalk,'schema_validation':proof.get('schema_evidence')})
    if scope:
        add('Silver · entity resolution','Used',str(scope.get('legal_name'))+' → '+str(scope.get('party_id')),scope)
    method=proof.get('relationship_method')
    if method=='LEGACY_FLUREE_GRAPH':
        add('Fluree v2 · counterparty ABox','Used','Observed hierarchy traversed and compared with Silver.',{'ledger':proof.get('source_relationship_ledger'),'edges':proof.get('relationship_evidence'),'silver_agreement':proof.get('fluree_silver_membership_agree')})
    elif method=='SILVER_RELATIONAL_METADATA':
        add('PostgreSQL Silver · counterparty hierarchy','Used','Observed hierarchy from metadata-selected relational keys.',{'source':proof.get('source_relationship_ledger'),'edges':proof.get('relationship_evidence'),'graph_used':False})
        add('Fluree v2 · counterparty ABox','Not used','Knowledge Graph traversal was not used.')
    elif method=='ENTITY_ONLY_NO_HIERARCHY_TRAVERSAL':
        add('Counterparty hierarchy','Not needed','Individual entity only; subsidiaries excluded. No relationship traversal.')
    elif output.get('status') in EXECUTED and proof.get('scope')=='FULL_BATCH':
        add('Counterparty hierarchy','Not needed','Entire reporting batch; no entity or group expansion.')
    if product:
        add('Data Product · quality and access','Passed' if product.get('status')=='ALLOW_SANDBOX' and product.get('quality_status')=='PASS' else 'Blocked',
            f"{product.get('product_id','')} · {product.get('quality_rule_pass_rate_pct','unknown')}% Gold DQ · {product.get('status','')}",product)
    block=next((x for x in reversed(trace) if x.get('status')=='blocked'),None)
    if output.get('status')=='BLOCKED':
        add('Governance gateway','Blocked',str((block or {}).get('reason') or output.get('answer','Request blocked.')),block)
    if output.get('status') in EXECUTED:
        add('PostgreSQL Gold · controlled read','Used',f"{proof.get('postgres_rows_read',0)} facility rows · {proof.get('as_of_date','')}",{'plan_sha256':proof.get('plan_sha256'),'scope':proof.get('scope'),'row_count':proof.get('postgres_rows_read'),'bindings':bindings,'controlled_read':proof.get('controlled_read')})
        add('Governed calculation · answer','Completed',format_result(result),result)
    else:
        n=output.get('postgres_rows_read')
        add('PostgreSQL Gold · financial detail','Not run' if n==0 else 'Unknown' if n is None else 'Read before rejection',f'Financial detail rows read: {n if n is not None else "unknown"}. No authorised answer returned.')
    return stages


def render_lineage(st,output):
    st.subheader('How was this answer derived?')
    st.caption('Execution lineage built from this run’s recorded evidence. A component being available does not establish that it contributed to the result.')
    stages=build_lineage(output)
    actual=[s['title'].split(' · ')[0] for s in stages if s['status'] in ('Used','Passed','Completed')]
    if actual:
        st.markdown('**'+' → '.join(actual)+'**')
    for i,stage in enumerate(stages):
        with st.container(border=True):
            st.markdown('**'+str(i+1)+'. '+stage['title']+'**')
            st.caption(stage['status'])
            st.write(stage['summary'])
            if stage['details']:
                with st.expander('View source evidence'):
                    st.json(stage['details'])
        if i<len(stages)-1:
            st.caption('↓')
    proof=output.get('evidence') or {}
    declared=proof.get('data_product_declared_lineage') or []
    if declared:
        st.subheader('Underlying data lineage')
        st.caption('Declared product lineage (not independently reconstructed row-by-row in this request).')
        st.write(' → '.join(declared)+' → governed calculation')
        counts=(proof.get('data_product_access_evidence') or {}).get('counts') or {}
        if counts:
            st.write(f"Live publication reconciliation: {counts.get('bronze_rows','?')} Bronze → {counts.get('silver_rows','?')} Silver → {counts.get('gold_rows','?')} Gold. Quarantined: {counts.get('quarantined','?')}; duplicates excluded: {counts.get('duplicate_excluded','?')}.")
