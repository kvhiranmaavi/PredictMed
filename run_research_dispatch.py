"""Run the pinned ML CLI after Detection in explicit synthetic replay mode."""
import argparse
import json
import subprocess
from pathlib import Path
from agents.research_dispatch import run


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for opt in ("dataset","ml-root","models","ml-python","output-dir"):
        p.add_argument("--"+opt,type=Path,required=True)
    p.add_argument("--engine",choices=("python","langgraph"),default="langgraph")
    p.add_argument("--reference-scores",type=Path)
    p.add_argument("--confirm-synthetic-research",action="store_true")
    a=p.parse_args()
    try:
        print(json.dumps(run(a.dataset,a.ml_root,a.models,a.ml_python,a.output_dir,
            engine=a.engine,confirm_research=a.confirm_synthetic_research,reference_scores=a.reference_scores),indent=2))
    except subprocess.CalledProcessError as e:
        raise SystemExit("ML CLI execution failed; no dispatch result published.\n"+e.stderr[-3000:])

if __name__=="__main__":
    main()
