# PredictMed | FastAPI handoff

Extract reference_run and backend_check beside the existing predict.py and src directory. Keep your team's corrected source. Do not overwrite an existing different model bundle. No training data or live patient records are included. Load Joblib files only from the trusted internal deployment folder. Never accept serialized models, model paths or hashes from an API caller. Keep the model server-side.

## Smoke test

Use the existing project virtual environment or a separate Python 3.12 environment. From the project root in PowerShell, install the requirements only if needed.

    .\.venv\Scripts\python.exe -m pip install -r backend_check\requirements.txt
    .\.venv\Scripts\python.exe backend_check\verify.py

To additionally verify your extracted linked dataset, provide its folder containing manifest.json as the last argument.

    .\.venv\Scripts\python.exe backend_check\verify.py "C:\path\to\PredictMed_Dataset"

The check runs your existing predict.py against the supplied fictional cases in a temporary directory. Expected output is 12 of 12 matching within 1e-10. This checks numerical compatibility. It does not establish clinical validity.

## Dataset and model

PredictMed_Dataset_Linked, Japanese CKD-ROUTE workbook derivative. The reference dataset's manifest SHA-256 matches model_metadata.json. The forest was fitted on all 747 eligible records after internal evaluation, 78 progression events, zero synthetic training rows, 200 trees. The fitted model is for research use. Its in-sample scores must not be presented as held-out evaluation results.

## Two input paths

1. Existing eligible linked records. Join clinical/baseline.csv and clinical/history.csv by member_key. Match the exact templates under input/ except for synthetic tags and simulation-only fields. History requires one compatible eGFR per visit_month 0, 6, 12. Use the existing baseline normalization, fitted preprocessing including the saved LMM and medians, and the corrected frozen-model adapter. Do not refit. No additional dates are required for this pre-screened cohort replay. Never use future outcomes as input.
2. Incoming records via predict.py. See input/patients.csv, laboratory_results.csv and baseline.csv for exact synthetic headers. In real research mode omit --synthetic, remove synthetic tags, add cohort_compatible=1 to independently reviewed patients, baseline_date and available_at to baseline and supply --events with member_key,event_type,event_date,available_at. Use an empty header only for a verified empty event history. Use ISO dates. Labs must be available by the prediction date. The model expects exact calendar months 0, 6, 12 and compatible JSN eGFR or supported creatinine inputs. Preserve all eligibility and safety checks. Do not silently generate dates from undated records. Keep synthetic replay separate.

## Frozen input contract

Use selected_features.json in its saved order. The forest expects a numeric DataFrame with those 36 columns, no member_key. B000_frozen_vector.csv has a leading lookup key to remove before comparison. The original model has a legacy naming mismatch in positions 1 and 2. Internally the column labelled baseline_age carries the sex code, and baseline_sex_code carries age. Keep incoming fields semantically correct. Use the corrected project adapter once at the model boundary. Do not manually swap raw patient fields or apply a second swap. B000 has age 45 and gender 1, so its frozen vector starts 1,45. Confirm against the sample vector using your corrected code. Match this before enabling the route.

Return risk_12m as 1 minus survival at month 12, a 0–1 probability for progression during months (12,24] from enrollment. Use the project's probability helper. Generic rsf.predict() does not return this probability. Preserve eligibility, flags and a null risk when withheld. Fail closed for missing or incompatible artifacts.

## Verified example

input/ contains the linked synthetic inputs. expected/ contains the reference CLI outputs. Member B000 on 2026-01-01 returned research_scored with risk_12m 0.006922820463693302. These are actual model outputs on fictional data. The available reference source was tested here. Your corrected backend needs its own smoke test.

## Runtime and ordered names

Python 3.12.16 (main, Dec  8 2026, 22:30:23) [Clang 23.1.3 ] 

numpy==2.3.5
scipy==1.17.0
pandas==2.2.3
statsmodels==0.14.6
scikit-learn==1.8.0
scikit-survival==0.27.0
pandera==0.29.0
joblib==1.5.3
openpyxl==3.1.5

1. baseline_age
2. baseline_sex_code
3. baseline_sbp
4. baseline_bmi
5. baseline_hemoglobin
6. baseline_albumin
7. baseline_creatinine
8. baseline_upcr
9. baseline_hypertension
10. baseline_cvd
11. baseline_diabetes
12. baseline_raasi
13. baseline_ccb
14. baseline_diuretic
15. baseline_occult_blood
16. baseline_upcr_missing
17. baseline_sbp_missing
18. baseline_diabetes_and_htn
19. egfr_m0
20. egfr_m6
21. egfr_m12
22. egfr_change_12m
23. egfr_change_pct
24. egfr_change_recent_6m
25. egfr_sd
26. lmm_slope_year
27. recent_drop_gt20pct
28. repeated_low_egfr
29. g_band_m12
30. g_band_worsened
31. egfr_min
32. egfr_max
33. egfr_mean
34. egfr_max_drop_pct
35. g_transition_count
36. egfr_below60_count
