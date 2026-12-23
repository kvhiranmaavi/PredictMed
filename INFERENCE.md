# Batch research inference

With the extracted dataset folder beside main.py, run in PowerShell. Adjust $s for a different dataset location.

```powershell
$s = ".\PredictMed_Dataset\simulation"
.\.venv\Scripts\python.exe predict.py --models reference_run/models --synthetic --patients "$s\replay\patients.csv" --labs "$s\replay\laboratory_results.csv" --baseline "$s\model_input\baseline.csv" --output runs/batch01
```

The output directory must be new. Read research_scores.csv, timeline.csv and audit.csv. A blank risk means withheld. Do not fill it with zero. Never send the fixtures to actual healthcare systems.

### Input format

Use the supplied fixture headers. The supported batch format has one as-of date per member, ISO day dates throughout and a common member_key. Accepted lab names and units appear in src/layer1/incoming.py. Provide specimen_id when deriving UACR. An IDMS assay is needed for Cr. Accepted reported equation is JSN2009. Extra observations may inform flags, but only exact calendar months 0, 6 and 12 enter the forest. Unmatched dates should produce abstention. Extra lab values do not become new trained predictors.

For compatible, pre-screened research input omit --synthetic. Real baseline must include all original clinical baseline columns plus baseline_date and available_at. The entire baseline snapshot must have been known by the cutoff. Include cohort_compatible=1 in patients.csv only after independent review of population and variable compatibility. Provide --events pointing to a CSV with member_key,event_type,event_date,available_at. Event types are AKI, dialysis and transplant. If no events were observed, supply the header alone. This interface assumes a complete supplied history and does not verify actual coverage, ethnicity, absence of previous progression, or the clinical appropriateness of the equation. An incompatible population must not be scored.

Training always reads clinical files from the linked dataset, independently of this scoring command. Synthetic replay is a software check. No treatment recommendations are generated.
