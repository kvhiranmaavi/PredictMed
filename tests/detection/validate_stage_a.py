"""Independent structural, fixture and parity checks. Not a clinical-agent test."""
from __future__ import annotations
import argparse,collections,csv,hashlib,json,math,subprocess,sys,tempfile
from datetime import date,datetime,timedelta
from decimal import Decimal
from pathlib import Path
from jsonschema import Draft202012Validator,FormatChecker
from openpyxl import load_workbook
BASE=Path(__file__).resolve().parent
PROJECT=BASE.parents[1]
SCHEMAS=PROJECT/"schemas"
CONFIG=PROJECT/"config"
FUNCTIONAL=PROJECT/"data"/"functional"
FIXTURES=PROJECT/"data"/"test_fixtures"
RESULTS=PROJECT/"results"/"detection"
KEYS={"patients":"patient_id","enrollments":"enrollment_id","coverage":"coverage_id","claims":"claim_id","conditions":"condition_id","risk_facts":"risk_id","assessment_markers":"marker_id","clinical_contexts":"context_id","lab_observations":"observation_id","medications":"medication_id","test_orders":"order_id","care_plans":"plan_id","access_factors":"access_id","events":"event_id","clinical_observations":"observation_id","ml_contexts":"event_id"}
def load(p):return json.loads(p.read_text())
def hashobj(o):return hashlib.sha256(json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def inst(s):
 if len(s)==10:return datetime.fromisoformat(s+"T12:00:00+05:30")
 return datetime.fromisoformat(s)
def main():
 ap=argparse.ArgumentParser();ap.add_argument("--directory",type=Path,default=FUNCTIONAL);ap.add_argument("--fixtures",type=Path,default=FIXTURES);ap.add_argument("--skip-excel",action="store_true");ap.add_argument("--skip-reproducibility",action="store_true");args=ap.parse_args();root=args.directory;fixtures=args.fixtures
 schema=load(SCHEMAS/"patient_dataset.schema.json");outschema=load(SCHEMAS/"detection_output.schema.json")
 data=load(root/"PredictMed_Functional_Input.json");t=data["tables"];man=load(fixtures/"Scenario_Manifest.json");exp=load(fixtures/"Expected_Results.json");h=load(fixtures/"Test_Harness.json");plan=load(fixtures/"Coverage_Plan.json")
 m=man["assessments"];x=exp["expected_results"];h=h["test_controls_only"];issues=[];intended=[];checks=[]
 def check(name,ok,detail=None):
    checks.append({"check":name,"pass":bool(ok),"detail":detail})
    if not ok:issues.append({"check":name,"detail":detail})
 def issue(code,event_id,detail):
    hit=[e for z in x for e in z["validation_exceptions"] if e["event_id"]==event_id and e["code"]==code]
    if hit:intended.append({"code":code,"event_id":event_id,"detail":detail})
    else:issues.append({"check":code,"event_id":event_id,"detail":detail})
 for sc in (schema,outschema):Draft202012Validator.check_schema(sc)
 es=list(Draft202012Validator(schema,format_checker=FormatChecker()).iter_errors(data));check("input_json_schema",not es,[str(e.message) for e in es][:20]);check("output_schema_definition_valid",True,"Expected_Results is assertion harness, not full detection output; no actual output generated.")
 p=subprocess.run([sys.executable,str(BASE/"validate_dataset.py"),str(root/"PredictMed_Functional_Input.json")],capture_output=True,text=True);provided=json.loads(p.stdout);check("supplied_validator",p.returncode==0,provided)
 patients={r["patient_id"]:r for r in t["patients"]};events={r["event_id"]:r for r in t["events"]};fact_by_event={};resources=collections.defaultdict(list);relations=collections.defaultdict(dict);allrows=[]
 check("unique_patient_and_event_ids",len(patients)==len(t["patients"]) and len(events)==len(t["events"]))
 for tab,rows in t.items():
    definition=schema["$defs"][schema["properties"]["tables"]["properties"][tab]["items"]["$ref"].split("/")[-1]]
    headers=list(definition["properties"])
    for r in rows:
        if list(r)!=headers:issues.append({"check":"exact_field_names_order","table":tab,"key":r.get(KEYS[tab])})
        if r["patient_id"] not in patients:issues.append({"check":"unknown_patient","row":r})
        if "missing_reasons" in r:
            for k,v in r.items():
                if v is None and k not in r["missing_reasons"]:issues.append({"check":"missing_null_reason","table":tab,"field":k,"patient":r["patient_id"]})
                if v is not None and k in r["missing_reasons"]:issues.append({"check":"spurious_missing_reason","table":tab,"field":k,"patient":r["patient_id"]})
        if tab in ("patients","events"):continue
        e=events.get(r["event_id"]);allrows.append(r)
        if e is None or e["patient_id"]!=r["patient_id"] or e["event_type"]!=tab:issues.append({"check":"event_link","table":tab,"record":r})
        if r["event_id"] in fact_by_event:issues.append({"check":"multiple_facts_same_event","event":r["event_id"]})
        fact_by_event[r["event_id"]]=r
        relations[tab].setdefault(r[KEYS[tab]],[]).append(r)
 check("event_fact_bijection",set(fact_by_event)==set(events))
 for k,e in events.items():
    resources[(e["source_id"],e["resource_id"],e["version_id"])].append(e)
    if e["patient_id"] not in patients or not all(e[a].startswith("SYN") for a in ["event_id","patient_id","source_id","resource_id"]):issues.append({"check":"synthetic_provenance","event":k})
    f=fact_by_event[k];payload={a:v for a,v in f.items() if a not in ("event_id","received_at","available_at")}
    if hashobj(payload)!=e["content_hash"]:issues.append({"check":"content_hash","event":k})
    if inst(e["available_at"])<inst(e["received_at"]):issues.append({"check":"arrival","event":k})
    if e.get("supersedes_id"):
        old=events.get(e["supersedes_id"])
        if not old or any(e[a]!=old[a] for a in ["patient_id","source_id","resource_id","event_type"]) or int(e["version_id"])<=int(old["version_id"]):issues.append({"check":"version_lineage","event":k})
 check("unique_source_resource_version",all(len(a)==1 for a in resources.values()))
 # Cross-patient references & lab validation. The raw string NaN is a deliberate representable corrupt lexeme.
 def ref(tab,r,key,target,byevent=False):
    if not r.get(key):return
    ids=r[key] if isinstance(r[key],list) else [r[key]]
    for val in ids:
        a=[fact_by_event.get(val)] if byevent else relations[target].get(val,[])
        if not any(q and q["patient_id"]==r["patient_id"] for q in a):issues.append({"check":"dangling_or_cross_patient_"+key,"table":tab,"id":val,"event":r["event_id"]})
 for r in t["lab_observations"]:
    e=events[r["event_id"]];ev=e["event_id"];code=r["code"];v=r["result_value"]
    if r["received_at"]!=e["received_at"] or r["available_at"]!=e["available_at"] or r["effective_at"]!=e["effective_at"]:issues.append({"check":"envelope_mismatch","event":ev})
    if inst(r["issued_at"])>inst(r["received_at"]):issues.append({"check":"release_after_received","event":ev})
    # Date precision: no assumed exact clock. Only compare calendar dates for date-only source.
    bad=inst(r["issued_at"])<inst(r["effective_at"]) if r["time_precision"]=="instant" else r["issued_at"][:10]<r["effective_at"][:10]
    if bad:issue("future_observation",ev,"Issued before specimen collection; invalid future observation.")
    if r["effective_end_at"] and (inst(r["effective_end_at"])<inst(r["effective_at"]) or inst(r["issued_at"])<inst(r["effective_end_at"])):issues.append({"check":"timed_collection","event":ev})
    if type(v) in (int,float) and v<0:issue("negative_egfr" if code=="SYN:EGFR" else "negative_acr",ev,"Negative numeric observation deliberately quarantined.")
    if code=="SYN:SCR" and isinstance(v,str):issue("nonfinite_scr",ev,"Nonfinite raw lexeme retained as JSON string, not invalid JSON NaN.")
    if r["raw_unit"] is None:issue("missing_unit",ev,"Source unit absent.")
    if code=="SYN:URINE_CREATININE" and v==0:issue("zero_denominator",ev,"Zero urine creatinine prevents ratio derivation.")
    if r["derived_from"]:
        src=[relations["lab_observations"].get(k,[{}])[0] for k in r["derived_from"]]
        if len({q.get("specimen_id") for q in src})>1:issue("mismatched_specimen",ev,"Deliberate bad derived input, raw sources differ.")
    for k,target,b in [("order_ref","test_orders",False),("derived_from","lab_observations",False),("context_refs","clinical_contexts",True)]:ref("lab_observations",r,k,target,b)
    if r["result_value"] is None and not r["absent_reason"]:issues.append({"check":"missing_lab_absent_reason","event":ev})
    if r["order_ref"]:
        orders=relations["test_orders"].get(r["order_ref"],[])
        if orders and not any(o["test_code"]==code for o in orders):issues.append({"check":"wrong_order_analyte","event":ev})
    allowed={"SYN:EGFR":{"mL/min/1.73m2"},"SYN:SCR":{"mg/dL","µmol/L"},"SYN:UACR":{"mg/g","mg/mmol"},"SYN:UPCR":{"mg/g"},"SYN:URINE_ALBUMIN":{"mg/dL"},"SYN:URINE_CREATININE":{"mg/dL"},"SYN:HB":{"g/dL"},"SYN:SERUM_ALBUMIN":{"g/dL"},"SYN:URINE_OCCULT_BLOOD":{"ordinal"},"SYN:UO_RATE":{"mL/kg/h"}}
    if r["raw_unit"] is not None and r["raw_unit"] not in allowed.get(code,set()):issues.append({"check":"analyte_unit","event":ev})
 # Detect intentionally conflicting same-sample records, not version corrections or identical imports.
 groups=collections.defaultdict(list)
 for r in t["lab_observations"]:groups[(r["patient_id"],r["specimen_id"],r["code"])].append(r)
 for rs in groups.values():
    if len({r["observation_id"] for r in rs})>1 and len({str(r["result_value"]) for r in rs})>1:issue("conflicting_same_sample",rs[0]["event_id"],"Two discordant final source facts without authoritative correction.")
 for r in t["test_orders"]:
    for k,target in [("replacement_order_id","test_orders"),("claim_ref","claims")]:ref("test_orders",r,k,target)
    for k in ("collected_at","completed_at","cancelled_at","appointment_effective_at"):
        if r[k] and inst(r[k])>inst(events[r["event_id"]]["available_at"]):issues.append({"check":"order_state_before_actual_event","field":k,"event":r["event_id"]})
    if r["collected_at"] and inst(r["authored_at"])>inst(r["collected_at"]):issues.append({"check":"order_after_collection","event":r["event_id"]})
 for r in t["claims"]:
    ref("claims",r,"order_ref","test_orders");ref("claims",r,"result_ref","lab_observations")
 for r in t["ml_contexts"]:
    if any(r[k] is not None for k in ("prior_target_event","prior_target_event_at","target_definition_version")):issues.append({"check":"unapproved_target_in_canonical_input","event":r["event_id"]})
 # Executable expected-output assertion contract: allowed status/routes and test references only.
 statuses=set(outschema["properties"]["prediction_eligibility"]["properties"]["status"]["enum"])
 routes=set(outschema["properties"]["routes"]["items"]["enum"])
 mids={r["expected_output_ref"]:r for r in m};xids={r["expected_output_ref"]:r for r in x}
 check("one_expected_per_checkpoint",len(mids)==len(m)==len(xids)==len(x) and set(mids)==set(xids))
 hids={r["expected_output_ref"] for r in h if r["kind"]=="ML_TEST_DOUBLE"}
 for r in m:
    e=xids[r["expected_output_ref"]];pid=r["patient_id"];asof=r["as_of_at"]
    if pid not in patients or any(e[k]!=r[k] for k in ("patient_id","variant_id","test_id","as_of_at")):issues.append({"check":"manifest_expected_mismatch","ref":r["expected_output_ref"]})
    visible=sorted(k for k,e in events.items() if e["patient_id"]==pid and inst(e["effective_at"])<=inst(asof) and inst(e["available_at"])<=inst(asof))
    if visible!=e["visible_event_refs"]:issues.append({"check":"visibility","ref":r["expected_output_ref"]})
    if set(e["required_routes"])&set(e["forbidden_routes"]) or not set(e["required_routes"]+e["forbidden_routes"])<=routes or e["ml_disposition"]["status"] not in statuses:issues.append({"check":"assertion_route_status","ref":r["expected_output_ref"]})
    if e["actual_output"] is not None:issues.append({"check":"fabricated_output"})
    if e["ml_disposition"]["status"]=="eligible" and (r["expected_output_ref"] not in hids or not e["ml_disposition"]["mock_only"]):issues.append({"check":"unmocked_eligible","ref":r["expected_output_ref"]})
 check("named_policy_profiles_declared",all(r["policy_profile"] in load(CONFIG/"Policy_Profiles.json")["policies"] for r in m))
 check("all_harness_controls_reference_existing_checkpoints",all(a["expected_output_ref"] in mids and mids[a["expected_output_ref"]]["patient_id"]==a["patient_id"] for a in h))
 vv=collections.defaultdict(list)
 for r in m:vv[r["variant_id"]].append(r)
 check("one_patient_per_independent_variant",len(vv)==len(patients) and len({a[0]["patient_id"] for a in vv.values()})==len(vv) and all(len({r["patient_id"] for r in a})==1 for a in vv.values()))
 check("checkpoint_sequence",all([r["checkpoint_order"] for r in a]==list(range(1,len(a)+1)) and all(inst(u["as_of_at"])<=inst(v["as_of_at"]) for u,v in zip(a,a[1:])) for a in vv.values()))
 expected_variants={4:11,5:2,8:3,18:18,21:2,27:2,28:3,29:10,30:8,34:4,43:2,44:2,46:2,49:2,52:2,53:2,57:5,60:3,62:3,72:2,74:3,75:2}
 expected_cps={7:3,20:3,21:5,65:2,67:2,69:2,70:3,84:2,85:2,86:3}
 limits={"all":(1,90),"1":(1,30),"2":(31,60),"3":(61,90)};lo,hi=limits[man["batch"]]
 spec={r["test_id"]:r for r in csv.DictReader((BASE/"scenario_specifications.csv").open())}
 actual_variants=collections.Counter(a[0]["test_id"] for a in vv.values());actual_cps=collections.Counter(a["test_id"] for a in m)
 expected_v={f"T{i:03d}":expected_variants.get(i,1) for i in range(lo,hi+1)}
 expected_c={f"T{i:03d}":expected_cps.get(i,expected_variants.get(i,1)) for i in range(lo,hi+1)}
 check("all_specified_case_ids_variant_counts",dict(actual_variants)==expected_v,{"actual":dict(actual_variants),"expected":expected_v})
 check("all_checkpoint_counts",dict(actual_cps)==expected_c,{"actual":dict(actual_cps),"expected":expected_c})
 check("rule_id_traceability",all(set(e["rule_ids"])==set(a.strip() for a in spec[e["test_id"]]["rule_ids"].split(",")) for e in x))
 check("coverage_plan_matches_manifest",sum(len(z["variants"]) for z in plan["cases"])==len(vv))
 # Actual boundary checks against literals from specification, not an agent algorithm.
 def case_pids(n):return {r["patient_id"] for r in m if r["test_id"]==f"T{n:03d}"}
 def labs(n,code):
    return [r for r in t["lab_observations"] if r["patient_id"] in case_pids(n) and r["code"]=="SYN:"+code]
 if lo<=18<=hi:
    matrix=set()
    for pid in case_pids(18):
        rs=[r for r in t["lab_observations"] if r["patient_id"]==pid and r["effective_at"]=="2026-12-21"]
        matrix.add((next(r["result_value"] for r in rs if r["code"]=="SYN:EGFR"),next(r["result_value"] for r in rs if r["code"]=="SYN:UACR")))
    check("18_ga_cells",matrix=={(g,a) for g in [95,70,52,38,22,10] for a in [10,100,450]})
 if lo<=29<=hi:check("native_gfr_boundary_values",sorted(r["result_value"] for r in labs(29,"EGFR"))==sorted([90,89.99,60,59.99,45,44.99,30,29.99,15,14.99]))
 if lo<=30<=hi:check("native_acr_boundary_values",{(r["raw_unit"],r["result_value"]) for r in labs(30,"UACR")}=={(u,v) for u,vs in [("mg/g",[29.99,30,299.99,300]),("mg/mmol",[2.99,3,29.99,30])] for v in vs})
 if lo<=47<=hi:
    a,b=sorted(labs(47,"SCR"),key=lambda r:r["effective_at"])
    check("scr_exact_0_30_and_48h",Decimal(str(b["result_value"]))-Decimal(str(a["result_value"]))==Decimal("0.30") and inst(b["effective_at"])-inst(a["effective_at"])==timedelta(hours=48))
 if lo<=48<=hi:
    a,b=sorted(labs(48,"SCR"),key=lambda r:r["effective_at"])
    check("scr_exact_1_5x_and_7d",Decimal(str(b["result_value"]))/Decimal(str(a["result_value"]))==Decimal("1.5") and inst(b["effective_at"])-inst(a["effective_at"])==timedelta(days=7))
 if lo<=49<=hi:check("uo_boundary_and_duration",{r["result_value"] for r in labs(49,"UO_RATE")}=={.49,.5} and all(inst(r["effective_end_at"])-inst(r["effective_at"])==timedelta(hours=6) for r in labs(49,"UO_RATE")))
 if lo<=61<=hi:
    a=labs(61,"URINE_ALBUMIN")[0];b=labs(61,"URINE_CREATININE")[0]
    check("same_specimen_ratio_inputs",a["specimen_id"]==b["specimen_id"] and a["raw_unit"]==b["raw_unit"]=="mg/dL" and Decimal(str(a["result_value"]))*1000/Decimal(str(b["result_value"]))==30 and not labs(61,"UACR"))
 if lo<=81<=hi:
    a=labs(81,"EGFR");check("mock_candidate_exact_history_missing_uacr",sorted(r["effective_at"] for r in a)==["2025-12-22","2026-06-22","2026-12-22"] and not labs(81,"UACR") and not labs(81,"SCR"))
 if lo<=84<=hi:
    a=sorted(labs(84,"EGFR"),key=lambda r:r["received_at"]);check("out_of_order_correction",events[a[0]["event_id"]]["version_id"]=="2" and events[a[1]["event_id"]]["version_id"]=="1" and events[a[0]["event_id"]]["supersedes_id"]==a[1]["event_id"])
 # Verify declared exceptions all detected; deliberate rejected specimens are valid lifecycle events.
 declared={(r["event_id"],r["code"]) for e in x for r in e["validation_exceptions"]}
 observed={(r["event_id"],r["code"]) for r in intended}
 check("declared_negative_fixtures_match_observed",declared==observed,{"declared":sorted(declared),"observed":sorted(observed)})
 leak={"test_id","variant_id","expected_output_ref","mock_only","eligibility_function_version","prediction_eligibility","expected_ml","expected_routes"}
 check("no_answer_columns_or_mock_outcomes",not any(leak & set(r) for rows in t.values() for r in rows))
 if not args.skip_excel:
    w=load_workbook(root/"PredictMed_Functional_Input.xlsx",read_only=False,data_only=False)
    check("xlsx_16_exact_sheets",list(w.sheetnames)==list(t))
    mismatch=[]
    for tab,rows in t.items():
        ws=w[tab];header=list(schema["$defs"][schema["properties"]["tables"]["properties"][tab]["items"]["$ref"].split("/")[-1]]["properties"])
        actual=list(ws.iter_rows(min_col=1,max_col=len(header),values_only=True));actual=[list(r) for r in actual]
        while len(actual)>1 and all(v is None for v in actual[-1]):actual.pop()
        if not actual or actual[0]!=header or len(actual)!=len(rows)+1:mismatch.append({"table":tab,"kind":"header_or_row_count","expected_rows":len(rows)+1,"actual_rows":len(actual)});continue
        for j,(row,r) in enumerate(zip(actual[1:],rows),2):
            for k,v in zip(header,row):
                target=r[k]
                if isinstance(target,(dict,list)):
                    try:v=json.loads(v)
                    except Exception:pass
                if (type(target)==bool and type(v)!=bool) or (target is None and v is not None) or (isinstance(target,str) and not isinstance(v,str)) or (type(target) in (int,float) and type(v) not in (int,float)) or v!=target:
                    mismatch.append({"table":tab,"row":j,"column":k,"expected":target,"actual":v})
                    if len(mismatch)>30:break
        if any(cell.data_type=="f" for row in ws.iter_rows() for cell in row):mismatch.append({"table":tab,"unexpected_formulas":True})
        if ws.max_column!=len(header):mismatch.append({"table":tab,"extra_columns":ws.max_column-len(header)})
    check("excel_json_exact_values_nulls_and_types",not mismatch,mismatch[:30]);w.close()
 if not args.skip_reproducibility:
    with tempfile.TemporaryDirectory() as tmp:
        rr=subprocess.run([sys.executable,str(BASE/"generate_dataset.py"),"--seed",str(man["seed"]),"--batch",man["batch"],"--output",tmp],capture_output=True,text=True)
        names=["PredictMed_Functional_Input.json","Scenario_Manifest.json","Expected_Results.json","Test_Harness.json","Coverage_Plan.json","Code_Map.json"]
        check("deterministic_regeneration",rr.returncode==0 and all((Path(tmp)/n).read_bytes()==(root/n).read_bytes() for n in names))
 result={"generator_version":man["generator_version"],"seed":man["seed"],"batch":man["batch"],"clinical_validation_performed":False,"agent_executed":False,"population_simulation":False,"counts":{"test_ids":len(actual_variants),"variants":len(vv),"patients":len(patients),"events":len(events),"checkpoints":len(m),"table_rows":{k:len(v) for k,v in t.items()},"mock_ml_controls":len(hids),"schema_limited_checkpoints":sum(r["fixture_status"]=="schema_limited" for r in m)},"test_ids":sorted(actual_variants),"checks":checks,"intentional_negative_findings":intended,"unplanned_issue_count":len(issues),"unplanned_issues":issues}
 (RESULTS/"Validation_Results.json").write_text(json.dumps(result,indent=2,ensure_ascii=False,default=str)+"\n")
 print(json.dumps({k:result[k] for k in ["counts","unplanned_issue_count","unplanned_issues","intentional_negative_findings"]},indent=2,ensure_ascii=False,default=str))
 return bool(issues)
if __name__=="__main__":sys.exit(main())
