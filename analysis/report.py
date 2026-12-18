"""Reproduce M4 reports offline. Each output is an exclusive directory under runs/m4."""
import argparse
import csv
import json
from pathlib import Path
import re
from statistics import mean

from optimizer import runner
from optimizer.calibration import digest, inventory, save
from optimizer.datasets import ROOT
from optimizer.execution import hint
from optimizer.setup import Blocked, require

from .evidence import RUN_ID, analysis_sources, compatible, read, validate
from .metrics import PERCENTILES, breakdown, case_rows, transfers
from .sensitivity import offline

TABLES = ("runs","cases","aggregates","exceptions","transfer","calibration","calibration_cases",
          "offline_samples","offline_cases","probes","failures","contrasts")


def development():
    archived = read(ROOT/"evidence/M3_VALIDATION.json")
    runs = []
    for phase in ("probe","smoke","replay"):
        item = archived[phase]
        runs.append(validate(runner.RUNS/item["run_id"], item["manifest_sha256"],
                             archived["smoke"]["freeze_sha256"]))
    require(runs[2]["meta"]["calibration_id"] == runs[1]["meta"]["run_id"], "development drift")
    return runs


def diagnose(root):
    """Count observed statuses only. Partial evidence never feeds the timing tables."""
    require(root.is_dir() and RUN_ID.fullmatch(root.name), "invalid run name")
    path = root/"manifest.json"
    meta = read(path) if path.exists() else {}
    require(not meta or meta.get("run_id") == root.name, "wrong failure run")
    intact = meta.get("files") == inventory(root) if meta else None
    require(meta.get("exit") != 0 or not intact, "successful manifest requires full verification")
    schedule = root/"schedule.json"
    expected_rows = read(schedule) if schedule.exists() else None
    expected = len(expected_rows) if expected_rows is not None else None
    rows, malformed = [], 0
    for filename in ("measurements.jsonl","overhead.jsonl","probes.jsonl"):
        file = root/filename
        if not file.exists():
            continue
        for line in file.read_bytes().splitlines():
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or row.get("run_id") != root.name:
                    raise ValueError()
            except (ValueError, UnicodeError):
                malformed += 1
                continue
            rows.append((filename, row))
    reads = [r for name,r in rows if name == "measurements.jsonl"]
    succeeded = sum(r.get("correct") is True and "error" not in r and not r.get("timeout") for r in reads)
    covered = set()
    for row in reads:
        position = row.get("order")
        if expected is not None and type(position) is int and 1 <= position <= expected:
            if all(row.get(k) == v for k,v in expected_rows[position-1].items()):
                covered.add(position)
    failure = meta.get("failure", {})
    return dict(run_id=root.name, expected_reads=expected, observed_reads=len(reads),
                reported_successes=succeeded, unsuccessful_reads=len(reads)-succeeded,
                missing_reads=None if expected is None else expected-len(covered),
                malformed_rows=malformed, timed_out_rows=sum(bool(r.get("timeout")) for _,r in rows),
                manifest_failure=bool(failure), manifest_timeout=bool(failure.get("timeout")),
                inventory_matches=intact,
                manifest_sha256=digest(path.read_bytes()) if path.exists() else None)


def summarize(runs, method=None, scope=None, grid=False):
    require(runs and (method is None or method in PERCENTILES), "invalid report settings")
    mode = runs[0]["meta"]["mode"]
    require(all(r["meta"]["mode"] == mode for r in runs), "mixed modes")
    if mode == "formal":
        compatible(runs)
        require(method and not scope, "formal p95 needs method and recorded scope")
        scope = runs[0]["meta"]["config"]["p95_aggregation"]
    require((method is None and scope is None) or
            (method and scope in ("per_case","pooled_by_dataset_and_strategy")), "incomplete p95")
    data = {k:[] for k in TABLES}
    data.update(scope=mode, p95_method=method, p95_scope=scope, analysis_sources=analysis_sources(),
                protocol="docs/research/M4_ANALYSIS.md")
    for run in runs:
        m = run["meta"]
        key = m["dataset"]
        binding = m["binding"]
        dataset = binding["dataset"]
        info = dict(run_id=m["run_id"], phase=m["phase"], dataset=key,
                    population=dataset["size"], distribution=dataset["distribution"],
                    sample_size=run["size"])
        record = dict(info, manifest_sha256=run["manifest_sha256"],
                      sample_sha256=m["files"]["sample.json"], sample_seed=m["config"]["sample_seed"],
                      workload_sha256=m["files"]["workload.json"], config=m["config"],
                      controls_sha256=binding["controls_sha256"], environment=m["environment"],
                      dataset_sha256=binding["sample"]["binding"]["manifest_sha256"],
                      initialization_ns=m["initialization_ns"], verification_ns=m["verification_ns"],
                      primary_initialization_ns=m.get("primary_initialization_ns"),
                      sample_bytes=m["sample_bytes"], started=m["started"], finished=m["finished"],
                      base=m.get("base"), dirty=m.get("dirty"), exit=m["exit"])
        data["runs"].append(record)
        if m["phase"] == "probe":
            data["probes"].extend(run["probes"])
            record.update(expected=5, completed_checks=5, matched_reads=3, expected_timeouts=2,
                          missing=0, failed=0, timeouts=2)
            continue
        rows = run["records"]
        t = run["tenth"]
        record.update(expected=len(rows), matched_reads=len(rows), missing=0, failed=0, timeouts=0,
                      measured=sum(not r["warmup"] for r in rows), freeze_sha256=run["freeze_sha256"],
                      tenth=t, calibration_id=m.get("calibration_id",m["run_id"]),
                      measurements_sha256=m["files"]["measurements.jsonl"])
        cases = case_rows(rows,run["workload"],run["plans"],run["size"],t,
                          method if scope=="per_case" else None)
        for row in cases:
            row.update(info, intended_hint=hint(row["choice"]).get("hint"),
                       predicate=run["workload"][row["case"]]["filter"])
            if row["case"].endswith(("-E09","-E10")):
                data["contrasts"].append(row)
            if row["slower"] or row["unstable"] or row["query_unstable"] or not row["all_exact"]:
                data["exceptions"].append(row)
        data["cases"].extend(cases)
        data["aggregates"].extend(dict(info, **r) for r in breakdown(
            cases, rows, method if scope=="pooled_by_dataset_and_strategy" else None))
        if m["phase"] in ("evaluate","replay"):
            pairs = list(transfers(cases))
            data["transfer"].extend(dict(info, **r) for r in pairs)
            record.update(transfer_alias=t==3, transfer_pairs=len(pairs),
                          mean_calibrated_reduction_vs_transfer_pct=mean(
                              r["calibrated_reduction_vs_transfer_pct"] for r in pairs))
        if run["scores"]:
            previous = {}
            for candidate in run["scores"]["candidates"]:
                predictions = candidate["predictions"]
                actions = {k:v["choice"] for k,v in predictions.items()}
                data["calibration"].append(dict(info, tenth=candidate["tenth"], selected=candidate["tenth"]==t,
                    predicted_ratio=candidate["mean_ratio"], overrides=list(actions.values()).count("natural"),
                    changes_from_previous=sum(actions[k]!=previous[k] for k in previous) if previous else None))
                previous = actions
                for k,v in predictions.items():
                    data["calibration_cases"].append(dict(info, case=k, tenth=candidate["tenth"], **v))
    if grid:
        if mode == "formal":
            require(all(r["meta"]["phase"] == "evaluate" and r["meta"]["dataset"] in ("D02","D04")
                        for r in runs), "grid requires primary D02/D04 evaluation")
        targets = [(r["meta"]["dataset"],r) for r in runs] if mode == "formal" else [("D02",None),("D04",None)]
        for key, origin in targets:
            details, samples = offline(key, origin)
            data["offline_cases"].extend(details)
            data["offline_samples"].extend(samples)
    return data


def markdown(data):
    label = "DEVELOPMENT ONLY" if data["scope"]=="development" else data["scope"].upper()
    lines = [f"# {label} · MongoDB scan selection", ""]
    if data["failures"]:
        lines.extend(["Unverified observation counts only. See failures.csv for missing and failed rows."])
    else:
        lines.extend([(f"End-to-end p95 · {data['p95_method']} / {data['p95_scope']}" if data['p95_method']
                      else "P95 omitted pending protocol confirmation."),
                      "","Warm-ups excluded. Reduction weights each eligible query equally. Negative values indicate slowdowns.",
                      "", "| Dataset | Phase | Sample | Strategy | Cases | Reads | Median of case medians (ms) | Reduction (%) | Serious |",
                      "|---|---|---:|---|---:|---:|---:|---:|---:|"])
        for r in data["aggregates"]:
            if r["dimension"]=="dataset":
                lines.append(f"| {r['dataset']} | {r['phase']} | {r['sample_size']} | {r['strategy']} | "
                             f"{r['n_cases']} | {r['measured']} | {r['median_case_median_ms']:.4f} | "
                             f"{r['reduction_pct']:.3f} | {r['serious_count']} |")
        lines.extend(["","See cases.csv for timing and explain work, exceptions.csv for slower, unstable or "
                      "suboptimal choices, and runs.csv for verification and initialization costs."])
        if data["scope"]=="development":
            lines.extend(["","One measured repetition per combination. Variability is unavailable. "
                          "D01 smoke predictions at 0.40 and 0.50 used identical choices. The score gap came from "
                          "hot-loop selector overhead. Replay uses calibration cases only."])
    return "\n".join(lines)+"\n"


def write_report(root, data):
    root.mkdir(parents=True, exist_ok=False)
    save(root/"summary.json", data)
    with (root/"summary.md").open("x", encoding="utf-8") as out:
        out.write(markdown(data))
    for name in TABLES:
        rows = data[name]
        if not rows:
            continue
        columns = sorted({k for r in rows for k in r})
        with (root/(name+".csv")).open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=["scope",*columns], lineterminator="\n")
            writer.writeheader()
            for row in rows:
                writer.writerow(dict(scope=data["scope"], **{
                    k:json.dumps(v, sort_keys=True) if isinstance(v,(list,dict)) else v for k,v in row.items()}))
    save(root/"manifest.json", dict(scope=data["scope"], files=inventory(root),
         inputs=[r["manifest_sha256"] for r in data["runs"]+data["failures"]]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--development", action="store_true")
    source.add_argument("--run", action="append", nargs=3, metavar=("PATH","MANIFEST_SHA","FREEZE_SHA"))
    source.add_argument("--diagnose", type=Path)
    parser.add_argument("--p95-method", choices=PERCENTILES)
    parser.add_argument("--development-p95-scope", choices=["per_case","pooled_by_dataset_and_strategy"])
    parser.add_argument("--offline-grid", action="store_true")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,79}", args.output):
        parser.error("use a fresh simple output name")
    try:
        if args.diagnose:
            require(not (args.p95_method or args.development_p95_scope or args.offline_grid),
                    "diagnostic counts only")
            data = {k:[] for k in TABLES}
            data.update(scope="incomplete", failures=[diagnose(args.diagnose)])
        else:
            runs = development() if args.development else [validate(Path(p), h, f) for p,h,f in args.run]
            if args.run:
                require(all(r["meta"]["mode"]=="formal" for r in runs), "formal inputs required")
            data = summarize(runs, args.p95_method, args.development_p95_scope, args.offline_grid)
        write_report(ROOT/"runs/m4"/args.output, data)
    except (Blocked, OSError, ValueError, KeyError, TypeError, IndexError, OverflowError) as error:
        parser.exit(1, "Report rejected: "+type(error).__name__+"\n")
    print("Generated runs/m4/"+args.output)


if __name__ == "__main__":
    main()
