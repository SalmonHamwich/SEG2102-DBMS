"""Offline M2 tests. No live database, fixture creation or timing comparisons."""
import copy
import hashlib
import math
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from optimizer.selector import Binding, Decision, Sample, choose_hint


def interval(lo, hi):
    return {"$gte": lo, "$lt": hi}


class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.coll = MagicMock(full_name="test.rows")
        self.binding = Binding("fixture", 10, "a"*64, "test.rows", "b"*64)
        self.a = np.arange(10)
        self.b = np.array([0, 0, 0, 0, 0, 1, 1, 4, 4, 8])
        self.sample = self.build()
        self.query = {"a": interval(0, 10)}

    def build(self, **changes):
        args = dict(collection=self.coll, binding=self.binding, a=self.a, b=self.b,
                    size=10, seed=123)
        return Sample(**dict(args, **changes))

    def test_replay_alignment_and_immutable_storage(self):
        for b in (self.a[::-1], self.b):
            first = self.build(size=7, b=b)
            second = self.build(size=7, b=b)
            self.assertEqual(first.ids.tolist(), second.ids.tolist())
            self.assertEqual(len(set(first.ids)), 7)
            self.assertNotEqual(first.ids.tolist(), self.build(size=7, seed=124).ids.tolist())
            rows = [(int(i), int(self.a[i]), int(b[i])) for i in first.ids]
            self.assertEqual(list(zip(first.ids, first.a, first.b)), rows)
            raw = "".join(f"{i},{a},{v}\n" for i, a, v in rows).encode()
            self.assertEqual(first.rows_sha256, hashlib.sha256(raw).hexdigest())
            self.assertEqual(first.rows_sha256, second.rows_sha256)
            self.assertEqual(first.payload_bytes, 7 * 12)
            for column in (first.ids, first.a, first.b):
                with self.assertRaises(ValueError):
                    column.flags.writeable = True
        self.a[:] = 0
        self.assertEqual(sorted(self.sample.a), list(range(10)))

    def test_configurable_sizes(self):
        a = np.arange(10001)
        binding = Binding("large", len(a), "a"*64, "test.rows", "b"*64)
        for size in (100, 1000, 10000):
            sample = self.build(a=a, b=a, binding=binding, size=size)
            self.assertEqual(len(set(sample.ids)), size)
            self.assertEqual(sample.payload_bytes, 12 * size)

    def test_invalid_sample(self):
        for size in (0, -1, True, 1.0, 11):
            with self.assertRaises(ValueError):
                self.build(size=size)
        for seed in (-1, False, 2.5, None):
            with self.assertRaises(ValueError):
                self.build(seed=seed)
        for b in (self.b[:-1], self.b.reshape(2, 5), self.b.astype(float),
                  self.b.astype(bool), self.b.tolist(), self.b - 1, self.b + 10):
            with self.assertRaises(ValueError):
                self.build(b=b)
        with patch("optimizer.selector.np.random.default_rng") as rng:
            rng.return_value.choice.return_value = np.zeros(10, dtype=int)
            with self.assertRaises(ValueError):
                self.build()
        with self.assertRaises(ValueError):
            self.build(collection=MagicMock(full_name="other.rows"))
        with self.assertRaises(ValueError):
            Binding("fixture", 10, "", "test.rows", "x"*64)

    def test_scalar_and_joint(self):
        for query in ({"a": interval(-2**63, 2**63-1)}, {"b": interval(0, 1)},
                      {"b": interval(0.5, 4.5)}, {"a": interval(3, 3)},
                      {"a": interval(2.5, 9), "b": interval(0, 4)}):
            count = sum(all(bounds["$gte"] <= row[k] < bounds["$lt"]
                            for k, bounds in query.items())
                        for row in (dict(a=x, b=y) for x, y in zip(self.a, self.b)))
            self.assertEqual(choose_hint(self.sample, query, 0.3).matches, count)
        joint = {"a": interval(0, 5), "b": interval(0, 1)}
        self.assertEqual(choose_hint(self.sample, joint, .3), Decision("natural", 5, .5))
        self.assertEqual(self.coll.mock_calls, [])

    def test_threshold(self):
        for count in (0, 2, 3, 4, 10):
            q = {"a": interval(0, count)}
            self.assertEqual(choose_hint(self.sample, q, .3),
                             Decision("natural" if count > 3 else "native", count, count/10))
        q = {"a": interval(0, 3)}
        for threshold, action in ((math.nextafter(.3, 0), "natural"), (.3, "native"),
                                  (math.nextafter(.3, 1), "native"), (0, "natural"), (1, "native")):
            self.assertEqual(choose_hint(self.sample, q, threshold).action, action)
        self.assertEqual(choose_hint(self.sample, self.query, 1).action, "native")

    def test_configuration_rejected_before_execution(self):
        for t in (True, -.01, 1.01, "0.3", math.nan, math.inf, None):
            with self.assertRaises(ValueError):
                self.sample.find(self.query, t)
        for changes in (dict(batch_size=False), dict(max_time_ms=0)):
            with self.assertRaises(ValueError):
                self.sample.find(self.query, .3, **changes)
        self.coll.find.assert_not_called()

    def test_original_filter_and_exact_hint(self):
        original = copy.deepcopy(self.query)
        for threshold, hints in ((.3, {"hint": {"$natural": 1}}), (1, {})):
            cursor, _ = self.sample.find(self.query, threshold, batch_size=33, max_time_ms=99)
            self.coll.find.assert_called_with(original, batch_size=33, max_time_ms=99, **hints)
            self.assertIs(self.coll.find.call_args.args[0], self.query)
            self.assertIs(cursor, self.coll.find.return_value)

    def test_unsupported_shapes_and_options(self):
        for query in ({}, {"x": interval(0, 1)}, {"a": 1}, {"$or": [self.query]},
                      {"a": {"$lt": 4}}, {"b": interval(True, 3)}, {"a": interval(0, math.nan)},
                      {"a": interval(0, math.inf)}, {"a": interval(0, 2**63)},
                      {"b": {"$gte": 1, "$lt": 2, "$ne": 0}}):
            _, decision = self.sample.find(query, .3)
            self.assertEqual(decision, Decision("native", None, None))
            self.coll.find.assert_called_with(query)
        for options in (dict(hint="b_1"), dict(sort=[("a", 1)], skip=1, limit=3),
                        dict(projection={"_id": 0}), dict(max_time_ms=77), dict(batch_size=9),
                        dict(collation={"locale": "en"})):
            original = copy.deepcopy(options)
            cursor, decision = self.sample.find(self.query, .3, options=options)
            self.assertEqual(decision, Decision("native", None, None))
            self.coll.find.assert_called_with(self.query, **original)
            self.assertIs(cursor, self.coll.find.return_value)
        self.assertEqual(self.coll.find.return_value.mock_calls, [])
