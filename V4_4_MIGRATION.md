# BankLab v4.4 | Fluree - FIBO Ledger

**Goal:** Banking facts/relationships remain in PostgreSQL; FIBO terms, direct axioms and audited mapping records are read from a separate **ontology-only** Fluree ledger. This is a targeted FIBO *slice*, not all of FIBO, and no OWL inference is enabled.

## What v4.4 changes

1. The five marketplace tabs remain; tab 3 is renamed **Fluree - FIBO Ledger** and now shows actual ontology terms, definitions, axiom relationships and mapping counts, not the CP-xxxx instance graph.
2. The agent's existing `get_group_members` tool now uses a bounded, parameterised `WITH RECURSIVE` query against `silver.dim_counterparty.is_subsidiary_of` in PostgreSQL. The group tool returns observed entity IDs, names, paths, and limitations. `query_governed_metric` remains unchanged.
3. The experiment sidebar now has four independent capabilities: **Metadata**, **Governed business measures**, **Relationship context (PostgreSQL)**, **FIBO ontology (Fluree)**. The `resolve_fibo_context` tool is exposed only with Metadata+FIBO ON; it no longer requires business measures or the relationship tool.
4. There are **no automatic database writes, deletions or ledger operations** from installing the zip, tests, or Streamlit. A separate CLI creates a new ledger only when explicitly approved.

### Why create a new ledger instead of deleting records from `bank/cib`?

The old ledger already contains party objects and parent links alongside our 131 FIBO term records, 119 direct axioms and seven exact mapping records. Deleting banking instances from it would risk damaging a known-good POC and its history. A clean `bank/fibo` ledger can contain only the selected ontology/mapping collections. The old `bank/cib` remains intact as a rollback reference.

## Installation (from `~/Downloads/BankLab_FIBO_Ledger_v4_4.zip`)

Stop Streamlit first (Ctrl+C in its Terminal window). From a **new Terminal**, run:

```bash
cd ~/bank-data-lab
cp banklab_poc_addon/app_poc.py banklab_poc_addon/app_poc.py.backup_v4_3
cp banklab_poc_addon/banklab_poc/agent.py banklab_poc_addon/banklab_poc/agent.py.backup_v4_3
unzip -o ~/Downloads/BankLab_FIBO_Ledger_v4_4.zip -d ~/bank-data-lab
cd banklab_poc_addon
source .venv/bin/activate
python -m pytest -q tests/test_v4_4.py
```

Do **not** delete `bank/cib`. The v4.4 read-only app can initially use the old ledger's FIBO records, but this is **not** yet an ontology-only physical ledger until steps below are completed.

## Separate ontology-only Fluree ledger (manual action)

**Before writing:** confirm that Docker Fluree is running and your existing Fluree volume backup is available; verify `ontology/build/fibo_slice.json` exists from the earlier FIBO import. Do not post credentials or the `.env` file.

1. Review what will be created (dry run; no HTTP writes):

```bash
python scripts/migrate_fibo_only_v4_4.py
```

2. After confirming the plan and backup, create `bank/fibo` and copy ontology records into it. This executes **new-ledger creation and import only**, never deletes/replaces `bank/cib` or modifies PostgreSQL:

```bash
python scripts/migrate_fibo_only_v4_4.py --apply --ack-new-ledger
```

3. Verify it (read-only):

```bash
python scripts/migrate_fibo_only_v4_4.py --verify
```

For our prepared FIBO slice, expect 131 terms, 119 direct axioms and seven mapping records **if using the identical existing manifest**. The script checks for absence of party/facility/covenant schema in the new ledger. Any count mismatch is a failure; stop and diagnose rather than rerunning an incomplete import. The legacy v1 Fluree API uses `/fdb/new-db`, `/fdb/.../transact` and `/fdb/.../query`; if you are running a different Fluree version, **stop** instead of trying unreviewed endpoints.

4. Open the local add-on `.env` file and set or replace the following value (do not change the original Docker compose file):

```text
BANKLAB_FLUREE_LEDGER=bank/fibo
```

Then restart Streamlit:

```bash
streamlit run app_poc.py --server.port 8503
```

Open tab **Fluree - FIBO Ledger** and click **Inspect live FIBO ledger**. Ensure `bank/fibo` is displayed and term/axiom/map counts match the verified output.

## Validation questions (CP-0020)

Ask Gemini:

> What is the committed exposure to CP-0020 including all subsidiaries at the current loaded snapshot? Retrieve group membership from PostgreSQL, run the approved committed_exposure measure, and check relevant FIBO mapping status in Fluree. Show evidence and limitations.

Expected *benchmark* for synthetic **2026-09-30** snapshot if your source tables are unchanged: **seven parties, 22 facilities, GBP 679,350,000**. The model may not retrieve FIBO if it does not deem it relevant; specify ontology evidence explicitly when testing ontology contributions. Its group membership evidence must now cite `silver.dim_counterparty.is_subsidiary_of`, **not Fluree `party/parent`**.

Compare FIBO ON/OFF, relationship ON/OFF and measures ON/OFF independently. None of these changes independently verifies the completeness of a legal ownership/control hierarchy; our source relationship is a synthetic `is_subsidiary_of` attribute, not a verified FIBO `hasControllingParty` assertion.

## What is NOT implemented

- Whole FIBO/OWL import closure; OWL reasoning/inference
- Automatic translation of arbitrary PostgreSQL SQL schema to FIBO RDF concepts
- MCP or Fluree virtual SQL graph integrations
- Historical as-of-date filtering in the metric compiler (it still selects the latest snapshot)
- Production certification of metric definitions, regulatory compliance or hierarchy completeness
- Physical removal of historical banking-instance records from `bank/cib` (intentionally preserved)

## Rollback

Stop Streamlit. Restore `app_poc.py.backup_v4_3` and `agent.py.backup_v4_3` if needed, and replace `BANKLAB_FLUREE_LEDGER=bank/fibo` with `bank/cib` in the add-on `.env`. Leave the new `bank/fibo` ledger untouched. No rollback should require database deletion.
