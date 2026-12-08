BankLab v4.4.1: Fluree Admin created ledger import fix

This patch replaces only scripts/migrate_fibo_only_v4_4.py and adds an offline
regression test. It does not alter the app, agent, the existing bank/cib ledger,
PostgreSQL, or credentials. Install in ~/bank-data-lab using:

  cd ~/bank-data-lab
  unzip -o ~/Downloads/BankLab_FIBO_Ledger_v4_4_1_import_fix.zip -d ~/bank-data-lab
  cd banklab_poc_addon
  source .venv/bin/activate
  python -m pytest -q tests/test_v4_4.py tests/test_v4_4_1_existing_ledger.py
  python scripts/migrate_fibo_only_v4_4.py --preflight

Once preflight confirms target is empty, and after checking a Fluree backup:

  python scripts/migrate_fibo_only_v4_4.py --apply --ack-existing-ledger
  python scripts/migrate_fibo_only_v4_4.py --verify

A partially imported ledger should NOT be rerun automatically. Stop and inspect.
Only after successful verification, change BANKLAB_FLUREE_LEDGER=bank/fibo in
banklab_poc_addon/.env and restart Streamlit.
