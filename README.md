# PredictMed | VS Code project

Open this folder in VS Code. The input is your modified PredictMed_ROUTE.xlsx. Keep the workbook and generated patient files private. No other ZIP is required. See docs/fields.csv for the 37 model inputs.

## First run on Windows
Install 64-bit Python 3.12, VS Code and its Python extension. Open Terminal > New Terminal in the folder containing main.py. In PowerShell run

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

Choose Python Select Interpreter from the command palette and select the .venv interpreter. Open Run and Debug and run the numbered configurations in order, or use the commands below. No environment activation is needed for these commands.

## Run one step at a time

1. Clinical preprocessing

       .\.venv\Scripts\python.exe main.py layer1

   Read src/layer1/harmonize.py for the CKD-EPI 2021 baseline calculation, src/layer1/classify.py for G categories and src/targets.py for the 12-month landmark. Check data/layer1/timeline.csv and eligibility.csv. Expect 1,138 members and 747 eligible for training or testing. Only baseline has creatinine, so longitudinal calculations use the original study eGFR values. UPCR remains distinct from UACR. Repeated low eGFR is a feature, not a diagnosis.

2. Deterioration and features

       .\.venv\Scripts\python.exe main.py layer2

   src/layer2/lmm.py estimates patient slopes. src/features.py builds the 37 model columns. Inspect data/layer2/candidates.csv and data/model_37/train_X.csv. The mixed model and median fills are learned only on 629 training histories. The remaining 118 are held out. The first column, member_key, joins records and is never an input feature. Hashes are pseudonyms only.

3. Train the model

       .\.venv\Scripts\python.exe main.py train

   src/layer3/train_rsf.py trains 400 trees using train_X.csv and train_y.csv. The output is models/forest.json and models/report.json. The portable export predicts at the 12-month horizon. Performance evaluation remains pending. The internal export check confirms matching scores on training records only.

4. Separate demonstration and checks

       .\.venv\Scripts\python.exe main.py demo
       .\.venv\Scripts\python.exe -m unittest discover -s tests

   src/simulation/members.py generates 120 fictional insurance members. src/layer2/piecewise.py estimates medication-phase trends for eligible simulated cases only. src/simulation/hybrid.py pairs simulated attributes with the development histories in data/hybrid_demo. The 53-column scenario file cannot be used to validate real predictive performance. Nothing in these demo folders enters RSF training.

To rebuild all four steps in sequence use

    .\.venv\Scripts\python.exe main.py all

For macOS or Linux use python3.12 -m venv .venv and replace the Windows interpreter path in subsequent commands with .venv/bin/python. Rerunning a stage overwrites its generated output. Rerun subsequent stages after changing earlier code. Do not use Python optimization flags.

## Optional prediction smoke test
Use only prepared input in the exact format of train_X.csv. The destination must be a new file.

    .\.venv\Scripts\python.exe -m src.layer3.predict data/model_37/train_X.csv data/example_scores.csv

## What the experiment means
CKD-ROUTE, Iimori et al., https://doi.org/10.5061/dryad.kq23s . The supplied modified workbook was not checked against the untouched archive. Data from months 0, 6 and 12 predict progression recorded after month 12 through month 24. The study event is over 50% eGFR loss from enrollment or dialysis initiation. The reference value does not reset at month 12. Event-free patients with short observation periods are censored. Death is treated as censoring in this prototype, so estimates are not competing-risk adjusted. Do not use for clinical decisions. The holdout has only 11 events. Refit all learned preprocessing within training folds during tuning.

The four agents, payer integrations and clinical deployment are separate future work. This project implements the data and model pipeline. The source workbook remains unchanged and contains all follow-up periods. The code limits prediction features to the first year.
