# BankLab v4 — entity-focused Fluree architecture

## Changes from v3.1 and the separate-ledger FIBO bridge

1. **One existing ledger**: the ontology importer targets only `bank/cib` and creates namespaced `fiboTerm`, `fiboAxiom`, `fiboMap` collections alongside existing `party` records.
2. **No new banking loan graph**: agent retrieves only `party/parent` relationships from Fluree. Facilities, covenants and financial calculations are read from PostgreSQL. Old Fluree facility/covenant records are not removed or trusted by the agent.
3. **Mapping activation**: Python extracts mappings from `meta.data_dictionary` and `metrics.yaml`, and validates them against a pinned FIBO release. The new agent tool `resolve_fibo_context` joins the audited exact IRI to live FIBO term/axiom records in `bank/cib`; unresolved mappings remain unresolved.
4. **Strict permission model**: the ontology resolver is available only when metadata, semantics and graph are all ON. The executor enforces the same rule independently of the model.
5. **Safe loader**: import has a dry-run default, requires `--apply --ack-existing-ledger`, rejects existing ontology schema collisions, checks party and hierarchy counts before/after, and does not delete data. Multiple transactions are not atomic as a group; make a backup first.
6. **Streamlit**: Fluree graph view shows party hierarchy only. The FIBO sidebar page now reads the ontology from the existing ledger, provides a mapping audit, and can exercise the agent's ontology lookup manually.
7. **No reasoning claim**: literal imported direct OWL axioms are graph records. No automatic OWL inference, ownership/control resolution, or independent regulatory certification.

## Unchanged
- Original `app_marketplace.py` and `agent_tools.py` (the add-on is independent).
- PostgreSQL Bronze/Silver/Gold and your `meta.data_dictionary` structure.
- Original committed/funded/undrawn/margin formulas in `metrics.yaml`.
- Legacy Fluree HTTP API (`/fdb/bank/cib/query`, `/transact`).
- Gemini SDK function-response regression fix from v3.1.

## What to test on your Mac
1. `python scripts/fibo_bridge.py prepare` — counts and mapping audit.
2. `python scripts/fibo_bridge.py import` — dry run.
3. Back up Docker Fluree volume, then `python scripts/fibo_bridge.py import --apply --ack-existing-ledger`.
4. `python scripts/fibo_bridge.py verify` and `python scripts/audit_graph_coverage.py`.
5. Streamlit FIBO Ontology page → Resolve `committed_exposure`; Gemini Agent Lab with all switches ON.

Only **offline** tests were run during this package build. The container creating this package has not connected to your Mac's Postgres, Fluree or Gemini API.
