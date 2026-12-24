"""Run from a trusted project copy. No fitting or overwriting project files."""
import csv, hashlib, json, math, sys, subprocess, tempfile
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parent
models=root/'reference_run'/'models'
def check(ok, message):
    if not ok: raise ValueError(message)
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
for line in (here/'checksums.txt').read_text().splitlines():
    expected,name=line.split('  ',1)
    check(digest(root/name)==expected,'File mismatch '+name)
meta=json.loads((models/'model_metadata.json').read_text())
for name,h in meta['hashes'].items():
    check(digest(models/name)==h,name)
if len(sys.argv)>1:
    d=Path(sys.argv[1])
    check(digest(d/'manifest.json')==meta['manifest'],'Dataset manifest mismatch')
    manifest=json.loads((d/'manifest.json').read_text())
    for name in ('clinical/baseline.csv','clinical/history.csv','outcomes/targets.csv'):
        check(digest(d/name)==manifest[name],name)
    print('Dataset manifest and clinical tables match.')
print('Model bundle checksums match.')
import joblib
model=joblib.load(models/'rsf_model.joblib')
fields=json.loads((models/'selected_features.json').read_text())
check(len(fields)==36 and list(model.feature_names_in_)==fields,'Feature order mismatch')
check(len(model.estimators_)==200,'Tree count mismatch')
def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
    result={r['member_key']:float(r['risk_12m']) for r in rows if r['eligibility']=='research_scored'}
    check(len(rows)==len(result)==12,'Expected 12 unique synthetic scores')
    return result
check((root/'predict.py').is_file(),'Place backend_check and reference_run beside your existing predict.py')
with tempfile.TemporaryDirectory() as t:
    out=Path(t)/'run'
    inp=here/'input'
    subprocess.run([sys.executable,'-B','predict.py','--models',str(models),'--synthetic',
                    '--patients',str(inp/'patients.csv'),'--labs',str(inp/'laboratory_results.csv'),
                    '--baseline',str(inp/'baseline.csv'),'--output',str(out)],cwd=root,check=True)
    a=read(out/'research_scores.csv')
    b=read(here/'expected'/'research_scores.csv')
    check(a.keys()==b.keys(),'Member IDs differ')
    for k in b:
        check(math.isfinite(a[k]) and abs(a[k]-b[k])<=1e-10,'Score mismatch '+k)
    print('PASS: 36 ordered features, 200 trees, 12/12 synthetic scores matched.')
