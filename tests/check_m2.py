"""Offline replay of the published M2 evidence. No database or selector imports."""
import json
from hashlib import sha256
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def check(ok, label):
    if not ok:
        raise ValueError(label)


def read(path):
    return json.loads((ROOT / path).read_bytes())


def digest(data):
    return sha256(data).hexdigest()


def encoded(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def calibration(key, a, b):
    columns = {"a": np.sort(a), "b": np.sort(b)}
    cases = {}
    for p in (10, 20, 35, 50, 70, 90):
        rank = (p * len(a) + 99) // 100
        for names in ("a", "b", "ab"):
            cases[f"{key}-C{len(cases)+1:02}"] = {
                "filter": {f: {"$gte": 0, "$lt": int(columns[f][rank-1]) + 1} for f in names},
                "percentiles": {f: [0, p] for f in names},
            }
    return cases


def identity(ids):
    payload = "".join(f"{i}\n" for i in sorted(ids)).encode("ascii")
    return {"count": len(ids), "sha256": digest(payload)}


def verify(key, result, offline, live):
    manifest = offline["datasets"][key]["manifest"]
    n = manifest["size"]
    check(result["binding"] == {
        "dataset": key, "population": n, "namespace": "seg2102_formal." + manifest["collection"],
        "uuid_sha256": live["runs"][-1]["collections"][key]["uuid_sha256"],
        "manifest_sha256": offline["inventory"][key],
    } and digest(encoded(manifest)) == offline["inventory"][key], "binding")
    rng = np.random.default_rng(43)
    a = rng.permutation(n)
    if manifest["distribution"] == "uniform":
        b = rng.permutation(n)
    else:
        weights = 1 / np.arange(1, n + 1, dtype=float)
        b = rng.choice(n, n, p=weights / weights.sum())
    ids = np.random.default_rng(123).choice(n, 1000, replace=False).tolist()
    check(result["seed"] == 123 and result["ordered_ids"] == ids
          and len(set(ids)) == 1000 and result["payload_bytes"] == 12000
          and result["initialization_ns"] > 0 and result["verification_ns"] > 0, "sample")
    rows = "".join(f"{i},{a[i]},{b[i]}\n" for i in ids).encode("ascii")
    check(digest(rows) == result["rows_sha256"] == result["replay_sha256"]
          and result["distinct_b"] == len(set(b[ids])), "sample rows")
    cases = calibration(key, a, b)
    check(digest(encoded(cases)) == manifest["sha256"]["calibration.json"]
          and cases.keys() == result["estimates"].keys(), "calibration workload")
    decisions = {}
    masks = {}
    for case, spec in cases.items():
        mask = np.ones(n, dtype=bool)
        for field, bounds in spec["filter"].items():
            values = a if field == "a" else b
            mask &= (bounds["$gte"] <= values) & (values < bounds["$lt"])
        masks[case] = mask
        count = int(mask[ids].sum())
        decisions[case] = dict(action="natural" if count > 300 else "native",
                               matches=count, estimate=count/1000)
        check(result["estimates"][case] == dict(decisions[case], scalar_matches=count), case)
    checks = result["checks"]
    check(set(checks) == {"C01", "C08", "C12", "C15", "unsupported", "caller_options"}, "pairs")
    for suffix, pair in checks.items():
        fallback = suffix in ("unsupported", "caller_options")
        case = key + "-" + ("C13" if fallback else suffix)
        query = cases[case]["filter"]
        if suffix == "unsupported":
            query = {"$and": [query]}
        decision = dict(action="native", matches=None, estimate=None) if fallback else decisions[case]
        check(pair["decision"] == decision and pair["query"] == query, suffix)
        cmd = dict(find=manifest["collection"], filter=query, batchSize=1000, maxTimeMS=30000)
        if suffix == "caller_options":
            cmd.update(hint="a_1", sort={"a": 1}, projection={"a": 1}, skip=2, limit=5)
            ordered = np.argsort(a)[2:7]
            rows = [{"_id": int(i), "a": int(a[i])} for i in ordered]
            check(pair["selector_rows"] == pair["native_rows"] == rows, "projection and order")
            truth = identity(ordered)
        else:
            truth = identity(np.flatnonzero(masks[case]))
            check(truth == offline["datasets"][key]["verified_cases"][case]["identity"], case)
        check(pair["native_command"] == cmd, "native command")
        if decision["action"] == "natural":
            cmd["hint"] = {"$natural": 1}
        check(pair["selector_command"] == cmd, "selector command")
        check(pair["selector"] == pair["native"] == pair["truth"] == truth, "result identity")
    print(key, "verified sample, 18 estimates, decisions and 6 live pairs")


def main():
    report = read("evidence/M2_VALIDATION.json")
    offline = read("evidence/M1_OFFLINE.json")
    live = read("evidence/M1_LIVE.json")
    check(report["exit"] == 0 and report["server"] == "9.0.8" and report["threshold"] == .3
          and report["roles"] == [{"db": "seg2102_formal", "role": "read"}]
          and report["config"] == read("config/formal.json")
          and set(report["datasets"]) == {"D01", "D02", "D03", "D04"}, "run settings")
    check(set(report["sources"]) == {"config/formal.json", "requirements.txt",
          "evidence/M1_OFFLINE.json", "optimizer/config.py", "optimizer/datasets.py",
          "optimizer/workloads.py", "optimizer/setup.py", "optimizer/sample_source.py",
          "optimizer/selector.py", "tests/check_m2_live.py", "tests/test_selector.py"}, "source list")
    for path, expected in report["sources"].items():
        check(digest((ROOT / path).read_bytes()) == expected, path)
    for key, result in report["datasets"].items():
        verify(key, result, offline, live)


if __name__ == "__main__":
    main()
