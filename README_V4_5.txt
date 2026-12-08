BankLab v4.5 — FINAL FEATURE SCOPE: Discovery-First Governed Agent (Approach C)
===============================================================================

What this update does
---------------------
This patch adds a second, discovery-first Gemini agent WITHOUT modifying the
existing v4.4.2 direct-tool agent, PostgreSQL schema, Fluree ledger or metrics.yaml.
Streamlit offers C (default) and B (existing direct-tool baseline).

C receives only THREE generic tool declarations:
  1. discover_data_products(query)
  2. inspect_data_product(product_id)
  3. execute_governed_request(product_id, operation, parameters_json)

The discovered data product contract advertises approved operations:
  lookup_entity, resolve_group, calculate_measure, raw_facility_summary,
  validate_fibo_mapping.

The model knows nothing about silver.fact_loan_facility, source-specific APIs or
metric names BEFORE discovery. The Python service is responsible for mapping
approved contract operations to known PostgreSQL / Fluree / metrics.yaml tools.
This is product discovery within a server-owned, POC catalogue, NOT automatic
arbitrary data-source discovery and NOT arbitrary SQL generation.

Governance controls that remain in Python, independent of the prompt:
- Can't consume a product before discovering then inspecting it.
- Can't call operations not advertised by the product contract.
- Four metadata/measures/relationships/FIBO switches enforce server-side access.
- Simulated local credit_analyst role. The model cannot provide/change roles.
- The agent cannot specify an arbitrary SQL query, registry file, server or URL.
- Group exposure requires fresh PostgreSQL hierarchy evidence and exactly matching
  entity IDs; otherwise the gateway denies the calculation.
- If relationship context is OFF, only one explicitly named / supplied entity
  may be evaluated, with an entity-only partial-scope caveat.
- A date explicitly stated as ISO or e.g. '30 September 2026' is checked against
  the latest-snapshot result even if Gemini omits it from parameters.
- No FIBO OWL reasoning, legal-control completeness certification or actual
  banking role/identity federation has been implemented.

What did NOT change
-------------------
- Existing BankLab v4.4.2 agent, governed SQL metrics and their formulas
- PostgreSQL schema or stored data; read-only queries only
- Fluree bank/fibo or legacy bank/cib; no writes or migrations
- GEMINI_API_KEY or .env; no credential changes
- Existing five marketplace tabs
- No LangChain / LangGraph / MCP dependency; custom Python + Gemini SDK

Install on your Mac (stop Streamlit with Control+C first)
--------------------------------------------------------
Ensure BankLab v4.4.2 is already installed; if not, apply that small patch first.

cd ~/bank-data-lab
cp banklab_poc_addon/app_poc.py banklab_poc_addon/app_poc.py.backup_v4_4_2
unzip -o ~/Downloads/BankLab_Discovery_First_v4_5.zip -d ~/bank-data-lab
cd banklab_poc_addon
source .venv/bin/activate
python -m pytest -q tests/test_discovery_first_v4_5.py tests/test_v4_4.py tests/test_v4_4_2_optimisation.py

Restart the same app (no extra service or DB setup):
unset GEMINI_API_KEY GOOGLE_API_KEY
streamlit run app_poc.py --server.port 8503

Use Gemini Agent tab
--------------------
- Pick C · Discovery-first (new); all four context controls ON.
- Ask a BUSINESS question with no tool or source names:
  What is our total committed exposure to Williams and Sons Group, including
  all its subsidiaries, as of 30 September 2026? Please explain how you
  arrived at the figure and any limitations.
- Expected independently tested benchmark: 7 entities, 22 facilities,
  GBP 679,350,000; SQL hierarchy from PostgreSQL. The ontology/mapping is
  accessible from bank/fibo, but it need NOT be queried on every calculation.
- Expand Evidence and full tool trace. The expected agent workflow is:
  discover_data_products → inspect_data_product → execute_governed_request
  (lookup_entity / resolve_group / calculate_measure, in model-chosen order).
- Look for the product ID DP-CIB-CREDIT-RISK-001 and a source-declared,
  NOT externally certified, calculated measure.
- For a B/C comparison, open Compare B versus C; this runs two Gemini calls
  and incurs API token costs.

Offline tests: 89 passed in the packaged build. A local mocked Gemini SDK
exercised the discovery and tool dispatch sequence. These tests do NOT prove
real Gemini compliance, actual user-identity enforcement, latency or accuracy.

Rollback (stop Streamlit):
-------------------------
cd ~/bank-data-lab
cp banklab_poc_addon/app_poc.py.backup_v4_4_2 banklab_poc_addon/app_poc.py

Your v4.4.2 direct-tool implementation in banklab_poc/agent.py remains untouched.
The two new Python modules and registry can stay on disk harmlessly.

Study these files, in order:
  reference/discovery_products.yaml  — Machine-readable product contract
  banklab_poc/discovery.py           — Catalogue and governed gateway
  banklab_poc/discovery_agent.py     — Gemini and the three generic tools
  app_poc.py                         — The mode switch and comparisons
  tests/test_discovery_first_v4_5.py — What the gateway allows and denies

This is the final planned feature. The next phase is explanation, independent
validation, trace review and demonstration — NOT Tier 3/Tier 4 or an MCP rewrite.
