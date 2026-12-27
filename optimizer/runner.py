"""Run one gated, reader-only phase on the approved M1 development instance."""
"""Coordinates the entire experimental workflow"""
import argparse
from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime, timezone
import fcntl
import json
import os
import platform
import re
import resource
import subprocess
import sys
from time import perf_counter_ns
from uuid import uuid4

from pymongo.errors import ExecutionTimeout

from .calibration import TRANSFER, digest, freeze, inventory, save, schedule, verify_freeze
from .config import load_config
from .datasets import MATRIX, ROOT, check_environment, encoded
from .execution import (ClientDeadline, diagnostics, execute, failure, measure,
                        measure_overheads, observation)
from .sample_source import collection_digest, prepare_sample
from .selector import choose_hint
from .setup import (CONTAINER, DB, PORT, PRIVATE, account, check_container,
                    check_namespace, require)
from .workloads import identity

RUNS = ROOT / "runs/m3"
PUBLIC = ROOT / "config/formal.json"
CONTROLS = ROOT / ".private/m3/controls.json"


def utc():
    return datetime.now(timezone.utc).isoformat()


def controls(phase, approval):
    public = load_config(PUBLIC)
    local = load_config(PRIVATE/"formal.json")
    require(local == dict(public, database=DB, port=PORT), "M1 target drift")
    if phase in ("calibrate", "evaluate"):
        require(approval and digest(CONTROLS.read_bytes()) == approval, "unconfirmed controls")
        config = load_config(CONTROLS)
        require(config["measured_repeats"] and config["p95_aggregation"] and
                config["database"] == DB and config["port"] == PORT, "incomplete formal controls")
        require(digest(CONTROLS.read_bytes()) == approval, "controls changed")
    else:
        require(not approval, "unexpected formal controls")
        config = dict(local, warmups=1, measured_repeats=1)
    require(config["sample_size"] == 1000 and config["sample_seed"] == 123,
            "primary sample settings required")
    return config


def sources():
    paths = [*sorted((ROOT/"optimizer").glob("*.py")), ROOT/"requirements.txt", PUBLIC,
             ROOT/"evidence/M1_OFFLINE.json"]
    return {p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in paths}


def environment(reader, config, cid):
    build = reader.client.server_info()
    limits = subprocess.check_output(
        ["docker", "inspect", "--type", "container", "--format",
         "{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.Image}}", CONTAINER],
        timeout=10, text=True).split()
    return dict(runtime=check_environment(config), os=platform.platform(), arch=platform.machine(),
                host_cpus=os.cpu_count(), host_ram=os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
                if "SC_PHYS_PAGES" in os.sysconf_names else None, container=CONTAINER,
                container_sha256=digest(cid.encode()), cpus=int(limits[0])/1e9,
                memory_bytes=int(limits[1]), image=limits[2], role="read", engine="unknown",
                server={k: build.get(k) for k in ("version", "gitVersion", "bits", "modules")})


def workloads(folder, key, offline):
    dataset = offline["datasets"][key]
    manifest = dataset["manifest"]
    phases = []
    for name, tag, n in (("calibration.json", "C", 18), ("held_out.json", "E", 12)):
        raw = (folder/name).read_bytes()
        require(digest(raw) == manifest["sha256"][name], "workload digest mismatch")
        cases = {k: v["filter"] for k, v in json.loads(raw).items()}
        require(set(cases) == {f"{key}-{tag}{i:02}" for i in range(1, n+1)}, "phase mismatch")
        phases.append(cases)
    require(len({encoded(q) for phase in phases for q in phase.values()}) == 30,
            "overlapping workload")
    return phases


def memory():
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return dict(process_peak_bytes=usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024),
                major_faults=usage.ru_majflt, swaps=usage.ru_nswap)


def probes(root, coll, sample, cfg, cases, truth):
    key = "D02-C16"
    query = cases[key]
    checks = [
        ("server", query, "natural", dict(server_max_time_ms=1), None),
        ("client", query, "natural", dict(client_deadline_seconds=0.05), None),
        ("memory", query, "proposed", {}, None),
        ("fallback", {"$and": [cases["D02-C01"]]}, "proposed", {}, None),
        ("options", cases["D02-C01"], "proposed", {}, {"hint": "a_1"}),
    ]
    with (root/"probes.jsonl").open("x") as stream:
        for label, q, method, changes, opts in checks:
            case = "D02-C01" if label in ("options", "fallback") else key
            row = dict(run_id=root.name, probe=label, case=case, strategy=method,
                       filter=q, options=opts, overrides=changes, before=memory())
            with observation(stream, row):
                start = perf_counter_ns()
                try:
                    docs, timing, decision = execute(coll, q, sample, dict(cfg, **changes),
                                                     method, TRANSFER, opts)
                except (ExecutionTimeout, ClientDeadline) as exc:
                    row.update(failure(exc), elapsed_ns=perf_counter_ns()-start)
                    require((label == "server" and row["code"] == 50) or
                            (label == "client" and isinstance(exc, ClientDeadline)),
                            "wrong timeout type")
                    row["expected_timeout"] = True
                else:
                    row.update(timing, after_materialization=memory(), decision=asdict(decision)
                               if decision is not None else None)
                    require(label not in ("server", "client"), "timeout did not fire")
                    row["identity"] = identity(d["_id"] for d in docs)
                    del docs
                    require(row["identity"] == truth[case], "probe identity mismatch")
                    if label in ("fallback", "options"):
                        require(decision.matches is None, "expected fallback")
                row["after"] = memory()

# Complete benchmarking workflow
def run_phase(args, root, meta, reader, config, environment_info):
    key = args.dataset
    folder = ROOT/"data/m1-primary"/key
    offline = json.loads((ROOT/"evidence/M1_OFFLINE.json").read_bytes())
    calibration, evaluation = workloads(folder, key, offline)
    dataset = offline["datasets"][key]
    ref = dataset["verified_cases"]
    sample, verification_ns = prepare_sample(reader, folder, key, offline["inventory"][key], config)
    coll = reader[dataset["manifest"]["collection"]]
    sample_data = dict(binding=asdict(sample.binding), seed=sample.seed,
                       ordered_ids=sample.ids.tolist(), rows_sha256=sample.rows_sha256)
    save(root/"sample.json", sample_data)
    meta.update(verification_ns=verification_ns, initialization_ns=sample.initialization_ns,
                sample_bytes=sample.payload_bytes)
    counts = {k: choose_hint(sample, q, 1).matches for k, q in calibration.items()}
    identities = {k: ref[k]["identity"] for k in calibration}
    binding = dict(mode=meta["mode"], config=config, environment=environment_info,
                   controls_sha256=args.confirmed_controls, sources=meta["sources"],
                   sample=dict(binding=sample_data["binding"], sha256=digest(encoded(sample_data))),
                   dataset=dataset["manifest"], calibration=calibration, counts=counts,
                   identities=identities)
    meta["binding"] = binding
    tenth = None
    cases = calibration
    if args.phase in ("evaluate", "replay"):
        origin = RUNS/args.calibration_id
        tenth = verify_freeze(origin, binding, args.freeze_sha256,
                              development=args.phase == "replay")
        meta.update(calibration_id=origin.name, parent_freeze_sha256=args.freeze_sha256,
                    tenth=tenth, transfer="alias" if tenth == TRANSFER else "separate")
        cases = evaluation if args.phase == "evaluate" else {
            k: calibration[k] for k in ("D01-C01", "D01-C15")}
    truth = {k: ref[k]["identity"] for k in cases}
    estimates = {k: choose_hint(sample, q, 1).matches for k, q in cases.items()}
    save(root/"workload.json", {k: dict(filter=q, truth=ref[k], matches=estimates[k])
                                for k, q in cases.items()})
    if args.phase == "probe":
        probes(root, coll, sample, config, cases, truth)
    else:
        order = schedule(cases, config, tenth)
        save(root/"schedule.json", order)
        measure(root, coll, sample, config, cases, truth, estimates, order, tenth)
        if tenth is None:
            measure_overheads(root, sample, config, cases, estimates)
        diagnostics(root, coll, cases, truth, config, meta)
        save(root/"validation.json", dict(total=len(order), passed=len(order),
             measured=sum(not item["warmup"] for item in order), reference="M1 count and sorted ID SHA256"))
    require(collection_digest(coll) == sample.binding.uuid_sha256, "collection drift")


def perform(args, root, meta):
    config = controls(args.phase, args.confirmed_controls)
    meta.update(config=config, sources=sources(), clock="perf_counter_ns",
                cursor="full document list", client="one sequential reader",
                cache_activity="typed validation reads before phase, separate explains after timing")
    if (ROOT/".git").exists():
        meta["base"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                               text=True).strip()
        meta["dirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
    if args.phase == "calibrate":
        for path in RUNS.glob("*/manifest.json"):
            prior = json.loads(path.read_bytes())
            require(not (prior["phase"] == "calibrate" and prior["exit"] == 0
                         and prior["dataset"] == args.dataset
                         and prior["config"] == config), "already calibrated for these controls")
    cid = (PRIVATE/"container-id").read_text().strip()
    check_container(config, cid)
    with ExitStack() as stack:
        reader = account(stack, config, "reader")
        check_namespace(reader, [f"{dist}_{n}" for n, dist in MATRIX.values()], False)
        info = environment(reader, config, cid)
        meta["environment"] = info
        run_phase(args, root, meta, reader, config, info)
        require(environment(reader, config, cid) == info, "environment drift")
    check_container(config, cid)
    require(sources() == meta["sources"] and controls(args.phase, args.confirmed_controls) == config,
            "source or configuration drift")
    if args.phase in ("smoke", "calibrate"):
        meta["freeze_sha256"] = freeze(root, meta["binding"])


def run(args, command):
    root = RUNS/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex)
    root.mkdir(mode=0o700, parents=True)
    meta = dict(phase=args.phase, dataset=args.dataset, command=command,
                mode="formal" if args.phase in ("calibrate", "evaluate") else "development",
                run_id=root.name, started=utc(), exit=1)
    print("Run", root.name, flush=True)
    try:
        with (RUNS/".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            perform(args, root, meta)
        meta["exit"] = 0
    except BaseException as exc:
        meta["failure"] = failure(exc)
        print(meta["failure"])
    finally:
        meta.update(finished=utc(), files=inventory(root))
        save(root/"manifest.json", meta)
    if meta["exit"] == 0 and "freeze_sha256" in meta:
        print("Freeze SHA-256", meta["freeze_sha256"])
    print("Exit", meta["exit"])
    return meta["exit"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["smoke", "probe", "replay", "calibrate", "evaluate"])
    parser.add_argument("dataset", choices=MATRIX)
    parser.add_argument("--approved-environment", required=True, choices=[CONTAINER])
    parser.add_argument("--confirmed-controls")
    parser.add_argument("--calibration-id")
    parser.add_argument("--freeze-sha256")
    args = parser.parse_args()
    for name, value, pattern, needed in (
        ("controls", args.confirmed_controls, "[a-f0-9]{64}", args.phase in ("calibrate", "evaluate")),
        ("calibration", args.calibration_id, "[0-9]{8}T[0-9]{6}Z-[a-f0-9]{32}",
         args.phase in ("replay", "evaluate")),
        ("freeze", args.freeze_sha256, "[a-f0-9]{64}", args.phase in ("replay", "evaluate"))):
        if (value is not None) != needed or (needed and not re.fullmatch(pattern, value)):
            parser.error(f"missing, unexpected or malformed {name} argument")
    if args.phase in ("smoke", "replay", "probe"):
        if args.dataset != ("D02" if args.phase == "probe" else "D01"):
            parser.error("wrong development dataset")
    return run(args, [".venv/bin/python", "-B", "-m", "optimizer.runner", *sys.argv[1:]])


if __name__ == "__main__":
    sys.exit(main())
