"""Simulation-only diagnostic comparison. Never changes the default model."""
import os
for key in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS"):
    os.environ[key]="1"
import json, warnings
import numpy as np
import pandas as pd
from statsmodels.regression.mixed_linear_model import MixedLM
from reference import D,C
from src.layer1.incoming import prepare
from src.layer2.piecewise import episodes

def compare():
    rd=lambda name:pd.read_csv(D/"simulation"/(name+".csv"))
    tl,mem,_=prepare(rd("patients"),rd("laboratory_results"),rd("clinical_events"),mode="simulation")
    data={}
    rows,m=episodes(tl,mem,rd("medications"),mode="simulation",diagnostics=data)
    complete=rows[rows.status=="estimated"]
    print("phase counts",complete.groupby(["pre_n","early_n","post_n"]).size().to_dict())
    x,y,g=data["x"],data["y"],data["groups"]
    print("observations",len(y),"episodes",len(complete),"unique members",complete.member_key.nunique())
    extended,fit=episodes(tl,mem,rd("medications"),mode="simulation",extended=True,diagnostics={})
    print("candidate",fit.get("method"),fit.get("attempts"),fit.get("warnings"),fit.get("reason"))
    report=[]
    for cols in [[0,2,3],[0,1,2,3]]:
        z=x[:,cols]
        # Rank of the map from symmetric covariance components and noise to V_i.
        basis=[np.eye(len(cols))[j:j+1].T@np.eye(len(cols))[k:k+1]
               for j in range(len(cols)) for k in range(j+1)]
        blocks=[]
        for group in np.unique(g):
            q=z[g==group]
            blocks.append(np.column_stack([(q@(a+a.T)@q.T).ravel() for a in basis]+[np.eye(len(q)).ravel()]))
        mapping=np.vstack(blocks)
        print("covariance design",cols,np.linalg.matrix_rank(mapping),mapping.shape[1],np.linalg.cond(mapping))
        for method in ("lbfgs","bfgs","powell"):
            row=dict(random=len(cols),method=method)
            try:
                with warnings.catch_warnings(record=True) as w:
                    warnings.simplefilter("always")
                    model=MixedLM(y,x,groups=g,exog_re=z)
                    res=model.fit(reml=True,method=method,maxiter=400,disp=False)
                    H,singular=model.hessian(res.params_object)
                    info=np.linalg.eigvalsh(-H)
                    eig=np.linalg.eigvalsh(res.cov_re)
                    row.update(converged=bool(res.converged),ll=float(res.llf),var=float(res.scale),
                               eigen=eig.tolist(),condition=float(np.linalg.cond(res.cov_re)),
                               hessian_singular=bool(singular),min_information=float(info.min()),
                               hessian_condition=float(np.linalg.cond(H)),
                               variance=np.diag(res.cov_re).tolist(),fixed=res.fe_params.tolist(),
                               warnings=sorted(set(str(item.message) for item in w)))
                    sd=[];err=[]
                    for group in np.unique(g):
                        j=g==group
                        q=z[j]
                        V=q@res.cov_re@q.T+np.eye(j.sum())*res.scale
                        gain=np.linalg.solve(V,q@res.cov_re).T
                        cov=res.cov_re-gain@q@res.cov_re
                        sd.append(np.sqrt(np.diag(cov)))
                        err.append(np.max(abs(gain@(y[j]-x[j]@res.fe_params)-res.random_effects[group].values)))
                    row.update(sd_min=np.min(sd,axis=0).tolist(),sd_max=np.max(sd,axis=0).tolist(),
                               max_blup_error=float(max(err)))
            except Exception as exc:
                row["error"]=repr(exc)
            print(row,flush=True)
            report.append(row)
    (C/"diagnostics.json").write_text(json.dumps(report,indent=2))
if __name__=="__main__":
    compare()

