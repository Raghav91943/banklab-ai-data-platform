# BankLab Redesign v0.2 — Stage 1: Visible Bronze / Silver / Gold data

**This replaces the Stage 1 v0.1 ZIP.** It is still a standalone preview app on port 8504 and does not alter the v4.5.1 app (`app_poc.py`) or existing `silver.fact_loan_facility`, `silver.dim_counterparty`, `silver.ref_fx_rates`, `metrics.yaml` or Fluree ontology.

## What changed in the UI

The previous Stage 1 UI had an overview, a combined before/after table and a Gold view largely hidden in an expander. That did not clearly show the three data layers.

This release displays:

1. **Three data previews side by side**, from the same actual PostgreSQL batch, with Bronze, Silver and Gold clearly labelled.
2. **Bronze — Actual raw records:** the full displayed batch, including original dirty values, duplicate records, missing IDs, bad borrower references and bad currency. Toggle to show only deliberately faulty records.
3. **Silver — Actual validated records:** clean rows with actual original Bronze currency, corrected flag and DQ rule IDs. Quarantined/duplicate rows are excluded.
4. **Gold — Actual curated data:** business-ready detailed facility rows (borrower names, GBP-translated amounts), plus a visible currency exposure aggregation and chart.
5. **Follow one record:** choose any Bronze record and view its actual Bronze, Silver and Gold state, and rule-event evidence. Quarantined/excluded records correctly show missing downstream rows.
6. **DQ rules & outcomes:** rule definitions, actual counts by rule and a full list of Bronze row decisions.

All displayed records are queried from actual PostgreSQL objects with a batch filter. No illustrative rows are invented by the Streamlit UI. Up to 2,000 rows per layer are shown, and the UI warns if a batch is larger.

### Database objects (unchanged from v0.1)

- `bronze.banklab_v2_facility_raw`: replayed synthetic raw records plus injected defects
- `silver.banklab_v2_facility_validated`: accepted and standardised records
- `gold.banklab_v2_credit_facilities`: read-only curated detailed facility view
- `gold.banklab_v2_exposure_by_currency`: read-only aggregate view
- `meta.banklab_v2_row_outcomes`, `meta.banklab_v2_dq_events`, `meta.banklab_v2_batches`: audit and reconciliation

**Provenance note:** Because the original upstream Bronze source was not included in the historical project, this Stage 1 pipeline replays synthetic Silver into a separate Bronze demonstration and introduces explicit DQ defects. It is a transparent test of Medallion processing, not an assertion that we ingested genuine original Bronze data.

## Install on Mac

After downloading `BankLab_Redesign_Stage1_v0_2_Three_Layers.zip`:

```bash
cd ~/bank-data-lab
unzip -o ~/Downloads/BankLab_Redesign_Stage1_v0_2_Three_Layers.zip -d ~/bank-data-lab
cd banklab_poc_addon
source .venv/bin/activate
python -m pytest -q tests/test_redesign_medallion_stage1.py tests/test_redesign_visible_layers_v0_2.py
```

If you **already ran v0.1 `--apply` successfully**, the records and Gold views already exist. You do not need to rerun `--apply` just to use the updated UI.

If you **haven't created the demo batch yet**, preview first (read-only):

```bash
python -m banklab_poc.redesign_medallion
```

Then, after reviewing the preview, apply the isolated demonstration once:

```bash
python -m banklab_poc.redesign_medallion --apply
```

`--apply` changes only the new demonstration tables and views; a DB account with appropriate CREATE/INSERT permissions is required. The command refuses to publish when source quality or the 30 Sep 2026 independent Williams Group benchmark does not match.

Start (or restart) the redesigned app:

```bash
streamlit run app_redesign.py --server.port 8504
```

Open http://localhost:8504, choose **1 · Medallion & Data Quality**. The three layers appear near the top. Select **Follow one record** to compare the row-level lineage. If a previous app instance is running, stop it with Ctrl+C before restart.

## Validation and limitations

- 113 offline tests passed in the combined BankLab source workspace, including five new explorer/UI-focused tests. **No live Mac/PostgreSQL/Streamlit acceptance test was performed here**.
- Existing BankLab v4.5.1 baseline and its independent GBP 679.35M / 22-facility benchmark remain protected.
- Gold consists of a **view** (facility-grain data) and **aggregation view**, not a separately materialised fact table.
- The fixture is reproducible, idempotent per snapshot, and append-only; no full upstream ingestion or SCD logic is claimed.
- Only Tab 1 is active; tabs 2–6 remain explicitly marked as planned.
