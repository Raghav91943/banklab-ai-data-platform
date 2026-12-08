"""Display and expose existing metadata / approved measures without fabricating FIBO ontology."""
from pathlib import Path
import json
import yaml
from .config import settings
from . import postgres as pg

YAML_NAMES = ('metrics.yaml', 'data_dictionary.yaml', 'measure_dictionary.yaml', 'catalogue.yaml', 'lineage.yaml', 'dataproduct.yaml')


def yaml_documents():
    result = {}
    for name in YAML_NAMES:
        for candidate in (settings.source_dir / name, settings.source_dir / 'metadata' / name, settings.source_dir / 'config' / name, Path(__file__).resolve().parent.parent / 'reference' / name):
            if candidate.is_file():
                try:
                    result[name] = yaml.safe_load(candidate.read_text(encoding='utf-8'))
                except Exception as exc:
                    result[name] = {'parse_error': str(exc)}
                break
    return result


def meta_tables():
    return [r['table_name'] for r in pg.available_tables('meta')]


def _rows(table, max_rows=200):
    return pg.sample_rows('meta', table, max_rows) if table in meta_tables() else []


def metadata_context(include_business_definitions=False):
    """Governance descriptions only; strip FIBO/measure columns from context sent to agent.
       Raw UI continues to display exact source metadata."""
    output = {'data_dictionary':[], 'catalogue':[], 'lineage':[]}
    for table in output:
        for r in _rows(table, 80):
            redacted = {k:v for k,v in r.items() if not any(x in k.lower()
                              for x in ('fibo', 'ontology', 'semantic', 'measure', 'metric'))
                        and (include_business_definitions or k.lower() != 'business_definition')}
            output[table].append(redacted)
    return _truncate(output)


def semantics_context(include_field_mappings=True):
    """Approved metric definitions and FIBO mappings, but never graph instance relationships."""
    docs = yaml_documents()
    output = {'metric_yaml': docs.get('metrics.yaml'), 'measure_dictionary':_rows('measure_dictionary', 120),
              'fibo_mappings': fibo_mappings()[:120] if include_field_mappings else 'Not exposed: metadata access disabled'}
    return _truncate(output)


def _truncate(x, limit=14000):
    s = json.dumps(x, default=str, ensure_ascii=False)
    return s[:limit] + (' [TRUNCATED]' if len(s)>limit else '')


def fibo_mappings():
    """Extract textual FIBO URI references from data dictionary, no ontology inference."""
    result=[]
    for row in _rows('data_dictionary', 500):
        for k,v in row.items():
            if v is None:
                continue
            val=str(v)
            if 'fibo' in k.lower() or 'spec.edmcouncil.org/fibo/' in val.lower():
                if val.strip():
                    result.append({'source':'meta.data_dictionary', 'attribute':k,
                                   'fibo_reference':val, 'record':row})
    return result
