"""BankLab redesign — Phase 1: reproducible, isolated medallion and DQ demonstration.

This module NEVER changes the baseline Silver facility/counterparty/FX tables.
It snapshots synthetic source records, introduces declared test defects, validates
records, and publishes demo-only Bronze/Silver/Gold objects on explicit --apply.

Python 3.9 compatible. No Gemini calls, data exfiltration or external network calls.
"""
import argparse
import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Tuple

from .config import settings

# The demo namespace is intentionally separate from the existing v4.5.1 tables.
BATCH_PREFIX = 'banklab-v2-medallion-'
GROUP_IDS = ('CP-0020', 'CP-0039', 'CP-0044', 'CP-0066', 'CP-0075', 'CP-0081', 'CP-0087')
BENCHMARK_DATE = '2026-09-30'
BENCHMARK_EXPOSURE_GBP = Decimal('679350000.00')
BENCHMARK_FACILITIES = 22

DQ_RULES = (
    ('DQ01', 'Currency ISO casing', 'Correct currency casing (e.g., usd → USD)'),
    ('DQ02', 'Unique facility per snapshot', 'Exclude duplicate source rows; preserve evidence'),
    ('DQ03', 'Required facility ID', 'Quarantine records with missing facility ID'),
    ('DQ04', 'Known borrower reference', 'Quarantine borrowers absent from counterparty reference'),
    ('DQ05', 'Financial amount integrity', 'Quarantine negative or inconsistent balances'),
    ('DQ06', 'GBP FX coverage', 'Quarantine records with unknown/unusable conversion currency'),
)

DDL = '''
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;
CREATE SCHEMA IF NOT EXISTS meta;
CREATE TABLE IF NOT EXISTS bronze.banklab_v2_facility_raw (
  batch_id TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  facility_id TEXT,
  borrower_party_id TEXT,
  as_of_date DATE NOT NULL,
  currency TEXT,
  commitment_amount NUMERIC,
  drawn_amount NUMERIC,
  undrawn_amount NUMERIC,
  margin_bps NUMERIC,
  source_kind TEXT NOT NULL,
  injected_issue TEXT,
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (batch_id, source_record_id)
);
CREATE TABLE IF NOT EXISTS silver.banklab_v2_facility_validated (
  batch_id TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  facility_id TEXT NOT NULL,
  borrower_party_id TEXT NOT NULL,
  as_of_date DATE NOT NULL,
  currency TEXT NOT NULL,
  commitment_amount NUMERIC NOT NULL,
  drawn_amount NUMERIC NOT NULL,
  undrawn_amount NUMERIC NOT NULL,
  margin_bps NUMERIC,
  corrected BOOLEAN NOT NULL,
  PRIMARY KEY (batch_id, source_record_id),
  UNIQUE (batch_id, facility_id, as_of_date)
);
CREATE TABLE IF NOT EXISTS meta.banklab_v2_row_outcomes (
  batch_id TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('ACCEPTED', 'CORRECTED', 'EXCLUDED_DUPLICATE', 'QUARANTINED')),
  rule_ids TEXT[] NOT NULL,
  reason TEXT NOT NULL,
  target_record_id TEXT,
  PRIMARY KEY (batch_id, source_record_id)
);
CREATE TABLE IF NOT EXISTS meta.banklab_v2_dq_events (
  batch_id TEXT NOT NULL,
  source_record_id TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL,
  PRIMARY KEY (batch_id, source_record_id, rule_id)
);
CREATE TABLE IF NOT EXISTS meta.banklab_v2_batches (
  batch_id TEXT PRIMARY KEY,
  source_snapshot_date DATE NOT NULL,
  source_facility_count INTEGER NOT NULL,
  bronze_count INTEGER NOT NULL,
  silver_count INTEGER NOT NULL,
  excluded_duplicate_count INTEGER NOT NULL,
  quarantined_count INTEGER NOT NULL,
  corrected_count INTEGER NOT NULL,
  original_source_checksum TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE OR REPLACE VIEW gold.banklab_v2_credit_facilities AS
SELECT s.batch_id, s.source_record_id, s.facility_id, s.borrower_party_id,
       c.legal_name AS borrower_name, c.industry_sector AS borrower_sector,
       c.is_subsidiary_of AS observed_parent_party_id,
       s.as_of_date, s.currency, s.commitment_amount, s.drawn_amount,
       s.undrawn_amount, s.margin_bps,
       CASE WHEN s.currency = 'GBP' THEN 1::numeric ELSE fx.rate_to_gbp END AS rate_to_gbp,
       ROUND(s.commitment_amount * (CASE WHEN s.currency = 'GBP' THEN 1::numeric ELSE fx.rate_to_gbp END),2) AS commitment_gbp,
       ROUND(s.drawn_amount * (CASE WHEN s.currency = 'GBP' THEN 1::numeric ELSE fx.rate_to_gbp END),2) AS drawn_gbp
FROM silver.banklab_v2_facility_validated s
JOIN silver.dim_counterparty c ON c.party_id = s.borrower_party_id
LEFT JOIN silver.ref_fx_rates fx
  ON fx.from_ccy = s.currency AND fx.to_ccy = 'GBP' AND fx.as_of_date = s.as_of_date;
CREATE OR REPLACE VIEW gold.banklab_v2_exposure_by_currency AS
SELECT batch_id, as_of_date, currency,
       COUNT(*) AS facility_count,
       SUM(commitment_amount) AS original_currency_commitment,
       SUM(commitment_gbp) AS total_commitment_gbp
FROM gold.banklab_v2_credit_facilities
GROUP BY batch_id, as_of_date, currency;
'''


@dataclass
class Transformation:
    raw_rows: List[Dict[str, Any]]
    clean_rows: List[Dict[str, Any]]
    outcomes: List[Dict[str, Any]]
    events: List[Dict[str, Any]]
    source_count: int
    snapshot: str
    checksum: str

    def counts(self):
        counts = {k: sum(x['outcome'] == k for x in self.outcomes)
                  for k in ('ACCEPTED', 'CORRECTED', 'EXCLUDED_DUPLICATE', 'QUARANTINED')}
        assert len(self.raw_rows) == len(self.outcomes)
        assert len(self.clean_rows) == counts['ACCEPTED'] + counts['CORRECTED']
        assert len(self.raw_rows) == len(self.clean_rows) + counts['EXCLUDED_DUPLICATE'] + counts['QUARANTINED']
        return counts


def _money(v):
    try:
        if v is None:
            return None
        out = Decimal(str(v))
        return out if out.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _clone(row):
    return {k: row.get(k) for k in ('facility_id','borrower_party_id','as_of_date','currency',
                                    'commitment_amount','drawn_amount','undrawn_amount','margin_bps')}


def _canonical_digest(rows):
    payload = json.dumps([{k: str(v) if v is not None else None for k,v in sorted(r.items())}
                          for r in rows], sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _inject_fixture(base_rows):
    """Derive an auditable test fixture from synthetic baseline, not from real customer data."""
    if len(base_rows) < 3:
        raise ValueError('Need at least three source facilities to create non-overlapping test defects.')
    raw = []
    for i, baseline in enumerate(base_rows):
        rec = _clone(baseline)
        rec['source_record_id'] = 'B%05d' % (i + 1)
        rec['source_kind'] = 'REPLAYED_SYNTHETIC_SILVER'
        rec['injected_issue'] = None
        raw.append(rec)
    # One existing baseline row is made deliberately incorrect in Bronze, repairable in Silver.
    raw[0]['currency'] = str(raw[0]['currency']).lower()
    raw[0]['injected_issue'] = 'LOWERCASE_CURRENCY'

    def extra(base_index, record_id, issue, changes):
        rec = _clone(base_rows[base_index])
        rec.update(changes)
        rec.update(source_record_id=record_id, source_kind='INJECTED_SYNTHETIC_TEST', injected_issue=issue)
        raw.append(rec)

    extra(1, 'DQ-DUPLICATE', 'DUPLICATE_FACILITY', {})
    extra(2, 'DQ-MISSING-ID', 'MISSING_FACILITY_ID', {'facility_id': None})
    extra(2, 'DQ-UNKNOWN-BORROWER', 'UNKNOWN_BORROWER', {'facility_id': 'DQ-UNKNOWN-BORROWER', 'borrower_party_id': 'CP-9999999'})
    extra(2, 'DQ-NEGATIVE-COMMITMENT', 'NEGATIVE_COMMITMENT',
          {'facility_id': 'DQ-NEGATIVE-COMMITMENT', 'commitment_amount': Decimal('-1')})
    extra(2, 'DQ-UNKNOWN-CURRENCY', 'NO_FX_RATE', {'facility_id':'DQ-UNKNOWN-CURRENCY', 'currency':'ZZZ'})
    return raw


def transform_baseline(base_rows, known_party_ids, fx_rates, inject=True):
    """Pure function: validate source records and create source-preserving lineage outcomes.

    base_rows must come from an independently controlled synthetic source snapshot.
    fx_rates maps currency to exactly one positive rate_to_gbp; GBP may be omitted.
    """
    base_rows = [_clone(r) for r in base_rows]
    base_rows.sort(key=lambda r: str(r.get('facility_id')))
    if not base_rows:
        raise ValueError('No baseline rows found')
    snapshots = {str(r['as_of_date']) for r in base_rows}
    if len(snapshots) != 1:
        raise ValueError('Only one source snapshot is allowed per batch')
    snapshot = snapshots.pop()
    digest = _canonical_digest(base_rows)
    raw = _inject_fixture(base_rows) if inject else [dict(r, source_record_id='B%05d' % (i+1),
                            source_kind='REPLAYED_SYNTHETIC_SILVER', injected_issue=None)
                            for i,r in enumerate(base_rows)]
    known = set(known_party_ids)
    accepted = []
    outcomes = []
    events = []
    seen = set()
    for source in raw:
        r = dict(source)
        sid = r['source_record_id']
        issues = []
        corrected = False
        value = r.get('currency')
        if isinstance(value, str) and value.strip().upper() != value:
            r['currency'] = value.strip().upper()
            issues.append(('DQ01', 'CORRECTED', '%r → %r' % (value, r['currency'])))
            corrected = True
        fid = str(r['facility_id']).strip() if r.get('facility_id') is not None else ''
        if not fid:
            issues.append(('DQ03', 'QUARANTINED', 'Facility ID is missing'))
        # First successfully accepted instance is authoritative; repeated source IDs are not consumed.
        key = (fid, snapshot)
        if fid and key in seen:
            issues.append(('DQ02', 'EXCLUDED_DUPLICATE', 'Duplicate facility ID in same snapshot'))
        if r.get('borrower_party_id') not in known:
            issues.append(('DQ04', 'QUARANTINED', 'Borrower reference not in the counterparty list'))
        committed = _money(r.get('commitment_amount'))
        drawn = _money(r.get('drawn_amount'))
        undrawn = _money(r.get('undrawn_amount'))
        if (committed is None or drawn is None or undrawn is None or committed < 0 or
                drawn < 0 or drawn > committed or abs((committed - drawn) - undrawn) > Decimal('.01')):
            issues.append(('DQ05', 'QUARANTINED', 'Invalid amounts or inconsistent undrawn balance'))
        ccy = r.get('currency')
        if ccy == 'GBP':
            gbp_rates = fx_rates.get('GBP', [Decimal(1)])
            valid_fx = len(gbp_rates) in (0,1) and (not gbp_rates or _money(gbp_rates[0]) == 1)
        else:
            rates = fx_rates.get(ccy, [])
            valid_fx = len(rates) == 1 and _money(rates[0]) is not None and _money(rates[0]) > 0
        if not valid_fx:
            issues.append(('DQ06', 'QUARANTINED', 'No unique positive GBP conversion rate for currency'))
        if any(action == 'QUARANTINED' for _,action,_ in issues):
            outcome = 'QUARANTINED'
        elif any(action == 'EXCLUDED_DUPLICATE' for _,action,_ in issues):
            outcome = 'EXCLUDED_DUPLICATE'
        elif corrected:
            outcome = 'CORRECTED'
        else:
            outcome = 'ACCEPTED'
        for rule_id,action,detail in issues:
            events.append(dict(source_record_id=sid, rule_id=rule_id, action=action, detail=detail))
        if outcome in ('ACCEPTED','CORRECTED'):
            seen.add(key)
            clean = dict(r)
            clean['facility_id'] = fid
            clean['commitment_amount'] = committed
            clean['drawn_amount'] = drawn
            clean['undrawn_amount'] = undrawn
            clean['corrected'] = corrected
            accepted.append(clean)
        outcomes.append(dict(source_record_id=sid, outcome=outcome,
                             rule_ids=sorted(set(x[0] for x in issues)),
                             reason='; '.join(x[2] for x in issues) if issues else 'All DQ checks passed',
                             target_record_id=sid if outcome in ('ACCEPTED','CORRECTED') else None))
    result = Transformation(raw, accepted, outcomes, events, len(base_rows), snapshot, digest)
    result.counts()
    # Defects must remain confined to test records (the single baseline casing fix is expected).
    for o in outcomes:
        if o['source_record_id'].startswith('B') and o['outcome'] not in ('ACCEPTED','CORRECTED'):
            raise ValueError('Baseline synthetic source has failing DQ controls; refusing to publish demo.')
    if len(accepted) != len(base_rows):
        raise ValueError('Baseline row count changed; demo cannot be published.')
    return result


def _connect():
    if not settings.pg_dsn:
        raise RuntimeError('BANKLAB_PG_DSN must be configured in .env; no credentials are shipped.')
    from psycopg import connect
    from psycopg.rows import dict_row
    return connect(settings.pg_dsn, autocommit=False, connect_timeout=5, row_factory=dict_row)


def _load_source(conn):
    with conn.cursor() as cur:
        cur.execute('SELECT MAX(as_of_date) AS snapshot FROM silver.fact_loan_facility')
        snapshot = cur.fetchone()['snapshot']
        if snapshot is None:
            raise ValueError('Existing Silver facility snapshot is empty.')
        cur.execute('''SELECT facility_id, borrower_party_id, as_of_date, currency,
                       commitment_amount, drawn_amount, undrawn_amount, margin_bps
                       FROM silver.fact_loan_facility WHERE as_of_date = %s ORDER BY facility_id''', (snapshot,))
        base = cur.fetchall()
        cur.execute('SELECT party_id FROM silver.dim_counterparty')
        known = {r['party_id'] for r in cur.fetchall()}
        cur.execute('''SELECT from_ccy, rate_to_gbp FROM silver.ref_fx_rates
                       WHERE as_of_date = %s AND to_ccy = 'GBP' ''',(snapshot,))
        rates = {}
        for r in cur.fetchall():
            rates.setdefault(r['from_ccy'], []).append(r['rate_to_gbp'])
    return base, known, rates


def _assert_benchmark(clean, fx_rates, snapshot):
    if snapshot != BENCHMARK_DATE:
        return {'benchmark_status': 'NOT_APPLICABLE_DIFFERENT_SNAPSHOT', 'snapshot': snapshot}
    group = [r for r in clean if r['borrower_party_id'] in GROUP_IDS]
    total = Decimal('0')
    for r in group:
        ccy = r['currency']
        rate = Decimal('1') if ccy == 'GBP' else _money(fx_rates[ccy][0])
        total += r['commitment_amount'] * rate
    rounded = total.quantize(Decimal('0.01'))
    if len(group) != BENCHMARK_FACILITIES or rounded != BENCHMARK_EXPOSURE_GBP:
        raise ValueError('Independent Williams Group benchmark mismatch: %s facilities, GBP %s; expected 22 and 679350000.00. No writes performed.' % (len(group),rounded))
    return {'benchmark_status': 'MATCHED', 'group_facilities': len(group), 'committed_gbp': str(rounded)}


def prepare(conn):
    base, known, rates = _load_source(conn)
    transformed = transform_baseline(base, known, rates, inject=True)
    benchmark = _assert_benchmark(transformed.clean_rows, rates, transformed.snapshot)
    return transformed, benchmark


def persist(conn, trans):
    """Atomic, append-only batch write. Never alter existing BankLab facility tables."""
    batch = BATCH_PREFIX + trans.snapshot
    counts = trans.counts()
    with conn.cursor() as cur:
        # Lock prevents concurrent runs with the same deterministic batch ID.
        cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (batch,))
        # DDL is transactional in PostgreSQL. We only create uniquely named objects.
        for statement in DDL.split(';'):
            if statement.strip():
                cur.execute(statement.strip())
        cur.execute('SELECT 1 FROM meta.banklab_v2_batches WHERE batch_id = %s', (batch,))
        if cur.fetchone():
            return {'status': 'ALREADY_PRESENT', 'batch_id': batch}
        for r in trans.raw_rows:
            cur.execute('''INSERT INTO bronze.banklab_v2_facility_raw
              (batch_id,source_record_id,facility_id,borrower_party_id,as_of_date,currency,
               commitment_amount,drawn_amount,undrawn_amount,margin_bps,source_kind,injected_issue)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
              (batch,r['source_record_id'],r.get('facility_id'),r.get('borrower_party_id'),
               r['as_of_date'],r.get('currency'),r.get('commitment_amount'),r.get('drawn_amount'),
               r.get('undrawn_amount'),r.get('margin_bps'),r['source_kind'],r.get('injected_issue')))
        for r in trans.clean_rows:
            cur.execute('''INSERT INTO silver.banklab_v2_facility_validated
              (batch_id,source_record_id,facility_id,borrower_party_id,as_of_date,currency,
               commitment_amount,drawn_amount,undrawn_amount,margin_bps,corrected)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
              (batch,r['source_record_id'],r['facility_id'],r['borrower_party_id'],
               r['as_of_date'],r['currency'],r['commitment_amount'],r['drawn_amount'],
               r['undrawn_amount'],r.get('margin_bps'),r['corrected']))
        for r in trans.outcomes:
            cur.execute('''INSERT INTO meta.banklab_v2_row_outcomes
             (batch_id,source_record_id,outcome,rule_ids,reason,target_record_id)
             VALUES (%s,%s,%s,%s,%s,%s)''',
             (batch,r['source_record_id'],r['outcome'],r['rule_ids'],r['reason'],r['target_record_id']))
        for r in trans.events:
            cur.execute('''INSERT INTO meta.banklab_v2_dq_events
              (batch_id,source_record_id,rule_id,action,detail) VALUES (%s,%s,%s,%s,%s)''',
              (batch,r['source_record_id'],r['rule_id'],r['action'],r['detail']))
        cur.execute('''INSERT INTO meta.banklab_v2_batches
           (batch_id,source_snapshot_date,source_facility_count,bronze_count,silver_count,
            excluded_duplicate_count,quarantined_count,corrected_count,original_source_checksum)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
           (batch,trans.snapshot,trans.source_count,len(trans.raw_rows),len(trans.clean_rows),
            counts['EXCLUDED_DUPLICATE'],counts['QUARANTINED'],counts['CORRECTED'],trans.checksum))
        cur.execute('SELECT COUNT(*) AS n FROM gold.banklab_v2_credit_facilities WHERE batch_id=%s',(batch,))
        gold_n = cur.fetchone()['n']
        if gold_n != len(trans.clean_rows):
            raise ValueError('Gold facility count mismatch; transaction rolled back.')
    return {'status': 'CREATED', 'batch_id': batch, 'bronze_count': len(trans.raw_rows),
            'silver_count': len(trans.clean_rows), 'gold_count': gold_n, **counts}


def main(argv=None):
    p = argparse.ArgumentParser(description='BankLab Phase 1: safe medallion preview/apply; no edits to v4.5.1.')
    p.add_argument('--apply', action='store_true', help='Explicitly create separate demonstration schemas/tables and ingest one synthetic batch.')
    args = p.parse_args(argv)
    conn = _connect()
    try:
        trans, benchmark = prepare(conn)
        info = {'mode':'APPLY' if args.apply else 'PREVIEW_ONLY',
                'snapshot': trans.snapshot, 'source_rows': trans.source_count,
                'bronze_rows': len(trans.raw_rows), 'silver_rows': len(trans.clean_rows),
                'expected_outcomes': trans.counts(), 'benchmark': benchmark,
                'existing_silver_unchanged': True}
        if args.apply:
            info['result'] = persist(conn, trans)
            conn.commit()
        else:
            conn.rollback()  # Reads only. No objects created by preview.
        print(json.dumps(info, indent=2, default=str))
        return 0
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == '__main__':
    raise SystemExit(main())
