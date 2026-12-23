"""Read-only evaluation of PredictMed reference predictions."""
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score
from verify_run import check
from src.layer3.training import weights

root = Path(__file__).resolve().parent
run = root/'reference_run'
m = run/'models'
check(run)
target = root.parents[1]/'PredictMed_Dataset_Linked/PredictMed_Dataset/outcomes/targets.csv'
d = pd.read_csv(m/'outer_predictions.csv').merge(pd.read_csv(target), on='member_key', validate='1:1')
report = json.loads((m/'training_report.json').read_text())
t = d.time_months.to_numpy()
e = d.event.to_numpy()
p = d.risk_12m.to_numpy()
w = d.ipcw.to_numpy()
assert len(d)==747 and d.event.isin([0,1]).all() and d.time_months.between(0,12).all()
assert e.sum()==report['events'] and ((e==0)&(t<12)).sum()==report['early_censored']
for fold in d.outer_fold.unique():
    test = d.outer_fold==fold
    np.testing.assert_allclose(weights(d[~test],d[test]),w[test],atol=1e-12,rtol=0)
for name in ['preprocessing','lmm_model','rsf_model']:
    obj = joblib.load(m/(name+'.joblib'))
    print(name,type(obj))
    assert obj is not None
assert len(obj.estimators_)==report['trees'] and obj.n_features_in_==report['selected_features']

cut = .20
hit = p>=cut
bins = np.searchsorted([.05,.1,.2,.4],p,side='right')
labels = ['[0,.05)','[.05,.10)','[.10,.20)','[.20,.40)','[.40,1]']
i = np.flatnonzero(e)
pairs = (t[i,None]<t) | ((t[i,None]==t)&(e==0))
delta = p[i,None]-p
credit = pairs*((delta>1e-8)+.5*(abs(delta)<=1e-8))

def metrics(n):
    a = n*w
    tp,fn,tn,fp = [a[(e==y)&(hit==h)].sum() for y,h in [(1,1),(1,0),(0,0),(0,1)]]
    c = n[i]*w[i]**2
    out = dict(Accuracy=(tp+tn)/a.sum(),Precision=tp/(tp+fp),Sensitivity=tp/(tp+fn),
               Specificity=tn/(tn+fp),F1=2*tp/(2*tp+fp+fn),
               ROC_AUC=roc_auc_score(e,p,sample_weight=a),
               PR_AUC_AP=average_precision_score(e,p,sample_weight=a),
               IPCW_C=(c*(credit*n).sum(axis=1)).sum()/(c*(pairs*n).sum(axis=1)).sum(),
               Brier=a.dot((e-p)**2)/n.sum(),TN=tn,FP=fp,FN=fn,TP=tp,
               Mean_prediction=n.dot(p)/n.sum(),Observed=a.dot(e)/a.sum())
    out['Observed_minus_predicted']=out['Observed']-out['Mean_prediction']
    for j,label in enumerate(labels):
        k = bins==j
        if a[k].sum():
            out[label+' observed']=a[k].dot(e[k])/a[k].sum()
            out[label+' predicted']=n[k].dot(p[k])/n[k].sum()
    return out

N=len(d)
point=metrics(np.ones(N))
rng=np.random.default_rng(42)
boot=pd.DataFrame(metrics(np.bincount(rng.integers(N,size=N),minlength=N)) for _ in range(2000))
stats={k:[float(v),*boot[k].quantile([.025,.975]).tolist(),int(boot[k].count())] for k,v in point.items()}
raw=np.histogram2d(e[w>0],hit[w>0].astype(int),bins=[[-.5,.5,1.5]]*2)[0].astype(int).tolist()
counts=np.bincount(bins,minlength=5).tolist()
note=f"""747 nested OOF patients, 5 folds, {e.sum()} events, {(w==0).sum()} early censored. Positive at risk >= 0.20.
Outer training censoring KM, event before censoring, G(t-) through 12 months. Independent censoring assumed.
Weighted confusion totals and ratios use IPCW. Raw known matrix {raw} (actual rows, predicted columns, negative first).
Brier divides by 747. PR area uses average precision. Uno-style C uses squared case weights and includes tied censor times.
Calibration compares all predictions with normalized IPCW event fractions. Bin sizes in ascending order {counts}.
Patient percentile bootstrap, 2000 draws, seed 42, fixed predictions and censoring weights. Excludes refitting uncertainty."""
md='# PredictMed 12-month evaluation\n\n'+note+'\n\nMetric | Estimate | Lower 95% | Upper 95% | Valid draws\n---|---:|---:|---:|---:\n'
for k,(v,l,h,b) in stats.items():
    md+=f'{k} | {v:.6f} | {l:.6f} | {h:.6f} | {b}\n'
(root/'evaluation.md').write_text(md)
(root/'evaluation.json').write_text(json.dumps(dict(method=note,threshold=cut,training_report=report,raw_matrix=raw,bin_sizes=counts,columns=['estimate','lower','upper','valid_draws'],metrics=stats),indent=2,allow_nan=False))
print(md)

