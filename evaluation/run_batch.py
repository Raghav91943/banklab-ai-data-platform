"""Explicitly opt-in benchmark: python evaluation/run_batch.py --limit 2 --cases A D

No automatic accuracy scores; independent ground truth required.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from banklab_poc.agent import PRESETS,run


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--limit',type=int,default=2,help='Maximum prompts; defaults to 2 to limit API spend')
    parser.add_argument('--cases',nargs='+',choices=['A','B','C','D'],default=['A','D'])
    parser.add_argument('--output',default='evaluation/runs.jsonl')
    args=parser.parse_args()
    if not (1 <= args.limit <= 50): parser.error('--limit must be 1..50')
    presets={name[0]: (name,sw) for name,sw in PRESETS.items()}
    outfile=(ROOT/args.output).resolve()
    if ROOT not in outfile.parents: parser.error('Output must remain inside this add-on directory')
    outfile.parent.mkdir(parents=True,exist_ok=True)
    with (ROOT/'evaluation/questions.csv').open(newline='',encoding='utf-8') as f:
        questions=list(csv.DictReader(f))[:args.limit]
    with outfile.open('w',encoding='utf-8') as out:
        for q in questions:
            for case in args.cases:
                label,flags=presets[case]
                try: result=run(q['question'],flags)
                except Exception as exc: result={'answer':'','error':str(exc),'trace':[]}
                record={'question_id':q['id'],'category':q['category'],'case':label,
                        'question':q['question'],'expected_dependency':q['expected_dependency'],
                        **result}
                out.write(json.dumps(record,default=str)+'\n')
                out.flush()
                print(f"{q['id']} {case}: {'ERROR' if 'error' in result else 'completed'}")
    print('Wrote observed runs to',outfile)


if __name__=='__main__': main()
