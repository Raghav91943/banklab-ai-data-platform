"""Safe local read-only smoke check. Never prints DSNs or tokens."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from banklab_poc.config import settings
from banklab_poc import postgres,fluree,catalog,certified_metrics


def check(name,fn):
    try:
        result=fn()
        print(f'[OK] {name}: {result}')
    except Exception as exc:
        print(f'[FAIL] {name}: {type(exc).__name__}. Check local configuration/README.')

print('BankLab local diagnostics — READ ONLY, no Gemini requests')
print('Gemini key configured:',bool(settings.gemini_key))
print('Gemini model:',settings.gemini_model)
print('Fluree dialect:',settings.fluree_api,'ledger:',settings.fluree_ledger)
print('Metric YAML loaded from:',certified_metrics.metric_path())
check('PostgreSQL tables',lambda:[f"{r['table_schema']}.{r['table_name']}" for r in postgres.available_tables()][:25])
check('Meta tables',catalog.meta_tables)
check('Governed measures',lambda:list(certified_metrics.metric_config()))
check('Fluree parent edges',lambda:len(fluree.query_relationships(limit_per_type=100,
    include_facilities=False,include_covenants=False)['edges']))
