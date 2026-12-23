@echo off
setlocal
cd /d "%~dp0"
set "PREDICTMED_DATA=%CD%\..\..\PredictMed_Dataset_Linked.zip"
.venv\Scripts\python.exe -m unittest discover -s tests -v
