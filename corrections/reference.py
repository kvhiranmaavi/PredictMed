from pathlib import Path
import hashlib,json,os,joblib
import numpy as np,pandas as pd
from src.layer3.training import predict
from src.demo import score_ready
from src.layer1.cohort import baseline

C=Path("corrections")
D=Path(os.environ["PREDICTMED_DATA"])
M=Path("reference_run/models")
def hashes():
    paths=[*Path("reference_run").rglob("*"),*D.rglob("*"),D.parents[1]/"PredictMed_Dataset_Linked.zip",Path("evaluation.md"),Path("evaluation.json"),Path("evaluate_oof.py")]
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}
def replay(**kwargs):
    read=lambda name:pd.read_csv(D/"simulation"/(name+".csv"))
    s=score_ready(read("replay/patients"),read("replay/laboratory_results"),read("model_input/baseline"),None,M,**kwargs)[0]
    assert s.risk_12m.between(0,1).all() and len(s)==12
    return s.set_index("member_key").risk_12m.sort_index()
def capture():
    assert not (C/"original.npz").exists()
    rs=joblib.load(M/"rsf_model.joblib")
    x=pd.read_csv(M/"candidate_features.csv",index_col="member_key").sort_index()[list(rs.feature_names_in_)]
    assert x.shape==(747,36)
    sim=replay()
    np.savez(C/"original.npz",keys=np.array(x.index.tolist()),fields=np.array(list(x)),x=x.values,risk=predict(rs,x),sim=sim.values,sim_keys=np.array(sim.index.tolist()))
    (C/"before.json").write_text(json.dumps(hashes(),indent=2))
    print(x.shape,len(sim),len(hashes()),hashlib.sha256((C/"original.npz").read_bytes()).hexdigest())
if __name__=="__main__":
    capture()

