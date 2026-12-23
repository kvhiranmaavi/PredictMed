import os

for name in [
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
]:
    os.environ[name] = "1"
import argparse
import tempfile
import zipfile
from pathlib import Path

from src.layer1.cohort import cohort, require, verify
from src.layer1.source import reconcile
from src.layer3.training import dump, train


def locate(arg, tmp):
    base = Path(__file__).resolve().parent
    options = (
        [Path(arg)]
        if arg
        else [
            p / name
            for p in (base, base.parent)
            for name in (
                "PredictMed_Dataset_Linked.zip",
                "PredictMed_Dataset_Linked",
                "PredictMed_Dataset",
            )
        ]
    )
    path = next((p for p in options if p.exists()), None)
    require(
        path is not None,
        "Place PredictMed_Dataset_Linked.zip beside main.py or specify --data PATH",
    )
    if path.is_file():
        with zipfile.ZipFile(path) as z:
            z.extractall(tmp)
        path = Path(tmp)
    if not (path / "manifest.json").exists():
        path = path / "PredictMed_Dataset"
    require((path / "manifest.json").exists(), "Missing manifest in " + str(path))
    return path


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "action", choices=["audit", "demo", "smoke", "train", "replay", "all"]
    )
    p.add_argument("--data")
    p.add_argument("--out")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--draws", type=int, default=8, choices=range(1, 101))
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = locate(args.data, tmp)
        manifest = verify(root)
        out = Path(
            args.out or ("runs/smoke" if args.action == "smoke" else "runs/research")
        ).resolve()
        require(not out.is_relative_to(root.resolve()), "Keep outputs outside dataset")
        out.mkdir(parents=True, exist_ok=True)
        b, h, y = cohort(root, out)
        dump(out / "source_audit.json", reconcile(root, b, h, y))
        print(
            "Verified real cohort:", len(b), "events:", int(y.event.sum()), flush=True
        )
        if args.action in ("all", "train", "smoke"):
            require(
                not (out / "models").exists(),
                "Choose fresh --out DIRECTORY to preserve existing models",
            )
            train(
                b,
                h,
                y,
                out / "models",
                manifest,
                args.action == "smoke",
                args.draws,
                args.jobs,
            )
        if args.action in ("demo", "all", "replay", "smoke"):
            from src.demo import demo

            demo(root, out, args.action != "demo", manifest)


if __name__ == "__main__":
    main()
