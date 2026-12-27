"""Statistics over validated observations. Times enter in nanoseconds."""
from collections import defaultdict
from statistics import mean, median

import numpy as np

from optimizer.setup import require

PERCENTILES = ("linear", "inverted_cdf", "nearest", "higher", "lower", "midpoint")


def percentile(values, method):
    require(method in PERCENTILES and len(values) > 0
            and all(type(v) is int and v > 0 for v in values), "invalid percentile definition")
    return float(np.percentile(values, 95, method=method))

# Median latency calculation
def distribution(values, method=None):
    require(values and all(type(v) is int and v > 0 for v in values), "invalid positive duration")
    mid = median(values)
    iqr = float(np.percentile(values, 75) - np.percentile(values, 25)) if len(values) > 1 else None
    return dict(median_ms=mid/1e6, min_ms=min(values)/1e6, max_ms=max(values)/1e6,
                iqr_ms=None if iqr is None else iqr/1e6,
                unstable=None if iqr is None else iqr > max(.2*mid, 2_000_000),
                p95_ms=percentile(values, method)/1e6 if method else None)


def relative(current, native):
    require(all(np.isfinite(v) and v > 0 for v in (current, native)), "invalid paired latency")
    ratio = current/native
    return dict(ratio=ratio, reduction_pct=100*(1-ratio), speedup=native/current,
                slower=current > native, serious=round(current*2e6)*5 > round(native*2e6)*6 and round((current-native)*2e6) > 4_000_000)


def accuracy(costs, choice, actual):
    """Query-only baseline ranking and policy total against the same candidate set."""
    require(choice in costs and all(v > 0 and np.isfinite(v) for v in [actual, *costs.values()]),
            "invalid candidate cost")
    best = min(costs.values())
    chosen = costs[choice]
    # M3 medians have half-nanosecond precision, including even repetition counts.
    gap = round((chosen-best)*2e6)
    return dict(fastest="|".join(sorted(k for k,v in costs.items() if v == best)),
                exact=chosen == best, near=gap*50 <= max(10_000_000, round(best*2e6)),
                impact=chosen/best, end_to_end_impact=actual/best)


def estimation(matches, size, actual, tenth):
    require(type(size) is int and size > 0 and type(matches) is int and 0 <= matches <= size
            and 0 <= actual <= 1, "invalid selectivity")
    estimate = matches/size
    error = 100*(estimate-actual)
    return dict(actual=actual, estimate=estimate, signed_pp=error, absolute_pp=abs(error),
                threshold=tenth/10, distance_pp=100*abs(estimate-tenth/10),
                flipped=(estimate > tenth/10) != (actual > tenth/10))


def estimate_summary(rows):
    require(rows, "empty estimate group")
    return dict(n_cases=len(rows), bias_pp=mean(r["signed_pp"] for r in rows),
                mae_pp=mean(r["absolute_pp"] for r in rows),
                worst_error_pp=max(r["absolute_pp"] for r in rows),
                flips=sum(r["flipped"] for r in rows))


def case_rows(records, workload, diagnostics, size, tenth, method=None):
    groups = defaultdict(list)
    for row in records:
        if not row["warmup"]:
            groups[row["case"], row["strategy"]].append(row)
    result = []
    for key, definition in sorted(workload.items()):
        truth = definition["truth"]
        stats = {}
        for name in sorted(diagnostics[key]):
            group = groups[key, name]
            total = distribution([r["total_ns"] for r in group], method)
            query = distribution([r["query_ns"] for r in group], method)
            choice = group[0]["choice"]
            t = group[0].get("tenth", tenth)
            plan = diagnostics[key][name]
            estimate = estimation(definition["matches"], size, truth["joint_fraction"], t)
            fields = "".join(sorted(definition["filter"]))
            row = dict(case=key, strategy=name, choice=choice, shape=fields,
                       selectivity_band="above" if estimate["actual"] > tenth/10 else "at_or_below",
                       marginal_a=truth["marginal_fractions"].get("a"),
                       marginal_b=truth["marginal_fractions"].get("b"),
                       **estimate, observations=len(group), **total,
                       query_ms=query["median_ms"], query_iqr_ms=query["iqr_ms"],
                       query_unstable=query["unstable"],
                       selection_ms=median(r["selection_ns"] for r in group)/1e6,
                       returned=plan["returned"], docs=plan["docs"], keys=plan["keys"],
                       keys_per_result=plan["keys"]/plan["returned"] if plan["returned"] else None,
                       docs_per_result=plan["docs"]/plan["returned"] if plan["returned"] else None,
                       explain_ms=plan["server_ms"], diagnostic_stages=plan["stages"],
                       id_sha256=truth["identity"]["sha256"])
            stats[name] = row
        costs = {m: r["query_ms"] for m,r in stats.items() if m not in ("proposed","transfer")}
        binary = {m: costs[m] for m in ("native","natural")}
        for name, row in stats.items():
            row.update(relative(row["median_ms"], stats["native"]["median_ms"]))
            for label, reference in (("binary",binary), ("all",costs)):
                if row["choice"] in reference:
                    quality = accuracy(reference, row["choice"], row["median_ms"])
                    row.update({label+"_"+k:v for k,v in quality.items()})
            result.append(row)
    return result


def aggregate(rows):
    """Each case contributes once, regardless of native latency."""
    require(rows and len({r["case"] for r in rows}) == len(rows), "duplicate or empty aggregate")
    worst = max(rows, key=lambda r: r["ratio"])
    out = dict(**estimate_summary(rows), measured=sum(r["observations"] for r in rows),
               reduction_pct=100*(1-mean(r["ratio"] for r in rows)),
               mean_case_median_ms=mean(r["median_ms"] for r in rows),
               median_case_median_ms=median(r["median_ms"] for r in rows),
               mean_case_selection_ms=mean(r["selection_ms"] for r in rows),
               worst_ratio=worst["ratio"], worst_case=worst["case"],
               worst_slowdown_pct=max(0, -worst["reduction_pct"]),
               slower_count=sum(r["slower"] for r in rows),
               serious_count=sum(r["serious"] for r in rows),
               serious_cases="|".join(r["case"] for r in rows if r["serious"]),
               variability_assessed=sum(r["unstable"] is not None for r in rows),
               unstable_count=sum(bool(r["unstable"] or r["query_unstable"]) for r in rows))
    if not out["variability_assessed"]:
        out["unstable_count"] = None
    for label in ("binary", "all"):
        if label+"_exact" in rows[0]:
            for metric in ("exact","near","impact","end_to_end_impact"):
                column = label+"_"+metric
                out[column] = mean(r[column] for r in rows)
    return out


def breakdown(rows, records, pooled_method=None):
    groups = defaultdict(list)
    for row in rows:
        for dimension in ("dataset","shape","selectivity_band"):
            groups[row["strategy"], dimension, row[dimension]].append(row)
    output = []
    for (strategy, dimension, value), group in sorted(groups.items()):
        result = dict(strategy=strategy, dimension=dimension, value=value, **aggregate(group))
        if dimension == "dataset":
            values = [r["total_ns"] for r in records if r["strategy"] == strategy and not r["warmup"]]
            require(len(values) == result["measured"], "missing measured durations")
            result["pooled_median_ms"] = median(values)/1e6
            if pooled_method:
                result["pooled_p95_ms"] = percentile(values, pooled_method)/1e6
        output.append(result)
    return output

# Threshold transfer comparison
def transfers(rows):
    by_key = {(r["case"],r["strategy"]):r for r in rows}
    for row in rows:
        if row["strategy"] != "proposed":
            continue
        alias = row["threshold"] == .30
        other = row if alias else by_key[row["case"],"transfer"]
        yield dict(case=row["case"], alias=alias, calibrated=row["threshold"],
                   calibrated_choice=row["choice"], transfer_choice=other["choice"],
                   calibrated_ms=row["median_ms"], transfer_ms=other["median_ms"],
                   calibrated_reduction_vs_transfer_pct=100*(1-row["median_ms"]/other["median_ms"]))
