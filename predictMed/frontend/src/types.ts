export type Mode = 'demo' | 'api'
export type Route = 'ML_PREDICTION'|'SCREENING_REVIEW'|'TESTING_GAP_REVIEW'|'OVERDUE_TEST_REVIEW'|'PENDING_TEST_FOLLOWUP'|'INSUFFICIENT_HISTORY'|'CLINICAL_REVIEW'|'ALTERNATIVE_CARE_PATHWAY'|'DATA_QUALITY_REVIEW'|'NO_ACTION_REQUIRED'
export type Eligibility = 'not_eligible'|'insufficient_history'|'unresolved'|'candidate'|'pending'|'safety_hold'|'eligible'
export interface Finding {finding_id:string;rule_id:string;status:string;evidence_refs:string[];recommended_action:string;due_at?:string|null;missing_reasons?:string[]}
export interface Assessment {
 assessment_id:string; patient_id:string;as_of_at:string;policy_profile:string;rule_version:string;snapshot_hash:string;
 clinical_assessment:{risk_indication:string[];ckd_status:string;chronicity_status:string;acute_review_status:string;gfr_category:string|null;albuminuria_category:string|null;findings:Finding[]};
 prediction_eligibility:{status:Eligibility;reason_codes:string[];model_version:string|null;eligibility_function_version:string|null;valid_egfr_measurements:number|null};
 routes:Route[];human_review_required:boolean;next_reassessment_at:string|null
}
export interface DetectionResponse {interface_version:string;request_id:string;trigger:string;engine:string;research_only:boolean;prediction_dispatch_allowed:boolean;assessment:Assessment}
export interface AssessmentRun {run_id:string;member_key:string;manifest_sha256:string;bundle_sha256:string;requested_by:string;recorded_at:string;trigger_event_id:string|null;response:DetectionResponse}
export interface PredictionRecord {
 run_id:string;member_key:string;assessment_id:string;snapshot_hash:string;bundle_sha256:string;research_status:string;research_risk_12m:number|null;research_only:boolean;clinical_dispatch_authorized:boolean;
 detail:{member_key:string;detection:DetectionResponse;layer1:Record<string,unknown>;research_decision:{status:string;reason_codes:string[];clinical_dispatch_authorized:boolean};research_model:Record<string,unknown>|null;clinical_dispatch_authorized:boolean}
}
export interface RunSummary {run_id:string;recorded_at:string;model_profile:string;summary:{assessments:number;research_selected:number;research_scored:number;withheld_before_model:number;withheld_after_model:number;reassessed_members:number;clinical_dispatches:number;research_only:boolean;clinical_dispatch_authorized:boolean;layer1_status_counts:Record<string,number>;withheld_reason_counts:Record<string,number>;dataset_manifest_sha256?:string;contract?:string}}
export interface Member {id:string;assessment?:Assessment;prediction?:PredictionRecord;latest?:AssessmentRun;demoTrend?:{date:string;egfr:number}[];error?:string}
export interface WorkspaceData {members:Member[];summary:RunSummary|null;warning?:string}
export type Page = 'overview'|'members'|'detection'|'predictions'|'care'
export const ROUTES:Record<Route,string> = {
 ML_PREDICTION:'ML prediction',SCREENING_REVIEW:'Screening review',TESTING_GAP_REVIEW:'Testing gap',OVERDUE_TEST_REVIEW:'Overdue tests',PENDING_TEST_FOLLOWUP:'Pending test follow-up',INSUFFICIENT_HISTORY:'Insufficient history',CLINICAL_REVIEW:'Clinical review',ALTERNATIVE_CARE_PATHWAY:'Alternative pathway',DATA_QUALITY_REVIEW:'Data-quality review',NO_ACTION_REQUIRED:'No action required'
}
export const humanize=(s?:unknown):string => s==null||s===''?'Unknown':String(s).toLowerCase().replaceAll('_',' ').replace(/^./,c=>c.toUpperCase())
export const dateLabel=(s?:string|null)=>s?new Date(s).toLocaleString('en-IN',{day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:'Asia/Kolkata'})+' IST':'Not available'
export const riskLabel=(v?:number|null)=>typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=1?(v*100).toFixed(1)+'%':'Unavailable'
export const scored=(m:Member)=>m.prediction?.research_status==='research_scored'&&riskLabel(m.prediction.research_risk_12m)!=='Unavailable'
export const reviewRoutes=(m:Member)=>m.assessment?.routes.filter(r=>r!=='NO_ACTION_REQUIRED'&&r!=='ML_PREDICTION')??[]
