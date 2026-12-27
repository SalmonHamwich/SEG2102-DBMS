"""Build the fixed percentile workloads and compute scalar truth offline."""
from hashlib import sha256

# candidate threshold
CALIBRATION = tuple(
    {field: (0, p) for field in fields}
    for p in (10, 20, 35, 50, 70, 90)
    for fields in ("a", "b", "ab")
)
# 12 held-out queries, each with a single field or both fields
# joint selectivity alone may not be sufficient to determine the fastest access strategy.
HELD_OUT = (
    {"a": (55, 57)}, {"a": (15, 50)}, {"a": (20, 80)}, {"a": (8, 98)},
    {"b": (55, 57)}, {"b": (15, 50)}, {"b": (20, 80)}, {"b": (8, 98)},
    {"a": (0, 10), "b": (5, 95)},
    {"a": (10, 40), "b": (10, 40)},
    {"a": (10, 75), "b": (10, 90)},
    {"a": (5, 90), "b": (5, 95)},
)

# identifies the numerical boundary corresponding to a target percentile
def cut(ordered, percentile):
    # tie effect
    n = len(ordered)
    if percentile == 0:
        return 0
    if percentile == 100:
        return n
    if not 0 < percentile < 100:
        raise ValueError("percentile outside [0,100]")
    rank = (percentile * n + 99) // 100
    return int(ordered[rank - 1]) + 1


def identity(ids):
    """Canonical decimal IDs in numerical order, each followed by LF."""
    ordered = sorted(ids)
    digest = sha256()
    for value in ordered:
        digest.update(f"{value}\n".encode("ascii"))
    return {"count": len(ordered), "sha256": digest.hexdigest()}

# Compute exact expected results
def scalar_truth(columns, query):
    n = len(columns["a"])
    bounds = {k: (v["$gte"], v["$lt"]) for k, v in query.items()}
    marginals = {
        key: sum(lo <= x < hi for x in columns[key])
        for key, (lo, hi) in bounds.items()
    }
    a_lo, a_hi = bounds.get("a", (0, n))
    b_lo, b_hi = bounds.get("b", (0, n))
    matches = identity(i for i, (a, b) in enumerate(zip(columns["a"], columns["b"], strict=True))
                       if a_lo <= a < a_hi and b_lo <= b < b_hi)
    return {
        "identity": matches,
        "joint_fraction": matches["count"] / n,
        "marginal_counts": marginals,
        "marginal_fractions": {key: value / n for key, value in marginals.items()},
    }

# Construct calibration and evaluation predicates
def build_workloads(dataset_id, a, b):
    columns = {"a": a.tolist(), "b": b.tolist()}
    ordered = {"a": sorted(columns["a"]), "b": sorted(columns["b"])}
    seen = set()
    phases = {}
    truth = {}
    for prefix, definitions in (("C", CALIBRATION), ("E", HELD_OUT)):
        cases = {}
        for number, intervals in enumerate(definitions, 1):
            key = f"{dataset_id}-{prefix}{number:02d}"
            query = {}
            for field, (lower, upper) in intervals.items():
                lo = cut(ordered[field], lower)
                hi = cut(ordered[field], upper)
                if not 0 <= lo < hi <= len(a):
                    raise ValueError(f"{key}: collapsed or invalid interval, review required")
                query[field] = {"$gte": lo, "$lt": hi}
            signature = tuple((k, q["$gte"], q["$lt"]) for k, q in sorted(query.items()))
            if signature in seen:
                raise ValueError(f"{key}: duplicate predicate, review required")
            seen.add(signature)
            reference = scalar_truth(columns, query)
            if not reference["identity"]["count"]:
                raise ValueError(f"{key}: empty result, review required")
            cases[key] = {"percentiles": intervals, "filter": query}
            truth[key] = reference
        phases[prefix] = cases
    if (len(phases["C"]), len(phases["E"])) != (18, 12):
        raise ValueError("incomplete workload")
    return phases["C"], phases["E"], truth
