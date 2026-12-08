"""Stage 4 operator-only Gold preview directed by *live* Fluree discovery.

No LLM SQL. Fluree selects measure/field/dependency nodes; the canonical
contracts and live PostgreSQL metadata validate the returned bindings. Neither
an operator preview nor its output authorises agent execution or group expansion.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from . import redesign_stage3_measures as s3
from . import redesign_stage4_graph as g
from .redesign_stage4_fluree import FlureeV4, FlureeNotReady, semantic_discovery

BATCH_RE = re.compile(r'^banklab-v2-medallion-\d{4}-\d{2}-\d{2}$')


class PlanRejected(ValueError):
    """A semantic discovery result cannot be safely translated to an operator preview."""


def _scope(batch_id, as_of_date):
    if not isinstance(batch_id, str) or not BATCH_RE.fullmatch(batch_id):
        raise PlanRejected('A valid banklab-v2-medallion-YYYY-MM-DD batch is required')
    try:
        snapshot = str(date.fromisoformat(as_of_date))
    except (TypeError, ValueError) as e:
        raise PlanRejected('A valid ISO reporting date is required') from e
    if batch_id != 'banklab-v2-medallion-' + snapshot:
        raise PlanRejected('Batch and as-of date must refer to the same snapshot')
    return snapshot


def _closure(measure_iri, by_iri, registry):
    """Select dependency closure from Fluree, cross-checking Stage 3's DAG."""
    definitions = {m['measure_iri']: m for m in registry['measures']}
    closure = []
    visiting = set()

    def visit(iri):
        if iri in visiting:
            raise PlanRejected('Cyclic Fluree measure dependency')
        if iri in closure:
            return
        if iri not in definitions or iri not in by_iri:
            raise PlanRejected('Measure or dependency not discovered in Fluree: ' + iri)
        visiting.add(iri)
        expected = s3._measure_references(definitions[iri]['formula'])
        actual = by_iri[iri]['dependent_measure_iris']
        if len(actual) != len(set(actual)) or set(actual) != set(expected):
            raise PlanRejected('Fluree dependency mismatch: ' + iri)
        for ref in expected:
            visit(ref)
        visiting.remove(iri)
        closure.append(iri)

    visit(measure_iri)
    return closure


def build_governed_plan(client, measure_iri, batch_id, as_of_date, *, catalog=None,
                        discovery=None):
    """Fluree-led selection; read-only plan, no SQL or agent authorisation issued.

    `discovery` exists only for deterministic offline tests. Production callers
    should omit it so every plan comes from a fresh Fluree query.
    """
    snapshot = _scope(batch_id, as_of_date)
    registry = s3.load_registry()
    discovered = discovery if discovery is not None else semantic_discovery(client, parent_class=registry['taxonomy']['root_class_iri'])
    if discovered.get('source') != 'FLUREE_LIVE_SEMANTIC_QUERIES' or discovered.get('safe_to_execute') is not False:
        raise PlanRejected('Expected verified, non-executable live Fluree discovery')
    if discovered.get('ledger') != 'banklab-stage4-sandbox-v052:main':
        raise PlanRejected('Unexpected Fluree source ledger')
    by_iri = {m['measure_iri']: m for m in discovered['discovered_measures']}
    if len(by_iri) != len(discovered['discovered_measures']):
        raise PlanRejected('Duplicate Fluree measure references')
    if measure_iri not in by_iri:
        raise PlanRejected('Requested measure not discovered by Fluree: ' + str(measure_iri))
    closure = _closure(measure_iri, by_iri, registry)

    # The live PostgreSQL catalogue supplies authoritative physical identities;
    # the canonical Stage 2 IRI mapping is used for *validation*, not selection.
    _, bound = s3.validate_live_catalogue(registry, catalog=catalog)
    expected_by_key = {(x['gold_dataset'], x['gold_column']): x for x in bound['fields']}
    definitions = {m['measure_iri']: m for m in registry['measures']}
    # Resolve eligible product/dataset from the registered measure IDs and
    # LIVE Fluree source-qualified field mappings, not a fixed table name.
    from . import redesign_stage6_data_products as products
    product_registry = products.load_registry()
    closure_ids={definitions[iri]['measure_id'] for iri in closure}
    candidates=[]
    for product in product_registry['products']:
        if (product.get('lifecycle')!='SANDBOX_PUBLISHED'
                or product.get('access')!='LOCAL_OPERATOR_ENABLED_READ_ONLY_SANDBOX'
                or not closure_ids.issubset(set(product.get('measure_ids',[])))):
            continue
        candidate=product.get('dataset')
        try:
            schema,table=candidate.split('.',1)
            s3._safe_identifier(schema);s3._safe_identifier(table)
        except (ValueError,AttributeError):
            continue
        if any(not any((candidate,f.get('gold_column')) in expected_by_key
                            and f.get('ontology_iri')==iri
                       for f in bound['fields'])
               for measure_iri in closure
               for iri in s3._field_references(definitions[measure_iri]['formula'])):
            continue
        candidates.append(product)
    if len(candidates)!=1:
        raise PlanRejected('No unique governed Data Product covers the measure and all Gold semantic inputs')
    product=candidates[0]
    dataset=product['dataset']
    dataset_iri=g._catalogue_iri(dataset)
    required = set(registry['calculation_scope']['required_context']) | {'facility_id'}
    binding_evidence = []
    seen_fields = set()

    for iri in closure:
        canonical = definitions[iri]
        entry = by_iri[iri]
        if (entry['measure_definition_iri'] != canonical['definition_iri']
                or entry['measure_class_iri'] != canonical['concept_class_iri']):
            raise PlanRejected('Fluree class/definition does not match governed registry')
        expected_iris = set(s3._field_references(canonical['formula']))
        actual_iris = set()
        for binding in entry['discovered_gold_fields']:
            physical = binding['gold_column']
            gold_key = (dataset, physical)
            ref = expected_by_key.get(gold_key)
            if (not ref or binding['gold_dataset_iri'] != dataset_iri
                    or binding['fluree_field_node'] != g._field_iri(*gold_key)
                    or binding['ontology_iri'] != ref['ontology_iri']
                    or binding['stable_gold_field_id'] != ref['gold_field_id']):
                raise PlanRejected('Fluree Gold IRI/physical ID mismatch: ' + repr(binding))
            if binding['ontology_iri'] in actual_iris:
                raise PlanRejected('Duplicate discovered measure input')
            actual_iris.add(binding['ontology_iri'])
            if (gold_key not in seen_fields):
                binding_evidence.append({
                    'measure_iri': iri,
                    'gold_dataset': dataset,
        'discovered_product_id': product['product_id'],
        'product_contract_version': product['version'],
                    'gold_dataset_iri': dataset_iri,
                    'gold_column': physical,
                    'gold_field_id': ref['gold_field_id'],
                    'gold_asset_id': ref['gold_asset_id'],
                    'ontology_iri': ref['ontology_iri'],
                })
                seen_fields.add(gold_key)
            required.add(physical)
        if actual_iris != expected_iris:
            raise PlanRejected('Fluree Gold inputs incomplete or unexpected: ' + iri)

    # Strict, fixed dataset boundary; never use user-provided SQL identifiers.
    schema, table = dataset.split('.', 1)
    columns = sorted(s3._safe_identifier(c) for c in required)
    sql = ('SELECT ' + ', '.join(columns) + ' FROM ' + s3._safe_identifier(schema)
           + '.' + s3._safe_identifier(table)
           + ' WHERE batch_id=%s AND as_of_date=%s ORDER BY facility_id LIMIT %s')
    params = [batch_id, snapshot, s3.MAX_SNAPSHOT_ROWS + 1]
    measure_definitions=[{k: definitions[iri][k] for k in ('measure_id','measure_iri','name','definition_iri','business_definition','formula','formula_display','unit','version')} for iri in closure]
    plan_fingerprint = hashlib.sha256(json.dumps({
        'measure': measure_iri, 'closure': closure, 'bindings': binding_evidence,
        'query': sql, 'params': params, 'definitions':measure_definitions, 'product_contract_sha256':product_registry['contract_sha256'],
    }, sort_keys=True).encode()).hexdigest()
    return {
        'plan_type': 'FLUREE_GUIDED_GOLD_OPERATOR_PREVIEW',
        'selected_measure_iri': measure_iri,
        'selected_measure': definitions[measure_iri]['name'],
        'measure_closure_iris': closure,
        'source_ledger': discovered['ledger'],
        'semantic_source': discovered['source'],
        'gold_bindings': binding_evidence,
        'measure_definitions': measure_definitions,
        'gold_dataset': dataset,
        'discovered_product_id': product['product_id'],
        'product_contract_version': product['version'],
        'read_only_sql_template': sql,
        'parameter_values': params,
        'plan_sha256': plan_fingerprint,
        'read_only': True,
        'population': 'Entire selected validated Gold batch and reporting date; no counterparty group expansion',
        'authorized_for_agent_execution': False,
        'group_scope_verified': False,
        'execution_status': 'PLAN_ONLY_OPERATOR_PREVIEW_NOT_YET_EXECUTED',
        'governance_note': 'Stage 3 source remains DESIGN_NOT_AUTHORISED_FOR_AGENT_EXECUTION.',
    }


def _calculate_rows(plan, rows, registry=None, *, allow_empty=False):
    registry = registry or s3.load_registry()
    rows = list(rows)
    if (not rows and not allow_empty) or len(rows) > s3.MAX_SNAPSHOT_ROWS:
        raise PlanRejected('Gold snapshot is empty or exceeds the complete-population row limit')
    batch_id, snapshot, _ = plan['parameter_values']
    seen = set()
    for row in rows:
        if row.get('batch_id') != batch_id or str(row.get('as_of_date')) != snapshot:
            raise PlanRejected('Gold returned mixed batch or reporting-date rows')
        facility_id = row.get('facility_id')
        if not facility_id or facility_id in seen:
            raise PlanRejected('Missing or duplicate facility_id in Gold snapshot')
        seen.add(facility_id)

    bindings = s3._iri_fields({'fields': plan['gold_bindings']})
    measures = {m['measure_iri']: m for m in registry['measures']}
    values = {}
    for iri in plan['measure_closure_iris']:
        measure = measures[iri]
        formula = measure['formula']
        if formula['op'] == 'SUBTRACT':
            refs = s3._measure_references(formula)
            value = values[refs[0]] - values[refs[1]]
            if value < 0:
                raise PlanRejected('Drawn exposure exceeds committed exposure in population')
        else:
            candidates = bindings.get(formula['field_iri'], [])
            if len(candidates) != 1:
                raise PlanRejected('Missing or ambiguous approved calculation binding')
            column = candidates[0]['gold_column']
            if formula['op'] == 'SUM':
                value = sum((s3._decimal(row.get(column)) for row in rows), Decimal('0'))
            elif formula['op'] == 'COUNT_DISTINCT':
                if any(row.get(column) is None for row in rows):
                    raise PlanRejected('Null distinct-count input')
                value = Decimal(len({row[column] for row in rows}))
            elif formula['op'] == 'AVERAGE_NON_NULL':
                if any(column not in row for row in rows):
                    raise PlanRejected('Missing average input')
                numbers = [s3._decimal(row[column]) for row in rows if row[column] is not None]
                value = sum(numbers, Decimal('0')) / len(numbers) if numbers else None
            else:
                raise PlanRejected('Unsupported formula operation')
        if value is not None:
            value = value.quantize(Decimal('1').scaleb(-measure['precision']), rounding=ROUND_HALF_UP)
        values[iri] = value
    target = plan['selected_measure_iri']
    return {'measure_iri': target, 'name': measures[target]['name'],
            'value': str(values[target]) if values[target] is not None else None,
            'unit': measures[target]['unit'], 'row_count': len(rows),
            'calculation_dependencies': {ref: str(values[ref]) if values[ref] is not None else None
                                         for ref in plan['measure_closure_iris'] if ref != target}}


def operator_read_only_preview(client, measure_iri, batch_id, as_of_date, *, ack_operator=False,
                               catalog=None, pg_read=None):
    if ack_operator is not True:
        raise PlanRejected('Explicit operator acknowledgement required for PostgreSQL read')
    # Rebuild plan at execution time, never trust stale session state or mutable JSON.
    plan = build_governed_plan(client, measure_iri, batch_id, as_of_date, catalog=catalog)
    if pg_read is None:
        from . import postgres as pg
        pg_read = pg._read
    batch, snapshot, max_rows = plan['parameter_values']
    from datetime import date as _date
    # The Stage 1 PostgreSQL reader accepts bound date parameters.
    rows = pg_read(plan['read_only_sql_template'], (batch, _date.fromisoformat(snapshot), max_rows))
    calculation = _calculate_rows(plan, rows)
    return {'source': 'FLUREE_GUIDED_POSTGRES_GOLD_READ_ONLY',
            'operation': 'HUMAN_INITIATED_READ_ONLY_TEST',
            'plan_sha256': plan['plan_sha256'],
            'as_of_date': snapshot, 'batch_id': batch,
            'result': calculation,
            'authorized_for_agent_execution': False,
            'group_scope_verified': False,
            'postgres_modified': False,
            'explanation': 'Operator-only preview; no general agent, group traversal or business approval.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Fluree-led, governed Gold read-only planning')
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--plan', action='store_true', help='Preview validated SQL and bindings, no Gold data read')
    modes.add_argument('--run-read-only-preview', action='store_true', help='Explicit operator read from PostgreSQL Gold')
    parser.add_argument('--ack-operator-read', action='store_true')
    parser.add_argument('--measure-iri', required=True)
    parser.add_argument('--batch-id', default='banklab-v2-medallion-2026-09-30')
    parser.add_argument('--as-of-date', default='2026-09-30')
    parser.add_argument('--url', default='http://127.0.0.1:8091')
    args = parser.parse_args(argv)
    client = FlureeV4(args.url)
    if args.plan:
        result = build_governed_plan(client, args.measure_iri, args.batch_id, args.as_of_date)
    else:
        result = operator_read_only_preview(client, args.measure_iri, args.batch_id, args.as_of_date,
                                            ack_operator=args.ack_operator_read)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
