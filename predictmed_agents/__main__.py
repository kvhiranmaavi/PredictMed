import argparse, csv, json
from pathlib import Path
from collections import defaultdict
from .clinical import clinical_reasoning
from .care import prioritize

def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))

def run(folder,patients,capacity,work_date,minutes=20,evidence=None):
    scores=read(folder/'research_scores.csv')
    groups=defaultdict(list)
    for row in read(folder/'timeline.csv'): groups[row['member_key']].append(row)
    extra={} if evidence is None else json.loads(evidence.read_text(encoding='utf-8-sig'))
    if set(extra)-{s['member_key'] for s in scores}: raise ValueError('Unknown evidence key')
    summaries=[clinical_reasoning(s,groups[s['member_key']],extra.get(s['member_key'])) for s in scores]
    queue=prioritize(summaries,read(patients),read(capacity),work_date,minutes)
    return dict(research_only=True,summaries=summaries,queue=queue)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for name in ('folder','patients','capacity','output'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--evidence',type=Path)
    p.add_argument('--date',required=True)
    p.add_argument('--minutes',type=int,default=20)
    a=p.parse_args()
    data=run(a.folder,a.patients,a.capacity,a.date,a.minutes,a.evidence)
    with a.output.open('x',encoding='utf-8') as out: json.dump(data,out,indent=2,allow_nan=False)
    print('Draft only.',{k:len(data['queue'][k]) for k in ('proposed','overflow','unassigned','data_review','unallocated_alerts')})
