"""M2 correctness only, on the existing M1 instance with the reader alone."""
import argparse
from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import platform
import subprocess
from uuid import uuid4

import numpy as np
from pymongo import monitoring

from optimizer.config import load_config
from optimizer.datasets import ROOT, MATRIX, check_environment, encoded, make_fields
from optimizer.sample_source import collection_digest, prepare_sample
from optimizer.selector import Sample, choose_hint
from optimizer.setup import (Blocked, CONTAINER, DB, PORT, PRIVATE, account, check_container,
                             check_namespace, require)
from optimizer.workloads import identity

THRESHOLD = 0.30  # Development correctness only
LIVE_CASES = ("C01", "C08", "C12", "C15")
SOURCES = ("config/formal.json", "requirements.txt", "evidence/M1_OFFLINE.json",
           "optimizer/config.py", "optimizer/datasets.py", "optimizer/workloads.py",
           "optimizer/setup.py", "optimizer/sample_source.py", "optimizer/selector.py",
           "tests/check_m2_live.py", "tests/test_selector.py")


class FindProbe(monitoring.CommandListener):
    """Observe find commands only. Never retain authentication traffic."""
    def __init__(self):
        self.calls = []

    def started(self, event):
        if event.command_name == "find":
            self.calls.append({k: event.command[k] for k in
                               ("find", "filter", "hint", "sort", "projection", "limit", "skip",
                                "batchSize", "maxTimeMS") if k in event.command})

    def succeeded(self, event):
        pass

    def failed(self, event):
        pass


def verify_estimates(sample, collection, manifest, cases, result):
    a, b = make_fields(manifest["size"], manifest["distribution"], manifest["seed"],
                       manifest["zipf_s"])
    replay = Sample(collection, sample.binding, a, b, size=len(sample.ids), seed=sample.seed)
    ids = sample.ids.tolist()
    require(replay.ids.tolist() == ids and replay.rows_sha256 == sample.rows_sha256
            and sample.a.tolist() == a[ids].tolist() and sample.b.tolist() == b[ids].tolist(),
            "sample replay or alignment mismatch")
    rows = [dict(a=int(a[i]), b=int(b[i])) for i in ids]
    result.update(binding=asdict(sample.binding), seed=sample.seed, ordered_ids=ids,
                  rows_sha256=sample.rows_sha256, replay_sha256=replay.rows_sha256,
                  distinct_b=len(set(sample.b.tolist())), payload_bytes=sample.payload_bytes,
                  initialization_ns=sample.initialization_ns, estimates={})
    for case, definition in cases.items():
        query = definition["filter"]
        count = sum(all(bounds["$gte"] <= row[k] < bounds["$lt"]
                        for k, bounds in query.items()) for row in rows)
        decision = choose_hint(sample, query, THRESHOLD)
        result["estimates"][case] = dict(asdict(decision), scalar_matches=count)
        require(decision.matches == count and decision.estimate == count / len(ids)
                and decision.action == ("natural" if count * 10 > len(ids) * 3 else "native"),
                "scalar or action mismatch")


def compare(collection, sample, query, options, expected, probe, controls, record,
            *, expected_decision=None, ordered=None):
    record.update(query=query, options=options, truth=expected)
    for name in ("native", "selector"):
        probe.calls.clear()
        if name == "native":
            cursor = collection.find(query, **(options or controls))
        else:
            cursor, decision = sample.find(query, THRESHOLD, options=options, **controls)
            record["decision"] = asdict(decision)
            if expected_decision is None:
                require(asdict(decision) == dict(action="native", matches=None, estimate=None),
                        "fallback did not delegate")
                if not options:
                    # Apply the harness limits to an otherwise untouched fallback cursor.
                    cursor.batch_size(controls["batch_size"]).max_time_ms(controls["max_time_ms"])
            else:
                require(asdict(decision) == expected_decision, "unexpected decision")
        with cursor:
            if ordered is None:
                actual = identity(row["_id"] for row in cursor)
            else:
                rows = list(cursor)
                actual = identity(row["_id"] for row in rows)
                record[name + "_rows"] = rows
                require(rows == ordered, "ordered projected output mismatch")
        record[name] = actual
        require(len(probe.calls) == 1, "unexpected find count")
        command, = probe.calls
        record[name + "_command"] = command
        require(actual == expected and command["find"] == collection.name
                and command["filter"] == query and command["maxTimeMS"] == controls["max_time_ms"]
                and command["batchSize"] == controls["batch_size"], "result or command mismatch")
        wanted = options.get("hint") if options else None
        if name == "selector" and expected_decision and expected_decision["action"] == "natural":
            wanted = {"$natural": 1}
        require(command.get("hint") == wanted, "unexpected wire hint")
    if expected_decision is None:
        require(record["native_command"] == record["selector_command"], "fallback command changed")


def check_dataset(reader, key, config, offline, probe, result):
    folder = ROOT / "data/m1-primary" / key
    dataset = offline["datasets"][key]
    manifest = dataset["manifest"]
    raw = (folder / "calibration.json").read_bytes()
    require(sha256(raw).hexdigest() == manifest["sha256"]["calibration.json"],
            "unexpected calibration workload")
    cases = json.loads(raw)
    require(set(cases) == {f"{key}-C{i:02d}" for i in range(1, 19)}, "wrong cases")
    sample, result["verification_ns"] = prepare_sample(
        reader, folder, key, offline["inventory"][key], config)
    collection = reader[manifest["collection"]]
    probe.calls.clear()
    verify_estimates(sample, collection, manifest, cases, result)
    require(not probe.calls, "find during estimation")
    controls = dict(batch_size=config["batch_size"], max_time_ms=config["server_max_time_ms"])
    checks = result["checks"] = {}
    for suffix in LIVE_CASES:
        case = key + "-" + suffix
        checks[suffix] = {}
        expected = dict(result["estimates"][case])
        del expected["scalar_matches"]
        compare(collection, sample, cases[case]["filter"], None, dataset["verified_cases"][case]["identity"],
                probe, controls, checks[suffix], expected_decision=expected)
    require({checks[k]["decision"]["action"] for k in LIVE_CASES} == {"native", "natural"},
            "incomplete branch coverage")
    case = key + "-C13"
    query = cases[case]["filter"]
    truth = dataset["verified_cases"][case]["identity"]
    checks["unsupported"] = {}
    compare(collection, sample, {"$and": [query]}, None, truth, probe, controls, checks["unsupported"])
    checks["caller_options"] = {}
    options = dict(controls, hint="a_1", projection={"a": 1}, sort=[("a", 1)], skip=2, limit=5)
    a = np.random.default_rng(manifest["seed"]).permutation(manifest["size"])
    ordered = [{"_id": int(np.flatnonzero(a == x)[0]), "a": x} for x in range(2, 7)]
    compare(collection, sample, query, options, identity(row["_id"] for row in ordered),
            probe, controls, checks["caller_options"], ordered=ordered)
    require(collection_digest(collection) == sample.binding.uuid_sha256, "collection identity drift")


def verify(report):
    config = load_config(PRIVATE / "formal.json")
    public = load_config(ROOT / "config/formal.json")
    require(config == dict(public, database=DB, port=PORT), "configuration drift")
    report.update(runtime=check_environment(config), os=platform.system(), arch=platform.machine(),
                  config=public, database=DB, port=PORT, container=CONTAINER,
                  threshold=THRESHOLD, method="default_rng.choice sequential IDs without replacement",
                  cache="development reads, no explicit flush", datasets={})
    report["sources"] = {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in SOURCES}
    if (ROOT / ".git").exists():
        report["base"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        report["dirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"]))
    offline = json.loads((ROOT / "evidence/M1_OFFLINE.json").read_bytes())
    container_id = (PRIVATE / "container-id").read_text().strip()
    check_container(config, container_id)
    probe = FindProbe()
    monitoring.register(probe)
    with ExitStack() as stack:
        reader = account(stack, config, "reader")
        report["server"] = reader.client.server_info()["version"]
        report["roles"] = reader.client.admin.command("connectionStatus")["authInfo"]["authenticatedUserRoles"]
        check_namespace(reader, [f"{dist}_{n}" for n, dist in MATRIX.values()], False)
        for key in MATRIX:
            result = report["datasets"][key] = {}
            check_dataset(reader, key, config, offline, probe, result)
            print(key, "sample replay, 18 estimates and 6 live pairs passed", flush=True)
    check_container(config, container_id)
    require(all(sha256((ROOT / p).read_bytes()).hexdigest() == digest
                for p, digest in report["sources"].items()), "source drift")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-environment", required=True, choices=[CONTAINER])
    parser.parse_args()
    now = datetime.now(timezone.utc)
    run = ROOT / "runs/m2" / (now.strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex)
    run.mkdir(parents=True)
    report = dict(phase="M2 development correctness", started=now.isoformat(), run_id=run.name,
                  command=".venv/bin/python -B -m tests.check_m2_live --approved-environment " + CONTAINER,
                  exit=1)
    try:
        verify(report)
        report["exit"] = 0
    except BaseException as exc:
        report["error"] = type(exc).__name__
        report["code"] = getattr(exc, "code", None)
        if isinstance(exc, Blocked):
            report["reason"] = str(exc)
    finally:
        report["finished"] = datetime.now(timezone.utc).isoformat()
        with (run / "validation.json").open("xb") as stream:
            stream.write(encoded(report))
    print(run.name, "exit", report["exit"], report.get("error", ""), report.get("reason", ""))
    return report["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
