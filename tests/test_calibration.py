"""Offline fixtures for scheduling, scoring and freeze integrity."""
import json
from pathlib import Path
import tempfile
import unittest

from optimizer.calibration import (GRID, action, digest, freeze, inventory, overhead_schedule,
                                   rescore, save, schedule, score, strategies, verify_freeze)
from optimizer.datasets import encoded
from optimizer.setup import Blocked
from optimizer.workloads import CALIBRATION, HELD_OUT


def cases(phase):
    definitions = CALIBRATION if phase == "C" else HELD_OUT
    return {f"D01-{phase}{i:02}": {name: {"$gte": lo, "$lt": hi}
            for name, (lo, hi) in spec.items()} for i, spec in enumerate(definitions, 1)}


class ScoreTests(unittest.TestCase):
    def test_balanced_schedules(self):
        cfg = dict(warmups=2, measured_repeats=5, order_seed=42)
        for phase, tenth, total in (("C", None, 420), ("E", 3, 364), ("E", 4, 448)):
            queries = cases(phase)
            rows = schedule(queries, cfg, tenth)
            self.assertEqual(rows, schedule(dict(reversed(list(queries.items()))), cfg, tenth))
            self.assertNotEqual(rows, schedule(queries, dict(cfg, order_seed=43), tenth))
            self.assertEqual(len(rows), total)
            for key, query in queries.items():
                methods = ["native", "natural"] + [k + "_1" for k in query]
                if tenth:
                    methods += ["proposed"] + (["transfer"] if tenth != 3 else [])
                actual = [r for r in rows if r["case"] == key]
                self.assertEqual([r["warmup"] for r in actual],
                                 [True]*int(2*len(methods)) + [False]*int(5*len(methods)))
                for warm, n in ((True, 2), (False, 5)):
                    for rep in range(1, n+1):
                        self.assertCountEqual(methods, [r["strategy"] for r in actual
                                              if r["warmup"] == warm and r["repetition"] == rep])

    def test_hand_scored_equal_weight_and_exact_tie(self):
        times = {("small", "native"): [99, 101], ("small", "natural"): [300],
                 ("large", "native"): [1000], ("large", "natural"): [500]}
        costs = {(key, t): [9, 11] for key in ("small", "large") for t in GRID}
        result = score(times, costs, {"small": 300, "large": 501}, 1000)
        self.assertEqual(result["tenth"], 5)
        self.assertEqual([v["mean_ratio"] for v in result["candidates"]],
                         [1.805]*2 + [.805]*3 + [1.055]*5)
        self.assertEqual(result["candidates"][2]["predictions"]["small"]["choice"], "native")
        self.assertEqual(result["candidates"][2]["exact"], "161/200")

    def test_sub_float_precision_and_even_medians(self):
        big = 10**18
        result = score({("x", "native"): [big, big+1]},
                       {("x", t): [t] for t in GRID}, {"x": 0}, 1000)
        self.assertEqual(result["tenth"], 1)
        self.assertEqual(len(set(v["mean_ratio"] for v in result["candidates"])), 1)
        self.assertEqual(action(299, 1000, 3), "native")
        self.assertEqual(action(300, 1000, 3), "native")
        self.assertEqual(action(301, 1000, 3), "natural")


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))/"fixture"
        self.root.mkdir()
        keys = cases("C")
        cfg = dict(sample_size=1000, warmups=1, measured_repeats=1, order_seed=42)
        ids = {k: dict(count=1, sha256="a"*64) for k in keys}
        sample = {"binding": {"dataset": "D01"}}
        self.binding = dict(config=cfg, calibration=keys, mode="formal", dataset=dict(id="D01"),
                            counts={k: 500 for k in keys}, identities=ids,
                            sample=dict(sample, sha256=digest(encoded(sample))))
        order = schedule(keys, cfg)
        save(self.root/"schedule.json", order)
        save(self.root/"validation.json", dict(total=120, passed=120, measured=60))
        save(self.root/"workload.json", keys)
        save(self.root/"sample.json", sample)
        diagnostics = {}
        for key, query in keys.items():
            folder = self.root/"plans"/key
            folder.mkdir(parents=True)
            diagnostics[key] = {}
            for method in strategies(query):
                diagnostics[key][method] = {"returned": 1}
                save(folder/(method+".json"), {"fixture": True})
        save(self.root/"diagnostics.json", diagnostics)
        with (self.root/"measurements.jsonl").open("x") as out:
            for spec in order:
                method = spec["strategy"]
                latency = 80 if method == "natural" else 100
                if spec["warmup"] and method == "natural":
                    latency = 10000
                row = dict(spec, run_id="fixture", choice=method, correct=True,
                           identity=ids[spec["case"]], query_ns=latency, total_ns=latency,
                           matches=500, estimate=.5, selection_ns=0)
                print(json.dumps(row), file=out)
        with (self.root/"overhead.jsonl").open("x") as out:
            for spec in overhead_schedule(keys, cfg):
                row = dict(spec, run_id="fixture", choice=action(500, 1000, spec["tenth"]),
                           matches=500, estimate=.5, selection_ns=20000 if spec["warmup"] else 5,
                           correct=True)
                print(json.dumps(row), file=out)
        self.sha = freeze(self.root, self.binding)
        self.meta = dict(phase="calibrate", mode="formal", dataset="D01", run_id="fixture",
                         exit=0, freeze_sha256=self.sha, files=inventory(self.root), binding=self.binding)
        save(self.root/"manifest.json", self.meta)

    def test_reproducible_and_warmups_excluded(self):
        self.assertEqual(verify_freeze(self.root, self.binding, self.sha), 4)
        result = rescore(self.root, self.binding)
        self.assertEqual(result["candidates"][0]["mean_ratio"], .85)
        self.assertEqual(encoded(result), (self.root/"scores.json").read_bytes())
        lock = json.loads((self.root/"frozen.json").read_bytes())
        self.assertEqual(digest(encoded(lock)), self.sha)
        with self.assertRaises(FileExistsError):
            freeze(self.root, self.binding)

    def test_binding_and_stage_rejection(self):
        for change in (dict(config={}), dict(sample={}), dict(environment={}), dict(sources={}),
                       dict(mode="development"), dict(dataset=dict(id="D04")), dict(calibration=cases("E"))):
            with self.assertRaises(Blocked):
                verify_freeze(self.root, dict(self.binding, **change), self.sha)
        with self.assertRaises(Blocked):
            verify_freeze(self.root, self.binding, "0"*64)
        for change in (dict(phase="smoke"), dict(phase="evaluate"), dict(exit=1), dict(run_id="other")):
            (self.root/"manifest.json").write_bytes(encoded(dict(self.meta, **change)))
            with self.assertRaises(Blocked):
                verify_freeze(self.root, self.binding, self.sha)

    def test_modified_threshold_even_with_rehashed_metadata(self):
        path = self.root/"frozen.json"
        data = dict(json.loads(path.read_bytes()), tenth=3, threshold=.3)
        path.write_bytes(encoded(data))
        sha = digest(path.read_bytes())
        (self.root/"manifest.json").write_bytes(encoded(dict(self.meta, freeze_sha256=sha)))
        with self.assertRaises(Blocked):
            verify_freeze(self.root, self.binding, sha)

    def test_incomplete_duplicate_failed_or_leaked_rows(self):
        with self.assertRaises(Blocked):
            rescore(self.root, dict(self.binding, calibration=cases("E")))
        for name in ("measurements.jsonl", "overhead.jsonl"):
            path = self.root/name
            rows = path.read_text().splitlines(keepends=True)
            for invalid in (rows[:-1], rows + [rows[0]], [rows[1]] + rows[1:],
                            [rows[0].replace("D01-C", "D01-E")] + rows[1:],
                            [rows[0].replace("true", "false")] + rows[1:]):
                path.write_text("".join(invalid))
                with self.assertRaises((Blocked, ValueError)):
                    rescore(self.root, self.binding)
            path.write_text("".join(rows))

    def test_missing_or_altered_evidence(self):
        for name in ("scores.json", "measurements.jsonl", "plans/D01-C01/native.json",
                     "overhead.jsonl", "diagnostics.json", "workload.json", "sample.json"):
            path = self.root/name
            raw = path.read_bytes()
            path.write_bytes(raw + b" ")
            with self.assertRaises(Blocked):
                verify_freeze(self.root, self.binding, self.sha)
            path.write_bytes(raw)
        (self.root/"frozen.json").unlink()
        with self.assertRaises(FileNotFoundError):
            verify_freeze(self.root, self.binding, self.sha)
