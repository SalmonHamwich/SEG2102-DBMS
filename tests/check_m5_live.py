"""Read-only integration on M5 fixtures. Every database predicate is a calibration case."""
import argparse
from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns
from uuid import uuid4

from analysis.evidence import analysis_sources, check_plan, check_rows, counts, read, sample_record
from analysis.metrics import breakdown, case_rows, transfers
from optimizer import runner
from optimizer.calibration import digest, freeze, inventory, save, schedule, verify_freeze
from optimizer.datasets import MATRIX, ROOT, documents, encoded, make_fields, materialize
from optimizer.execution import diagnostics, failure, measure, measure_overheads
from optimizer.sample_source import collection_digest
from optimizer.selector import Binding, Sample
from optimizer.setup import check_namespace, require
from tests.m5_fixture import DATA, FIXTURES, NAME, RUNS, check_service, scoped, settings


def prepare(reader, key, cfg, original):
    start = perf_counter_ns()
    dataset = original["datasets"][key]
    manifest = dataset["manifest"]
    coll = reader[manifest["collection"]]
    uid = collection_digest(coll)
    a, b = make_fields(*MATRIX[key], cfg["data_seed"], cfg["zipf_exponent"])
    with coll.find({}, sort=[("_id", 1)], batch_size=cfg["batch_size"],
                   max_time_ms=cfg["server_max_time_ms"]) as cursor:
        for actual, expected in zip(cursor, documents(a, b), strict=True):
            require(actual == expected and all(type(v) is int for v in actual.values()),
                    "M5 typed row mismatch")
    require(collection_digest(coll) == uid, "collection drift")
    binding = Binding(key, len(a), original["inventory"][key], coll.full_name, uid)
    verification = perf_counter_ns() - start
    sample = Sample(coll, binding, a, b, size=cfg["sample_size"], seed=cfg["sample_seed"])
    cases, _ = runner.workloads(DATA/key, key, original)
    expected = read(ROOT/"evidence/M2_VALIDATION.json")["datasets"][key]
    require(sample.rows_sha256 == expected["rows_sha256"], "sample row mismatch")
    estimates = counts(sample, cases)
    require(all(v == expected["estimates"][k]["scalar_matches"] for k, v in estimates.items()),
            "sample predicate mismatch")
    return coll, sample, cases, estimates, verification


def execute_phase(root, coll, sample, workload, binding, tenth=None):
    root.mkdir()
    cfg = binding["config"]
    cases = {k: row["filter"] for k, row in workload.items()}
    truth = {k: row["truth"]["identity"] for k, row in workload.items()}
    estimates = {k: row["matches"] for k, row in workload.items()}
    require(set(cases) <= binding["calibration"].keys(), "calibration cases only")
    order = schedule(cases, cfg, tenth)
    save(root/"sample.json", sample_record(sample))
    save(root/"workload.json", workload)
    save(root/"schedule.json", order)
    measure(root, coll, sample, cfg, cases, truth, estimates, order, tenth)
    if tenth is None:
        measure_overheads(root, sample, cfg, cases, estimates)
    diagnostics(root, coll, cases, truth, cfg, {})
    rows = check_rows(root, order, workload, len(sample.ids), tenth)
    plans = {}
    for row in rows:
        k, method = row["case"], row["strategy"]
        if method not in plans.setdefault(k, {}):
            plans[k][method] = check_plan(root, k, method, row, workload[k],
                                          coll.full_name, cfg["batch_size"])
    require(encoded(plans) == (root/"diagnostics.json").read_bytes(), "diagnostic drift")
    save(root/"validation.json", dict(total=len(rows), passed=len(rows),
                                      measured=sum(not r["warmup"] for r in rows)))
    return rows, plans


def integrate(root, reader, key, cfg, env, original):
    root.mkdir()
    coll, sample, cases, estimates, verification = prepare(reader, key, cfg, original)
    dataset = original["datasets"][key]
    truth = dataset["verified_cases"]
    workload = {k: dict(filter=q, truth=truth[k], matches=estimates[k]) for k, q in cases.items()}
    binding = dict(mode="development", config=cfg, environment=env, sources=runner.sources(),
                   controls_sha256=None, dataset=dataset["manifest"], calibration=cases,
                   counts=estimates, identities={k: truth[k]["identity"] for k in cases},
                   sample=dict(binding=sample_record(sample)["binding"],
                               sha256=digest(encoded(sample_record(sample)))))
    smoke = root / ("smoke-"+uuid4().hex)
    execute_phase(smoke, coll, sample, workload, binding)
    anchor = freeze(smoke, binding)
    save(smoke/"manifest.json", dict(mode="development", phase="smoke", exit=0, dataset=key,
                                     binding=binding, files=inventory(smoke), run_id=smoke.name,
                                     freeze_sha256=anchor))
    tenth = verify_freeze(smoke, binding, anchor, development=True)
    replay = root / ("replay-"+uuid4().hex)
    subset = {k: workload[k] for k in (key+"-C01", key+"-C15")}
    rows, plans = execute_phase(replay, coll, sample, subset, binding, tenth)
    require(collection_digest(coll) == sample.binding.uuid_sha256, "fixture changed")
    require(verify_freeze(smoke, binding, anchor, development=True) == tenth, "freeze drift")
    save(replay/"manifest.json", dict(mode="development", phase="replay", run_id=replay.name,
                                      dataset=key, exit=0, calibration_id=smoke.name,
                                      parent_freeze_sha256=anchor, files=inventory(replay)))
    metrics = case_rows(rows, subset, plans, len(sample.ids), tenth)
    for item in metrics:
        item["dataset"] = key
    report = dict(scope="development only", dataset=key, cases=metrics,
                  aggregates=breakdown(metrics, rows), transfer=list(transfers(metrics)),
                  calibration=read(smoke/"scores.json"), freeze_sha256=anchor)
    save(root/"report.json", report)
    require(encoded(read(root/"report.json")) == encoded(report), "report round trip failed")
    return dict(dataset=key, collection=coll.name, rows=sample.binding.population,
                verification_ns=verification, initialization_ns=sample.initialization_ns,
                sample_bytes=sample.payload_bytes, sample_rows_sha256=sample.rows_sha256,
                threshold=tenth/10, freeze_sha256=anchor, calibration=read(smoke/"validation.json"),
                replay=read(replay/"validation.json"), plans=len(metrics)+sum(len(v) for v in read(smoke/"diagnostics.json").values()),
                report_sha256=digest(encoded(report)), metrics=len(metrics))


def run(root, meta):
    cfg = settings()
    original = read(ROOT/"evidence/M1_OFFLINE.json")
    expected = {k: original["inventory"][k] for k in FIXTURES}
    require(materialize(DATA, cfg, create=False) == expected, "fixture manifest drift")
    cid = check_service()
    meta.update(config=cfg, inputs=expected, sources=runner.sources(), analysis=analysis_sources(),
                harness={p.name: digest(p.read_bytes()) for p in
                         (Path(__file__), Path(__file__).with_name("m5_fixture.py"))})
    if (ROOT/".git").exists():
        meta["base"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        meta["dirty"] = bool(subprocess.check_output(
            ["git", "--no-optional-locks", "status", "--porcelain"], cwd=ROOT))
    with ExitStack() as stack:
        reader = scoped(stack, "reader")
        names = [original["datasets"][k]["manifest"]["collection"] for k in FIXTURES]
        check_namespace(reader, names, False)
        env = runner.environment(reader, cfg, cid)
        env["container"] = NAME
        meta["environment"] = env
        for key in FIXTURES:
            meta["current"] = key
            meta["results"].append(integrate(root/key, reader, key, cfg, env, original))
        check_namespace(reader, names, False)
        require(dict(runner.environment(reader, cfg, cid), container=NAME) == env, "host drift")
    require(check_service() == cid and runner.sources() == meta["sources"]
            and analysis_sources() == meta["analysis"], "environment or code changed")
    del meta["current"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-environment", required=True, choices=[NAME])
    parser.parse_args()
    os.umask(0o077)
    root = RUNS / ("integration-"+uuid4().hex)
    root.mkdir(parents=True)
    meta = dict(run_id=root.name, started=runner.utc(), mode="development", results=[], exit=1,
                command=["python", "-B", "-m", "tests.check_m5_live", *sys.argv[1:]])
    try:
        runner.RUNS.mkdir(parents=True, exist_ok=True)
        with (runner.RUNS/".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(root, meta)
        meta["exit"] = 0
    except BaseException as error:
        meta["failure"] = failure(error)
        print(meta["failure"])
    finally:
        meta.update(finished=runner.utc(), files=inventory(root))
        save(root/"manifest.json", meta)
        require(read(root/"manifest.json")["files"] == inventory(root), "M5 inventory drift")
        print(root.name, "exit", meta["exit"], "manifest SHA-256", digest(encoded(meta)))
    return meta["exit"]


if __name__ == "__main__":
    sys.exit(main())
