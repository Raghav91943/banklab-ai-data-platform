# BankLab v3 — Governed AI Data Enablement POC

A **read-only, non-destructive Streamlit add-on** to your existing synthetic CIB BankLab. It does not overwrite `app_marketplace.py`, change your PostgreSQL data, rebuild Docker, or write to Fluree.

It demonstrates one architectural question: **How much do physical metadata, governed business measures and a relationship graph improve Gemini's credit-exposure responses?** Each capability can be disabled at both the Gemini tool declaration and Python dispatcher level.

## What's in the application

| Streamlit section | Contents |
|---|---|
| Architecture | Bronze → Silver → Gold + metadata/FIBO references + Fluree instances → agent |
| Bronze / Silver / Gold | Live PostgreSQL table discovery, safe read-only sampling, column inventory |
| Metadata & lineage | Existing `meta` tables and YAML catalogues, lineage, dictionary |
| FIBO mapping | `meta.data_dictionary` field mappings + the **exact** supplied metric definitions |
| Fluree graph | Interactive parent/child tree, facility → borrower/lender, covenant → facility |
| Gemini Agent Lab | Independent metadata, business semantics and graph ON/OFF controls; tool traces |
| Compare & evaluate | Run identical question across four tool configurations and export actual results |
| Data product | Existing YAML product definition; SLAs are presented as claims, not measured evidence |

### Actual uploaded artifacts used

- `metrics.yaml`: original 4 expressions for funded exposure, committed exposure, undrawn commitment and weighted-average margin. An **unchanged** copy is in `reference/metrics.yaml` for local fallback; the original project file overrides it.
- `load_fluree_graph.py`: inspected to confirm graph predicate names. Its writer code, containing an embedded password, is **not bundled or run**. The POC only reads Fluree.
- `agent_tools.py` and `app_marketplace.py`: reviewed for column names, existing agent calls and medallion tables; neither is overwritten.
- `dataproduct.yaml`: existing product contract in `reference/dataproduct.yaml`.
- `docker-compose.yml`: retained unchanged in your existing project.

## Installation on your Mac

Assumes your existing Docker Postgres and Fluree containers work and Python 3.10+ is installed. Unzip the archive so the folder appears as `~/bank-data-lab/banklab_poc_addon/`.

```bash
cd ~/bank-data-lab/banklab_poc_addon
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements_poc.txt
cp .env.example .env
```

Edit `.env` **on your Mac** (do not share it). Set:

- `BANKLAB_PG_DSN`: connection for a read-only PostgreSQL account to database `bank_datalab`.
- `GEMINI_API_KEY`: newly rotated key; the previous source upload contained a hard-coded key.
- `BANKLAB_FLUREE_API=legacy`: your loader and original agent use `/fdb/bank/cib/*`.
- `BANKLAB_SOURCE_DIR=..`: parent directory containing your original `metrics.yaml` and `dataproduct.yaml`. The packaged copies are only fallbacks.

If you have not created a read-only PostgreSQL account, execute the following statements **as a local database administrator**, replacing the placeholder with a newly chosen secret:

```sql
CREATE ROLE banklab_poc_readonly LOGIN PASSWORD '<new-unique-secret>';
GRANT CONNECT ON DATABASE bank_datalab TO banklab_poc_readonly;
GRANT USAGE ON SCHEMA bronze, silver, gold, meta TO banklab_poc_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA bronze, silver, gold, meta TO banklab_poc_readonly;
```

The password in your original Docker Compose file was exposed in the chat. Rotate it for any environment you will use beyond an isolated disposable demo, and secure the Docker configuration. Do not commit secrets to Git.

### Diagnostics and launch

```bash
docker ps
python -m pytest -q
python scripts/diagnose.py
python scripts/audit_graph_coverage.py
streamlit run app_poc.py --server.port 8503
```

Open **http://localhost:8503**. Your original Streamlit app can remain on port 8502. The application does **not** show fake status indicators or substitute synthetic database results if a service is unavailable.

If you do not intend to run the graph reconciliation every time, you can skip `audit_graph_coverage.py`; it is a read-only optional verification step.

## Your actual source relationships (important correction)

The original loader stores:

```text
party/parent:                 child counterparty → parent counterparty
facility/borrower:           facility → borrowing counterparty
facility/lender:             facility → lending counterparty
covenant/facility:           covenant → facility
```

The previous POC searched for a `fiboControllingParty` predicate. That was **not** the relationship written by your loader, so it could incorrectly show an empty corporate hierarchy. The new adapter makes **targeted FlureeQL joins against `party/parent` and stable ID predicates**. It no longer attempts to infer a complete group using the first 1,000–3,000 unrelated triples, which could omit relationships when the graph also contains loans and covenants.

The UI includes a **live graph** and an independent `audit_graph_coverage.py` command comparing Fluree edges with Silver source relationships. The audit runs **outside the agent**, so graph-OFF experiments are not secretly informed by Silver hierarchy columns. An audit mismatch is diagnostic, not automatic proof of data error; snapshots and loading order matter.

Fluree has several incompatible API generations. This build targets the legacy API actually shown in your code. For new Fluree endpoints, the modern setting uses the shared `/v1/fluree/query` endpoint with a JSON-LD `from` clause, but completeness in that fallback is not guaranteed. Test against your installed version before presenting results.

## The four original metrics

| YAML key | Business definition | Unit in result |
|---|---|---|
| `funded_exposure` | Sum of drawn principal converted to GBP using source FX | GBP |
| `committed_exposure` | Sum of contractual facility commitment converted to GBP | GBP |
| `undrawn_commitment` | Sum of commitment minus drawn principal, converted to GBP | GBP |
| `weighted_average_margin` | Exposure-weighted loan margin | basis points (bps) |

The expression strings in `reference/metrics.yaml` are **bit-for-bit identical** to the uploaded file. Gemini never composes the SQL formula. It can request only an allowlisted metric/grouping/entity filter; Python executes the source-defined expression.

**Safety fix for the original SQL:** All four formulas contain `COALESCE(fx.rate_to_gbp, 1.0)`. The application now checks that every non-GBP currency has **exactly one positive GBP rate** at the selected snapshot date; otherwise it does **not** run the metric. It also checks for multiple GBP rates, invalid GBP self-conversion, missing critical values and duplicate facility IDs. The expressions remain unchanged. Validate that these controls match the real schema and feed semantics when running locally.

The metrics are *source-declared as governed*. A SHA fingerprint proves that a formula string can be identified, **not** that BCBS 239 compliance, FIBO alignment, quality, FX methodology, eliminations or model answers are independently certified.

## Experiment design

| Configuration | Metadata | Business semantics | Fluree graph | Base columns |
|---|---|---|---|---|
| A — Data only | OFF | OFF | OFF | ON |
| B — Data + metadata | ON | OFF | OFF | ON |
| C — Data + metadata + semantics | ON | ON | OFF | ON |
| D — All capabilities | ON | ON | ON | ON |

Try this question in the **Compare & evaluate** tab:

> What is the total committed exposure in GBP for CP-0006 and all subsidiaries shown in Fluree? Show the entity IDs, relationship evidence, snapshot and calculation controls. If a capability is unavailable, explain the limitation.

A/B cannot use the approved metric or graph. C can run the approved metric but cannot establish the subsidiary scope. D can retrieve Fluree group descendants and compute the source-defined approved metric for that set (if all validation checks pass). The graph still only establishes observed relationships; do not claim that Fluree alone proves all legal control relationships or eliminates intercompany loans.

The agent calls a fresh, independent Gemini conversation for every run. ON/OFF switches remove tool declarations **and** block calls in the Python dispatcher. The human UI stays inspectable and does not imply agent permissions. Results include exact tool calls, outputs, latency and token usage. Use independently checked ground truth to score accuracy; do **not** interpret fluency as correctness.

## Batch evaluation

There are 30 sample questions in `evaluation/questions.csv`, not invented answers. Run a small real test first to manage API spend:

```bash
python evaluation/run_batch.py --limit 2 --cases A D
```

This produces `evaluation/runs.jsonl` containing observed responses. Your team should independently verify the answers against Silver data, graph coverage checks and documented metric requirements before scoring. The POC does not label unreviewed results as accurate.

## Learning path (read in this order)

1. `banklab_poc/postgres.py`: data access, safe SQL sampling, raw currency-separated sums.
2. `banklab_poc/catalog.py`: physical metadata vs approved business definitions and FIBO mappings.
3. `banklab_poc/certified_metrics.py`: original YAML formula selection, latest snapshot and FX/DQ controls.
4. `banklab_poc/fluree.py`: **actual parent relationship joins** and group traversal.
5. `banklab_poc/graph_viz.py`: colour-coded counterparty/facility/covenant nodes from Fluree results.
6. `banklab_poc/agent.py`: explicit tool contracts, feature isolation and Gemini function-call loop.
7. `app_poc.py`: presentation layer wiring.
8. `tests/test_loaded_source_contracts.py`: regression checks for your actual source data contracts.

## What is verified and what is not

- **Verified offline:** source parsing, Python compilation, 25 mock/offline regression tests, checksum identity of metrics YAML.
- **Not verified here:** direct connectivity to your Mac's PostgreSQL/Fluree, installed Fluree version, schema/role permissions, live Gemini API results, or actual POC answer accuracy.
- This is a **local single-user POC**, not a bank-production application. Production needs architecture/security approvals, authentication, policy-filtered data access, formal metadata contracts, testing and observability.

## Gemini SDK compatibility fix — v3.1

If version 3 produced `from_function_response() got an unexpected keyword argument 'id'`, replace `banklab_poc/agent.py` with the updated file in this package. Restart Streamlit. The fix preserves function-call IDs in `types.FunctionResponse` while avoiding the unsupported `id` parameter of `types.Part.from_function_response`. No changes are needed to `.env`, PostgreSQL or Fluree.


## v4 entity-only Fluree + same-ledger FIBO integration

This add-on supersedes the previous experimental separate-ledger FIBO instructions. See **FIBO_SETUP.md** for the safe import procedure into the existing `bank/cib` ledger, and for the metadata+mapping+ontology agent tool. BankLab no longer queries facility/covenant objects from Fluree; all financial facts remain in PostgreSQL. Historical nodes may still exist in Fluree until an independently reviewed cleanup.
