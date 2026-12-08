"""Safely import BankLab's prepared FIBO slice into an EXISTING empty bank/fibo ledger.

Target ledger bank/fibo must already be created through Fluree Admin.
Never creates, drops, overwrites, or writes to the original bank/cib ledger.

Usage (from banklab_poc_addon, with active .venv):
  python scripts/migrate_fibo_only_v4_4.py             # offline dry run
  python scripts/migrate_fibo_only_v4_4.py --preflight # read-only live safety check
  python scripts/migrate_fibo_only_v4_4.py --apply --ack-existing-ledger
  python scripts/migrate_fibo_only_v4_4.py --verify    # read-only counts/checks

WARNING: Import is not atomic over all batches. If anything fails after the
first write, stop and inspect the ledger; do NOT blindly rerun --apply.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ontology import fibo_bridge as importer

TARGET = 'bank/fibo'
SOURCE = 'bank/cib'


def preflight(base, target):
    """Read-only proof that source exists and target has no user-created schema."""
    if target != TARGET:
        raise RuntimeError(f'Target must be exactly {TARGET}; received {target!r}')
    source_before = importer.source_graph_status(base, SOURCE)
    names = importer.existing_schema_names(base, target)
    # Newly created Fluree v1 ledgers contain system collections/predicates.
    # Any non-system name means this ledger is not demonstrably empty, so stop.
    unexpected = sorted(n for n in names if not n.startswith('_'))
    if unexpected:
        raise RuntimeError(
            'Refusing import: target ledger already contains application schema ' 
            f'or a partial import: {unexpected[:15]}. Do not rerun --apply; inspect first.'
        )
    print(f'READ ONLY: source {SOURCE} parties={source_before["party_count"]}, '
          f'parent edges={source_before["parent_edge_count"]}.')
    print(f'READ ONLY: existing target {target} is queryable and has no application schema.')
    return source_before


def verify(base, target, data):
    if target != TARGET:
        raise RuntimeError('Only bank/fibo can be verified by this script.')
    importer.verify_build(base, target, data)
    names = importer.existing_schema_names(base, target)
    prohibited = sorted(n for n in names if n.startswith(('party','facility','covenant')))
    if prohibited:
        raise RuntimeError(f'Ledger has banking-instance collections/predicates: {prohibited[:12]}')
    print(f'OK: {target} has imported ontology collections and no party/facility/covenant schema.')
    print('Original bank/cib remains untouched. OWL inference is NOT enabled.')


def main(argv=None):
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env', override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=ROOT / 'ontology' / 'build' / 'fibo_slice.json')
    parser.add_argument('--base', default=os.environ.get('BANKLAB_FLUREE_BASE', 'http://localhost:8090'))
    parser.add_argument('--target', default=TARGET)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--preflight', action='store_true', help='Read-only inspection before importing into existing bank/fibo.')
    mode.add_argument('--apply', action='store_true', help='Load ontology into existing EMPTY bank/fibo. Does not create it.')
    mode.add_argument('--verify', action='store_true', help='Read-only verification after import.')
    parser.add_argument('--ack-existing-ledger', action='store_true',
                        help='I approve writing to existing empty bank/fibo, have a backup and will not rerun on failure.')
    args = parser.parse_args(argv)
    if args.target != TARGET or args.target == SOURCE or args.target == os.getenv('BANKLAB_FLUREE_LEGACY_LEDGER', SOURCE):
        parser.error(f'Target must be exactly {TARGET}, and cannot be the legacy ledger.')
    if not args.manifest.is_file():
        parser.error('Prepared ontology/build/fibo_slice.json not found. Do not import without source manifest.')
    data = json.loads(args.manifest.read_text(encoding='utf-8'))
    terms, axioms, mappings = importer.rows_for_import(data)
    if not terms or not axioms:
        parser.error('Refusing empty or incomplete FIBO manifest.')
    print(f'Prepared FIBO-only copy: {len(terms)} term records; '
          f'{len(axioms)} direct axioms; {len(mappings)} exact mappings.')
    print(f'Source untouched: {SOURCE} | Existing target: {args.target}')

    if args.verify:
        verify(args.base, args.target, data)
        return
    if args.preflight:
        preflight(args.base, args.target)
        return
    if not args.apply:
        print('DRY RUN: no Fluree requests or changes. To inspect live target run --preflight.')
        return
    if not args.ack_existing_ledger:
        parser.error('Live import requires --apply --ack-existing-ledger and an existing backup.')

    before = preflight(args.base, args.target)
    print(f'Importing ontology schema into existing {args.target}; NO ledger creation...')
    importer.post(args.base, f'/fdb/{args.target}/transact', importer.schema())
    for label, rows in [('terms', terms), ('axioms', axioms), ('verified mappings', mappings)]:
        for batch in importer.chunked(rows, 70):
            importer.post(args.base, f'/fdb/{args.target}/transact', batch, timeout=45)
        print(f'Inserted {label}: {len(rows)}')
    verify(args.base, args.target, data)
    after = importer.source_graph_status(args.base, SOURCE)
    if before != after:
        raise RuntimeError(f'WARNING: source graph changed during migration: {before} vs {after}')
    print(f'Confirmed original {SOURCE} unchanged: {after}')
    print(f'NEXT: set BANKLAB_FLUREE_LEDGER={args.target} in .env and restart Streamlit.')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'ERROR: {type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
