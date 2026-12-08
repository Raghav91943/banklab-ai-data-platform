**Update for v4:** See V4_CHANGELOG.md and FIBO_SETUP.md. The earlier v3 notes below describe the original fixes; the v4 entity-only graph and same-ledger FIBO adapter supersede portions of the old graph-view descriptions.

# BankLab code review — integrated v3

Reviewed original `app_marketplace.py`, `agent_tools.py`, `gemini_config.py`, `docker-compose.yml`, `dataproduct.yaml`, **`metrics.yaml`**, and **`load_fluree_graph.py`** supplied by the user.

## Main findings and decisions

1. **Actual Fluree relationship is `party/parent`.** The earlier add-on expected `fiboControllingParty`, so it could return root-only group membership with no descendants. The updated `fluree.py` queries the *stored* predicate and joins `party/partyId` to resolve actual stable identifiers. The v4 presentation queries **only** `party/parent` for the graph; facilities and covenants remain in PostgreSQL. Historical facility/covenant records, if present in Fluree, are not deleted. None of this loads FIBO OWL definitions; the graph remains an instance graph (ABox).
2. **Triple scan is not a safe basis for group scope.** Your loader writes many facility/covenant records. The first 1,000 arbitrary triples may not include all `party/parent` edges. The new group tool executes a dedicated bounded hierarchy query; it still warns when limits are hit and does not assert authoritative completeness.
3. **Four YAML metric expressions are available and included unchanged.** The uploaded formulas are retained in `reference/metrics.yaml` and used only if your project-local `metrics.yaml` is unavailable. No LLM-generated SQL or guessed formula is substituted.
4. **FX handling requires validation.** Each original formula uses `COALESCE(fx.rate_to_gbp, 1.0)`, which can silently treat a non-GBP facility as GBP if FX data are missing. New pre-execution checks block missing/duplicate/non-positive conversion rates, invalid GBP self-rates, duplicate facility IDs and missing critical amounts.
5. **Keep business-measure units distinct.** Exposure measures return GBP; weighted-average margin is basis points, not GBP.
6. **Do not confuse claims with attestation.** YAML says `certified_by` and `dataproduct.yaml` declares a historical DQ pass, but this code has not independently verified those assertions. A formula hash identifies a source expression, not factual correctness or regulatory certification.
7. **Your earlier agent tool schema has already been repaired.** `entity_ids` is an `ARRAY` with `items=STRING` in the uploaded `agent_tools.py`; the previous 400 schema failure should not be diagnosed as currently unresolved without a fresh test.
8. **Tool ablation is enforceable.** `metadata`, `semantics` and `graph` switches affect both Gemini tool declarations and Python dispatch. Data access remains common. No graph results or business definitions are leaked through the data-only tools.
9. **The original uploader is write-capable and needs caution.** `load_fluree_graph.py` posts batches without `raise_for_status()`/timeouts and prints only status codes. It also assigns `_id: "covenant"` for every covenant; depending on the running Fluree version this may request generated IDs, but it is not an application-level unique subject key. Re-running it could create duplicates unless the ledger enforces uniqueness/upsert semantics. The new add-on **does not rerun or replace the loader**; use the read-only graph audit first.
10. **Secrets were embedded in the original files.** Key/password values are intentionally not reproduced. The revised app requires environment variables, and the original hard-coded credentials should be rotated. Original Postgres/Fluree containers and the original Streamlit app remain untouched.

## Current integration boundaries

- PostgreSQL: `bank_datalab` schemas `bronze`, `silver`, `gold`, `meta`.
- Data dictionary: `meta.data_dictionary` with FIBO class/predicate text references.
- Metrics: YAML names `funded_exposure`, `committed_exposure`, `undrawn_commitment`, `weighted_average_margin`.
- Graph: original `http://localhost:8090/fdb/bank/cib/query` query dialect, relation names above.
- Gemini: configurable `gemini-3.8-flash`, fresh per-run conversation, trace of permitted function calls. Function response preserves call IDs and model content (including any thought-signature parts).
- Data product: original synthetic contract, clearly labelled declarative.

## Unverified claims / limitations

This environment cannot query the user's running Mac containers or make a live Gemini call using an exposed/reused key. The 25 offline tests validate contracts and mock flows, not production correctness. Complete group scope, currency reference data lineage, group intragroup eliminations and BCBS 239 conformance require independent acceptance checks. Use `python scripts/audit_graph_coverage.py` to check Silver-vs-Fluree link coverage without contaminating the graph-OFF agent path.

## Evaluation concept

Test identical exposure questions in four isolation modes; score against *independently verified* results. Record evidence completeness, supported entity resolution, measure selection, currency and snapshot correctness, unsupported conclusions, latency and token usage. Treat it as an **AI architecture experiment** rather than a benchmark performance claim before actual scored runs.

## v3.1 — SDK function-call response compatibility (2026-11-03)

**Observed Mac error:** `from_function_response() got an unexpected keyword argument 'id'` after Gemini authentication succeeded.

**Root cause:** The Google Gen AI SDK `types.Part.from_function_response()` helper accepts only `name` and `response`, even though `types.FunctionResponse` contains an optional `id` for matching model function calls.

**Fix:** Construct `types.FunctionResponse(name=..., response=..., id=...)` and wrap it with `types.Part(function_response=...)`. This preserves matching function-call IDs without passing unsupported arguments to the helper.

A regression test now uses a strict mock of the SDK helper signature and verifies that the call ID is retained. This is an offline fix: a live Gemini request still needs to validate the full round trip on the user's Mac.
