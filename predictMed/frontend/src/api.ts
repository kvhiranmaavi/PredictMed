import type {AssessmentRun,PredictionRecord,RunSummary,WorkspaceData,Member} from './types'
export type TokenProvider=()=>string|null|undefined|Promise<string|null|undefined>
export class ApiError extends Error { constructor(public status:number,message:string){super(message)} }
const message=(status:number)=>status===401?'Session missing or expired. Open this workspace from the parent application.':status===403?'This account is not an authorized research reviewer.':status===503?'Research service unavailable or disabled. Verify the backend configuration.':status===404?'No persisted record found.':status===409?'Request ID already used with different inputs.':status===422?'The backend rejected this assessment request. Check the timestamp and input contract.':'Backend request failed ('+status+').'
export class PredictMedApi {
 constructor(private base='/api/v1',private token?:TokenProvider,private onUnauthorized?:()=>void){}
 async request<T>(path:string,init:RequestInit={}):Promise<T>{
  const token=await this.token?.();
  const headers=new Headers(init.headers); headers.set('Accept','application/json'); if(init.body) headers.set('Content-Type','application/json'); if(token)headers.set('Authorization','Bearer '+token)
  let response:Response
  try {response=await fetch(this.base.replace(/\/$/,'')+path,{...init,headers,credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)})}catch{throw new ApiError(0,'Cannot reach the backend. Check the API host and dev proxy.')}
  if(!response.ok){if(response.status===401)this.onUnauthorized?.();let detail='';try{const json=await response.json();if(response.status===422&&typeof json.detail?.code==='string') detail=' ('+json.detail.code+')'}catch{}throw new ApiError(response.status,message(response.status)+detail)}
  try{return await response.json() as T}catch{throw new ApiError(0,'Expected a JSON API response. Check the proxy and API prefix.')}
 }
 async optional<T>(path:string):Promise<T|null>{try{return await this.request<T>(path)}catch(e){if(e instanceof ApiError&&e.status===404)return null;throw e}}
 async pages<T>(load:(offset:number)=>Promise<T[]>):Promise<T[]>{let out:T[]=[];for(let offset=0;offset<100000;offset+=100){const batch=await load(offset);out.push(...batch);if(batch.length<100)return out}throw Error('Pagination limit reached')}
 async overview():Promise<WorkspaceData>{
  // Canonical Stage C member registry, never join legacy CSV /patients.
  const keys=await this.pages(async offset=>(await this.request<{member_keys:string[]}>('/detection/patients?limit=100&offset='+offset)).member_keys)
  const summary=await this.optional<RunSummary>('/predictions/research-runs/latest')
  let records:PredictionRecord[]=[];let warning:string|undefined
  if(summary){try{records=await this.pages(async offset=>(await this.request<{records:PredictionRecord[]}>('/predictions/research-runs/'+encodeURIComponent(summary.run_id)+'/records?limit=100&offset='+offset)).records)}catch(e){warning=String((e as Error).message)}}
  const lookup=new Map(records.map(r=>[r.member_key,r]))
  // Prefer persisted latest assessments; retain a labeled run snapshot if no
  // individual assessment has been persisted. Bounded fan-out until the backend
  // exposes a bulk assessment-list endpoint. No legacy CSV join.
  const members:Member[]=keys.map(id=>{const prediction=lookup.get(id);return {id,prediction,assessment:prediction?.detail.detection.assessment}})
  let failed=0
  for(let i=0;i<members.length;i+=8){
   await Promise.all(members.slice(i,i+8).map(async member=>{
    try{const latest=await this.optional<AssessmentRun>('/patients/'+encodeURIComponent(member.id)+'/assessment');if(latest){member.latest=latest;member.assessment=latest.response.assessment}}
    catch(e){failed++;member.error=(e as Error).message}
   }))
  }
  if(failed)warning=[warning,failed+' latest assessments could not be retrieved; available research-run snapshots are retained.'].filter(Boolean).join(' ')
  return {summary,warning,members}
 }
 async member(id:string,runId?:string):Promise<{latest:AssessmentRun|null;prediction:PredictionRecord|null;history:AssessmentRun[]}> {
  const path='/patients/'+encodeURIComponent(id)
  const [latest,prediction,history]=await Promise.all([this.optional<AssessmentRun>(path+'/assessment'),this.optional<PredictionRecord>(path+'/prediction'+(runId?'?run_id='+encodeURIComponent(runId):'')),this.pages(async offset=>(await this.request<{assessments:AssessmentRun[]}>(path+'/assessments?limit=100&offset='+offset)).assessments)])
  return {latest,prediction,history}
 }
 historical=(id:string,runId:string)=>this.request<AssessmentRun>('/patients/'+encodeURIComponent(id)+'/assessments/'+encodeURIComponent(runId))
 findings=(id:string)=>this.optional<{findings:unknown[];routes:string[];assessment_id:string}>('/patients/'+encodeURIComponent(id)+'/alerts')
 assess=(id:string,asOf:string,requestId:string)=>this.request<AssessmentRun>('/patients/'+encodeURIComponent(id)+'/assess',{method:'POST',body:JSON.stringify({request_id:requestId,as_of_at:asOf,trigger:'manual'})})
}
