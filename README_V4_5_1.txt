BankLab v4.5.1 — final Approach C reliability + Streamlit FIBO UI patch
=================================================
Applies over the installed BankLab v4.5 discovery-first add-on.

Changed:
- banklab_poc/discovery.py
  * Machine-readable grouping constraints and precise FIBO lookup guidance
    in the inspected data product contract
  * Actionable error details for unsupported group_by requests
  * Per-question case-insensitive FIBO lookup deduplication
  * Clarifies that NO_MAPPING_FOUND is NOT proof of ontology-term absence
- banklab_poc/discovery_agent.py
  * Focused model responses for FIBO evidence (bounded metadata, audit, ontology terms)
  * Full unabridged evidence is still retained in the Streamlit tool trace
  * Direct Fluree axioms and verified identifiers are preserved
  * Instructions to conclude once relevant mapping evidence is gathered
- tests/test_discovery_reliability_v4_5_1.py
  * Six isolated, offline regression tests
- app_poc.py
  * Fixes StreamlitAPIException in Fluree - FIBO Ledger tab: Inspect button
    now uses fibo_ledger_inspect_button instead of reusing the
    fibo_ledger_status session-state result key. No Fluree query changes.
- tests/test_fibo_ledger_streamlit_ui_v4_5_1.py
  * Two offline UI-key regression checks

Unchanged:
- PostgreSQL schema/data, Fluree bank/fibo ledger, metrics.yaml, 4 context toggles,
  original direct-tool Approach B, other Streamlit UI components, Gemini model and permissions model.

Install on Mac (after downloading ZIP into ~/Downloads):
  cd ~/bank-data-lab/banklab_poc_addon
  cp app_poc.py app_poc.py.backup_v4_5
  cp banklab_poc/discovery.py banklab_poc/discovery.py.backup_v4_5
  cp banklab_poc/discovery_agent.py banklab_poc/discovery_agent.py.backup_v4_5
  cd ~/bank-data-lab
  unzip -o ~/Downloads/BankLab_v4_5_1_Reliability_and_Fluree_UI_Fix.zip -d ~/bank-data-lab
  cd banklab_poc_addon
  source .venv/bin/activate
  python -m pytest -q tests/test_discovery_first_v4_5.py tests/test_discovery_reliability_v4_5_1.py tests/test_fibo_ledger_streamlit_ui_v4_5_1.py
  unset GEMINI_API_KEY GOOGLE_API_KEY
  streamlit run app_poc.py --server.port 8503

Note: Stop the old Streamlit process (Control+C) before restarting.
If the pytest module is not installed in your .venv, install requirements only
through your existing project setup; do not reinstall all project dependencies.

Acceptance:
- Open Fluree - FIBO Ledger and click Inspect live FIBO ledger; counts and terms should appear without StreamlitAPIException.
- Ask the semantic governance question again with all context capabilities ON.
- Inspect the trace for discover -> inspect -> validate_fibo_mapping (execute_governed_request).
- Compare elapsed time, input tokens and whether the agent concludes without a guard.
- These improvements reduce redundant payloads and retry causes, but are NOT
  a guarantee of lower cost/latency for every nondeterministic live model run.

Rollback:
  cp app_poc.py.backup_v4_5 app_poc.py
  cp banklab_poc/discovery.py.backup_v4_5 banklab_poc/discovery.py
  cp banklab_poc/discovery_agent.py.backup_v4_5 banklab_poc/discovery_agent.py

After acceptance, freeze feature development and study the architecture.
