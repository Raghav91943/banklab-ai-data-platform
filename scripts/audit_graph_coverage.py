"""Read-only check: compare Silver source relationships to the Fluree graph.

This is *outside* the agent tool allowlist and is never used to answer
knowledge-graph-OFF experiment questions. It helps validate source consistency.
"""
from pathlib import Path
import json
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from banklab_poc import postgres as pg, fluree


def audit():
    actual=fluree.query_relationships(limit_per_type=5000,include_facilities=False,
                                      include_covenants=False)
    stored={(x['source'],x['target'],x['relationship']) for x in actual['edges']}
    sources={'parent': pg._read("""SELECT party_id AS source, is_subsidiary_of AS target
             FROM silver.dim_counterparty WHERE is_subsidiary_of IS NOT NULL""")}
    report={'scope':'Read-only, synthetic data; Silver snapshot versus graph live ledger',
            'graph_query_truncated':actual['truncated'],
            'graph_query_warnings':actual['warnings'],'relations':{}}
    for relation,rows in sources.items():
        expected={(str(r['source']),str(r['target']),relation) for r in rows}
        observed={x for x in stored if x[2]==relation}
        missing=sorted(expected-observed);extra=sorted(observed-expected)
        report['relations'][relation]={
            'silver_count':len(expected),'fluree_count':len(observed),
            'missing_from_fluree_count':len(missing),'extra_in_fluree_count':len(extra),
            'missing_sample':missing[:8],'extra_sample':extra[:8],
            'matches':not missing and not extra and not actual['truncated']}
    report['warning']='A mismatch can reflect source-data snapshots, incomplete graph ingestion or version differences. No mutations performed.'
    return report

if __name__=='__main__':
    try:
        print(json.dumps(audit(),indent=2,default=str))
    except Exception as exc:
        print('Graph audit failed:',type(exc).__name__,str(exc),file=sys.stderr)
        sys.exit(1)
