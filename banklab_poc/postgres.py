"""Read-only PostgreSQL adapter; does not mutate the user's BankLab."""
from collections import defaultdict
from decimal import Decimal
from .config import settings

SCHEMAS = ('bronze', 'silver', 'gold', 'meta')


def _conn():
    if not settings.pg_dsn:
        raise RuntimeError('Set BANKLAB_PG_DSN (see .env.example). No credentials are embedded in code.')
    # Explicit read-only transaction and short timeout. Use a SELECT-only DB role in production.
    from psycopg import connect
    from psycopg.rows import dict_row
    conn = connect(settings.pg_dsn, autocommit=False, connect_timeout=5, row_factory=dict_row)
    conn.execute('SET TRANSACTION READ ONLY')
    conn.execute("SET LOCAL statement_timeout = '6000ms'")
    return conn


def _read(query, params=None):
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return [dict(r) for r in cur.fetchall()]


def available_tables(schema=None):
    schema = schema if schema in SCHEMAS else None
    rows = _read('''SELECT table_schema, table_name, table_type FROM information_schema.tables
                    WHERE table_schema = ANY(%s) ORDER BY table_schema, table_name''', (list(SCHEMAS),))
    return [r for r in rows if schema is None or r['table_schema'] == schema]


def column_names(schema, table):
    _check_table(schema, table)
    return [r['column_name'] for r in _read('''SELECT column_name FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position''', (schema, table))]


def _check_table(schema, table):
    if schema not in SCHEMAS or not any(t['table_name'] == table and t['table_schema'] == schema
                                          for t in available_tables(schema)):
        raise ValueError('Table is not in the approved BankLab schemas')


def sample_rows(schema, table, limit=50):
    _check_table(schema, table)
    limit = max(1, min(int(limit), 500))
    from psycopg import sql
    return _read(sql.SQL('SELECT * FROM {}.{} LIMIT %s').format(sql.Identifier(schema), sql.Identifier(table)), (limit,))


def table_counts():
    """pg_class estimates only; counts are explicitly labelled estimates in UI."""
    return _read('''SELECT n.nspname AS schema, c.relname AS table_name,
              GREATEST(c.reltuples, 0)::bigint AS estimated_rows
              FROM pg_class c JOIN pg_namespace n ON c.relnamespace = n.oid
              WHERE n.nspname = ANY(%s) AND c.relkind IN ('r','p')
              ORDER BY n.nspname, c.relname''', (list(SCHEMAS),))


def find_counterparties(name_fragment):
    term = str(name_fragment).strip()[:80]
    if len(term) < 2:
        return {'error': 'Enter at least two characters'}
    # Deliberately do NOT expose is_subsidiary_of to the base agent.
    rows = _read('''SELECT party_id, legal_name, jurisdiction, entity_type
                     FROM silver.dim_counterparty WHERE legal_name ILIKE %s
                     ORDER BY legal_name LIMIT 15''', (f'%{term}%',))
    return {'source':'silver.dim_counterparty', 'results':rows}


def exposure_summary(entity_ids):
    """Raw financial column sums, grouped by currency; not a governed metric definition."""
    if not isinstance(entity_ids, list) or not (1 <= len(entity_ids) <= 60):
        return {'error': 'Provide a list of 1–60 counterparty IDs'}
    ids = list(dict.fromkeys(str(x) for x in entity_ids))
    if any(len(x) > 120 for x in ids):
        return {'error':'Invalid counterparty ID'}
    snapshot = _read('SELECT MAX(as_of_date) AS date FROM silver.fact_loan_facility')[0]['date']
    rows = _read('''SELECT borrower_party_id, currency, COUNT(*) AS facility_count,
                  SUM(commitment_amount) AS raw_commitment_amount,
                  SUM(drawn_amount) AS raw_drawn_amount,
                  SUM(undrawn_amount) AS raw_undrawn_amount
                  FROM silver.fact_loan_facility
                  WHERE borrower_party_id = ANY(%s) AND as_of_date = %s
                  GROUP BY borrower_party_id, currency
                  ORDER BY borrower_party_id, currency''', (ids, snapshot))
    output = []
    currency_totals = defaultdict(lambda: {'facility_count':0, 'raw_commitment_amount':Decimal(0),
                                          'raw_drawn_amount':Decimal(0), 'raw_undrawn_amount':Decimal(0)})
    for r in rows:
        t = currency_totals[r['currency']]
        t['facility_count'] += r['facility_count']
        for k in ('raw_commitment_amount','raw_drawn_amount','raw_undrawn_amount'):
            t[k] += r[k] or Decimal(0)
        output.append({k:(str(v) if isinstance(v, Decimal) else v) for k,v in r.items()})
    totals = [{'currency':ccy, **{k:(str(v) if isinstance(v,Decimal) else v) for k,v in values.items()}}
              for ccy, values in sorted(currency_totals.items())]
    return {'source':'silver.fact_loan_facility', 'grain':'borrower_party_id + currency',
            'as_of_date':str(snapshot),
            'warning':'Raw borrower-column totals; no approved exposure definition, intragroup elimination, netting or FX conversion is applied. Do not sum currencies.',
            'rows':output, 'currency_totals':totals, 'requested_party_ids':ids}


def base_data_contract():
    """Structural only, intentionally excludes relationships and business definitions."""
    return {'sources': ['silver.dim_counterparty', 'silver.fact_loan_facility'],
            'counterparty_fields': ['party_id','legal_name','jurisdiction','entity_type'],
            'loan_fields':['borrower_party_id','currency','commitment_amount','drawn_amount','undrawn_amount'],
            'notes':'Data columns are visible; measure meanings and group membership are not guaranteed.'}


def group_members(root_party_id, max_depth=20, max_rows=300):
    """Return observed parent hierarchy directly from authoritative Silver records.

    Uses bounded, parameterised recursive SQL; never reads Fluree instance data.
    An observed hierarchy is NOT proof of legally complete ownership/control.
    """
    import re
    from collections import deque
    root = str(root_party_id).strip().upper()
    if not re.fullmatch(r'CP-\d{4,}', root):
        return {'error':'Root must be a counterparty ID such as CP-0020'}
    max_depth = min(max(1, int(max_depth)), 30)
    max_rows = min(max(1, int(max_rows)), 1000)
    rows = _read('''
        WITH RECURSIVE hierarchy (party_id, legal_name, parent_party_id, depth, path) AS (
          SELECT c.party_id::text, c.legal_name::text,
                 c.is_subsidiary_of::text, 0, ARRAY[c.party_id::text]
          FROM silver.dim_counterparty c WHERE c.party_id = %s
          UNION ALL
          SELECT c.party_id::text, c.legal_name::text,
                 c.is_subsidiary_of::text, h.depth + 1,
                 h.path || c.party_id::text
          FROM silver.dim_counterparty c
          JOIN hierarchy h ON c.is_subsidiary_of::text = h.party_id
          WHERE h.depth < %s AND NOT c.party_id::text = ANY(h.path)
        )
        SELECT party_id, legal_name, parent_party_id, depth, path
        FROM hierarchy ORDER BY depth, party_id LIMIT %s
        ''', (root, max_depth, max_rows + 1))
    if not rows:
        return {'error':f'{root} does not exist in silver.dim_counterparty'}
    truncated=len(rows)>max_rows
    usable=rows[:max_rows]
    ids=sorted({str(x['party_id']).upper() for x in usable})
    evidence=[{'child':r['party_id'], 'parent':r['parent_party_id'],
               'predicate':'silver.dim_counterparty.is_subsidiary_of',
               'depth':int(r['depth']),
               'path':list(r['path']), 'source':'PostgreSQL (Silver)'}
              for r in usable if r['depth']>0]
    return {'source':'PostgreSQL silver.dim_counterparty',
            'root_party_id':root, 'party_ids':ids,
            'entities':[{'party_id':r['party_id'],'legal_name':r['legal_name'],
                         'depth':int(r['depth'])} for r in usable],
            'relationship_evidence':evidence,
            'relationship_rows_seen':len(evidence),
            'scope_verified':False,
            'bounded_query_exhausted':truncated or any(int(r['depth'])>=max_depth for r in usable),
            'warnings':[
                'Observed parent links are sourced from PostgreSQL; no entity/relationship nodes were read from Fluree.',
                'Silver hierarchy completeness, legal ownership/control and effective dates are not independently certified.',
                'No intragroup lending elimination or netting is performed.',
                *(['Hierarchy query may be truncated at row/depth limits.'] if truncated or any(int(r['depth'])>=max_depth for r in usable) else [])]}
