import React, { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { LogOut, RefreshCw, ShieldCheck } from "lucide-react";
import { Brand, Empty, Tag } from "./common";
import { backendRequest, canRequestPatientAnalysis, handleRequestFailure, loadRunDetails, orchestrationComponents, presentExecution, requestPatientAnalysis } from "./orchestration-api.mjs";
import { PredictMedAssistant } from "../../../backend/app/predictmed-ai-assistant";
import { adminPages, integratedRoleSupported } from "./admin-navigation.mjs";
import { AdministratorWorkspace } from "./AdministratorWorkspace";
import { OrganizationCare } from "./OrganizationCare";

type Role = "admin" | "doctor" | "nurse";
type History = { visit_month: number; egfr: number; equation_evidence: string };
type Member = {
  member_key: string;
  gender: number;
  age: number;
  baseline: Record<string, number | null>;
  history: History[];
  risk_12m: number | null;
  prediction_status: string;
};
type Workspace = {
  mode: "backend_read_only";
  user: { username: string; role: Role };
  coverage: {
    baseline_patients: number | null;
    history_observations: number | null;
    clinical_predictions_available: number;
  };
  research_cohort_status: "available" | "unavailable";
  individual_records_available: boolean;
  members: Member[];
  unavailable_workflows: string[];
};
type ResearchResult = {
  member_key: string;
  as_of: string;
  risk_12m: number;
  survival_at_12m: number;
  research_only: true;
  synthetic_fixture: true;
  not_clinically_validated: true;
};
type AgentName = (typeof orchestrationComponents)[number];
type AgentResult = { agent: AgentName; status: "running" | "success" | "failed" | "skipped"; duration_ms?: number; reason?: string | null; output?: Record<string, unknown> | null };
type AnalysisResult = { run_id: string; patient_id: string; status: "success" | "partial" | "failed"; research_only: true; clinical_prediction_available: false; executions: AgentResult[]; report?: Record<string, unknown> | null };
type RunRecord = { run_id: string; requesting_user: string; task_type: string; status: "running" | "completed" | "partial" | "failed"; requested_components: string[]; started_at: string; completed_at?: string | null; duration_ms?: number | null; error_summary?: string | null };
type ExecutionRecord = { execution_id: string; run_id: string; component_name: string; status: "running" | "success" | "failed" | "skipped"; started_at?: string | null; completed_at?: string | null; duration_ms: number; output_summary?: Record<string, unknown> | null; error_summary?: string | null };
type AuditRecord = { event_id: string; actor: string; event_type: string; event_at: string; event_metadata: Record<string, unknown>; outcome: string };
type RunDetail = { run: RunRecord; executions: ExecutionRecord[]; audit: AuditRecord[] };

function VirtualAgentPage({ workspace, token, onExpired }: { workspace: Workspace; token: string; onExpired: () => void }) {
  const [patientId, setPatientId] = useState("");
  const [runId, setRunId] = useState("");
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [error, setError] = useState("");
  const canReadIndividual = canRequestPatientAnalysis(workspace.user.role);

  useEffect(() => {
    if (!canReadIndividual) return;
    let active = true;
    backendRequest<RunRecord[]>("/agents/runs?limit=50", { token })
      .then((records) => { if (active) setRuns(records); })
      .catch((cause) => {
        if (!active) return;
        if ((cause as { status?: number }).status === 401) onExpired();
        else setError(cause instanceof Error ? cause.message : "Run history is unavailable.");
      });
    return () => { active = false; };
  }, [token, canReadIndividual]);

  async function refreshRuns() {
    if (!canReadIndividual) return;
    try {
      setRuns(await backendRequest<RunRecord[]>("/agents/runs?limit=50", { token }));
    } catch (cause) {
      if ((cause as { status?: number }).status === 401) onExpired();
      else setError(cause instanceof Error ? cause.message : "Run history is unavailable.");
    }
  }

  return <section>
    <h2>PredictMed Virtual Agent</h2>
    <p><Tag warn>Grounded knowledge support</Tag> <Tag warn>Research information only</Tag> <Tag warn>Not clinically validated</Tag></p>
    <p>This assistant uses deterministic knowledge rules. It is not an LLM, diagnosis service, or clinical prediction service. Patient and run details are loaded by the backend from your authenticated context.</p>
    {canReadIndividual && <div className="row">
      <label>Patient context (optional)
        <select value={patientId} onChange={(event) => { setPatientId(event.target.value); setRunId(""); }}>
          <option value="">General education only</option>
          {workspace.members.map((member) => <option value={member.member_key} key={member.member_key}>{member.member_key}</option>)}
        </select>
      </label>
      <label>Persisted run (optional)
        <select value={runId} onChange={(event) => { setRunId(event.target.value); setPatientId(""); }}>
          <option value="">No run selected</option>
          {runs.map((run) => <option value={run.run_id} key={run.run_id}>{run.run_id} · {run.status}</option>)}
        </select>
      </label>
    </div>}
    {error && <p role="alert">{error}</p>}
    <p>Open the assistant button at the lower right to ask a question. Selecting another patient or run clears the chat.</p>
    <PredictMedAssistant
      key={`${patientId}|${runId}`}
      apiBaseUrl=""
      endpoint="/api/v1/assistant/chat"
      getToken={() => token}
      onUnauthorized={onExpired}
      onRunCreated={() => { void refreshRuns(); }}
      patientContext={patientId ? { patientId } : undefined}
      runId={runId || undefined}
      mockMode={false}
    />
  </section>;
}

function Login({ onLogin }: { onLogin: (username: string, password: string) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <div className="login">
      <aside>
        <Brand />
        <div>Backend-connected workspace</div>
        <footer>PredictMed / Authenticated API</footer>
      </aside>
      <form
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          const values = new FormData(event.currentTarget);
          try {
            await onLogin(String(values.get("username")), String(values.get("password")));
          } catch (cause) {
            setError(cause instanceof Error ? cause.message : "Sign in failed");
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="signicon"><ShieldCheck /></div>
        <h1>Sign in to PredictMed</h1>
        <p><strong>Research prototype — use fictional test records only.</strong> Not clinically validated.</p>
        <p>Use a backend account. Roles are assigned by the backend. <a href="/api/v1/ready" target="_blank" rel="noreferrer">Check backend readiness</a>.</p>
        <label>
          Username
          <input name="username" autoComplete="username" required />
        </label>
        <label>
          Password
          <input name="password" autoComplete="current-password" type="password" required />
        </label>
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <small>Tokens are held in memory and cleared when you sign out or reload.</small>
      </form>
    </div>
  );
}

function OrchestrationPanel({ workspace, token, onExpired }: { workspace: Workspace; token: string; onExpired: () => void }) {
  const [patientId, setPatientId] = useState(workspace.members[0]?.member_key || "");
  const [components, setComponents] = useState<string[]>([...orchestrationComponents]);
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [error, setError] = useState("");
  const [historyError, setHistoryError] = useState("");

  async function refreshRuns() {
    setHistoryBusy(true);
    setHistoryError("");
    try {
      setRuns(await backendRequest<RunRecord[]>("/agents/runs", { token }));
    } catch (cause) {
      setHistoryError(handleRequestFailure(cause, onExpired));
    } finally {
      setHistoryBusy(false);
    }
  }

  useEffect(() => { void refreshRuns(); }, [token]);

  async function startAnalysis() {
    if (!patientId || components.length === 0 || busy || !canRequestPatientAnalysis(workspace.user.role)) return;
    setBusy(true);
    setError("");
    setAnalysis(null);
    setDetail(null);
    try {
      const result = await requestPatientAnalysis<AnalysisResult>(patientId, components, workspace.user.role, token);
      setAnalysis(result);
      await refreshRuns();
    } catch (cause) {
      setError(handleRequestFailure(cause, onExpired));
    } finally {
      setBusy(false);
    }
  }

  async function openRun(runId: string) {
    setHistoryError("");
    setHistoryBusy(true);
    try {
      setDetail(await loadRunDetails<RunRecord, ExecutionRecord, AuditRecord>(runId, token));
    } catch (cause) {
      setHistoryError(handleRequestFailure(cause, onExpired));
      setDetail(null);
    } finally {
      setHistoryBusy(false);
    }
  }

  function toggleComponent(name: string) {
    setComponents((current) => current.includes(name) ? current.filter((item) => item !== name) : [...current, name]);
  }

  function renderExecution(execution: AgentResult, key: string) {
    const view = presentExecution(execution);
    const isCkd = execution.agent === "ckd_risk_analysis";
    const researchOutput = view.researchModelOutput;
    return <section key={key} className="agent-result">
      <div className="row"><h3>{view.name}</h3><Tag warn={view.status !== "success"}>{view.status}</Tag></div>
      {view.duration && <small>Backend-reported duration: {view.duration}</small>}
      {view.reason && <p>Reason: <code>{view.reason}</code></p>}
      {isCkd && <div className="info"><Tag warn>research boundary</Tag> <Tag warn>not clinically validated</Tag><p>No clinical patient score is returned by this component. Synthetic fixture scores are not shown in patient analysis.</p></div>}
      {researchOutput && <div className="info"><b>Research model output, separate from patient observations</b><p>{researchOutput}</p><small>Research only · not clinically validated</small></div>}
      {execution.agent === "explanation_reporting" && execution.output && <>
        {(["observed_information", "generated_summaries", "missing_information", "uncertainty_and_limitations"] as const).map((field) => Array.isArray(execution.output?.[field]) && <details key={field}><summary>{field.replaceAll("_", " ")}</summary><pre>{JSON.stringify(execution.output?.[field], null, 2)}</pre></details>)}
        {typeof execution.output.feature_explanation === "string" && <p>Feature explanation: {execution.output.feature_explanation}</p>}
      </>}
      {execution.output && !isCkd && execution.agent !== "explanation_reporting" && <details><summary>Structured component result</summary><pre>{JSON.stringify(execution.output, null, 2)}</pre></details>}
      {isCkd && execution.output && <details><summary>CKD component status details</summary><pre>{JSON.stringify({ status: execution.output.status, reason: execution.output.reason, research_only: execution.output.research_only }, null, 2)}</pre></details>}
    </section>;
  }

  return <>
    <section>
      <h2>Persistent AI orchestration</h2>
      <p><Tag warn>research only</Tag> <Tag warn>not clinically validated</Tag></p>
      <p>Choose a patient identifier returned by the authenticated backend workspace. This workflow reports research-dataset analysis and does not provide live clinical prediction.</p>
      {!workspace.members.length ? <Empty>No authorized patient records were returned by the backend workspace.</Empty> : <>
        <label>Patient record
          <select value={patientId} onChange={(event) => setPatientId(event.target.value)} disabled={busy}>
            {workspace.members.map((member) => <option key={member.member_key} value={member.member_key}>{member.member_key} · age {member.age}</option>)}
          </select>
        </label>
        <fieldset disabled={busy}>
          <legend>Components to request</legend>
          {orchestrationComponents.map((name) => <label key={name} className="agent-check"><input type="checkbox" checked={components.includes(name)} onChange={() => toggleComponent(name)} />{name.replaceAll("_", " ")}</label>)}
        </fieldset>
        <button className="primary" disabled={busy || !patientId || components.length === 0} onClick={startAnalysis}>{busy ? "Waiting for backend response…" : "Start patient analysis"}</button>
      </>}
      {busy && <p role="status">Analysis request in progress. Component statuses will appear when the backend responds.</p>}
      {error && <p role="alert">{error}</p>}
    </section>

    {analysis && <section>
      <div className="row"><h2>Backend analysis response</h2><Tag warn={analysis.status !== "success"}>{analysis.status}</Tag></div>
      <p>Run <code>{analysis.run_id}</code> · patient <code>{analysis.patient_id}</code></p>
      <p><Tag warn>research only</Tag> <Tag warn>not clinically validated</Tag> Clinical prediction available: no.</p>
      {analysis.executions.map((execution, index) => renderExecution(execution, `${analysis.run_id}-${index}`))}
      {analysis.report && <details><summary>Explanation report</summary><pre>{JSON.stringify(analysis.report, null, 2)}</pre></details>}
    </section>}

    <section>
      <div className="row"><h2>Persistent run history</h2><button disabled={historyBusy} onClick={() => void refreshRuns()}>{historyBusy ? "Loading…" : "Refresh runs"}</button></div>
      {historyError && <p role="alert">{historyError}</p>}
      {!runs.length && !historyBusy ? <Empty>No persisted orchestration runs were returned.</Empty> : <div className="scroll"><table>
        <thead><tr><th>Run ID</th><th>Status</th><th>Requester</th><th>Started</th><th>Duration</th><th></th></tr></thead>
        <tbody>{runs.map((run) => <tr key={run.run_id}>
          <td><code>{run.run_id}</code></td><td>{run.status}</td><td>{run.requesting_user}</td><td>{new Date(run.started_at).toLocaleString()}</td><td>{run.duration_ms == null ? "—" : `${run.duration_ms.toFixed(1)} ms`}</td>
          <td><button onClick={() => void openRun(run.run_id)}>Open details</button></td>
        </tr>)}</tbody>
      </table></div>}
    </section>

    {detail && <section>
      <div className="row"><h2>Run details</h2><button onClick={() => setDetail(null)}>Close</button></div>
      <p><code>{detail.run.run_id}</code> · {detail.run.status} · requested by {detail.run.requesting_user}</p>
      <p>Started: {new Date(detail.run.started_at).toLocaleString()} · Completed: {detail.run.completed_at ? new Date(detail.run.completed_at).toLocaleString() : "in progress"} · Duration: {detail.run.duration_ms == null ? "—" : `${detail.run.duration_ms.toFixed(1)} ms`}</p>
      <h3>Persisted component executions</h3>
      {detail.executions.map((execution) => <section key={execution.execution_id} className="agent-result"><div className="row"><b>{execution.component_name.replaceAll("_", " ")}</b><Tag warn={execution.status !== "success"}>{execution.status}</Tag></div><small>{execution.duration_ms.toFixed(1)} ms</small>{execution.error_summary && <p>Reason: <code>{execution.error_summary}</code></p>}{execution.output_summary && <pre>{JSON.stringify(execution.output_summary, null, 2)}</pre>}</section>)}
      <h3>Audit events</h3>
      {!detail.audit.length ? <Empty>No audit events were returned for this run.</Empty> : detail.audit.map((event) => <p key={event.event_id}><code>{event.event_type}</code> · {event.outcome} · {event.actor} · {new Date(event.event_at).toLocaleString()} <small>{JSON.stringify(event.event_metadata)}</small></p>)}
    </section>}
  </>;
}

const unavailable = "Not configured in the current backend.";
const modelMetrics = [
  { name: "Accuracy", value: "89.97%", interval: "87.66%–92.16%", detail: "Correct classification proportion at the reported threshold." },
  { name: "Sensitivity", value: "83.21%", interval: "74.16%–91.35%", detail: "Share of observed progression cases identified at the reported threshold." },
  { name: "Specificity", value: "90.80%", interval: "88.43%–92.99%", detail: "Share of observed non-progression cases correctly classified at the reported threshold." },
  { name: "Precision", value: "52.59%", interval: "44.09%–61.62%", detail: "Share of positive classifications that were observed progression cases." },
  { name: "ROC-AUC", value: "0.9557", interval: "0.9336–0.9737", detail: "Ranking discrimination across thresholds in the internal evaluation." },
  { name: "C-index (IPCW)", value: "0.9446", interval: "0.9237–0.9628", detail: "Censoring-adjusted ranking concordance in the internal evaluation." },
  { name: "Brier score", value: "0.0475", interval: "0.0377–0.0587", detail: "Mean squared prediction error; lower is better." },
];
const benchmarkMetrics = [
  { model: "Random Survival Forest", brier: "0.0475", auc: "0.9557", sensitivity: "83.21%", cindex: "0.9446" },
  { model: "Kaplan–Meier baseline", brier: "0.0974", auc: "Unavailable", sensitivity: "Unavailable", cindex: "Unavailable" },
  { model: "Elastic Net Cox", brier: "0.0438", auc: "0.9640", sensitivity: "88.42%", cindex: "0.9522" },
  { model: "Gradient Boosting Survival", brier: "0.0519", auc: "0.9374", sensitivity: "70.23%", cindex: "0.9261" },
];
const shapMetrics = [
  { feature: "eGFR percentage change", importance: 8.03 },
  { feature: "Month 12 eGFR", importance: 3.32 },
  { feature: "Baseline UPCR", importance: 1.67 },
  { feature: "Minimum eGFR", importance: 1.30 },
  { feature: "Maximum eGFR decline", importance: 1.23 },
  { feature: "Baseline creatinine", importance: 0.84 },
  { feature: "LMM slope", importance: 0.65 },
  { feature: "12-month eGFR change", importance: 0.56 },
  { feature: "Month 6 eGFR", importance: 0.46 },
  { feature: "Mean eGFR", importance: 0.41 },
];

function Unavailable({ children = unavailable }: { children?: React.ReactNode }) {
  return <div className="admin-unavailable" role="status"><b>Unavailable</b><span>{children}</span></div>;
}

function AdminView({ workspace, token, page, filter, onExpired, onNavigate }: { workspace: Workspace; token: string; page: string; filter: string; onExpired: () => void; onNavigate: (page: string, filter?: string) => void }) {
  const [query, setQuery] = useState("");
  const [ageGroup, setAgeGroup] = useState("all");
  const [diabetes, setDiabetes] = useState("all");
  const [hypertension, setHypertension] = useState("all");
  const [requestedFilter, setRequestedFilter] = useState("");
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [runError, setRunError] = useState("");
  const [runBusy, setRunBusy] = useState(false);
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [nurseCost, setNurseCost] = useState("35");
  const [manualMinutes, setManualMinutes] = useState("30");
  const [savedMinutes, setSavedMinutes] = useState("10");
  useEffect(() => { setRequestedFilter(filter); }, [filter, page]);

  async function refreshRuns() {
    setRunBusy(true);
    setRunError("");
    try {
      setRuns(await backendRequest<RunRecord[]>("/agents/runs?limit=100", { token }));
    } catch (cause) {
      if ((cause as { status?: number }).status === 401) onExpired();
      setRunError(cause instanceof Error ? cause.message : "Persisted orchestration runs are unavailable.");
    } finally {
      setRunBusy(false);
    }
  }

  useEffect(() => {
    if (page === "Organization & Audit Logs") void refreshRuns();
  }, [page, token]);

  const filteredMembers = workspace.members.filter((member) => {
    const normalized = query.trim().toLowerCase();
    const matchesQuery = !normalized || member.member_key.toLowerCase().includes(normalized);
    const matchesAge = ageGroup === "all" || (ageGroup === "under45" ? member.age < 45 : ageGroup === "45to64" ? member.age >= 45 && member.age < 65 : member.age >= 65);
    const matchesDiabetes = diabetes === "all" || String(member.baseline.diabetes) === diabetes;
    const matchesHypertension = hypertension === "all" || String(member.baseline.hypertension) === hypertension;
    return matchesQuery && matchesAge && matchesDiabetes && matchesHypertension;
  });

  async function openRun(runId: string) {
    try {
      setDetail(await loadRunDetails<RunRecord, ExecutionRecord, AuditRecord>(runId, token));
    } catch (cause) {
      if ((cause as { status?: number }).status === 401) onExpired();
      setRunError(cause instanceof Error ? cause.message : "Run details are unavailable.");
    }
  }

  const pageTitle = page || "Overview";
  if (pageTitle === "Overview") return <>
    <section className="admin-intro"><div><p className="eyebrow">Insurance Administrator</p><h2>Operational overview</h2><p>Current connected data is a read-only research cohort projection. The backend does not report live insurance enrollment or care operations.</p></div><span className="status-pill">Backend connected · read only</span></section>
    <div className="admin-cards">
      <button className="admin-stat" onClick={() => onNavigate("Member Assessment Coverage")}><small>Total Members</small><strong>{workspace.coverage.baseline_patients?.toLocaleString() ?? "Unavailable"}</strong><span>Existing backend baseline records</span></button>
      {["Risk Assessed", "Awaiting Assignment", "Records Requiring Attention"].map((title) => <button className="admin-stat" key={title} onClick={() => onNavigate("Member Assessment Coverage", title)}><small>{title}</small><strong>Unavailable</strong><span>Backend status is not supplied</span></button>)}
    </div>
    <div className="admin-two-col">
      <section><h3>Member assessment coverage</h3><p>Assessment outcome categories are not returned by the current workspace API.</p><Unavailable>Assessment eligibility and processing status endpoints have not been implemented.</Unavailable><div className="admin-chart-empty"><span aria-hidden="true">◌</span><span>Coverage distribution unavailable</span></div><button onClick={() => onNavigate("Member Assessment Coverage")}>Open member directory</button></section>
      <section><h3>Care operations</h3><p>Counts reflect persisted backend responses only.</p><div className="admin-status-list">{["Pending review", "Assigned cases", "Clinical escalations", "Returned cases", "Follow-up pending", "Completed cases"].map((name) => <div key={name}><span>{name}</span><b>Unavailable</b></div>)}</div><Unavailable>Assignment, review, escalation and follow-up APIs are not configured.</Unavailable></section>
    </div>
    <section><h3>Quick actions</h3><div className="admin-quick-actions"><button onClick={() => onNavigate("Data Integration Hub")}>Import new data</button><button onClick={() => onNavigate("Member Assessment Coverage", "Assessment gaps")}>View assessment gaps</button><button onClick={() => onNavigate("Organization & Audit Logs")}>Manage nurse assignments</button><button onClick={() => onNavigate("Data Integration Hub", "Unresolved Exceptions")}>View pending exceptions</button></div></section>
    <section className="admin-footer-status"><span>Workspace refresh is manual or automatic every 30 seconds.</span><span>Processing status: unavailable</span><span>Last sync: no backend synchronization timestamp</span></section>
  </>;

  if (pageTitle === "Data Integration Hub") return <>
    <section><p className="eyebrow">Data Integration Hub</p><h2>Healthcare data sources</h2><p>No import or synchronization endpoint is available. No file upload, API connection or scheduled job is started from this page.</p><div className="admin-three-col">{["Bulk data upload", "Live API integration", "Scheduled synchronization"].map((name) => <div className="admin-card" key={name}><h3>{name}</h3><p>{name === "Bulk data upload" ? "CSV, Excel and structured ZIP" : name === "Live API integration" ? "Organization source credentials and connectivity" : "Hourly, daily or weekly schedule"}</p><Unavailable>{name} is not configured in the backend.</Unavailable><button disabled title="No backend operation is available">Not configured</button></div>)}</div></section>
    <section><h3>Supported data categories</h3><div className="admin-chip-list">{["Member demographics", "Insurance enrollment", "Historical laboratory measurements", "Clinical measurements and vital signs", "Medical history and comorbidities", "Medication history", "Medical claims", "Pharmacy claims", "Social determinants of health", "Appointments and interventions"].map((item) => <span key={item}>{item}</span>)}</div><p className="muted">These are requested integration categories. Their ingestion and mapping are not implemented.</p></section>
    <section><h3>Mapping and processing workflow</h3><div className="admin-flow">{["Healthcare data", "Automatic schema mapping", "Member record linking", "Clinical processing", "Eligibility and feature engineering", "Supported research inference", "Agent orchestration", "Care management"].map((step, index) => <React.Fragment key={step}><span>{step}</span>{index < 7 && <b aria-hidden="true">›</b>}</React.Fragment>)}</div><p>Clinical validation and eligibility remain backend responsibilities. This UI does not duplicate them or map the 36 internal model features.</p><Unavailable>Import processing, eligibility decisions, reassessment and care-management transitions are not implemented.</Unavailable></section>
    <section><h3>Live processing monitor</h3><div className="admin-status-list">{["Records received", "Unique members identified", "Records processed", "Members eligible", "Screening required", "Additional history required", "Records requiring correction", "Assessments completed", "Processing failures"].map((item) => <div key={item}><span>{item}</span><b>Unavailable</b></div>)}</div></section>
    <section><h3>Unresolved exceptions</h3><p>Automatically resolved issues, correction requests, bulk error grouping, retry, resolution history and downloadable reports require import exception APIs.</p><Unavailable /></section>
    <section><h3>Import history</h3><p>Source name, timestamps, received and processed counts, duration, status and reports are unavailable because imports are not persisted.</p><Unavailable /></section>
  </>;

  if (pageTitle === "Member Assessment Coverage") return <>
    <section><p className="eyebrow">Member Assessment Coverage</p><h2>Member directory</h2><p>Directory rows come from existing backend baseline records. They are linked-cohort research records, not live insurance enrollment. No assessment status or last-updated date is returned.</p>{requestedFilter && <p className="admin-filter-note">Requested view: {requestedFilter}. Status data is unavailable, so records cannot be filtered by this category. <button onClick={() => setRequestedFilter("")}>Clear</button></p>}<div className="admin-filter-row"><label>Member ID<input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search member ID" /></label><label>Age group<select value={ageGroup} onChange={(event) => setAgeGroup(event.target.value)}><option value="all">All ages</option><option value="under45">Under 45</option><option value="45to64">45–64</option><option value="65plus">65+</option></select></label><label>Diabetes<select value={diabetes} onChange={(event) => setDiabetes(event.target.value)}><option value="all">All</option><option value="1">Recorded</option><option value="0">Not recorded</option></select></label><label>Hypertension<select value={hypertension} onChange={(event) => setHypertension(event.target.value)}><option value="all">All</option><option value="1">Recorded</option><option value="0">Not recorded</option></select></label><label>Assessment status<select disabled value=""><option value="">Unavailable</option></select></label></div><div className="admin-cards admin-coverage-cards">{["Successfully assessed", "Screening required", "Insufficient clinical history", "Clinical review required", "Outside assessment eligibility", "Processing pending"].map((name) => <div className="admin-stat" key={name}><small>{name}</small><strong>Unavailable</strong></div>)}</div><Unavailable>Assessment status, gap reasons, provider, assessment dates and status history are not available in the current APIs.</Unavailable><div className="scroll"><table><thead><tr><th>Member ID</th><th>Assessment status</th><th>Reason</th><th>Last updated</th><th>Next action</th></tr></thead><tbody>{filteredMembers.slice(0, 50).map((member) => <tr key={member.member_key}><td><code>{member.member_key}</code></td><td>Unavailable</td><td>Backend does not provide assessment status</td><td>Unavailable</td><td>Assessment workflow not configured</td></tr>)}</tbody></table></div><small>Showing {Math.min(50, filteredMembers.length)} of {filteredMembers.length} matching backend records. Provider and date filters cannot be applied without those fields.</small></section>
    <div className="admin-two-col"><section><h3>Assessment coverage over time</h3><Unavailable>No dated assessment history is available.</Unavailable></section><section><h3>Reasons for incomplete assessments</h3><Unavailable>No backend assessment gap reasons are available.</Unavailable></section></div>
    <section><h3>Reports and reassessment tracking</h3><p>CSV/PDF export, filtered assessment reports, historical coverage changes and reassessment tracking are not exposed by authorized backend APIs.</p><Unavailable>Export endpoints and persistent assessment history are not configured.</Unavailable></section>
  </>;

  if (pageTitle === "Business Analytics") {
    const inputsValid = [nurseCost, manualMinutes, savedMinutes].every((value) => Number.isFinite(Number(value)) && Number(value) >= 0);
    return <section><p className="eyebrow">Business Analytics</p><h2>Estimated operational savings</h2><p>Operational reviewed-case totals are not available from the backend. The assumptions below can be edited, but no financial result is calculated until an actual reviewed-case count is provided by a backend service.</p><div className="admin-filter-row"><label>Reviewed cases<input value="Unavailable" readOnly aria-label="Reviewed cases unavailable" /></label><label>Nurse hourly cost<input type="number" min="0" step="0.01" value={nurseCost} onChange={(event) => setNurseCost(event.target.value)} /></label><label>Manual review duration (minutes)<input type="number" min="0" value={manualMinutes} onChange={(event) => setManualMinutes(event.target.value)} /></label><label>Estimated time saved per case (minutes)<input type="number" min="0" value={savedMinutes} onChange={(event) => setSavedMinutes(event.target.value)} /></label></div><Unavailable>{inputsValid ? "Reviewed-case count is unavailable, so hours and costs cannot be calculated." : "Enter non-negative numeric assumptions."}</Unavailable><div className="admin-chart-empty"><span aria-hidden="true">▥</span><span>Manual cost, assisted cost and estimated savings chart unavailable until reviewed cases are supplied.</span></div></section>;
  }

  if (pageTitle === "AI Transparency") return <>
    <section><p className="eyebrow">AI Transparency</p><h2>Internal research evaluation</h2><p>These values are from the project audit’s out-of-fold evaluation report over 747 linked cohort records. They are internal research results, not clinical validation or live patient performance. Expand each metric for its reported 95% patient-bootstrap percentile interval.</p><div className="admin-metric-grid">{modelMetrics.map((metric) => <details className="admin-metric" key={metric.name}><summary><span>{metric.name}</span><strong>{metric.value}</strong></summary><p>{metric.detail}</p><p><b>95% bootstrap interval:</b> {metric.interval}</p><small>2,000 patient-bootstrap resamples; fixed out-of-fold risks. This interval reflects the recorded internal evaluation procedure.</small></details>)}</div></section>
    <div className="admin-two-col"><section><h3>Exploratory global SHAP importance</h3><p>Mean absolute sampled interventional permutation SHAP contribution to 12-month risk, shown in percentage points. These describe model behavior, not causal effects or clinical advice.</p><div className="admin-shap-chart"><ResponsiveContainer width="100%" height={330}><BarChart data={shapMetrics} layout="vertical" margin={{ left: 12, right: 22, top: 8, bottom: 8 }}><CartesianGrid strokeDasharray="3 3" /><XAxis type="number" tickFormatter={(value) => `${value} pp`} /><YAxis type="category" dataKey="feature" width={155} tick={{ fontSize: 11 }} /><Tooltip formatter={(value) => [`${Number(value).toFixed(2)} percentage points`, "Mean absolute contribution"]} /><Bar dataKey="importance" fill="#165dea" radius={[0, 4, 4, 0]} /></BarChart></ResponsiveContainer></div><small>Source: project explainability/top10.csv; 50 sampled records, exploratory permutation estimator. Correlated eGFR features may share contribution.</small><p>Individual SHAP explanations are not shown in this Administrator view.</p></section><section><h3>Fairness analysis</h3><Unavailable>Subgroup metrics and subgroup sample sizes for age, recorded sex, diabetes and hypertension are not available.</Unavailable></section></div>
    <section><h3>Comparable internal benchmark results</h3><p>Values are from the project’s shared nested out-of-fold benchmark report. Metrics use the documented evaluation procedures; Kaplan–Meier does not provide risk ranking or positive classifications here.</p><div className="scroll"><table><thead><tr><th>Model</th><th>Brier score ↓</th><th>ROC-AUC</th><th>Sensitivity</th><th>IPCW C-index</th></tr></thead><tbody>{benchmarkMetrics.map((row) => <tr key={row.model}><td>{row.model}</td><td>{row.brier}</td><td>{row.auc}</td><td>{row.sensitivity}</td><td>{row.cindex}</td></tr>)}</tbody></table></div><small>Source: benchmarking/reports/benchmark_results.json and methodology.md. Kaplan–Meier ranking metrics are unavailable by design.</small></section>
    <section><h3>Model limitations</h3><details><summary>Read research and use limitations</summary><ul><li>Internal out-of-fold evaluation used 747 linked cohort records; the fitted research forest was trained on those eligible records after cross-fitting.</li><li>The reported prediction horizon is 12 months.</li><li>The model expects its documented fixed historical observation inputs. Current backend records do not meet the live clinical provenance and dated-event contract.</li><li>External clinical validation remains pending.</li><li>Human review is required before any intervention.</li><li>Research replay outputs must not be presented as clinical predictions.</li></ul></details></section>
  </>;

  return <>
    <section><p className="eyebrow">Organization & Audit Logs</p><h2>Staff and workload management</h2><div className="admin-two-col"><div><h3>Staff management</h3><p>Finalized roles are Insurance Administrator, Care Manager (Nurse), and Clinical Reviewer (Doctor).</p><Unavailable>Staff listing, account creation, profile updates, activation and permission APIs are not implemented.</Unavailable></div><div><h3>Nurse workload</h3><p>Nurse capacity, assigned cases, availability and workload distribution require persisted assignment data.</p><Unavailable>Capacity configuration, automatic prioritization, manual reassignment and assignment confirmation are not implemented.</Unavailable></div></div></section>
    <section><h3>Organization-wide audit log</h3><Unavailable>Organization-wide audit query, filtering, date search and exports are not implemented. The table below contains persisted orchestration runs only.</Unavailable><div className="row"><h3>Persisted orchestration runs</h3><button disabled={runBusy} onClick={() => void refreshRuns()}>{runBusy ? "Loading…" : "Refresh"}</button></div>{runError && <p role="alert">{runError}</p>}{!runs.length && !runBusy ? <Empty>No persisted runs were returned.</Empty> : <div className="scroll"><table><thead><tr><th>Run ID</th><th>Requester</th><th>Task</th><th>Status</th><th>Started</th><th>Details</th></tr></thead><tbody>{runs.map((run) => <tr key={run.run_id}><td><code>{run.run_id}</code></td><td>{run.requesting_user}</td><td>{run.task_type}</td><td>{run.status}</td><td>{new Date(run.started_at).toLocaleString()}</td><td><button onClick={() => void openRun(run.run_id)}>Open</button></td></tr>)}</tbody></table></div>}</section>
    {detail && <section><div className="row"><h3>Run record and scoped events</h3><button onClick={() => setDetail(null)}>Close</button></div><p>{detail.run.run_id} · {detail.run.status} · {detail.run.requesting_user}</p><h4>Component executions</h4>{detail.executions.map((item) => <p key={item.execution_id}>{item.component_name} · {item.status}{item.error_summary ? ` · ${item.error_summary}` : ""}</p>)}<h4>Run audit events</h4>{!detail.audit.length ? <Empty>No run-scoped audit events.</Empty> : detail.audit.map((event) => <p key={event.event_id}>{new Date(event.event_at).toLocaleString()} · {event.actor} · {event.event_type} · {event.outcome}</p>)}</section>}
  </>;
}

function DoctorView({ workspace, token, page, onExpired }: { workspace: Workspace; token: string; page: string; onExpired: () => void }) {
  const [selected, setSelected] = useState<Member | null>(null);
  const [fixture, setFixture] = useState("B000");
  const [result, setResult] = useState<ResearchResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function scoreFixture() {
    setBusy(true);
    setError("");
    setResult(null);
    try {
      setResult(await backendRequest<ResearchResult>("/predictions/research", { token, body: { member_key: fixture } }));
    } catch (cause) {
      if ((cause as { status?: number }).status === 401) onExpired();
      setError(cause instanceof Error ? cause.message : "Research replay failed");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {page === "Patient review" && <section>
        <h2>Patient review</h2>
        <p>These records have no eligible clinical prediction. History shows nominal visit months because dated observations are unavailable.</p>
        <div className="scroll">
          <table>
            <thead><tr><th>Member key</th><th>Age</th><th>Gender code</th><th>Clinical prediction</th><th>History</th></tr></thead>
            <tbody>{workspace.members.map((member) => (
              <tr key={member.member_key}>
                <td><button className="text" onClick={() => setSelected(member)}>{member.member_key}</button></td>
                <td>{member.age}</td>
                <td>{member.gender}</td>
                <td>{member.risk_12m == null ? member.prediction_status : `${(100 * member.risk_12m).toFixed(2)}%`}</td>
                <td>{member.history.length} observations</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        {!workspace.members.length && <Empty>No individual patient records are available.</Empty>}
      </section>}
      {page === "Agent orchestration" && <OrchestrationPanel workspace={workspace} token={token} onExpired={onExpired} />}
          {page === "Patient review" && selected && (
        <section>
          <div className="row"><h2>{selected.member_key}</h2><button onClick={() => setSelected(null)}>Close</button></div>
          <p>{selected.prediction_status}</p>
          <div className="scroll"><table><thead><tr><th>Visit month</th><th>eGFR</th><th>Equation evidence</th></tr></thead>
            <tbody>{selected.history.map((entry) => <tr key={entry.visit_month}><td>{entry.visit_month}</td><td>{entry.egfr}</td><td>{entry.equation_evidence}</td></tr>)}</tbody>
          </table></div>
        </section>
      )}
      {page === "Research replay" && <section>
        <h2>Synthetic research replay</h2>
        <p>These fixture scores are separate from the patient list and must never be interpreted as predictions for database patients.</p>
        <div className="row">
          <label>Fixture ID <select value={fixture} onChange={(event) => setFixture(event.target.value)}>{Array.from({ length: 12 }, (_, index) => `B${String(index).padStart(3, "0")}`).map((id) => <option key={id}>{id}</option>)}</select></label>
          <button className="primary" disabled={busy} onClick={scoreFixture}>{busy ? "Scoring…" : "Run research replay"}</button>
        </div>
        {error && <p role="alert">{error}</p>}
        {result && <div className="info">
          <Tag warn>synthetic fixture</Tag> <Tag warn>research only</Tag> <Tag warn>not clinically validated</Tag>
          <p><b>{result.member_key}</b> · as of {result.as_of}</p>
          <p>12-month progression risk: {(100 * result.risk_12m).toFixed(4)}%</p>
          <p>12-month survival estimate: {(100 * result.survival_at_12m).toFixed(4)}%</p>
        </div>}
      </section>}
      {page === "Patient review" && <section><h2>Unavailable workflows</h2><p>Notes, referrals, approvals, follow-ups, imports, corrections, and assignment changes are disabled because persistent backend workflows are not implemented.</p></section>}
    </>
  );
}

export function BackendApp() {
  const [token, setToken] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [page, setPage] = useState("");
  const [adminFilter, setAdminFilter] = useState("");
  const [message, setMessage] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [lastRefresh, setLastRefresh] = useState<Date | null>(null);
  async function login(username: string, password: string) {
    const session = await backendRequest<{ access_token: string }>("/auth/login", { body: { username, password } });
    const me = await backendRequest<{ username: string; role: Role }>("/auth/me", { token: session.access_token });
    if (!integratedRoleSupported(me.role)) throw new Error("This backend role has no connected integrated workspace.");
    const data = await backendRequest<Workspace>("/workspace", { token: session.access_token });
    if (data.user.username !== me.username || data.user.role !== me.role) throw new Error("Backend identity check failed.");
    setToken(session.access_token);
    setWorkspace(data);
    setPage(me.role === "doctor" ? "Organization review" : me.role === "admin" ? "Overview" : "Assigned patients");
    setLastRefresh(new Date());
  }
  function logout() {
    setToken(null);
    setWorkspace(null);
    setPage("");
    setMessage("");
  }
  async function refresh() {
    if (!token) return;
    setRefreshing(true);
    setMessage("");
    try {
      setWorkspace(await backendRequest<Workspace>("/workspace", { token }));
      setLastRefresh(new Date());
    } catch (cause) {
      if ((cause as { status?: number }).status === 401) logout();
      else setMessage(cause instanceof Error ? cause.message : "Refresh failed");
    } finally {
      setRefreshing(false);
    }
  }
  useEffect(() => {
    if (!token) return;
    const timer = window.setInterval(() => { if (!document.hidden) void refresh(); }, 30_000);
    return () => window.clearInterval(timer);
  }, [token]);
  if (!workspace || !token) return <Login onLogin={login} />;
  const pages = workspace.user.role === "doctor"
    ? ["Organization review", "Patient review", "Agent orchestration", "Virtual Agent", "Research replay"]
    : workspace.user.role === "admin"
      ? adminPages
      : ["Assigned patients", "Follow-ups", "Virtual Agent"];
  return (
    <div className="shell">
      <aside className="side">
        <Brand />
        <small>Backend-connected</small>
        <nav>{pages.map((name) => <button key={name} className={page === name ? "sel" : ""} onClick={() => setPage(name)}>{name}</button>)}</nav>
        <footer><b>{workspace.user.username}</b><small>{workspace.user.role}</small><button onClick={logout}><LogOut /> Sign out</button></footer>
      </aside>
      <main>
        <header><b>{workspace.user.role === "admin" ? "Insurance Administrator" : workspace.user.role === "doctor" ? "Clinical Reviewer (Doctor)" : "Care Manager (Nurse)"}</b><span className="mode">Backend API</span><button title="Refresh workspace" aria-label="Refresh workspace" disabled={refreshing} onClick={refresh}><RefreshCw /></button></header>
        {message && <p role="alert">{message}</p>}
        {workspace.research_cohort_status === "unavailable" && workspace.user.role === "doctor" && <p role="status">The private research cohort is not configured or readable. Organization workflows and synthetic research replay are separate.</p>}
        <article><div className="row"><h1>{page}</h1><small>Authenticated FastAPI workspace</small></div>
          {page === "Virtual Agent"
            ? <VirtualAgentPage workspace={workspace} token={token} onExpired={logout} />
            : workspace.user.role === "doctor"
            ? page === "Organization review" ? <OrganizationCare role="doctor" token={token} page={page} onExpired={logout} /> : <DoctorView workspace={workspace} token={token} page={page} onExpired={logout} />
            : workspace.user.role === "admin"
              ? <AdministratorWorkspace token={token} page={page} filter={adminFilter} onExpired={logout} onNavigate={(nextPage, nextFilter = "") => { setAdminFilter(nextFilter); setPage(nextPage); }} />
              : workspace.user.role === "nurse"
                ? <OrganizationCare role="nurse" token={token} page={page} onExpired={logout} />
                : <section><h2>Role unavailable</h2><p>This account does not have a role supported by the integrated workspace.</p></section>}
          {workspace.user.role === "admin" && lastRefresh && <small className="admin-last-refresh">Last workspace refresh: {lastRefresh.toLocaleString()}. This is not a source synchronization timestamp.</small>}
        </article>
      </main>
    </div>
  );
}
