"""Offline estimation grid and separately authorized D02/D04 timing path."""
import argparse
from contextlib import ExitStack
import fcntl
import sys
import subprocess
from datetime import datetime, timezone
from uuid import uuid4

from optimizer import runner
from optimizer.calibration import digest, inventory, save, schedule, verify_freeze
from optimizer.datasets import ROOT, encoded
from optimizer.execution import diagnostics, failure, measure
from optimizer.sample_source import collection_digest, prepare_sample
from optimizer.selector import Binding
from optimizer.setup import CONTAINER, PRIVATE, account, check_container, require

from .evidence import (RUN_ID, SHA, analysis_sources, counts, read, rebuild, reference,
                       sample_record, validate)
from .metrics import estimation, estimate_summary

SIZES = (100, 1000, 10000)
SEEDS = (123, 124, 125)
TIMED = ROOT/"runs/m4-sensitivity"


def offline(key, evaluation=None):
    require(key in ("D02","D04"), "unsupported sensitivity dataset")
    held = evaluation is not None
    dataset, phases, a, b = reference(key, held)
    if held:
        meta = evaluation["meta"]
        require(meta["phase"] == "evaluate" and meta["mode"] == "formal"
                and meta["dataset"] == key and evaluation["size"] == 1000, "primary evaluation required")
        binding = meta["binding"]["sample"]["binding"]
        threshold = evaluation["tenth"]
        origin = meta["run_id"]
    else:
        binding = read(ROOT/"evidence/M2_VALIDATION.json")["datasets"][key]["binding"]
        threshold = 3
        origin = "M2 development reference"
    frame = Binding(**binding)
    require(frame.dataset == key and frame.manifest_sha256 == digest(encoded(dataset["manifest"])),
            "wrong sensitivity population")
    cases = phases["E" if held else "C"]
    primary = rebuild(frame, a, b)
    base = counts(primary, cases)
    if held:
        require(digest(encoded(sample_record(primary))) == meta["files"]["sample.json"],
                "primary sample mismatch")
    else:
        require(primary.rows_sha256 == read(ROOT/"evidence/M2_VALIDATION.json")["datasets"][key]["rows_sha256"],
                "development sample mismatch")
    rows, groups = [], []
    for size in SIZES:
        for seed in SEEDS:
            sample = rebuild(frame, a, b, size, seed)
            info = dict(dataset=key, origin=origin, sample_size=size, seed=seed,
                        sample_sha256=digest(encoded(sample_record(sample))), threshold=threshold/10)
            group = []
            for case, m in counts(sample, cases).items():
                truth = dataset["verified_cases"][case]["joint_fraction"]
                stats = estimation(m, size, truth, threshold)
                natural = m*10 > size*threshold
                group.append(dict(info, case=case, matches=m, choice="natural" if natural else "native",
                                  changed_from_primary=natural != (base[case] > 100*threshold), **stats))
            rows.extend(group)
            groups.append(dict(info, **estimate_summary(group),
                               changed_from_primary=sum(r["changed_from_primary"] for r in group)))
    return rows, groups


def timed_phase(args, root, meta):
    """Require an independently pinned primary evaluation, then recheck its live binding."""
    key = args.dataset
    require(args.authorized_timed_sensitivity and key in ("D02","D04") and args.size in SIZES
            and args.approved_environment == CONTAINER and RUN_ID.fullmatch(args.evaluation_id),
            "unapproved sensitivity request")
    cfg = runner.controls("evaluate", args.confirmed_controls)
    original = validate(runner.RUNS/args.evaluation_id, args.manifest_sha256, args.freeze_sha256)
    parent = original["meta"]
    require(parent["phase"] == "evaluate" and parent["dataset"] == key and parent["config"] == cfg
            and parent["binding"]["controls_sha256"] == args.confirmed_controls,
            "wrong primary evaluation")
    tenth = original["tenth"]
    cid = (PRIVATE/"container-id").read_text().strip()
    check_container(cfg, cid)
    meta.update(config=cfg, sources=runner.sources(), analysis_sources=analysis_sources(),
                calibration_id=parent["calibration_id"], parent_freeze_sha256=args.freeze_sha256,
                evaluation_id=args.evaluation_id, evaluation_sha256=args.manifest_sha256,
                binding=parent["binding"], environment=parent["environment"], tenth=tenth,
                sensitivity_size=args.size, sensitivity_seed=123, clock="perf_counter_ns",
                cursor="full document list", client="one sequential reader")
    folder = ROOT/"data/m1-primary"/key
    original_data = read(ROOT/"evidence/M1_OFFLINE.json")
    with ExitStack() as stack:
        reader = account(stack, cfg, "reader")
        require(runner.environment(reader, cfg, cid) == parent["environment"], "host drift")
        cases = runner.workloads(folder, key, original_data)[1]
        primary, verification = prepare_sample(reader, folder, key, original_data["inventory"][key], cfg)
        require(digest(encoded(sample_record(primary))) == parent["files"]["sample.json"],
                "live primary sample drift")
        verify_freeze(runner.RUNS/meta["calibration_id"], meta["binding"], args.freeze_sha256)
        sample, sample_verify = prepare_sample(reader, folder, key, original_data["inventory"][key],
                                               dict(cfg, sample_size=args.size))
        require(sample.binding == primary.binding and sample.seed == primary.seed, "sensitivity drift")
        meta.update(verification_ns=verification+sample_verify, primary_initialization_ns=primary.initialization_ns,
                    initialization_ns=sample.initialization_ns, sample_bytes=sample.payload_bytes)
        save(root/"sample.json", sample_record(sample))
        ref = original_data["datasets"][key]["verified_cases"]
        truth = {k:ref[k]["identity"] for k in cases}
        estimates = counts(sample, cases)
        save(root/"workload.json", {k:dict(filter=q, truth=ref[k], matches=estimates[k])
                                     for k,q in cases.items()})
        # Reuse M3's single-policy schedule shape. Measurement uses the real frozen tenth.
        order = schedule(cases, cfg, 3)
        save(root/"schedule.json", order)
        coll = reader[meta["binding"]["dataset"]["collection"]]
        measure(root, coll, sample, cfg, cases, truth, estimates, order, tenth)
        diagnostics(root, coll, cases, truth, cfg, meta)
        require(collection_digest(coll) == primary.binding.uuid_sha256 and
                runner.environment(reader, cfg, cid) == parent["environment"], "live drift")
    check_container(cfg, cid)
    require(meta["sources"] == runner.sources() and meta["analysis_sources"] == analysis_sources()
            and runner.controls("evaluate", args.confirmed_controls) == cfg, "configuration drift")
    save(root/"validation.json", dict(total=len(order), passed=len(order),
                                      measured=sum(not item["warmup"] for item in order)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=["D02","D04"])
    parser.add_argument("size", type=int, choices=SIZES)
    parser.add_argument("--approved-environment", required=True, choices=[CONTAINER])
    parser.add_argument("--authorized-timed-sensitivity", required=True, action="store_true")
    parser.add_argument("--evaluation-id", required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--freeze-sha256", required=True)
    parser.add_argument("--confirmed-controls", required=True)
    args = parser.parse_args()
    if not RUN_ID.fullmatch(args.evaluation_id) or not all(SHA.fullmatch(s) for s in
           (args.manifest_sha256, args.freeze_sha256, args.confirmed_controls)):
        parser.error("invalid primary provenance")
    root = TIMED/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")+uuid4().hex)
    root.mkdir(mode=0o700, parents=True)
    meta = dict(run_id=root.name, mode="formal", phase="sensitivity", dataset=args.dataset,
                command=["python","-B","-m","analysis.sensitivity",*sys.argv[1:]], started=runner.utc(), exit=1)
    print("Run", root.name, flush=True)
    try:
        if (ROOT/".git").exists():
            meta["base"] = subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
            meta["dirty"] = bool(subprocess.check_output(["git","--no-optional-locks","status","--porcelain"], cwd=ROOT))
        with (runner.RUNS/".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            timed_phase(args, root, meta)
        meta["exit"] = 0
    except BaseException as exc:
        meta["failure"] = failure(exc)
    finally:
        meta.update(finished=runner.utc(), files=inventory(root))
        save(root/"manifest.json", meta)
    print(root.name, "exit", meta["exit"], "manifest", digest(encoded(meta)))
    return meta["exit"]


if __name__ == "__main__":
    sys.exit(main())
