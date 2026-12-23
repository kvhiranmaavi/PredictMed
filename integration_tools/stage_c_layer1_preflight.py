"""Run in the separately installed ML interpreter, adjacent to pinned src/."""
import sys
import pandas as pd
from src.layer1.incoming import prepare, anchors, provenance
from src.layer1.cohort import baseline
from src.layer1.rules import jsn


def main():
    patient_path,lab_path,base_path,event_path,output=sys.argv[1:]
    read=lambda path:pd.read_csv(path,dtype={"member_key":str})
    patients,labs,base,events=map(read,(patient_path,lab_path,base_path,event_path))
    provenance("simulation",patients,labs,base,events)
    timeline,members,_=prepare(patients,labs,events,mode="simulation")
    members["baseline_check"]="not_checked"
    for i,row in members.iterrows():
        if row.eligibility!="schedule_ready":continue
        raw=base.loc[base.member_key==row.member_key]
        if len(raw)!=1:
            members.at[i,"baseline_check"]="failed"
            continue
        try:
            b=baseline(raw)
            first=timeline.loc[(timeline.member_key==row.member_key)&(timeline.date==anchors(row.as_of)[0])].iloc[0]
            valid=(b.gender.iloc[0]==first.gender and b.age.iloc[0]==first.age and
                abs(float(jsn(b.Cr.iloc[0],first.age,b.gender.iloc[0]))-first.egfr)<=0.1)
            members.at[i,"baseline_check"]="passed" if valid else "failed"
        except (ValueError,TypeError,KeyError,IndexError):
            members.at[i,"baseline_check"]="failed"
    members["as_of"]=members["as_of"].dt.strftime("%Y-%m-%d")
    members.to_csv(output,index=False)


if __name__=="__main__":main()
