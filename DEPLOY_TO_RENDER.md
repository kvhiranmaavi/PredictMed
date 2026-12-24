# Submit the deployed PredictMed prototype

This branch repairs backend integration and adds one same-origin Docker service
and PostgreSQL. The existing frozen trained model runs its 12 synthetic replay
fixtures. The separate Detection Agent is deliberately excluded. The original
private research cohort, original agent capacity archive and SHAP/evaluation
archives are not in the public source. Live clinical inference is unavailable.
The deployed site is for **fictional demonstration records only**.

## 1. Push the source on a new branch

Unzip PredictMed_Render_Ready.zip as a new folder. Copy its contents into a new
Git branch of the original repository (do not replace existing `.env`, private
datasets, credentials or local database files; never commit those files).
If using the original checked out repository on a Mac:

```bash
cd /path/to/PredictMed
git status --short
git fetch origin
git switch -c deploy/render-prototype origin/main
rsync -av --exclude='.git' --exclude='.env' --exclude='datasets' \
    ~/Downloads/PredictMed_Render_Ready/PredictMed-main/ ./
git add -A
git diff --cached --stat
git commit -m "Repair backend integration and deploy prototype to Render"
git push -u origin deploy/render-prototype
```

If downloads were extracted directly as `PredictMed-main`, adjust the rsync source
to `~/Downloads/PredictMed-main/`. Check the original branch is the intended
base. Do not force-push; do not include private patient records.

## 2. Deploy the Blueprint

1. Open https://dashboard.render.com/ and sign in with GitHub.
2. Select New → Blueprint and choose the PredictMed repository and
   `deploy/render-prototype` branch. Blueprint path: `render.yaml`.
3. Supply strong distinct 12+ character passwords for
   `PREDICTMED_ADMIN_PASSWORD` and `PREDICTMED_REVIEWER_PASSWORD`.
   Store them privately; do not put them in Git or this document.
4. Review the plan: the blueprint requests a free web service and free
   PostgreSQL. Do not approve paid resources without deciding you want them.
5. Apply the blueprint. Render builds both React and Python, provisions
   PostgreSQL, runs migrations and seeds four explicitly fictional organization
   members only if the organization is empty. Wait for Live.
6. Open the actual web service URL displayed by Render and check
   `/api/v1/ready`. Expect database ready and research model ready.
   Missing research CSVs and unavailable clinical inference are expected.
7. Sign into the frontend using `demo-admin` with your admin password, or
   `demo-doctor` with the separately chosen reviewer password.
   Admin: Overview, data import, directory, staffing and assignments.
   Doctor: organization review and Research replay (B000–B011).
   Create a nurse and assign a fictional member via the admin UI.
8. Submit the **actual Render URL**, not localhost. Give reviewer credentials
   using a private channel, never publicly publish an admin password.

The free services may cold-start; the frozen scientific stack may need
more memory than the free plan offers. If model readiness is unavailable,
inspect the logs; do not misrepresent it as working. Docker is designed
for this hosting workflow but was not built in the authoring environment.
The free database's availability/expiration is subject to Render's plan.
No real health data, provider credentials, secrets or private research
assets should be uploaded to the deployed prototype.

## Verification

- /api/v1/health: process liveness
- /api/v1/ready: database/schema and research worker readiness
- /docs: FastAPI API schema
- /: React UI, served from the same origin as all API routes
