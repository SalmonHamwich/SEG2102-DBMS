import hashlib
from pathlib import Path
import tempfile
import unittest

import numpy as np

from optimizer.datasets import (
    ROOT, check_environment, check_rows, diagnostics, jsonl_bytes, load_config,
    make_fields, write_or_verify,
)
from optimizer.workloads import CALIBRATION, HELD_OUT, build_workloads, cut, identity, scalar_truth


class GenerationTests(unittest.TestCase):
    def test_pins_and_design(self):
        config = load_config(ROOT / "config/formal.json")
        self.assertEqual(check_environment(config)["numpy"], "2.5.5")
        for changes in ({"data_seed": 42}, {"zipf_exponent": 2}):
            with self.assertRaises(ValueError):
                check_environment(dict(config, **changes))

    def test_fields(self):
        a, b = make_fields(10000, "uniform", 43, 1.0)
        paired, skew = make_fields(10000, "zipf", 43, 1.0)
        np.testing.assert_array_equal(a, paired)
        np.testing.assert_array_equal(skew, make_fields(10000, "zipf", 43, 1.0)[1])
        for field in a, b:
            self.assertEqual(diagnostics(field, 10000)["distinct"], 10000)
        self.assertEqual(diagnostics(skew, 10000, True)["mode"], 0)
        with self.assertRaises(ValueError):
            diagnostics(skew, 10000)
        with self.assertRaises(ValueError):
            diagnostics(b, 10000, True)

    def test_jsonl_and_immutable_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows"
            expected = b'{"_id":0,"a":1,"b":0}\n{"_id":1,"a":0,"b":0}\n'
            self.assertEqual(b"".join(jsonl_bytes([1, 0], [0, 0])), expected)
            digest = write_or_verify(path, [expected], True)
            self.assertEqual(check_rows(path, [1, 0], [0, 0]), digest)
            with self.assertRaises(FileExistsError):
                write_or_verify(path, [expected], True)
            for bad in (expected[:-1], expected + b" ", b"x" + expected[1:]):
                with self.assertRaises(ValueError):
                    write_or_verify(path, [bad], False)
            for bad in (expected.splitlines()[0], expected.replace(b'"a":1', b'"a":true'),
                        expected.replace(b'"b":0', b'"b":0.0'), expected + expected):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    check_rows(path, [1, 0], [0, 0])

    def test_ceiling_rank_endpoints_and_ties(self):
        ordered = [0, 0, 0, 3, 3, 5, 5]
        self.assertEqual([cut(ordered, p) for p in (0, 1, 42, 43, 55, 100)],
                         [0, 1, 1, 4, 4, 7])
        with self.assertRaisesRegex(ValueError, "duplicate|collapsed"):
            build_workloads("fixture", np.arange(100), np.zeros(100, dtype=int))

    def test_exact_intervals_and_empty_join(self):
        self.assertEqual([list(case) for case in CALIBRATION],
                         [["a"], ["b"], ["a", "b"]] * 6)
        self.assertEqual([case["a"][1] for case in CALIBRATION[::3]], [10, 20, 35, 50, 70, 90])
        self.assertEqual([(case.get("a"), case.get("b")) for case in HELD_OUT], [
            ((55, 57), None), ((15, 50), None), ((20, 80), None), ((8, 98), None),
            (None, (55, 57)), (None, (15, 50)), (None, (20, 80)), (None, (8, 98)),
            ((0, 10), (5, 95)), ((10, 40), (10, 40)), ((10, 75), (10, 90)),
            ((5, 90), (5, 95)),
        ])
        with self.assertRaisesRegex(ValueError, "empty result"):
            build_workloads("fixture", np.arange(100), np.arange(99, -1, -1))

    def test_canonical_truth(self):
        self.assertEqual(identity([10, 2])["sha256"], hashlib.sha256(b"2\n10\n").hexdigest())
        columns = {"a": [3, 2, 1, 0], "b": [0, 1, 0, 0]}
        ref = scalar_truth(columns, {"a": {"$gte": 1, "$lt": 3},
                                     "b": {"$gte": 0, "$lt": 1}})
        self.assertEqual(ref["identity"], identity([2]))
        self.assertEqual(ref["marginal_fractions"], {"a": 0.5, "b": 0.75})
        self.assertEqual(ref["joint_fraction"], 0.25)
