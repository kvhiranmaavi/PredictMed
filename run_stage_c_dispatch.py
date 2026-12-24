"""Run the verified fictional Stage C joint research workflow."""
import argparse
import json
import subprocess
from pathlib import Path
from agents.stage_c_dispatch import run

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for flag in ("dataset","ml-root","models","ml-python","output-dir"):p.add_argument("--"+flag,type=Path,required=True)
    p.add_argument("--engine",choices=("python","langgraph"),default="langgraph")
    p.add_argument("--confirm-synthetic-research",action="store_true")
    a=p.parse_args()
    try:print(json.dumps(run(a.dataset,a.ml_root,a.models,a.ml_python,a.output_dir,engine=a.engine,
                   confirm_research=a.confirm_synthetic_research),indent=2))
    except subprocess.CalledProcessError as e:
        raise SystemExit("ML execution failed; no successful output published.\n"+str(e.stderr)[-3000:])
if __name__=="__main__":main()
