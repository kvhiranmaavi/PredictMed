export const orchestrationComponents = [
  "patient_data_analysis",
  "ckd_risk_analysis",
  "clinical_information_support",
  "care_coordination",
  "explanation_reporting",
];

export const componentLabels = {
  patient_data_analysis: "Patient Data Analysis",
  ckd_risk_analysis: "CKD Risk Analysis",
  clinical_information_support: "Clinical Information Support",
  care_coordination: "Care Coordination",
  explanation_reporting: "Explanation and Reporting",
};

export function canRequestPatientAnalysis(role) {
  return role === "doctor" || role === "admin";
}

export function presentExecution(execution) {
  const isResearchRisk = execution.agent === "ckd_risk_analysis";
  const output = execution.output || null;
  return {
    name: componentLabels[execution.agent] || "Agent component",
    status: execution.status,
    duration: Number.isFinite(execution.duration_ms) ? `${execution.duration_ms.toFixed(1)} ms` : null,
    reason: execution.reason || null,
    output: isResearchRisk && output ? {
      status: output.status,
      reason: output.reason,
      research_only: output.research_only,
    } : output,
    researchModelOutput: execution.agent === "explanation_reporting" && typeof output?.research_model_output === "string"
      ? output.research_model_output : null,
    researchOnly: isResearchRisk,
  };
}

function safeError(status) {
  if (status === 401) return "Your session expired. Sign in again.";
  if (status === 403) return "Your role does not have permission to access this information.";
  if (status === 404) return "The requested patient or orchestration run is unavailable.";
  if (status === 422) return "The request did not pass validation. Check the selected components.";
  if (status === 503) return "A backend dependency is unavailable. Check the API readiness endpoint and the required dataset/model configuration.";
  if (status >= 500) return "The backend could not complete the request. Try again later.";
  return "The backend rejected the request.";
}

export function handleRequestFailure(cause, onExpired) {
  if (cause?.status === 401) onExpired();
  return cause instanceof Error ? cause.message : "Request failed";
}

export async function backendRequest(path, { token, body, method, fetchImpl = fetch } = {}) {
  let response;
  try {
    response = await fetchImpl("/api/v1" + path, {
      method: method || (body === undefined ? "GET" : "POST"),
      cache: "no-store",
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch {
    throw Object.assign(new Error("Cannot reach the PredictMed backend. Check the connection and try again."), {
      status: 0,
    });
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw Object.assign(new Error(path === "/auth/login" && response.status === 401 ? "Invalid username or password." : safeError(response.status)), { status: response.status });
  }
  return payload;
}

export function requestPatientAnalysis(patientId, components, role, token, fetchImpl = fetch) {
  if (!canRequestPatientAnalysis(role)) {
    throw Object.assign(new Error("Your role does not have permission to start patient analysis."), { status: 403 });
  }
  if (typeof patientId !== "string" || !patientId.trim() || !Array.isArray(components) || components.length === 0) {
    throw Object.assign(new Error("Select a patient and at least one component."), { status: 422 });
  }
  return backendRequest(`/agents/patients/${encodeURIComponent(patientId)}/analysis`, {
    token,
    body: { components },
    fetchImpl,
  });
}

export async function loadRunDetails(runId, token, fetchImpl = fetch) {
  const safeRunId = encodeURIComponent(runId);
  const [run, executions, audit] = await Promise.all([
    backendRequest(`/agents/runs/${safeRunId}`, { token, fetchImpl }),
    backendRequest(`/agents/runs/${safeRunId}/executions`, { token, fetchImpl }),
    backendRequest(`/agents/runs/${safeRunId}/audit`, { token, fetchImpl }),
  ]);
  return { run, executions, audit };
}
