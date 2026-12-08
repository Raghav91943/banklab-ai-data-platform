# BankLab v4 — entity-centric graph with FIBO in the existing ledger

## Why this architecture?

- Keep **all facilities, covenants, exposure calculations, snapshots and rates in PostgreSQL**.
- Query **only the `party` hierarchy as banking instance nodes** in Fluree `bank/cib`.
- Add a small, audited **FIBO term/axiom/mapping subset** in the **same** ledger, under new `fiboTerm`, `fiboAxiom`, `fiboMap` collections. These are *ontology nodes*, not facility/covenant banking-data nodes.
- Keep **metadata and mapping claims** in `meta.data_dictionary` and `metrics.yaml`; `fiboMap` records are additional verified links to published ontology terms, not a replacement for PostgreSQL.
- Agent uses `get_metadata`, `get_semantics`, `get_group_members`, `resolve_fibo_context`, and `query_governed_metric` as permissions allow.
- Existing historical facility/covenant nodes, if previously loaded into Fluree, **are not deleted**. BankLab v4 ignores them. No reloading of loan/covenant data into Fluree.

**Ontology limitation:** This is a selected and literal TBox representation (classes, properties, labels, definitions and direct subclass/domain/range axioms) from official FIBO. Fluree v1 is not automatically an OWL reasoner; no inference is implied. Ontology prefix claims in the original YAML can be unresolved, in which case we show that explicitly.

## Installation — no replacement of your old app

Place the `banklab_poc_addon` directory inside `~/bank-data-lab/`. If you had the v3.1 add-on, this package replaces the **add-on files only**, not your original `app_marketplace.py`, `agent_tools.py`, `docker-compose.yml` or database.

```bash
cd ~/bank-data-lab/banklab_poc_addon
source .venv/bin/activate
python -m pip install -r requirements_poc.txt -r requirements_fibo.txt
```

If you haven't downloaded the **official fixed FIBO source** yet:

```bash
git clone --depth 1 --filter=blob:none --sparse --branch master_2026Q2 https://github.com/edmcouncil/fibo.git reference/fibo_source
cd reference/fibo_source
git sparse-checkout set BE FBC FND LOAN
cd ../..
```

If it already exists, do not re-clone. Verify it is the expected release before proceeding.

## Stage 1 — parse and inspect (READ ONLY)

```bash
python scripts/fibo_bridge.py prepare
python scripts/fibo_bridge.py import
python -m pytest -q tests
```

`prepare` reads the official RDF files, audits your `meta.data_dictionary` and `metrics.yaml` mappings, and creates `ontology/build/fibo_slice.json` as a **local preview**. `import` without `--apply` is a dry run. Review `mappings` statuses; do not treat candidate name matches as verified IRIs.

## Stage 2 — safe local Docker backup before any ledger changes

From the project root, with Docker running, use the volume mount defined in your `docker-compose.yml`:

```bash
cd ~/bank-data-lab
docker compose stop fluree
docker run --rm --volumes-from bank_fluree -v "$PWD:/backup" alpine sh -c 'tar -czf /backup/fluree-before-fibo.tar.gz -C /var/lib/fluree .'
docker compose start fluree
ls -lh fluree-before-fibo.tar.gz
```

The backup is made while Fluree is stopped to avoid inconsistent volume files. Make sure the archive is nonempty, and do not overwrite a previous backup. Keep it local. If the volume configuration differs, check `docker inspect bank_fluree` before proceeding.

## Stage 3 — controlled import into EXISTING bank/cib (WRITES)

Only after inspecting the dry run **and verifying your backup**:

```bash
cd ~/bank-data-lab/banklab_poc_addon
source .venv/bin/activate
python scripts/fibo_bridge.py import --apply --ack-existing-ledger
python scripts/fibo_bridge.py verify
python scripts/audit_graph_coverage.py
```

`--apply` is the only path that changes the ledger. The preflight checks the original parties and parent-edge counts, existing collection/predicate names, and refuses overwriting any existing `fiboTerm/fiboAxiom/fiboMap` collections. It then transacts **new ontology collections and terms only**, verifies them, and compares original party/parent counts before/after.

**Batch imports are not atomic across batches.** If one fails, STOP and share the sanitized error. Do not rerun `--apply` blindly: a partial import needs inspection/recovery from the backup.

## Stage 4 — see ontology and test agent

```bash
streamlit run app_poc.py --server.port 8503
```

Use the sidebar page **FIBO Ontology** to see terms, axioms, mapping audit and the live lookup. In **Agent Lab**, switch all capabilities ON and ask:

> Explain how BankLab defines committed exposure, show its FIBO mapping validation and identify the parties in the CP-0006 group before calculating the governed GBP total.

The tool `resolve_fibo_context(search_term)` joins the local audit to PostgreSQL metadata and exact Fluree ontology term definitions. The agent never gets model-authored SQL or unbounded arbitrary Fluree queries.

## Expected limitations

1. The complete FIBO ontology is not loaded; only a **selected subset** with direct axioms.
2. Original `fibo-loan-ln:CommittedAmount` and similar references **may not match real published IRIs**. They remain unresolved until verified and explicitly corrected; no guessed equivalences.
3. We do not auto-assert that `party` instances belong to a formal FIBO class, or derive ownership/control automatically. That requires a reviewed model mapping and instance typing in the next iteration.
4. 55 visible group links do not independently prove legal ownership coverage. The agent must disclose that.

Sources:
- https://github.com/edmcouncil/fibo/releases/tag/master_2026Q2
- https://docsarchive.flur.ee/docs/overview/schema/overview/
- https://docsarchive.flur.ee/docs/overview/transact/basics/
