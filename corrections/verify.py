import json, hashlib, joblib, numpy as np, pandas as pd
from reference import C,M,D,hashes,replay
from src.layer1.cohort import baseline
from src.layer2.features import transform,forest_input,CANONICAL,LEGACY
from src.layer3.training import predict

def verify():
    ref=C/"original.npz"
    assert hashlib.sha256(ref.read_bytes()).hexdigest()=="d5af0d32d7cb569ba2d89bf36af735e45f9c1d6c52f1ee5fb252f67cb6a2dbdf"
    old=np.load(ref)
    before=json.loads((C/"before.json").read_text())
    after=hashes()
    assert before==after
    b=baseline(pd.read_csv(D/"clinical/baseline.csv")).sort_index()
    h=pd.read_csv(D/"clinical/history.csv")
    rs=joblib.load(M/"rsf_model.joblib")
    prep=joblib.load(M/"preprocessing.joblib")
    fields=json.loads((M/"selected_features.json").read_text())
    x,_=transform(b,h,prep)
    assert np.array_equal(x.baseline_age,b.age) and np.array_equal(x.baseline_sex_code,b.gender)
    frozen=forest_input(x,prep,fields,rs)
    assert list(frozen)==old["fields"].tolist()==fields and list(frozen.index)==old["keys"].tolist()
    assert frozen.shape==(747,36)
    original=old["risk"]
    new=predict(rs,frozen)
    assert np.allclose(new,[1-s(12) for s in rs.predict_survival_function(frozen)],atol=1e-10,rtol=0)
    diff=abs(new-original)
    sim=replay(mode="simulation")
    assert list(sim.index)==old["sim_keys"].tolist()
    sdiff=abs(sim.values-old["sim"])
    err=abs(frozen.values-old["x"])
    assert max(diff.max(),sdiff.max(),err.max())<=1e-10
    assert np.array_equal(frozen.values.astype("float32"),old["x"].astype("float32"))
    assert json.loads((M/"feature_schema.json").read_text())["horizon"]==12
    pd.DataFrame(dict(member_key=old["keys"],original=original,corrected=new,absolute_difference=diff)).to_csv(C/"paired_predictions.csv",index=False)
    report=dict(reference_sha256=hashlib.sha256(ref.read_bytes()).hexdigest(),canonical=CANONICAL,
                frozen=LEGACY,canonical_candidates=list(x),legacy_order=fields,
                matrix_shape=list(frozen.shape),matrix_max_abs_error=err.max(),float32_identical=True,
                horizon_months=12,threshold_unchanged=.20,tolerance=1e-10,
                clinical=dict(n=len(new),max_abs_difference=diff.max(),within=int(sum(diff<=1e-10))),
                simulation=dict(n=len(sim),max_abs_difference=sdiff.max(),within=int(sum(sdiff<=1e-10))),
                hashes_identical=before==after,protected_files=len(after),sha256=after)
    (C/"frozen_model_compatibility.json").write_text(json.dumps(report,indent=2))
    print({k:v for k,v in report.items() if k not in ("canonical_candidates","legacy_order","sha256")})
if __name__=="__main__":
    verify()

