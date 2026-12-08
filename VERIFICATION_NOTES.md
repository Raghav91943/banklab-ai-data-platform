# Source provenance and verification notes

- Recovered from `banklab_backup_before_v083_20261119_174149`, a complete pre-v0.8.3 backup of the local application. The backup includes `tests/test_stage4_business_view_v082.py` and v0.8.2 graph code. This is strong evidence of a v0.8.2-era snapshot, **not** proof that every file is byte-identical to the exact demo environment.
- Application Python modules have been preserved from the backup; this repository adds a new README, launcher, `.env.example`, `.gitignore`, a GitHub checklist and these verification notes. Historical snapshot file backups (`*.before_v*`, `*.backup_v*`) and a stale checksum manifest were excluded.
- Locally runnable smoke-test command: `python -m pytest -q tests/test_stage4_business_view_v082.py tests/test_stage8_scoped_lineage_v081.py tests/test_stage7_discovery_first_v080.py`.
- Offline prepack verification: 45/45 targeted tests passed; a broader run had 440 passes, 2 existing ontology UI test failures, and six warnings. Two PostgreSQL-related test modules did not collect because `psycopg` is absent in this packaging environment.
- No live PostgreSQL, Fluree or Gemini integration test was possible in this packaging environment. Do the short local smoke test before sharing.
- Static secret-pattern scanning found no obvious live API tokens or private-key blocks in the checked text files, but cannot prove there are no secrets or sensitive data. Examples/fixtures contain synthetic-looking names and documented contacts; review suitability for sharing.
- FIBO reference material has its original licence/attribution under `reference/fibo_source/LICENSE` and the original project README.
