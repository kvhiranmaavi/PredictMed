# PredictMed Virtual Agent

This folder contains the reusable React/TypeScript chat widget. The PredictMed
frontend imports it directly; it is not a separate application. The widget's
local mock is keyword-based simulation only. The connected backend responder is
deterministic and knowledge-grounded; neither mode uses an LLM.

## Connected use

The main frontend passes the current in-memory bearer token using `getToken`,
uses the existing same-origin `/api` proxy, and posts to
`POST /api/v1/assistant/chat`. It passes only an optional `patientId` or
`runId`; it does not send browser-supplied clinical values. Patient and run
context are loaded and authorized by FastAPI.

The request contains `message`, optional recent conversational `history`, and
at most one of `patient_id` or `run_id`. The server validates the request and
does not use the supplied chat history as factual patient context. The response
contains `reply`, `scope`, source labels, limitations, research-safety flags,
and an optional `run_id` when the user explicitly requests the five-component
research analysis.

Doctor and Admin roles can select patient or run context according to existing
backend policies. Analysts can ask general educational questions only. The
backend is authoritative for access control.

## Local demo

`demo/main.tsx` explicitly sets `mockMode`. These keyword responses are local
simulation and are not connected to FastAPI or an LLM. The main PredictMed local
demo remains separate and does not mount this chat widget.

## Clinical and privacy boundary

The assistant does not diagnose, prescribe, calculate CKD risk, or create SHAP
explanations. Patient records currently come from the project's research cohort,
not a live EHR. Synthetic B000-B011 fixture scores are never attached to
patient records. A requested orchestration run is executed by the existing
`GeneralAgentOrchestrator`; its run, component statuses, and audit events use
the existing persistence service. Proposed care coordination items are not
reported as completed actions.

No provider SDK, API key, or paid external service is used.
