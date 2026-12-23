"""Cross-check two generation directories using independent NumPy masks."""
import argparse
from hashlib import file_digest, sha256
import json
import math
from pathlib import Path

import numpy as np


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def verify_cases(folder, identifier, columns):
    n = len(columns["a"])
    ordered = {field: np.sort(values) for field, values in columns.items()}
    truth = read(folder / "truth.json")
    seen = set()
    results = {}
    for phase, prefix, size in (("calibration", "C", 18), ("held_out", "E", 12)):
        cases = read(folder / f"{phase}.json")
        check(sorted(cases) == [f"{identifier}-{prefix}{i:02d}" for i in range(1, size + 1)],
              "unexpected case IDs")
        for key, case in cases.items():
            query = case["filter"]
            signature = json.dumps(query, sort_keys=True)
            check(signature not in seen, f"{key} duplicate")
            seen.add(signature)
            mask = np.ones(n, dtype=bool)
            marginal = {}
            check(set(query) == set(case["percentiles"]), f"{key} fields")
            for field, bounds in query.items():
                cuts = []
                for p in case["percentiles"][field]:
                    rank = math.ceil(n * p / 100)
                    cuts.append(rank if p in (0, 100) else int(ordered[field][rank - 1]) + 1)
                lo, hi = cuts
                check(0 <= lo < hi <= n and bounds == {"$gte": lo, "$lt": hi}, f"{key} cuts")
                partial = (columns[field] >= lo) & (columns[field] < hi)
                marginal[field] = int(partial.sum())
                mask &= partial
            ids = np.flatnonzero(mask)
            check(ids.size > 0, f"{key} empty")
            payload = "".join(f"{v}\n" for v in ids.tolist()).encode("ascii")
            expected = {
                "identity": {"count": len(ids), "sha256": sha256(payload).hexdigest()},
                "joint_fraction": len(ids) / n,
                "marginal_counts": marginal,
                "marginal_fractions": {k: v / n for k, v in marginal.items()},
            }
            check(expected == truth[key], f"{key} ground truth")
            results[key] = expected
    check(len(seen) == len(truth) == 30, "case count")
    return results


def verify(first, second):
    check(first.resolve() != second.resolve(), "provide two distinct generations")
    index = read(first / "inventory.json")
    check(sorted(index) == ["D01", "D02", "D03", "D04"], "dataset matrix")
    paths = [Path("inventory.json")]
    uniforms = {}
    report = {}
    for key, (n, distribution) in zip(sorted(index), (
            (100_000, "uniform"), (1_000_000, "uniform"),
            (100_000, "zipf"), (1_000_000, "zipf")), strict=True):
        folder = first / key
        manifest = read(folder / "manifest.json")
        check(digest(folder / "manifest.json") == index[key], f"{key} manifest")
        check(manifest["size"] == n and manifest["distribution"] == distribution
              and manifest["seed"] == 43 and manifest["id"] == key, "dataset metadata")
        paths.append(Path(key, "manifest.json"))
        for file in ("documents.jsonl", "calibration.json", "held_out.json", "truth.json"):
            check(digest(folder / file) == manifest["sha256"][file], f"{key} {file}")
            paths.append(Path(key, file))
        columns = {field: np.empty(n, dtype=np.int64) for field in ("a", "b")}
        with (folder / "documents.jsonl").open("rb") as stream:
            for i, line in zip(range(n), stream, strict=True):
                doc = json.loads(line)
                check(set(doc) == {"_id", "a", "b"} and doc["_id"] == i
                      and all(type(v) is int and 0 <= v < n for v in doc.values()), "row schema")
                for field in columns:
                    columns[field][i] = doc[field]
        check(np.array_equal(np.sort(columns["a"]), np.arange(n)), "a permutation")
        b = columns["b"]
        if distribution == "uniform":
            uniforms[n] = columns["a"]
            check(np.array_equal(np.sort(b), np.arange(n)), "b permutation")
        else:
            check(np.array_equal(columns["a"], uniforms[n]), "paired a")
            check(len(np.unique(b)) < n and int((b < n // 10).sum()) > n // 2, "skew")
        results = verify_cases(folder, key, columns)
        report[key] = {"manifest": manifest, "verified_cases": results}
    for path in paths:
        check(digest(first / path) == digest(second / path), f"{path} regeneration")
    return {"phase": "M1 offline validation", "matched_artifacts": len(paths),
            "inventory": index, "datasets": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary", type=Path)
    parser.add_argument("replay", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    evidence = verify(args.primary, args.replay)
    with args.report.open("x") as stream:
        json.dump(evidence, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print("4 datasets, 2,200,000 rows, 120 distinct within-dataset cases verified.")
    print("21/21 artifact hashes match across generations.")
