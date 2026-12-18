"""Rebuild the complete development report from sanitized M1–M3 evidence."""
import argparse
from collections import defaultdict
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.evidence import read, reference
from analysis.report import summarize, write_report
from optimizer.calibration import digest, inventory, score
from optimizer.datasets import ROOT, encoded
from optimizer.setup import require
from tests import check_m3


def reconstruct():
    check_m3.main()
    source = read(ROOT/"evidence/M3_VALIDATION.json")
    runs = []
    for phase in ("probe", "smoke", "replay"):
        entry = source[phase]
        key = entry["dataset"]
        dataset, phases, _, _ = reference(key)
        cases = phases["C"]
        if phase == "replay":
            cases = {k:cases[k] for k in ("D01-C01","D01-C15")}
        estimates = read(ROOT/"evidence/M2_VALIDATION.json")["datasets"][key]["estimates"]
        workload = {k:dict(filter=q, truth=dataset["verified_cases"][k],
                           matches=estimates[k]["scalar_matches"]) for k,q in cases.items()}
        files = dict({"sample.json":entry["sample_sha256"], "workload.json":digest(encoded(workload))})
        meta = dict(entry, mode="development", phase=phase, files=files, config=source["config"],
                    environment=source["environment"], binding=dict(dataset=dataset["manifest"],
                    controls_sha256=None, sample=dict(binding=entry["collection"])))
        run = dict(meta=meta, size=1000, workload=workload, manifest_sha256=entry["manifest_sha256"])
        runs.append(run)
        if phase == "probe":
            run["probes"] = entry["checks"]
            continue
        plans = {}
        for row in check_m3.unpack(entry["plans"]):
            plans.setdefault(row.pop("case"), {})[row.pop("strategy")] = row
        files["measurements.jsonl"] = entry["reads_sha256"]
        records = check_m3.unpack(entry["reads"])
        for row in records:
            if row["tenth"] is None:
                del row["tenth"]
        run.update(records=records, plans=plans, tenth=entry["tenth"], scores=None,
                   freeze_sha256=source["smoke"]["freeze_sha256"])
        if phase == "smoke":
            timings, overhead = defaultdict(list), defaultdict(list)
            for row in records:
                if not row["warmup"]:
                    timings[row["case"],row["strategy"]].append(row["query_ns"])
            for row in check_m3.unpack(entry["overheads"]):
                if not row["warmup"]:
                    overhead[row["case"],row["tenth"]].append(row["selection_ns"])
            run["scores"] = score(timings, overhead, {k:v["matches"] for k,v in workload.items()}, 1000)
        else:
            meta["calibration_id"] = source["smoke"]["run_id"]
    return summarize(runs, grid=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="optional new directory name inside runs/m4")
    args = parser.parse_args()
    if args.output and not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", args.output):
        parser.error("invalid output name")
    data = reconstruct()
    published = read(ROOT/"evidence/M4_VALIDATION.json")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)/"report"
        write_report(root, data)
        require(inventory(root) == published["files"], "report digest mismatch")
        require(read(root/"manifest.json") == published["manifest"], "manifest mismatch")
        require(published["datasets"] == [r for r in data["aggregates"] if r["dimension"]=="dataset"]
                and published["offline_samples"] == data["offline_samples"]
                and published["calibration"] == data["calibration"]
                and published["transfer"] == data["transfer"], "published summary mismatch")
    if args.output:
        write_report(ROOT/"runs/m4"/args.output, data)
    print("M4 development report matched all file hashes, 71 case-strategy rows and 324 offline estimates.")


if __name__ == "__main__":
    main()
