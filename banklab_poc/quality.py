"""Read-only, explicitly run BankLab Silver snapshot data-quality diagnostics.

These are local POC checks, NOT a Great Expectations execution or a regulatory
attestation.  Existing governed metric execution separately enforces uniqueness,
critical null checks, conditional margin checks and FX safeguards.
"""
from . import postgres as pg, certified_metrics


def run_snapshot_checks():
    """Run live SELECT-only diagnostics against the most recent Silver snapshot."""
    dates = pg._read('SELECT MAX(as_of_date) AS snapshot_date FROM silver.fact_loan_facility')
    snapshot = dates[0].get('snapshot_date') if dates else None
    if snapshot is None:
        return {'status': 'UNAVAILABLE', 'message': 'No Silver facility snapshot available.', 'checks': []}

    rows = pg._read('''
        SELECT COUNT(*) AS facility_rows,
               COUNT(*) - COUNT(DISTINCT f.facility_id) AS duplicate_facility_ids,
               COUNT(*) FILTER (WHERE f.facility_id IS NULL
                   OR f.borrower_party_id IS NULL OR f.currency IS NULL
                   OR f.commitment_amount IS NULL OR f.drawn_amount IS NULL) AS missing_critical_values,
               COUNT(*) FILTER (WHERE f.margin_bps IS NULL) AS missing_margin_values,
               COUNT(*) FILTER (WHERE c.party_id IS NULL) AS unknown_borrower_ids,
               COUNT(*) FILTER (WHERE f.commitment_amount < 0 OR f.drawn_amount < 0
                   OR f.drawn_amount > f.commitment_amount) AS invalid_commitment_drawn,
               COUNT(*) FILTER (WHERE f.undrawn_amount IS NULL OR
                   ABS((f.commitment_amount - f.drawn_amount) - f.undrawn_amount) > 0.01)
                   AS undrawn_arithmetic_mismatch
        FROM silver.fact_loan_facility f
        LEFT JOIN silver.dim_counterparty c ON c.party_id = f.borrower_party_id
        WHERE f.as_of_date = %(snapshot)s
    ''', {'snapshot': snapshot})
    counts = rows[0] if rows else {}
    checks = []

    def add(label, actual, condition, origin, note):
        checks.append({'control': label, 'result': 'PASS' if condition else 'FAIL',
                       'observed': actual, 'category': origin, 'interpretation': note})

    n = int(counts.get('facility_rows') or 0)
    add('Silver snapshot contains facilities', n, n > 0, 'Marketplace diagnostic',
        'Checks a current snapshot exists; it does not prove source completeness.')
    for key, label, origin, note in (
        ('duplicate_facility_ids','Unique facility IDs per snapshot','Metric execution guard',
         'Zero duplicate facility IDs in the selected snapshot.'),
        ('missing_critical_values','Required facility fields populated','Metric execution guard',
         'Checks facility ID, borrower ID, currency, committed and drawn values.'),
        ('missing_margin_values','Margin values populated','Metric-specific guard',
         'Required by weighted_average_margin, not every exposure metric.'),
        ('unknown_borrower_ids','Borrower IDs match counterparty reference','Marketplace diagnostic',
         'Checks borrower references against silver.dim_counterparty.'),
        ('invalid_commitment_drawn','Committed and drawn amounts non-negative; drawn <= committed',
         'Marketplace diagnostic', 'Basic facility consistency check; specialised products may need other rules.'),
        ('undrawn_arithmetic_mismatch','Undrawn amount reconciles to commitment minus drawn',
         'Marketplace diagnostic', 'Assumes the local source model defines undrawn this way.'),
    ):
        value = int(counts.get(key) or 0)
        add(label, value, value == 0, origin, note)

    fx = certified_metrics._validate_fx(snapshot, 'committed_exposure')
    if 'error' in fx:
        checks.append({'control': 'GBP FX coverage, uniqueness and positive rates',
                       'result': 'FAIL', 'observed': '; '.join(fx.get('failures') or [fx['error']]),
                       'category': 'Metric execution guard',
                       'interpretation': 'Missing/duplicate/invalid FX blocks governed calculations.'})
    else:
        checks.append({'control': 'GBP FX coverage, uniqueness and positive rates',
                       'result': 'PASS',
                       'observed': ', '.join(fx['fx_checked_currencies']) +
                                   f" ({fx['fx_rate_rows']} stored rate rows)",
                       'category': 'Metric execution guard',
                       'interpretation': fx['fx_rule']})

    return {'status': 'CHECKED', 'snapshot': str(snapshot), 'facility_rows': n,
            'checks': checks, 'passed': sum(x['result'] == 'PASS' for x in checks),
            'failed': sum(x['result'] == 'FAIL' for x in checks),
            'fx_detail': fx,
            'disclaimer': ('Live read-only POC diagnostics, NOT independent BCBS 239 certification. '
                           'Existing metric execution enforces a subset of these checks. '
                           'The data-product YAML contains a separate historical attestation claim.')}
