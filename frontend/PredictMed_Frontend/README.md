# PredictMed frontend

Backend-connected mode now includes persisted Administrator data imports,
organization member assessments, operational analytics, staff/capacity and
assignment workflows, audit search/export, external JSON synchronization, and
verified research transparency. See [API.md](API.md) for the current routes,
security scopes, migration and startup details. The local simulation mode below
remains a separate demonstration mode.

First working integration build. React 18, TypeScript, Vite, Recharts, Lucide, Papa Parse and read-excel-file. Use Node 22.12 or newer with npm. Open this folder beside your existing project. No Python source or model files need replacement.

## Start in VS Code

Open the terminal in the folder containing package.json.

    npm ci
    npm run dev:local

For this fictional walkthrough, first unset PREDICTMED_API. Use the local URL printed in the terminal. Keep the terminal running. In local mode the terminal prints an automatically generated shared test password on startup. Each account has its own server-assigned role. Sign out before switching accounts or use separate browser profiles. Do not enter real credentials or patient data.

| Workspace | Local sign-in |
| --- | --- |
| Insurance administrator | admin@predictmed.test |
| Care manager | nurse@predictmed.test |
| Clinical reviewer | doctor@predictmed.test |
| Care supervisor | supervisor@predictmed.test |
| Additional nurses | ben@predictmed.test and sara@predictmed.test |

1. Administrator → Data imports. Upload public/labs.csv and check member coverage. Import it twice to see duplicates held. Corrections are editable. ISO dates, JSN2009 eGFR in mL/min/1.73m2, one row per member and date. The local importer is a narrow file intake, not clinical validation.
2. Supervisor → Preview available slots, review the case list, then confirm. Changing nurse minutes or dragging a case only stages changes. Unassigned cases remain visible. All active cases count toward this simple local capacity calculation.
3. Nurse → Maya Rao → click a graph point, enter a question, then Send to clinician.
4. Doctor → select Maya and send a reply. Return to the nurse account, open Handoffs, select the returned case and approve with a dated task. Use Follow-ups to record completion. No real messages are sent.
5. Activity shows saved actions. Use the refresh button or allow 15 seconds for another session to update. Reset unsaved assignments if the workspace revision changes.

Local-only helper stores fictional data in .predictmed-local-v1.json under your user home. Stop the server and rename that file to start fresh. The password changes on restart. This is a single-machine development helper with a shared session password, unencrypted file storage and no production identity or compliance controls. Never expose it to a network. The 12 B member histories and probabilities are saved outputs from the supplied synthetic research replay. Names, staffing, review flags, screening example and task states are illustrative. No real clinical records are packaged. AI transparency displays historical research summaries provided by the team. Screenshots in previews show one walkthrough.

## Connect the backend

See [backend integration repair/setup](../../BACKEND_INTEGRATION_REPAIR.md)
for PostgreSQL, database migration, admin provisioning, isolated ML and macOS
startup instructions. The normal `npm run dev` now connects to FastAPI on port
8001 by default. Set `PREDICTMED_API` if the API uses another address.
Administrator, doctor and nurse organization workflows use persistent backend
routes. Private cohort and synthetic research scoring remain separate.
Use `npm run dev:local` with PREDICTMED_API unset for fictional simulation only.

    npm test
    npm run build
    npm run preview

## Scope

The local build exercises account workflows, intake, corrections, recorded scores, review tasks and assignment edits. It does not run Python, call agents, connect hospital feeds, send alerts or provision accounts. Clinical scores from the replay are cleared for reassessment on new data. Incoming members stay unscored until a connected service provides scores. Live SHAP explanations, LMM values, connected-source status and care suggestions require backend data. Organization access is read-only. Full payer file mapping, staffing calendars, provider drill-downs, live notifications, detailed agent traces, PDF reports, tracking of reassessment versions and external integrations remain further work.
