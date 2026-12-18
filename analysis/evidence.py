"""Validate M3 artifacts against supplied digests and reconstructed M1/M2 inputs."""
from dataclasses import asdict
import json
from pathlib import Path
import re
from types import SimpleNamespace

import numpy as np

from optimizer import runner
from optimizer.calibration import action, digest, inventory, read_rows, schedule, verify_freeze
from optimizer.config import validate_config
from optimizer.datasets import ROOT, MATRIX, encoded, make_fields, check_environment
from optimizer.execution import hint, stages
from optimizer.selector import Binding, Sample, choose_hint
from optimizer.setup import DB, PORT, require
from optimizer.workloads import CALIBRATION, HELD_OUT, cut

RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{32}")
SHA = re.compile("[0-9a-f]{64}")


def read(path):
    return json.loads(path.read_bytes())


def analysis_sources():
    return {p.name: digest(p.read_bytes()) for p in sorted(Path(__file__).parent.glob("*.py"))}


def reference(key, held=False):
    """Reconstruct the approved filters and bind independent M1 scalar ground truth."""
    original = read(ROOT/"evidence/M1_OFFLINE.json")
    dataset = original["datasets"][key]
    manifest = dataset["manifest"]
    require(digest(encoded(manifest)) == original["inventory"][key]
            and digest(encoded(dataset["verified_cases"])) == manifest["sha256"]["truth.json"],
            "M1 inventory mismatch")
    n, dist = MATRIX[key]
    a, b = make_fields(n, dist, 43, 1)
    ordered = dict(a=np.sort(a), b=np.sort(b))
    phases = {}
    for tag, name, definitions in (("C","calibration",CALIBRATION), ("E","held_out",HELD_OUT)):
        if tag == "E" and not held:
            continue
        cases = {}
        for i, ranges in enumerate(definitions, 1):
            query = {k: {"$gte": cut(ordered[k], lo), "$lt": cut(ordered[k], hi)}
                     for k,(lo,hi) in ranges.items()}
            cases[f"{key}-{tag}{i:02}"] = dict(filter=query, percentiles=ranges)
        require(digest(encoded(cases)) == manifest["sha256"][name+".json"], "workload drift")
        phases[tag] = {k:v["filter"] for k,v in cases.items()}
    return dataset, phases, a, b


def sample_record(sample):
    return dict(binding=asdict(sample.binding), ordered_ids=sample.ids.tolist(),
                seed=sample.seed, rows_sha256=sample.rows_sha256)


def rebuild(binding, a, b, size=1000, seed=123):
    collection = SimpleNamespace(full_name=binding.namespace)
    return Sample(collection, binding, a, b, size=size, seed=seed)


def counts(sample, cases):
    return {k: choose_hint(sample, q, 1).matches for k,q in cases.items()}


def confirm_primary(meta, dataset, calibration, a, b):
    binding = meta["binding"]
    cfg = validate_config(meta["config"])
    env = meta["environment"]
    dev = meta["mode"] == "development"
    require(meta["mode"] in ("development", "formal") and cfg["database"] == DB
            and cfg["port"] == PORT and cfg["data_seed"] == 43 and cfg["zipf_exponent"] == 1
            and cfg["sample_size"] == 1000 and cfg["sample_seed"] == 123
            and cfg["measured_repeats"] and env["role"] == "read"
            and env["server"]["version"] == cfg["mongodb_version"]
            and meta["sources"] == runner.sources(), "unrecognized runtime or settings")
    runtime = check_environment(cfg)
    require(env["runtime"] == runtime and meta["clock"] == "perf_counter_ns"
            and meta["cursor"] == "full document list" and meta["client"] == "one sequential reader",
            "measurement protocol drift")
    require(type(meta["initialization_ns"]) is int and type(meta["verification_ns"]) is int,
            "invalid setup observations")
    if dev:
        require(binding["controls_sha256"] is None and cfg["p95_aggregation"] is None,
                "invalid development controls")
    else:
        require(SHA.fullmatch(binding["controls_sha256"]) and cfg["p95_aggregation"],
                "missing formal controls")
    manifest = dataset["manifest"]
    identity = Binding(**binding["sample"]["binding"])
    require(identity.dataset == meta["dataset"] == manifest["id"]
            and identity.population == manifest["size"] and identity.namespace == DB+"."+manifest["collection"]
            and identity.manifest_sha256 == digest(encoded(manifest)), "wrong collection")
    primary = rebuild(identity, a, b)
    expected = dict(mode=meta["mode"], config=cfg, environment=env, sources=meta["sources"],
                    controls_sha256=binding["controls_sha256"], dataset=manifest,
                    calibration=calibration, counts=counts(primary, calibration),
                    identities={k:dataset["verified_cases"][k]["identity"] for k in calibration},
                    sample=dict(binding=asdict(identity), sha256=digest(encoded(sample_record(primary)))))
    require(encoded(binding) == encoded(expected), "primary binding mismatch")
    return primary


def check_plan(root, key, method, row, item, namespace, batch):
    path = f"plans/{key}/{method}.json"
    plan = read(root/path)
    command = dict(find=namespace.split(".")[1], filter=item["filter"], batchSize=batch,
                   **hint(row["choice"]))
    require(all(plan["command"].get(k) == v for k,v in command.items())
            and plan["command"].get("hint") == command.get("hint")
            and plan["queryPlanner"]["namespace"] == namespace, "wrong diagnostic request")
    winning = plan["queryPlanner"]["winningPlan"]
    observed = list(stages(winning.get("queryPlan", winning)))
    stats = plan["executionStats"]
    require(stats["executionSuccess"] is True and observed
            and stats["nReturned"] == item["truth"]["identity"]["count"], "diagnostic mismatch")
    choice = row["choice"]
    require(choice == "native" or (choice == "natural" and ("COLLSCAN", None) in observed)
            or any(index == choice for _,index in observed), "incorrect explain strategy")
    require(all(type(stats[k]) is int and stats[k] >= 0 for k in
                ("totalDocsExamined","totalKeysExamined","executionTimeMillis")), "invalid work counters")
    return dict(choice=row["choice"], stages=observed, docs=stats["totalDocsExamined"],
                keys=stats["totalKeysExamined"], server_ms=stats["executionTimeMillis"],
                returned=stats["nReturned"])


def check_rows(root, expected, workload, size, tenth):
    records = list(read_rows(root, "measurements.jsonl", expected))
    for r in records:
        item = workload[r["case"]]
        method = r["strategy"]
        policy = method in ("proposed","transfer")
        t = 3 if method == "transfer" else tenth
        choice = action(item["matches"], size, t) if policy else method
        require(type(r["matches"]) is int and r["choice"] == choice and r.get("tenth") == (t if policy else None)
                and r["matches"] == item["matches"] and r["estimate"] == item["matches"]/size
                and encoded(r["identity"]) == encoded(item["truth"]["identity"])
                and not r.get("timeout"), "identity, sample or decision mismatch")
        require(all(type(r[k]) is int for k in ("total_ns","selection_ns","query_ns"))
                and r["query_ns"] > 0 and r["total_ns"] == r["selection_ns"] + r["query_ns"]
                and (r["selection_ns"] > 0 if policy else r["selection_ns"] == 0),
                "invalid latency")
    return records


def validate(root, manifest_sha, freeze_sha):
    require(RUN_ID.fullmatch(root.name), "invalid run id")
    raw = (root/"manifest.json").read_bytes()
    require(digest(raw) == manifest_sha, "manifest digest mismatch")
    meta = json.loads(raw)
    require(type(meta.get("exit")) is int and meta["exit"] == 0 and "failure" not in meta,
            "failed or incomplete run")
    phase, key = meta["phase"], meta["dataset"]
    dev = phase in ("smoke","replay","probe")
    require(phase in ("smoke","probe","replay","calibrate","evaluate","sensitivity")
            and meta["mode"] == ("development" if dev else "formal")
            and meta["run_id"] == root.name and meta["files"] == inventory(root),
            "incompatible, failed or altered run")
    is_cal = phase in ("smoke","calibrate")
    timed = phase == "sensitivity"
    held = phase in ("evaluate","sensitivity")
    cfg = meta["config"]
    dataset, phases, a, b = reference(key, held)
    primary = confirm_primary(meta, dataset, phases["C"], a, b)
    sample = primary
    if timed:
        require(key in ("D02","D04") and meta["analysis_sources"] == analysis_sources()
                and type(meta["sensitivity_size"]) is int and meta["sensitivity_size"] in (100, 1000, 10000)
                and meta["sensitivity_seed"] == 123, "invalid sensitivity settings")
        require(RUN_ID.fullmatch(meta["evaluation_id"]), "invalid sensitivity origin")
        origin = runner.RUNS/meta["evaluation_id"]
        origin_manifest = read(origin/"manifest.json")
        require(origin_manifest["phase"] == "evaluate" and origin_manifest["binding"] == meta["binding"]
                and origin_manifest["calibration_id"] == meta["calibration_id"],
                "wrong sensitivity parent")
        validate(origin, meta["evaluation_sha256"], freeze_sha)
        sample = rebuild(primary.binding, a, b, meta["sensitivity_size"])
    size = len(sample.ids)
    require((root/"sample.json").read_bytes() == encoded(sample_record(sample))
            and meta["sample_bytes"] == sample.payload_bytes and meta["initialization_ns"] > 0
            and meta["verification_ns"] > 0, "wrong sample or setup evidence")
    cases = phases["E" if held else "C"]
    if phase == "replay":
        cases = {k: cases[k] for k in ("D01-C01","D01-C15")}
    matches = counts(sample, cases)
    workload = {k:dict(filter=q, truth=dataset["verified_cases"][k], matches=matches[k])
                for k,q in cases.items()}
    require((root/"workload.json").read_bytes() == encoded(workload), "workload mismatch")
    result = dict(meta=meta, manifest_sha256=manifest_sha, workload=workload, size=size)
    if phase == "probe":
        original = read(ROOT/"evidence/M3_VALIDATION.json")["probe"]
        probes = [json.loads(line) for line in (root/"probes.jsonl").read_text().splitlines()]
        require(manifest_sha == original["manifest_sha256"] and probes == original["checks"],
                "unknown development probe")
        return dict(result, probes=probes)
    if is_cal:
        parent = root
    else:
        require(RUN_ID.fullmatch(meta["calibration_id"])
                and meta["parent_freeze_sha256"] == freeze_sha, "wrong freeze reference")
        parent = (runner.RUNS if timed else root.parent)/meta["calibration_id"]
    t = verify_freeze(parent, meta["binding"], freeze_sha, development=dev)
    if not is_cal:
        require(type(meta["tenth"]) is int and meta["tenth"] == t and (timed or meta["transfer"] == ("alias" if t == 3 else "separate")),
                "policy or transfer mismatch")
    # A transfer-aliased schedule supplies exactly one policy for timed sensitivity.
    expected = schedule(cases, cfg, None if is_cal else (3 if timed else t))
    require((root/"schedule.json").read_bytes() == encoded(expected), "wrong schedule")
    records = check_rows(root, expected, workload, size, t)
    summary = read(root/"validation.json")
    require(summary["total"] == summary["passed"] == len(expected)
            and summary["measured"] == sum(not r["warmup"] for r in expected), "invalid denominators")
    plans = {}
    for r in records:
        k, method = r["case"], r["strategy"]
        methods = plans.setdefault(k, {})
        if method not in methods:
            methods[method] = check_plan(root, k, method, r, workload[k],
                                         sample.binding.namespace, cfg["batch_size"])
    require((root/"diagnostics.json").read_bytes() == encoded(plans), "plan summary drift")
    if not is_cal:
        names = {"sample.json","workload.json","schedule.json","validation.json",
                 "measurements.jsonl","diagnostics.json"}
        names.update(f"plans/{k}/{m}.json" for k,methods in plans.items() for m in methods)
        require(meta["files"].keys() == names and not (root/"frozen.json").exists(),
                "invalid evaluation inventory")
    return dict(result, tenth=t, records=records, plans=plans, freeze_sha256=freeze_sha,
                scores=read(parent/"scores.json") if is_cal else None)


def compatible(runs):
    first = runs[0]["meta"]
    seen = set()
    for run in runs:
        m = run["meta"]
        require(all(m[k] == first[k] for k in ("mode","phase","config","environment","sources"))
                and m["binding"]["controls_sha256"] == first["binding"]["controls_sha256"],
                "incompatible comparisons")
        pair = m["dataset"], run["size"]
        require(pair not in seen, "duplicate experiment")
        seen.add(pair)
        if m["phase"] == "sensitivity":
            require(all(r["freeze_sha256"] == run["freeze_sha256"]
                        and r["meta"]["evaluation_sha256"] == m["evaluation_sha256"]
                        for r in runs if r["meta"]["dataset"] == m["dataset"]),
                    "sensitivity parent changed")
