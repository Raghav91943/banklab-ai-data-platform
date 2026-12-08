"""Deterministic execution of the user's original four YAML measure formulas.

Important: `certified_by` in a supplied synthetic YAML document is a CLAIM, not an
independent control attestation.  FX must pass cardinality and availability
checks *before* a formula containing COALESCE(rate, 1) can be executed.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
import re
import yaml
from . import postgres as pg
from .config import settings

ALLOWED_METRICS=('funded_exposure','committed_exposure','undrawn_commitment','weighted_average_margin')
ALLOWED_GROUPS=('borrower','currency','sector','all')
AMOUNT_METRICS=('funded_exposure','committed_exposure','undrawn_commitment')
PARTY_ID=re.compile(r'CP-\d{4,}',re.I)


def metric_path():
    """Prefer the local project's YAML; include the exact uploaded snapshot as fallback."""
    local=Path(settings.source_dir)/'metrics.yaml'
    packaged=Path(__file__).resolve().parents[1]/'reference'/'metrics.yaml'
    return local if local.is_file() else packaged


def metric_config():
    path=metric_path()
    if not path.is_file():
        return {'error':f'No original metrics.yaml found in {settings.source_dir} or bundled reference/.'}
    try:
        root=yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    except (OSError,yaml.YAMLError) as exc:
        return {'error':f'Could not parse metrics.yaml: {type(exc).__name__}'}
    if not isinstance(root,dict) or not isinstance(root.get('metrics'),dict):
        return {'error':'metrics.yaml requires a metrics mapping'}
    return root['metrics']


def _safe_expression(expression):
    """Local-only expressions, never LLM-generated; reject statements/comments."""
    if not isinstance(expression,str) or not expression.strip() or len(expression)>1500:
        return False
    if any(v in expression for v in (';', '--', '/*','*/')):
        return False
    if re.search(r'\b(SELECT|WITH|INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|COPY|TRUNCATE|GRANT|REVOKE|EXECUTE|CALL|DO)\b',expression,re.I):
        return False
    return True


def _validate_fx(snapshot_date, metric_name):
    """Block false 1:1 currency conversions and FX-join row multiplication."""
    currencies=[r['currency'] for r in pg._read('''
        SELECT DISTINCT currency FROM silver.fact_loan_facility
        WHERE as_of_date = %(snapshot_date)s''',{'snapshot_date':snapshot_date})]
    if not currencies or any(not x for x in currencies):
        return {'error':'No valid facility currencies found for the selected snapshot.'}
    params={'snapshot_date':snapshot_date,'currencies':currencies}
    fx_rows=pg._read('''SELECT from_ccy, rate_to_gbp FROM silver.ref_fx_rates
            WHERE as_of_date=%(snapshot_date)s AND to_ccy='GBP'
              AND from_ccy = ANY(%(currencies)s)''',params)
    grouped=defaultdict(list)
    for r in fx_rows:
        grouped[r['from_ccy']].append(r['rate_to_gbp'])
    problems=[]
    for currency in sorted(currencies):
        rates=grouped[currency]
        if len(rates)>1:
            problems.append(f'{currency}: {len(rates)} GBP conversion rows (duplicates would inflate totals)')
            continue
        if currency=='GBP':
            if rates:
                try:
                    if Decimal(str(rates[0])) != 1:
                        problems.append('GBP: self-conversion rate must be 1.0')
                except (InvalidOperation,TypeError,ValueError):
                    problems.append('GBP: invalid self-conversion rate')
        elif len(rates)!=1:
            problems.append(f'{currency}: no GBP conversion rate; COALESCE(…,1.0) would misstate GBP')
        else:
            try:
                if not (Decimal(str(rates[0])) > 0):
                    problems.append(f'{currency}: invalid non-positive conversion rate')
            except (InvalidOperation,TypeError,ValueError):
                problems.append(f'{currency}: invalid conversion rate')
    if problems:
        return {'error':'FX controls failed: governed metric withheld.',
                'failures':problems,'as_of_date':str(snapshot_date)}
    return {'fx_checked_currencies':sorted(currencies),
            'fx_rate_rows':len(fx_rows),
            'fx_rule':'One positive GBP spot rate per non-GBP facility currency/date; GBP rate absent or 1.'}


def query_certified_metric(metric_name,group_by='all',entity_ids=None):
    if metric_name not in ALLOWED_METRICS or group_by not in ALLOWED_GROUPS:
        return {'error':'Metric or grouping is not approved by the BankLab allowlist.'}
    if entity_ids is None:entity_ids=[]
    if not isinstance(entity_ids,list) or len(entity_ids)>250 or any(
        not isinstance(x,str) or not PARTY_ID.fullmatch(x) for x in entity_ids):
        return {'error':'entity_ids must be a list of up to 250 CP-xxxx party IDs.'}
    entity_ids=list(dict.fromkeys(x.upper() for x in entity_ids))
    metrics=metric_config()
    if 'error' in metrics:return metrics
    entry=metrics.get(metric_name)
    if not isinstance(entry,dict):
        return {'error':f'Metric {metric_name} is not present in the supplied metrics.yaml.'}
    expression=entry.get('aggregation_sql')
    if not _safe_expression(expression):
        return {'error':f'Unsafe or missing local aggregation_sql for {metric_name}.'}
    if group_by not in entry.get('allowed_groupings',[]):
        return {'error':f'Grouping {group_by} is not approved for {metric_name} in metrics.yaml.'}
    dates=pg._read('SELECT MAX(as_of_date) AS snapshot_date FROM silver.fact_loan_facility')
    snapshot=dates[0].get('snapshot_date') if dates else None
    if snapshot is None: return {'error':'No silver facility snapshots found.'}
    # An approved formula is insufficient if source grain or critical values are bad.
    integrity=pg._read('''SELECT COUNT(*)-COUNT(DISTINCT facility_id) AS duplicate_facility_ids,
        COUNT(*) FILTER (WHERE borrower_party_id IS NULL OR currency IS NULL
          OR commitment_amount IS NULL OR drawn_amount IS NULL) AS missing_critical_values,
        COUNT(*) FILTER (WHERE margin_bps IS NULL AND %(margin_metric)s) AS missing_margin_values
        FROM silver.fact_loan_facility WHERE as_of_date=%(snapshot_date)s''',
        {'snapshot_date':snapshot,'margin_metric':metric_name=='weighted_average_margin'})
    check=integrity[0] if integrity else {}
    if any(check.get(k,0) for k in ('duplicate_facility_ids','missing_critical_values','missing_margin_values')):
        return {'error':'Snapshot grain or required value controls failed; metric withheld.',
                'source_quality_counts':check,'as_of_date':str(snapshot)}
    fx_check=_validate_fx(snapshot,metric_name)
    if 'error' in fx_check:return fx_check
    cols={
        'borrower':('c.party_id AS borrower_id, c.legal_name AS borrower_name','c.party_id,c.legal_name'),
        'currency':('f.currency AS facility_currency','f.currency'),
        'sector':('c.industry_sector AS sector','c.industry_sector'),
        'all':("'ALL_PORTFOLIO' AS portfolio_segment",'')}
    select_cols,group_cols=cols[group_by]
    where='f.as_of_date = %(snapshot_date)s'
    params={'snapshot_date':snapshot}
    if entity_ids:
        where+=' AND f.borrower_party_id = ANY(%(entity_ids)s)'
        params['entity_ids']=entity_ids
    group_sql=f'GROUP BY {group_cols}' if group_cols else ''
    compiled=f'''SELECT {select_cols}, COUNT(f.facility_id) AS active_facility_count,
            {expression} AS calculated_metric
            FROM silver.fact_loan_facility f
            JOIN silver.dim_counterparty c ON f.borrower_party_id = c.party_id
            LEFT JOIN silver.ref_fx_rates fx ON fx.from_ccy = f.currency
              AND fx.to_ccy = 'GBP' AND fx.as_of_date = f.as_of_date
            WHERE {where} {group_sql}
            ORDER BY calculated_metric DESC NULLS LAST'''
    rows=pg._read(compiled,params)
    def enc(v):
        return str(v) if isinstance(v,Decimal) else v
    encoded=[{k:enc(v) for k,v in row.items()} for row in rows]
    is_money=metric_name in AMOUNT_METRICS
    return {'source':f'Original metrics.yaml ({metric_path()}) and live silver tables',
            'definition_status':'SOURCE_DECLARED_GOVERNED_FORMULA_NOT_INDEPENDENTLY_CERTIFIED',
            'metric_name':metric_name,'business_label':entry.get('business_name',metric_name),
            'unit':'GBP' if is_money else 'basis points (bps)',
            'framework_claim_from_yaml':entry.get('regulatory_framework'),
            'fibo_alignment_claim_from_yaml':entry.get('fibo_alignment'),
            'formula_sha256_prefix':sha256((metric_name+expression).encode()).hexdigest()[:12],
            'as_of_date':str(snapshot),'group_by':group_by,'filter_ids':entity_ids,
            'fx_control':fx_check,'source_quality_counts':check,
            'sql_executed':compiled,'rows':encoded,
            'limitations':('No intercompany elimination, netting, or external verification of FIBO alignment/BCBS 239 compliance. '
                           'YAML approval label and SHA fingerprint are not independent attestations. '
                           'FX rate feed/methodology also require business validation.')}
