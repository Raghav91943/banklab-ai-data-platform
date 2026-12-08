"""Stage 5C: explicitly operator-enabled *local sandbox* Gold read.

This is not a production authorisation or a modification of the Stage 3
registry. Gemini may select a named financial tool, but cannot provide SQL,
physical field references, a query, or an execution approval. The gateway
rebuilds a fresh Fluree-led plan and compares its fingerprint to the already
validated plan before one bounded PostgreSQL SELECT. Returns aggregates only.
"""
from __future__ import annotations

import re
from datetime import date

from . import redesign_stage3_measures as s3
from .redesign_stage4_execution import PlanRejected, build_governed_plan, _calculate_rows

SANDBOX_BATCH = 'banklab-v2-medallion-2026-09-30'
SANDBOX_DATE = '2026-09-30'
def _sandbox_measures():
    # Sandboxed execution permissions come from a versioned Data Product
    # contract, not the first three measures' positions in the ontology.
    from .redesign_stage6_data_products import load_registry, CREDIT_ID
    products=load_registry()['products']
    matches=[p for p in products if p['product_id']==CREDIT_ID]
    if len(matches)!=1 or 'FULL_BATCH' not in matches[0].get('allowlisted_scope',[]):
        raise SandboxExecutionRejected('Full-batch product permission missing')
    by_id={m['measure_id']:m['measure_iri'] for m in s3.load_registry()['measures']}
    allowed=matches[0].get('measure_ids',[])
    if not allowed or any(mid not in by_id for mid in allowed):
        raise SandboxExecutionRejected('Unrecognised product measure permissions')
    return frozenset(by_id[mid] for mid in allowed)



class SandboxExecutionRejected(PlanRejected):
    """Refused before Gold access, or calculation rejected by existing controls."""


class SandboxGoldReadFailed(SandboxExecutionRejected):
    """A read was attempted; don't falsely claim zero financial rows were read."""
    def __init__(self, message, rows_read=None):
        super().__init__(message)
        self.rows_read = rows_read  # None means unknown, not zero.


def validate_measure_request(question, measure_iri):
    """Verify the user's text matches one governed name/alias, not a model guess."""
    matches=set()
    for m in s3.load_registry()['measures']:
        name=m['name']
        terms={name,re.sub(r'\s+GBP$', '',name,flags=re.I),*m.get('question_aliases',[])}
        if any(re.search(r'(?<!\w)'+re.escape(t)+r'(?!\w)',question,re.I) for t in terms if t):
            matches.add(m['measure_iri'])
    if matches!={measure_iri}:
        raise SandboxExecutionRejected('Specify one unambiguous registered measure matching the requested calculation.')
    if re.search(r'\b(?:USD|EUR|JPY|dollars?|euros?)\b',question,re.I):
        raise SandboxExecutionRejected('Alternative reporting currencies are not supported.')


def _require_explicit_snapshot(question):
    """Independent, conservative user-text scope check; never trust model route."""
    if not isinstance(question, str):
        raise SandboxExecutionRejected('A complete reporting-batch question is required.')
    # Dates must be explicit in the user text, never injected by a model route.
    if not (
        re.search(r'\b2026-09-30\b', question)
        or re.search(r'\b30\s+September\s+2026\b', question, re.I)
        or re.search(r'\bSeptember\s+30,?\s+2026\b', question, re.I)
    ):
        raise SandboxExecutionRejected(
            'For local financial execution, explicitly request the 2026-09-30 reporting date.'
        )
    dates_in_question = set(re.findall(r'\b20\d{2}-\d{2}-\d{2}\b', question))
    if dates_in_question - {SANDBOX_DATE}:
        raise SandboxExecutionRejected('Conflicting reporting dates are not allowed for sandbox execution.')
    # Require an explicit entire population and reject entity-specific or
    # segmented requests even if Gemini reports scope=FULL_BATCH.
    if not re.search(r'\b(?:full|entire|whole|all)\b.{0,90}\b(?:batch|portfolio|population|book|dataset|facilities)\b',
                     question, flags=re.I):
        raise SandboxExecutionRejected('Only explicitly complete reporting-batch calculations are supported.')
    groups = (
        r'\bsubsidiar(?:y|ies)\b', r'\bgroup\b', r'\bholdings\b',
        r'\bborrower\b', r'\bcustomer\b', r'\bclient\b',
        r'\bcounterpart(?:y|ies)\b', r'\bparty\s+id\b',
        r'\bcp-\d+\b', r'\bfac-\d+\b',
        r'\bfacilit(?:y|ies)\s+(?:of|for|belonging to)\b',
        r'\bWilliams\s+and\s+Sons\b',
        r'\b(?:excluding|exclude|only|specific|filtered|subset|legal entity|standalone|where|sector|country|top|bottom)\b',
    )
    if any(re.search(pattern, question, flags=re.I) for pattern in groups):
        raise SandboxExecutionRejected('Entity-specific or filtered populations are not authorised for sandbox execution.')


def execute_local_sandbox(client, original_plan, question, *,
                          operator_ack=False, feature_enabled=False,
                          catalog=None, pg_read=None, product_assessment=None):
    """Single aggregate query; requires two *independent* operator permissions.

    ``pg_read`` and ``catalog`` are injected only for offline tests; normal
    execution uses BankLab's existing PostgreSQL read function and live catalogue.
    No raw financial records are returned to Gemini or the Streamlit UI.
    """
    if feature_enabled is not True:
        raise SandboxExecutionRejected('Local sandbox Gold execution is disabled by the operator.')
    if operator_ack is not True:
        raise SandboxExecutionRejected('Explicit per-request operator consent is required.')
    _require_explicit_snapshot(question)
    if not isinstance(original_plan, dict):
        raise SandboxExecutionRejected('Missing independently validated Fluree-led plan.')
    measure_iri = original_plan.get('selected_measure_iri')
    validate_measure_request(question,measure_iri)
    if measure_iri not in _sandbox_measures():
        raise SandboxExecutionRejected('Measure is outside the approved full-batch product permissions.')
    if (original_plan.get('source_ledger') != 'banklab-stage4-sandbox-v052:main'
            or original_plan.get('authorized_for_agent_execution') is not False
            or original_plan.get('read_only') is not True
            or original_plan.get('group_scope_verified') is not False
            or original_plan.get('parameter_values') != [SANDBOX_BATCH, SANDBOX_DATE, s3.MAX_SNAPSHOT_ROWS + 1]):
        raise SandboxExecutionRejected('Plan has unexpected ledger, scope or permissions.')
    # An independent, current graph/catalogue lookup is mandatory: neither
    # Gemini nor a stale UI session can supply a pre-approved execution plan.
    fresh = build_governed_plan(client, measure_iri, SANDBOX_BATCH, SANDBOX_DATE,
                                catalog=catalog)
    if fresh['plan_sha256'] != original_plan.get('plan_sha256'):
        raise SandboxExecutionRejected('Revalidated Fluree plan differs from the previously inspected plan.')
    from .redesign_stage6_data_products import load_registry, CREDIT_ID
    product=next(x for x in load_registry()['products'] if x['product_id']==CREDIT_ID)
    if fresh['discovered_product_id']!=CREDIT_ID or fresh['gold_dataset']!=product['dataset'] or fresh.get('product_contract_version')!=product['version']:
        raise SandboxExecutionRejected('Selected plan is outside the permitted Data Product.')
    sql = fresh['read_only_sql_template']
    expected_prefix = 'SELECT '
    expected_suffix = ' FROM '+fresh['gold_dataset']+' WHERE batch_id=%s AND as_of_date=%s ORDER BY facility_id LIMIT %s'
    if (not sql.startswith(expected_prefix) or not sql.endswith(expected_suffix)
            or sql.count('%s') != 3 or ';' in sql or '--' in sql or '/*' in sql):
        raise SandboxExecutionRejected('Only a bounded, parameterised Gold SELECT is allowed.')
    cols = sql[len(expected_prefix):-len(expected_suffix)].split(', ')
    if not cols or any(not s3.SAFE_SQL_NAME.fullmatch(c) for c in cols):
        raise SandboxExecutionRejected('Unapproved SQL identifier in constructed plan.')
    # The data product gateway is independent of Gemini, Fluree measure lookup
    # and the Streamlit tab. A live request always checks live DQ *before* the
    # financial SELECT. Existing offline fixture readers are injected test doubles;
    # new tests can inject a policy decision to verify fail-closed behaviour.
    from .redesign_stage6_data_products import enforce_access, ProductGateError
    injected_reader = pg_read is not None
    try:
        data_product_decision = enforce_access(
            assessment=product_assessment, injected_test_reader=injected_reader)
    except ProductGateError as err:
        raise SandboxExecutionRejected(str(err)) from None
    if data_product_decision is not None and (data_product_decision.get('dataset')!=fresh['gold_dataset'] or data_product_decision.get('contract_version')!=product['version']):
        raise SandboxExecutionRejected('Quality evidence differs from discovered product.')
    if pg_read is None:
        from . import postgres as pg
        pg_read = pg._read
    batch, reporting_date, maximum = fresh['parameter_values']
    # Existing PostgreSQL reader receives only gateway-created SQL and bound
    # parameters; a dedicated SELECT-only DB role is recommended for deployment.
    try:
        rows = list(pg_read(sql, (batch, date.fromisoformat(reporting_date), maximum)))
    except Exception as err:
        raise SandboxGoldReadFailed('Sandbox PostgreSQL read failed; read count is unknown.') from err
    try:
        if data_product_decision is not None and len(rows)!=data_product_decision.get('counts',{}).get('gold_rows'):
            raise SandboxExecutionRejected('Full-batch row count differs from live product evidence.')
        result = _calculate_rows(fresh, rows)
    except (PlanRejected, ValueError, TypeError) as err:
        raise SandboxGoldReadFailed('Gold calculation refused after read: ' + str(err),
                                    rows_read=len(rows)) from err
    return {
        'status': 'SANDBOX_EXECUTED',
        'source': 'FLUREE_GUIDED_POSTGRES_GOLD_READ_ONLY',
        'execution_context': 'LOCAL_OPERATOR_CONSENT_SYNTHETIC_POC_ONLY',
        'production_agent_authorised': False,
        'governance_registry_unchanged': True,
        'selected_measure_iri': measure_iri,
        'data_product_access_evidence': data_product_decision,
        'measure_definition_and_field_evidence': fresh['gold_bindings'],
        'governed_measure_definitions': fresh['measure_definitions'],
        'data_product_declared_lineage': product['lineage'],
        'data_product_lineage_status': 'DECLARED_CONTRACT_NOT_ROW_LEVEL_TRACE',
        'scope': 'FULL_BATCH',
        'plan_sha256': fresh['plan_sha256'],
        'controlled_read': {'sql_template':sql,'parameter_values':[str(batch),str(reporting_date),str(maximum)],'dataset':fresh['gold_dataset']},
        'source_ledger': fresh['source_ledger'],
        'batch_id': batch,
        'as_of_date': reporting_date,
        'result': result,
        'postgres_rows_read': result['row_count'],
        'group_scope_verified': False,
        'postgres_modified': False,
        'restrictions': 'Full validated Gold batch only; product-authorised measures; no group/entity expansion; no production execution',
    }
