"""Offline tests for actual runner paths with mock collections and local timers."""
from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import signal
import tempfile
from time import sleep
import unittest
from unittest.mock import MagicMock, patch

from pymongo.errors import ExecutionTimeout

from optimizer import execution, runner
from optimizer.calibration import digest
from optimizer.datasets import encoded
from optimizer.selector import Decision
from optimizer.setup import Blocked


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.collection = MagicMock()
        self.cursor = self.collection.find.return_value
        self.cursor.__enter__.return_value = self.cursor
        self.config = dict(batch_size=42, server_max_time_ms=300, client_deadline_seconds=1)
        self.query = {"a": {"$gte": 1, "$lt": 3}}
        self.sample = MagicMock()
        self.sample.ids = range(10)

    def execute(self, method="native", query=None, opts=None):
        return execution.execute(self.collection, self.query if query is None else query,
                                 self.sample, self.config, method, 6, opts)

    def test_full_consumption_and_selection_boundary(self):
        events = []
        def documents():
            for i in range(2):
                events.append(i)
                yield {"_id": i}

        def select(*args):
            events.append("select")
            return Decision("natural", 8, .8)

        def tick():
            events.append("tick")
            return len(events)

        self.cursor.__iter__.side_effect = documents
        with patch.object(execution, "clock", tick), patch.object(execution, "choose_hint", select):
            docs, times, _ = self.execute("proposed")
        self.assertEqual(docs, [{"_id": 0}, {"_id": 1}])
        self.assertEqual(events, ["tick", "tick", "select", "tick", 0, 1, "tick", "tick"])
        self.assertEqual(times, dict(choice="natural", selection_ns=2, query_ns=3, total_ns=5))
        self.collection.find.assert_called_once_with(self.query, hint={"$natural": 1},
                                                     max_time_ms=300, batch_size=42)
        self.cursor.__exit__.assert_called_once()

    def test_transfer_and_applicable_hints(self):
        with patch.object(execution, "choose_hint", return_value=Decision("native", 3, .3)) as select:
            self.execute("transfer")
            select.assert_called_once_with(self.sample, self.query, .3, None)
            self.collection.find.assert_called_with(self.query, batch_size=42, max_time_ms=300)
        self.execute("a_1")
        self.collection.find.assert_called_with(self.query, hint="a_1", batch_size=42, max_time_ms=300)
        with self.assertRaises(Blocked):
            self.execute("b_1")

    def test_fallback_limits_and_option_preservation(self):
        query = {"$and": [self.query]}
        self.execute("proposed", query)
        self.collection.find.assert_called_with(query, batch_size=42, max_time_ms=300)
        options = dict(hint="a_1", sort=[("a", 1)], limit=3, batch_size=7, max_time_ms=15)
        self.execute("proposed", opts=options)
        self.collection.find.assert_called_with(self.query, **options)

    def test_client_deadline_covers_selection_and_getmore(self):
        previous = signal.getsignal(signal.SIGALRM)
        self.config["client_deadline_seconds"] = .02
        with patch.object(execution, "choose_hint", side_effect=lambda *_: sleep(.2)):
            with self.assertRaises(execution.ClientDeadline):
                self.execute("proposed")
        self.collection.find.assert_not_called()

        def stalled():
            yield {"_id": 1}
            sleep(.2)
        self.cursor.__iter__.side_effect = stalled
        with self.assertRaises(execution.ClientDeadline):
            self.execute()
        self.cursor.__exit__.assert_called_once()
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0, 0))
        self.assertEqual(previous, signal.getsignal(signal.SIGALRM))

    def test_server_timeout_and_wrong_result_are_recorded(self):
        for problem in (ExecutionTimeout("private message", 50), None):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.cursor.__iter__.side_effect = problem or (lambda: iter(()))
                with self.assertRaises(ExecutionTimeout if problem else Blocked):
                    execution.measure(root, self.collection, self.sample, self.config,
                                      {"C": self.query}, {"C": {"count": 1}}, {"C": 1},
                                      [dict(case="C", strategy="native")], None)
                raw = (root/"measurements.jsonl").read_text()
                self.assertNotIn("private message", raw)
                row = json.loads(raw)
                self.assertFalse(row["correct"])
                self.assertEqual(row["timeout"], bool(problem))
                self.assertEqual(row["code"], 50 if problem else None)
        self.assertEqual(self.cursor.__exit__.call_count, 2)


class GateTests(unittest.TestCase):
    def test_formal_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            local = dict(runner.load_config(runner.PUBLIC), database=runner.DB, port=runner.PORT)
            (folder/"formal.json").write_bytes(encoded(local))
            path = folder/"controls.json"
            path.write_bytes(encoded(local))
            with patch.object(runner, "PRIVATE", folder), patch.object(runner, "CONTROLS", path):
                for token in (None, "0"*64, digest(path.read_bytes())):
                    with self.assertRaises(Blocked):
                        runner.controls("calibrate", token)
                local.update(measured_repeats=5, p95_aggregation="per_case")
                path.write_bytes(encoded(local))
                self.assertEqual(runner.controls("evaluate", digest(path.read_bytes())), local)

    def test_evaluation_blocked_before_schedule_or_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = Namespace(phase="evaluate", dataset="D01", calibration_id="missing",
                             freeze_sha256="0"*64, confirmed_controls="0"*64)
            reader = MagicMock()
            sample = MagicMock(rows_sha256="0"*64, seed=123, payload_bytes=12000, initialization_ns=1)
            from optimizer.selector import Binding
            sample.binding = Binding("D01", 100000, "0"*64, "test.rows", "0"*64)
            sample.ids.tolist.return_value = []
            with patch.object(runner, "prepare_sample", return_value=(sample, 1)), \
                 patch.object(runner, "choose_hint", return_value=Decision("native", 0, 0)), \
                 patch.object(runner, "workloads", return_value=({}, {})), \
                 patch.object(runner, "RUNS", root), patch.object(runner, "measure") as measure:
                with self.assertRaises(FileNotFoundError):
                    runner.run_phase(args, root, dict(mode="formal", sources={}), reader, {}, {})
                measure.assert_not_called()
                reader.__getitem__.return_value.find.assert_not_called()

    def test_failed_runs_are_unique_and_sanitized(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner, "RUNS", Path(tmp)), \
             patch.object(runner, "perform", side_effect=RuntimeError("sensitive")), \
             redirect_stdout(StringIO()):
            for _ in range(2):
                self.assertEqual(runner.run(Namespace(phase="probe", dataset="D02"), ["test"]), 1)
            paths = list(Path(tmp).glob("*/manifest.json"))
            self.assertEqual(len(paths), 2)
            for path in paths:
                raw = path.read_text()
                self.assertNotIn("sensitive", raw)
                self.assertEqual(json.loads(raw)["exit"], 1)
