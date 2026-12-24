import { test } from "node:test";
import assert from "node:assert/strict";
import { people, seed, apply, view, date } from "./core.mjs";
import {
  backendRequest,
  canRequestPatientAnalysis,
  handleRequestFailure,
  loadRunDetails,
  presentExecution,
  requestPatientAnalysis,
} from "../src/orchestration-api.mjs";
import { sendGroundedChat } from "../../../backend/app/predictmed-ai-assistant/services/api-core.mjs";
import { adminPages, integratedRoleLabels, integratedRoleSupported } from "../src/admin-navigation.mjs";
import { MAX_IMPORT_BYTES, validateImportFile } from "../src/admin-import.mjs";
const [admin, nurse, doctor, supervisor] = people;
const run = (s, u, data) => apply(s, u, { ...data, version: s.version });
test("Integrated administrator navigation has exactly the finalized six sections", () => {
  assert.deepEqual(adminPages, [
    "Overview",
    "Data Integration Hub",
    "Member Assessment Coverage",
    "Business Analytics",
    "AI Transparency",
    "Organization & Audit Logs",
  ]);
  assert.deepEqual(Object.keys(integratedRoleLabels), ["admin", "nurse", "doctor"]);
  assert.equal(integratedRoleSupported("analyst"), false);
  assert.equal(integratedRoleSupported("supervisor"), false);
});
test("Administrator file picker accepts supported types within the backend size limit", () => {
  assert.equal(validateImportFile({ name: "members.CSV", size: 12 }), null);
  assert.equal(validateImportFile({ name: "records.xlsx", size: MAX_IMPORT_BYTES }), null);
  assert.equal(validateImportFile({ name: "records.zip", size: 20 }), null);
  assert.match(validateImportFile({ name: "records.pdf", size: 20 }), /CSV, XLSX, or ZIP/);
  assert.match(validateImportFile({ name: "records.csv", size: MAX_IMPORT_BYTES + 1 }), /20 MiB/);
});
test("Nurse referral, clinician response and follow-up", () => {
  let s = seed(),
    id = "B000",
    text = "Reviewed";
  assert.equal(
    view(s, doctor).members.some((x) => x.id === id),
    false,
  );
  run(s, nurse, { type: "Refer", id, text });
  assert.equal(
    view(s, doctor).members.find((x) => x.id === id).status,
    "Clinical review",
  );
  run(s, doctor, { type: "Reply", id, text });
  run(s, nurse, { type: "Approve", id, text, due: date() });
  run(s, nurse, { type: "Complete", id, text });
  assert.equal(s.members[0].status, "Closed");
});
test("Scope and stale revision checks", () => {
  let s = seed();
  assert.throws(() => run(s, nurse, { id: "B009", type: "Refer", text: "x" }));
  assert.throws(() => run(s, admin, { id: "B009", type: "Refer", text: "x" }));
  assert.throws(() => apply(s, nurse, { version: -1 }));
  assert.equal(view(s, supervisor).members[0].visits.length, 0);
});
test("No automatic risk for new lab data or duplicate dates", () => {
  let s = seed();
  let row = {
    id: "B000",
    name: "Maya Rao",
    date: "2026-01-02",
    egfr: 42,
    unit: "mL/min/1.73m2",
    equation: "JSN2009",
  };
  run(s, admin, { type: "import", rows: [row, row] });
  assert.equal(s.members[0].risk, null);
  assert.equal(s.issues.length, 1);
  assert.equal(s.members[0].visits.length, 4);
});
test("Supervisor assignments change nurse scope and respect capacity", () => {
  let s = seed(),
    owners = Object.fromEntries(s.members.map((m) => [m.id, m.owner]));
  owners.B009 = "N1";
  run(s, supervisor, {
    type: "assign",
    owners,
    minutes: 20,
    capacity: s.capacity,
  });
  assert.ok(view(s, nurse).members.find((m) => m.id === "B009"));
  assert.throws(() =>
    run(s, supervisor, {
      type: "assign",
      owners,
      minutes: 20,
      capacity: { ...s.capacity, N1: 10 },
    }),
  );
});

test("Doctor and admin submit authenticated orchestration requests using workspace IDs", async () => {
  for (const role of ["doctor", "admin"]) {
    let requested;
    const response = { ok: true, json: async () => ({ run_id: "run-real", status: "partial", executions: [] }) };
    const result = await requestPatientAnalysis("R 12", ["patient_data_analysis"], role, "bearer-value", async (url, init) => {
      requested = { url, init };
      return response;
    });
    assert.equal(requested.url, "/api/v1/agents/patients/R%2012/analysis");
    assert.equal(requested.init.method, "POST");
    assert.equal(requested.init.headers.Authorization, "Bearer bearer-value");
    assert.deepEqual(JSON.parse(requested.init.body), { components: ["patient_data_analysis"] });
    assert.equal(result.run_id, "run-real");
  }
});

test("Analyst analysis is rejected before an individual-patient API request", async () => {
  let calls = 0;
  assert.equal(canRequestPatientAnalysis("analyst"), false);
  await assert.rejects(Promise.resolve().then(() => requestPatientAnalysis("R1", ["patient_data_analysis"], "analyst", "token", async () => {
    calls += 1;
    return { ok: true, json: async () => ({}) };
  })), (error) => error.status === 403);
  assert.equal(calls, 0);
});

test("Successful and partial backend responses are returned without fabricated results", async () => {
  const actual = { run_id: "real-run", status: "partial", research_only: true, executions: [
    { agent: "patient_data_analysis", status: "success", duration_ms: 3.2, output: { available_fields: [] } },
    { agent: "ckd_risk_analysis", status: "skipped", reason: "live_clinical_inference_unavailable", output: { status: "unavailable_for_clinical_patient", risk_12m: null } },
  ] };
  const result = await backendRequest("/agents/patients/R1/analysis", {
    token: "doctor-token", body: { components: ["patient_data_analysis", "ckd_risk_analysis"] },
    fetchImpl: async () => ({ ok: true, json: async () => actual }),
  });
  assert.deepEqual(result, actual);
  assert.equal(result.executions[1].status, "skipped");
});

test("Failed and skipped component presentation keeps actual states and safe reasons", () => {
  const failed = presentExecution({ agent: "clinical_information_support", status: "failed", duration_ms: 2, reason: "component_failed" });
  const skipped = presentExecution({ agent: "care_coordination", status: "skipped", reason: "required_upstream_output_unavailable" });
  assert.equal(failed.status, "failed");
  assert.equal(failed.reason, "component_failed");
  assert.equal(skipped.status, "skipped");
  assert.equal(skipped.reason, "required_upstream_output_unavailable");
});

test("Research risk output is separated and numerical fixture values are suppressed in patient analysis", () => {
  const presented = presentExecution({
    agent: "ckd_risk_analysis", status: "skipped", reason: "live_clinical_inference_unavailable",
    output: { status: "unavailable_for_clinical_patient", risk_12m: 0.42, survival_at_12m: 0.58, research_only: true },
  });
  assert.equal(presented.researchOnly, true);
  assert.equal(presented.output.status, "unavailable_for_clinical_patient");
  assert.equal("risk_12m" in presented.output, false);
  assert.equal("survival_at_12m" in presented.output, false);
  const report = presentExecution({ agent: "explanation_reporting", status: "success", output: { research_model_output: "Skipped: no clinical inference." } });
  assert.equal(report.researchModelOutput, "Skipped: no clinical inference.");
});

test("Persistent history detail uses all three authenticated run endpoints", async () => {
  const urls = [];
  const data = {
    "/api/v1/agents/runs/run-1": { run_id: "run-1", status: "completed" },
    "/api/v1/agents/runs/run-1/executions": [{ component_name: "patient_data_analysis" }],
    "/api/v1/agents/runs/run-1/audit": [{ event_type: "run_finished" }],
  };
  const result = await loadRunDetails("run-1", "admin-token", async (url, init) => {
    urls.push(url);
    assert.equal(init.headers.Authorization, "Bearer admin-token");
    return { ok: true, json: async () => data[url] };
  });
  assert.equal(urls.length, 3);
  assert.equal(result.run.run_id, "run-1");
  assert.equal(result.executions[0].component_name, "patient_data_analysis");
  assert.equal(result.audit[0].event_type, "run_finished");
});

test("Backend errors and network failures never fall back to a mock success", async () => {
  for (const status of [401, 403, 404, 422, 503]) {
    await assert.rejects(backendRequest("/agents/runs", {
      token: "token", fetchImpl: async () => ({ ok: false, status, json: async () => ({ detail: "private backend detail" }) }),
    }), (error) => error.status === status && !error.message.includes("private backend detail"));
  }
  await assert.rejects(backendRequest("/agents/runs", { fetchImpl: async () => { throw new Error("socket details"); } }),
    (error) => error.status === 0 && !error.message.includes("socket details"));
});

test("Authentication expiry invokes the connected workspace sign-out handler", () => {
  let expired = 0;
  const message = handleRequestFailure(Object.assign(new Error("Your session expired."), { status: 401 }), () => { expired += 1; });
  assert.equal(expired, 1);
  assert.equal(message, "Your session expired.");
});

test("Virtual Agent sends only a patient reference, run reference, chat text and bearer token", async () => {
  let captured;
  const result = await sendGroundedChat({
    apiBaseUrl: "",
    body: { message: "Summarize", history: [], patient_id: "R000001" },
    token: "memory-token",
    signal: new AbortController().signal,
    fetchImpl: async (url, options) => {
      captured = { url, options };
      return { ok: true, status: 200, json: async () => ({ reply: "Actual backend answer", scope: "patient", sources: [], limitations: [], research_only: true, not_clinically_validated: true }) };
    },
  });
  assert.equal(captured.url, "/api/v1/assistant/chat");
  assert.equal(captured.options.headers.Authorization, "Bearer memory-token");
  assert.deepEqual(JSON.parse(captured.options.body), { message: "Summarize", history: [], patient_id: "R000001" });
  assert.equal("patientContext" in JSON.parse(captured.options.body), false);
  assert.equal(result.reply, "Actual backend answer");
});

test("Virtual Agent handles auth, role, validation, backend, empty-response and timeout errors", async () => {
  let expired = 0;
  for (const status of [401, 403, 404, 422, 500, 503]) {
    await assert.rejects(sendGroundedChat({
      apiBaseUrl: "", body: { message: "Question" }, signal: new AbortController().signal,
      onUnauthorized: () => { expired += 1; },
      fetchImpl: async () => ({ ok: false, status, json: async () => ({ detail: "private traceback" }) }),
    }), (error) => !error.message.includes("private traceback"));
  }
  assert.equal(expired, 1);
  await assert.rejects(sendGroundedChat({
    apiBaseUrl: "", body: { message: "Question" }, signal: new AbortController().signal,
    fetchImpl: async () => ({ ok: true, status: 200, json: async () => ({ reply: "  ", scope: "education" }) }),
  }), /invalid or empty response/);
  await assert.rejects(sendGroundedChat({
    apiBaseUrl: "", body: { message: "Question" }, signal: new AbortController().signal, timeoutMs: 5,
    fetchImpl: async (_url, { signal }) => new Promise((_resolve, reject) => {
      signal.addEventListener("abort", () => reject(Object.assign(new Error("aborted"), { name: "AbortError" })), { once: true });
    }),
  }), /timed out/);
});

test("Invalid login and dependency failures are not reported as successful sessions", async () => {
  await assert.rejects(backendRequest("/auth/login", {
    body: {username:"test", password:"incorrect"},
    fetchImpl: async () => ({ok:false,status:401,json:async()=>({detail:"Invalid username or password"})})
  }), (error)=>error.status===401 && error.message==="Invalid username or password.");
  await assert.rejects(backendRequest("/workspace", {
    token:"test", fetchImpl:async()=>({ok:false,status:503,json:async()=>({})})
  }), (error)=>error.status===503 && error.message.includes("dependency"));
});
