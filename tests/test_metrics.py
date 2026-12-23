"""Hand-calculated examples. No benchmark or database access."""
import math
import unittest

from analysis import metrics
from optimizer.setup import Blocked


def fixture():
    workload, plans, rows = {}, {}, []
    for key, native, natural in (("small",1,2), ("large",100,50)):
        workload[key] = dict(filter={"a":{}}, matches=6,
                             truth=dict(joint_fraction=.4, marginal_fractions={"a":.4},
                                        identity={"sha256":"a"*64}))
        plans[key] = {}
        for name, value in (("native",native),("natural",natural),("a_1",native*3),("proposed",natural)):
            plans[key][name] = dict(docs=10,keys=0,returned=4,server_ms=1,stages=[])
            for warm, ms in ((True, 5000),(False,value),(False,value)):
                rows.append(dict(case=key, warmup=warm, strategy=name,
                                 choice="natural" if name=="proposed" else name,
                                 selection_ns=0, query_ns=int(ms*1e6), total_ns=int(ms*1e6)))
    cases = metrics.case_rows(rows, workload, plans, 10, 5)
    for case in cases:
        case["dataset"]="fixture"
    return cases, rows


class MetricTests(unittest.TestCase):
    def test_median_percentiles_and_tails(self):
        d = metrics.distribution([1_000_000,2_000_000,3_000_000,100_000_000], "linear")
        self.assertEqual(d["median_ms"],2.5)
        self.assertAlmostEqual(d["p95_ms"],85.45)
        self.assertEqual(d["max_ms"],100)
        self.assertTrue(d["unstable"])
        self.assertEqual(metrics.percentile([1,2,3,100],"inverted_cdf"),100)
        self.assertIsNone(metrics.distribution([1])["unstable"])
        self.assertFalse(metrics.distribution([8_000_000,12_000_000])["unstable"])

    def test_invalid(self):
        for v in (0,-1,True,float("inf"),float("nan")):
            with self.assertRaises(Blocked):
                metrics.distribution([v])
        for v in (0,-1,math.inf,math.nan):
            with self.assertRaises(Blocked):
                metrics.relative(1, v)
            with self.assertRaises(Blocked):
                metrics.accuracy({"native":v},"native",1)
        with self.assertRaises(Blocked):
            metrics.estimate_summary([])
        with self.assertRaises(Blocked):
            metrics.estimation(1,0,.5,3)

    def test_equal_case_warmups_and_pooled_p95(self):
        cases, rows = fixture()
        groups = metrics.breakdown(cases,rows,"linear")
        both, = [g for g in groups if g["strategy"]=="proposed" and g["dimension"]=="dataset"]
        self.assertEqual(both["reduction_pct"],-25)
        self.assertNotAlmostEqual(both["reduction_pct"],100*(1-52/101))
        self.assertEqual(both["pooled_p95_ms"],50)
        self.assertEqual(both["measured"],4)
        self.assertEqual(both["worst_slowdown_pct"],100)
        self.assertEqual(both["binary_exact"],.5)
        self.assertEqual(both["all_impact"],1.5)
        self.assertEqual(both["serious_count"],0)
        self.assertEqual(metrics.relative(50,100)["speedup"],2)

    def test_dataset_median_weighting(self):
        cases, rows = fixture()
        # Three case medians 1, 100 and 3. The middle two pooled observations are 1 and 5.5.
        native = next(r for r in cases if r["strategy"]=="native")
        cases.append(dict(native,case="third",median_ms=3,observations=2))
        rows.extend(dict(rows[0],case="third",warmup=False,total_ns=int(ms*1_000_000)) for ms in (.5,5.5))
        result, = [r for r in metrics.breakdown(cases,rows)
                   if r["strategy"]=="native" and r["dimension"]=="dataset"]
        self.assertEqual(result["median_case_median_ms"],3)
        self.assertEqual(result["pooled_median_ms"],3.25)
        self.assertAlmostEqual(result["mean_case_median_ms"],104/3)

    def test_tie_regression_and_impact(self):
        costs = dict(native=10, natural=10.2, a_1=5)
        binary = metrics.accuracy(dict(native=10,natural=10.2),"natural",11)
        self.assertFalse(binary["exact"])
        self.assertTrue(binary["near"])
        self.assertAlmostEqual(binary["impact"],1.02)
        self.assertAlmostEqual(binary["end_to_end_impact"],1.1)
        self.assertEqual(metrics.accuracy(costs,"natural",11)["end_to_end_impact"],2.2)
        self.assertTrue(metrics.accuracy(dict(native=1,natural=1.1),"natural",1.2)["near"])
        self.assertFalse(metrics.relative(12,10)["serious"])
        self.assertFalse(metrics.relative(5,3)["serious"])
        self.assertTrue(metrics.relative(12.1,10)["serious"])

    def test_estimate_and_threshold_flip(self):
        first = metrics.estimation(3,10,.4,3)
        second = metrics.estimation(4,10,.2,3)
        self.assertTrue(first["flipped"])
        self.assertAlmostEqual(first["signed_pp"],-10)
        result = metrics.estimate_summary([first,second])
        self.assertAlmostEqual(result["mae_pp"],15)
        self.assertAlmostEqual(result["bias_pp"],5)
        self.assertEqual(result["flips"],2)

    def test_transfer_alias_and_missing(self):
        row = dict(case="C",strategy="proposed",threshold=.3,choice="native",median_ms=5)
        pair, = metrics.transfers([row])
        self.assertTrue(pair["alias"])
        self.assertEqual(pair["calibrated_reduction_vs_transfer_pct"],0)
        with self.assertRaises(KeyError):
            list(metrics.transfers([dict(row,threshold=.5)]))
        pair, = metrics.transfers([dict(row,threshold=.5),dict(row,strategy="transfer",median_ms=10)])
        self.assertFalse(pair["alias"])
        self.assertEqual(pair["calibrated_reduction_vs_transfer_pct"],50)
