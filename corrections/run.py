import subprocess,sys,os,tempfile
from pathlib import Path
C=Path('corrections')
with tempfile.TemporaryDirectory(dir=C) as tmp:
    os.environ['TEMP']=os.environ['TMP']=str(Path(tmp).resolve())
    with (C/'regression_test_results.txt').open('w') as f:
        codes=[]
        for name in ['test_project.py','test_corrections.py']:
            print(name,file=f,flush=True)
            codes.append(subprocess.call([sys.executable,'-B','-m','unittest','discover','-s','tests','-p',name,'-v'],stdout=f,stderr=subprocess.STDOUT))
        codes.append(subprocess.call([sys.executable,'-B','corrections/verify.py'],stdout=f,stderr=subprocess.STDOUT))
print((C/'regression_test_results.txt').read_text()[-2400:])
sys.exit(max(codes))

