# PredictMed — embedded kidney health workspace

**Frontend-only drop-in package.** Designed to match the supplied PredictMed navy/blue/light-slate theme. No login, signout, registration, or new backend migrations.

## Get started in 2 minutes

1. Extract the delivered ZIP into the **root of your PredictMed repository**. It contains `predictMed/frontend/`; do not replace `predictMed/backend/`.
2. In a terminal at the repository root:

   ```sh
   cd predictMed/frontend
   npm ci
   npm run dev
   ```

3. Open http://127.0.0.1:5173/

Default demo mode contains **16 invented UI fixture members** (6 fictional scores, 10 withheld). No real patient records, actual model outputs, external AI service, or clinical execution are involved. Explore all five sections. In Members, search DEMO-0006 and use **Replay demo result** to see a simulated new-result reassessment. In Care Management, add a fictional note and approve tracking (local in-memory state, not clinical approval). Refreshing the browser resets the demonstration.

If npm installation is inconvenient, the included `dist/` build is already compiled. Run `cd dist && python3 -m http.server 5173` and open http://127.0.0.1:5173/. The separately supplied one-file HTML preview can be opened directly without npm; it is demo-only.

## Integrate into the existing application (no duplicate sidebar/login)

### Option A: React parent

Copy the `src/` component files into an appropriate feature folder in the existing React application, install `lucide-react` alongside the existing React dependencies, then mount the exported component inside the parent's existing authenticated route:

```tsx
import { PredictMed } from './features/predictmed'
<PredictMed
  embedded
  mode="api"
  apiBase="/api/v1"
  getAccessToken={() => existingAuth.getAccessToken()}
/>
```

Replace `existingAuth.getAccessToken()` with the existing parent's actual authorized token accessor. The frontend has no independent auth state. Pass a stable callback (e.g., useCallback) to prevent unnecessary refreshes.

### Option B: Non-React parent / prebuilt module

Serve the two files in `dist-embed/` on the parent application's **trusted same-origin** static asset server. Include the stylesheet and mount the workspace inside the parent shell, using its existing authenticated context:

```html
<link rel="stylesheet" href="/assets/predictmed/predictmed.css">
<div id="predictmed-module"></div>
<script type="module">
  import { mountPredictMed } from '/assets/predictmed/predictmed.js';
  const handle = mountPredictMed(document.getElementById('predictmed-module'), {
    embedded: true,
    mode: 'api',
    apiBase: '/api/v1',
    getAccessToken: () => existingAuth.getAccessToken()
  });
  // Call handle.unmount() when the parent route is removed.
</script>
```

You may use `mode: 'demo'` while developing the parent integration. For React source builds run `npm run build`; for the standalone embeddable ES module run `npm run build:embed`.

## Backend connection

Target: `feature/backend-integration` from the uploaded archive. Run the existing backend as instructed in `predictMed/backend/README_DETECTION_BACKEND.md` on port 8001. Import the pinned Stage C synthetic dataset and optionally execute the separate research dispatch job to generate saved scores. The backend requires an authorized doctor/admin research reviewer, enabled research endpoints and an allowlisted username. Do not disable any authentication or clinical authorization gates.

The local Vite development server proxies `/api/v1` to `http://127.0.0.1:8001` by default. Override only with your trusted backend using `PREDICTMED_BACKEND_URL` in a local .env file. In deployed mode use the parent application's same-origin reverse proxy. The standalone API switch is intended for integration testing; an authorized token must be supplied by the parent via the callback. Without an authorized session the app displays the backend error, not fabricated results. No tokens are embedded in code, stored by this module, or sent to third-party services.

## Contract mapping

| UI | Actual route (prefix /api/v1) |
|---|---|
| Members | GET /detection/patients (paginated) |
| Overview / prediction batch | GET /predictions/research-runs/latest |
| Prediction registry | GET /predictions/research-runs/{run_id}/records (paginated) |
| Latest member assessment | GET /patients/{id}/assessment |
| Member score | GET /patients/{id}/prediction?run_id=... |
| Assessment history | GET /patients/{id}/assessments (paginated) |
| Run reassessment | POST /patients/{id}/assess (request_id, as_of_at, trigger=manual) |

The findings UI reads the persisted assessment's `clinical_assessment.findings`. The client exposes the equivalent existing `/alerts` and historical run retrieval methods. The registry loads current persisted assessments with bounded concurrency, using the linked research-run assessment as a labeled fallback when no latest record exists. It does not join the unrelated legacy CSV patient routes. No model recalculation happens in the browser. A valid 0.0 score remains 0.0%; null/missing means unavailable. A score linked to an older assessment shows a landmark mismatch warning on a member page.

## Scope and limitations

- The canonical clinical-record/lab history API is absent; the live member profile displays actual assessment categories and finding references, not invented lab histories. The lab chart is fictional/demo-only.
- Clinical reasoning, capacity allocation, human approval, and follow-up are not mounted backend endpoints in the inspected integration branch. Live Care Management is read-only. Its simple capacity preview uses the Detection urgent flag first and then member ID; it is not a clinically validated optimizer. Demo tracking decisions and delayed-result replay are local and do not call or mutate backend data. No test orders, patient outreach, medication changes, or coverage decisions are authorized.
- The default registry data is synthetic research, not a deployed insurance population. Production access, clinical validation, and real inference remain the backend team's responsibility.
- The original brand logo file wasn't supplied; the preview uses a simple activity icon. The parent embeds just the feature's internal navigation, no second shell.
- React + TypeScript + Vite + lucide-react; custom scoped CSS and CSS charts are used for fast, dependency-light integration instead of Tailwind/shadcn or Recharts.

## Branch review (24 Dec 2026)

GitHub All Branches displayed six branches: `dev` (default; current ML research and research reasoning/prioritization/follow-up code), `Backend` (earlier backend folder), `feature/detection-agent` (detection rules), `feature/predictmed-integration` (research orchestration), `feature/backend-integration` (latest uploaded FastAPI + persisted research results), and `main` (older base). The three feature branch ZIPs were examined locally. GitHub's branch list and top-level dev/Backend/main trees were inspected; the full remote branches were not cloned due to a TLS certificate error. No GitHub branch was changed or pushed. Integrate the source from this archive into the backend integration branch or your team's eventual merged branch.

The older architecture guide's 37-feature model is not used as the current integration contract: the uploaded backend README specifies the JSN2009 36-feature profile.
