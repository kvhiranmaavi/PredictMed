"""Portable scoring for already prepared V3 data, Python 3.12."""

import csv, json, sys, struct, math
from pathlib import Path


def risk(row, model):
    x = [
        struct.unpack("f", struct.pack("f", float(row[k])))[0]
        for k in model["features"]
    ]
    if not all(map(math.isfinite, x)):
        raise ValueError("Expected preprocessed finite inputs")
    results = []
    for tree in model["trees"]:
        node = tree[0]
        while len(node) == 4:
            f, cut, left, right = node
            node = tree[left if x[f] <= cut else right]
        results.append(node[0])
    return sum(results) / len(results)


if __name__ == "__main__":
    model = json.loads(
        (Path(__file__).resolve().parents[2] / "models" / "forest.json").read_text()
    )
    with open(sys.argv[1], newline="") as src, open(
        sys.argv[2], "x", newline=""
    ) as dst:
        w = csv.writer(dst)
        w.writerow(["member_key", "research_risk_12m"])
        for row in csv.DictReader(src):
            w.writerow([row["member_key"], risk(row, model)])
