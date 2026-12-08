"""Read-only data explorer for the redesigned BankLab medallion demonstration.

Queries ACTUAL batch-scoped PostgreSQL Bronze/Silver/Gold objects. No synthetic
rows are created by this module and no SQL identifiers come from user input.
"""
from . import postgres as pg

MAX_DISPLAY_ROWS = 2000

_LAYER_SQL = {
    'bronze': '''
        SELECT r.source_record_id, r.facility_id, r.borrower_party_id,
               r.as_of_date, r.currency, r.commitment_amount, r.drawn_amount,
               r.undrawn_amount, r.margin_bps, r.source_kind, r.injected_issue,
               o.outcome AS dq_outcome, o.rule_ids AS dq_rule_ids,
               o.reason AS dq_explanation
        FROM bronze.banklab_v2_facility_raw r
        JOIN meta.banklab_v2_row_outcomes o
          ON o.batch_id=r.batch_id AND o.source_record_id=r.source_record_id
        WHERE r.batch_id=%s
        ORDER BY r.source_record_id LIMIT %s''',
    'silver': '''
        SELECT s.source_record_id, s.facility_id, s.borrower_party_id,
               s.as_of_date, s.currency, s.commitment_amount, s.drawn_amount,
               s.undrawn_amount, s.margin_bps, s.corrected,
               r.currency AS bronze_currency, r.injected_issue AS original_dq_issue,
               o.outcome AS dq_outcome, o.rule_ids AS dq_rule_ids
        FROM silver.banklab_v2_facility_validated s
        JOIN bronze.banklab_v2_facility_raw r
          ON r.batch_id=s.batch_id AND r.source_record_id=s.source_record_id
        JOIN meta.banklab_v2_row_outcomes o
          ON o.batch_id=s.batch_id AND o.source_record_id=s.source_record_id
        WHERE s.batch_id=%s
        ORDER BY s.source_record_id LIMIT %s''',
    'gold': '''
        SELECT g.source_record_id, g.facility_id, g.borrower_party_id,
               g.borrower_name, g.borrower_sector, g.observed_parent_party_id,
               g.as_of_date, g.currency, g.commitment_amount, g.drawn_amount,
               g.undrawn_amount, g.rate_to_gbp, g.commitment_gbp, g.drawn_gbp
        FROM gold.banklab_v2_credit_facilities g
        WHERE g.batch_id=%s
        ORDER BY g.source_record_id LIMIT %s''',
}


def list_batches():
    return pg._read('''SELECT batch_id, source_snapshot_date, source_facility_count,
         bronze_count, silver_count, excluded_duplicate_count, quarantined_count,
         corrected_count, created_at
         FROM meta.banklab_v2_batches ORDER BY created_at DESC LIMIT 20''')


def layer_rows(layer, batch_id, limit=MAX_DISPLAY_ROWS):
    """Fetch a real layer. Fixed SQL allowlist; safe, parameterised batch filter."""
    if layer not in _LAYER_SQL:
        raise ValueError('Layer must be bronze, silver or gold.')
    if not isinstance(batch_id, str) or not batch_id.startswith('banklab-v2-medallion-'):
        raise ValueError('Invalid medallion batch ID.')
    n = max(1, min(int(limit), MAX_DISPLAY_ROWS))
    return pg._read(_LAYER_SQL[layer], (batch_id, n))


def gold_currency_summary(batch_id):
    return pg._read('''SELECT as_of_date,currency,facility_count,
       original_currency_commitment,total_commitment_gbp
       FROM gold.banklab_v2_exposure_by_currency
       WHERE batch_id=%s ORDER BY currency''', (batch_id,))


def gold_count(batch_id):
    rows = pg._read('''SELECT COUNT(*) AS row_count
       FROM gold.banklab_v2_credit_facilities WHERE batch_id=%s''', (batch_id,))
    return rows[0]['row_count']


def dq_rule_counts(batch_id):
    return pg._read('''SELECT e.rule_id, e.action,
        COUNT(*) AS affected_records
        FROM meta.banklab_v2_dq_events e
        WHERE e.batch_id=%s
        GROUP BY e.rule_id,e.action
        ORDER BY e.rule_id,e.action''', (batch_id,))


def dq_outcomes(batch_id):
    return pg._read('''SELECT r.source_record_id, r.facility_id,
       r.injected_issue, o.outcome, o.rule_ids, o.reason
       FROM bronze.banklab_v2_facility_raw r
       JOIN meta.banklab_v2_row_outcomes o
       ON o.batch_id=r.batch_id AND o.source_record_id=r.source_record_id
       WHERE r.batch_id=%s ORDER BY r.source_record_id''', (batch_id,))


def record_journey(batch_id, source_record_id):
    """One Bronze record through outcome, Silver, and Gold; empty stages are evidence."""
    if not source_record_id or len(str(source_record_id)) > 128:
        raise ValueError('Invalid source record ID.')
    bronze = pg._read('''SELECT r.*, o.outcome, o.rule_ids, o.reason
        FROM bronze.banklab_v2_facility_raw r
        JOIN meta.banklab_v2_row_outcomes o
        ON o.batch_id=r.batch_id AND o.source_record_id=r.source_record_id
        WHERE r.batch_id=%s AND r.source_record_id=%s''', (batch_id, source_record_id))
    silver = pg._read('''SELECT * FROM silver.banklab_v2_facility_validated
        WHERE batch_id=%s AND source_record_id=%s''', (batch_id, source_record_id))
    gold = pg._read('''SELECT * FROM gold.banklab_v2_credit_facilities
        WHERE batch_id=%s AND source_record_id=%s''', (batch_id, source_record_id))
    events = pg._read('''SELECT rule_id,action,detail FROM meta.banklab_v2_dq_events
        WHERE batch_id=%s AND source_record_id=%s ORDER BY rule_id''', (batch_id, source_record_id))
    return {'bronze': bronze[0] if bronze else None,
            'silver': silver[0] if silver else None,
            'gold': gold[0] if gold else None,
            'events': events}
