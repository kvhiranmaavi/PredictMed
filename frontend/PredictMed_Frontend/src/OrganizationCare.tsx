import React, { useEffect, useState } from "react";
import { backendRequest } from "./orchestration-api.mjs";
type Member = {
  member_id: string; external_member_id: string;
  assessment?: { status: string; reason: string; next_action: string } | null;
  observations?: { field_name: string; value: unknown; unit?: string; observed_at?: string }[];
};
type Assignment = { assignment_id: string; member: Member };
type FollowUp = { follow_up_id: string; member: Member; due_at: string; note: string; status: string };
type Props = { role: "doctor" | "nurse"; token: string; page: string; onExpired: () => void };
const statuses = ["successfully_assessed", "screening_required", "insufficient_clinical_history", "clinical_review_required", "outside_assessment_eligibility", "processing_pending"];
const readable = (value: string) => value.replaceAll("_", " ");
export function OrganizationCare({ role, token, page, onExpired }: Props) {
  const [members, setMembers] = useState<Member[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [tasks, setTasks] = useState<FollowUp[]>([]);
  const [selected, setSelected] = useState<Member | null>(null);
  const [status, setStatus] = useState("clinical_review_required");
  const [reason, setReason] = useState("");
  const [nextAction, setNextAction] = useState("");
  const [due, setDue] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function request<T>(path: string, options: { method?: string; body?: unknown } = {}) {
    try { return await backendRequest<T>(path, { token, ...options }); }
    catch (cause) { if ((cause as { status?: number }).status === 401) onExpired(); throw cause; }
  }
  async function refresh() {
    if (role === "doctor") {
      const result = await request<{items: Member[]; total: number}>("/admin/members?status=clinical_review_required&limit=200");
      setMembers(result.items);
    } else if (page === "Follow-ups") setTasks(await request<FollowUp[]>("/admin/follow-ups"));
    else setAssignments(await request<Assignment[]>("/admin/assignments"));
  }
  async function run(action: () => Promise<unknown>) {
    setBusy(true); setError("");
    try { await action(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Request failed."); }
    finally { setBusy(false); }
  }
  useEffect(() => { setSelected(null); void run(refresh); }, [role, token, page]);
  async function open(member: Member) {
    await run(async () => {
      const detail = await request<Member>(`/admin/members/${encodeURIComponent(member.member_id)}`);
      setSelected(detail); setStatus(detail.assessment?.status || "clinical_review_required");
      setReason(detail.assessment?.reason || ""); setNextAction(detail.assessment?.next_action || "");
      setNote(""); setDue("");
    });
  }
  const entries = role === "doctor" ? members.map(member => ({member, assignment_id: ""})) : assignments;
  return <section>
    <h2>{role === "doctor" ? "Organization clinical review queue" : page}</h2>
    <p>Persisted organization records, scoped by your backend account. No clinical risk score is inferred from workflow status.</p>
    <button disabled={busy} onClick={() => void run(refresh)}>Refresh</button>
    {error && <p role="alert">{error}</p>}
    {busy && <p role="status">Waiting for backend…</p>}
    {role === "nurse" && page === "Follow-ups" ? <>
      {!busy && !tasks.length && <p>No follow-ups assigned to this account.</p>}
      {tasks.map(task => <div className="admin-card" key={task.follow_up_id}><b>{task.member.external_member_id}</b><p>{new Date(task.due_at).toLocaleString()} · {task.status}</p><p>{task.note}</p>{task.status === "pending" && <button disabled={busy} onClick={() => void run(async () => { await request(`/admin/follow-ups/${task.follow_up_id}/complete`, {method:"POST"}); await refresh(); })}>Mark complete</button>}</div>)}
    </> : <>
      {!busy && !entries.length && <p>No cases available for this account.</p>}
      <table><thead><tr><th>Member</th><th>Assessment status</th><th>Action</th></tr></thead><tbody>
        {entries.map(({member, assignment_id}) => <tr key={member.member_id}><td>{member.external_member_id}</td><td>{readable(member.assessment?.status || "not assessed")}</td><td><button disabled={busy} onClick={() => void open(member)}>View record</button> {role === "nurse" && <button disabled={busy} onClick={() => void run(async () => { await request(`/admin/assignments/${assignment_id}/return`, {method:"POST"}); setSelected(null); await refresh(); })}>Return case</button>}</td></tr>)}
      </tbody></table>
      {selected && <section><h3>{selected.external_member_id}</h3><button onClick={() => setSelected(null)}>Close</button>
        <p>{selected.assessment?.reason}</p>
        <table><thead><tr><th>Observation</th><th>Value</th><th>Recorded at</th></tr></thead><tbody>{(selected.observations || []).map((obs,i) => <tr key={i}><td>{obs.field_name}</td><td>{String(obs.value ?? "Unavailable")} {obs.unit}</td><td>{obs.observed_at || "Unrecorded"}</td></tr>)}</tbody></table>
        {role === "doctor" ? <form onSubmit={e => {e.preventDefault(); void run(async () => {await request(`/admin/members/${selected.member_id}/assessment`, {method:"PUT",body:{status,reason,next_action:nextAction}}); setSelected(null); await refresh();});}}>
          <label>Assessment status<select value={status} onChange={e=>setStatus(e.target.value)}>{statuses.map(s=><option key={s} value={s}>{readable(s)}</option>)}</select></label>
          <label>Review reason<input required minLength={2} maxLength={512} value={reason} onChange={e=>setReason(e.target.value)} /></label>
          <label>Next action<input required minLength={2} maxLength={512} value={nextAction} onChange={e=>setNextAction(e.target.value)} /></label>
          <button disabled={busy} className="primary">Save human review</button>
        </form> : <form onSubmit={e=>{e.preventDefault(); void run(async()=>{await request(`/admin/members/${selected.member_id}/follow-ups`,{body:{due_at:new Date(due).toISOString(),note}});setSelected(null);await refresh();});}}>
          <label>Follow-up date and time<input type="datetime-local" required value={due} onChange={e=>setDue(e.target.value)} /></label>
          <label>Note<input required minLength={2} maxLength={512} value={note} onChange={e=>setNote(e.target.value)} /></label>
          <button disabled={busy} className="primary">Schedule follow-up</button>
        </form>}
      </section>}
    </>}
  </section>;
}
