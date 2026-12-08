"""Offline contract tests for read-only three-layer PostgreSQL evidence explorer."""
from pathlib import Path
import pytest

from banklab_poc import redesign_explorer as exp


BATCH = 'banklab-v2-medallion-2026-09-30'


def test_real_layer_queries_are_parameterised_and_separate(monkeypatch):
    seen = []

    def fake_read(sql, params=None):
        seen.append((sql, params))
        return [{'source_record_id': 'B00001'}]

    monkeypatch.setattr(exp.pg, '_read', fake_read)
    for name, table in [('bronze','bronze.banklab_v2_facility_raw'),
                        ('silver','silver.banklab_v2_facility_validated'),
                        ('gold','gold.banklab_v2_credit_facilities')]:
        assert exp.layer_rows(name, BATCH) == [{'source_record_id':'B00001'}]
        sql, params = seen[-1]
        assert table in sql
        assert 'batch_id=%s' in sql
        assert params == (BATCH, exp.MAX_DISPLAY_ROWS)
        assert 'LIMIT %s' in sql
        assert 'DELETE ' not in sql.upper()


def test_layer_is_allowlisted_and_page_size_bounded(monkeypatch):
    calls = []
    monkeypatch.setattr(exp.pg, '_read', lambda q,p: calls.append((q,p)) or [])
    with pytest.raises(ValueError, match='Layer'):
        exp.layer_rows('silver; DROP TABLE meta.x', BATCH)
    with pytest.raises(ValueError, match='batch'):
        exp.layer_rows('silver', 'bad-batch')
    exp.layer_rows('bronze', BATCH, limit=999999)
    assert calls[-1][1][1] == exp.MAX_DISPLAY_ROWS


def test_full_dq_and_gold_queries_are_read_only(monkeypatch):
    calls = []
    monkeypatch.setattr(exp.pg, '_read', lambda q,p=None: calls.append((q,p)) or [{'row_count':3}])
    assert exp.gold_count(BATCH) == 3
    exp.gold_currency_summary(BATCH)
    exp.dq_rule_counts(BATCH)
    exp.dq_outcomes(BATCH)
    assert len(calls)==4
    assert all(q.strip().upper().startswith('SELECT') for q,_ in calls)
    assert all(p==(BATCH,) for _,p in calls)


def test_record_journey_returns_missing_stages_as_none(monkeypatch):
    calls = []
    def fake_read(sql, params):
        calls.append((sql,params))
        if 'FROM bronze.banklab_v2_facility_raw' in sql:
            return [{'source_record_id':'DQ-MISSING-ID','outcome':'QUARANTINED'}]
        if 'FROM meta.banklab_v2_dq_events' in sql:
            return [{'rule_id':'DQ03','action':'QUARANTINED','detail':'missing facility ID'}]
        return []
    monkeypatch.setattr(exp.pg, '_read', fake_read)
    result = exp.record_journey(BATCH, 'DQ-MISSING-ID')
    assert result['bronze']['outcome']=='QUARANTINED'
    assert result['silver'] is None
    assert result['gold'] is None
    assert result['events'][0]['rule_id']=='DQ03'
    assert len(calls)==4
    assert all(p==(BATCH, 'DQ-MISSING-ID') for _,p in calls)


def test_app_exposes_actual_three_layers_and_trace():
    app = Path(__file__).resolve().parents[1] / 'app_redesign.py'
    src = app.read_text(encoding='utf-8')
    assert "explorer.layer_rows('bronze'" in src
    assert "explorer.layer_rows('silver'" in src
    assert "explorer.layer_rows('gold'" in src
    assert 'Three layers — actual data at a glance' in src
    assert 'Bronze — Actual raw records' in src
    assert 'Silver — Actual validated records' in src
    assert 'Gold — Actual curated data' in src
    assert 'Follow one record' in src
    assert 'explorer.record_journey' in src
    assert 'st.dataframe' in src
    assert 'st.json' in src
    assert 'Gold: exposure aggregated by currency' in src
    assert 'app_poc.py' not in src
