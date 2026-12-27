"""Balanced schedules, exact offline scoring and evidence-bound calibration."""
"""Calculates and selects the threshold"""
from collections import defaultdict
from fractions import Fraction
from hashlib import sha256
import json
import random
from statistics import median

from .datasets import encoded
from .selector import eligible
from .setup import require

GRID = range(1, 11)
TRANSFER = 3
RULE = "Minimum equal-case mean predicted/native ratio, higher tenth on exact tie"


def digest(data):
    return sha256(data).hexdigest()


def save(path, data):
    with path.open("xb") as stream:
        stream.write(encoded(data))

# Baseline strategy definitions
def strategies(query, tenth=None):
    require(eligible(query), "unsupported benchmark predicate")
    methods = ["native", "natural"] + [field + "_1" for field in sorted(query)]
    if tenth is not None:
        require(type(tenth) is int and tenth in GRID, "invalid policy")
        methods.append("proposed")
        if tenth != TRANSFER:
            methods.append("transfer")
    return methods


def rounds(config):
    for warm, count in ((True, config["warmups"]), (False, config["measured_repeats"])):
        for rep in range(1, count + 1):
            yield dict(warmup=warm, repetition=rep)

# Warm-up and repetition scheduling
def schedule(cases, config, tenth=None):
    rng = random.Random(config["order_seed"])
    keys = sorted(cases)
    rng.shuffle(keys)
    result = []
    for key in keys:
        for repeat in rounds(config):
            methods = strategies(cases[key], tenth)
            rng.shuffle(methods)
            for method in methods:
                result.append(dict(order=len(result)+1, case=key, strategy=method, **repeat))
    return result


def overhead_schedule(cases, config):
    return [dict(case=key, tenth=t, **repeat) for key in sorted(cases)
            for t in GRID for repeat in rounds(config)]


def action(matches, size, tenth):
    return "natural" if matches * 10 > size * tenth else "native"


def score(times, overheads, counts, size):
    """Inputs are measured-only integer ns lists. Even medians stay exact."""
    def midpoint(values):
        require(values and all(type(x) is int and x > 0 for x in values), "invalid timing")
        return median([Fraction(x) for x in values])

    candidates = []
    ranking = []
    for tenth in GRID:
        ratios = []
        predictions = {}
        for key, matches in sorted(counts.items()):
            require(type(matches) is int and 0 <= matches <= size, "invalid sample count")
            choice = action(matches, size, tenth)
            native = midpoint(times[key, "native"])
            baseline = midpoint(times[key, choice])
            overhead = midpoint(overheads[key, tenth])
            predicted = baseline + overhead
            ratios.append(predicted / native)
            predictions[key] = dict(choice=choice, native_ns=float(native),
                                    chosen_ns=float(baseline), overhead_ns=float(overhead),
                                    predicted_ns=float(predicted), ratio=float(ratios[-1]))
        mean = sum(ratios) / len(counts)
        candidates.append(dict(tenth=tenth, mean_ratio=float(mean), exact=str(mean),
                               predictions=predictions))
        ranking.append((mean, -tenth))
    return dict(candidates=candidates, tenth=-min(ranking)[1], rule=RULE)


def inventory(root):
    return {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in sorted(root.rglob("*"))
            if p.is_file() and p not in (root/"manifest.json", root/"frozen.json")}


def read_rows(root, name, expected):
    with (root/name).open() as stream:
        for line, spec in zip(stream, expected, strict=True):
            row = json.loads(line)
            keys = dict(spec, run_id=root.name)
            require(encoded({k: row[k] for k in keys}) == encoded(keys), "wrong order or phase")
            require("error" not in row and row["correct"] is True, "failed observation")
            yield row


def rescore(root, binding):
    """Reconstruct the mandatory C-only matrix, including warm-ups and indexes."""
    cases = binding["calibration"]
    cfg = binding["config"]
    size = cfg["sample_size"]
    key = binding["sample"]["binding"]["dataset"]
    require(set(cases) == {f"{key}-C{i:02d}" for i in range(1, 19)}, "wrong calibration cases")
    expected = schedule(cases, cfg)
    require((root/"schedule.json").read_bytes() == encoded(expected), "schedule changed")
    counts = binding["counts"]
    require(counts.keys() == cases.keys(), "incomplete sample counts")
    times, costs = defaultdict(list), defaultdict(list)
    for row in read_rows(root, "measurements.jsonl", expected):
        case, method = row["case"], row["strategy"]
        require(row["identity"] == binding["identities"][case] and row["choice"] == method
                and row["matches"] == counts[case] and row["estimate"] == counts[case]/size
                and row["selection_ns"] == 0 and row["total_ns"] == row["query_ns"]
                and type(row["query_ns"]) is int and row["query_ns"] > 0, "invalid baseline")
        if not row["warmup"]:
            times[case, method].append(row["query_ns"])
    for row in read_rows(root, "overhead.jsonl", overhead_schedule(cases, cfg)):
        case, t = row["case"], row["tenth"]
        require(row["matches"] == counts[case] and row["estimate"] == counts[case]/size
                and row["choice"] == action(counts[case], size, t)
                and type(row["selection_ns"]) is int and row["selection_ns"] > 0,
                "invalid selector observation")
        if not row["warmup"]:
            costs[case, t].append(row["selection_ns"])
    return score(times, costs, counts, size)


def checked_files(root, binding):
    files = inventory(root)
    expected = {"schedule.json", "measurements.jsonl", "overhead.jsonl", "scores.json",
                "diagnostics.json", "validation.json", "sample.json", "workload.json"}
    expected.update(f"plans/{case}/{method}.json" for case, q in binding["calibration"].items()
                    for method in strategies(q))
    require(files.keys() == expected, "incomplete calibration artifacts")
    require(files["sample.json"] == binding["sample"]["sha256"], "sample artifact mismatch")
    summary = json.loads((root/"validation.json").read_bytes())
    order = schedule(binding["calibration"], binding["config"])
    require(summary["total"] == summary["passed"] == len(order)
            and summary["measured"] == sum(not item["warmup"] for item in order),
            "validation incomplete")
    diagnostics = json.loads((root/"diagnostics.json").read_bytes())
    for case, query in binding["calibration"].items():
        for method in strategies(query):
            require(diagnostics[case][method]["returned"] == binding["identities"][case]["count"],
                    "incomplete diagnostics")
    return files


def freeze(root, binding):
    result = rescore(root, binding)
    save(root/"scores.json", result)
    files = checked_files(root, binding)
    data = dict(run_id=root.name, binding=binding, files=files, tenth=result["tenth"],
                threshold=result["tenth"]/10, rule=RULE)
    save(root/"frozen.json", data)
    return digest(encoded(data))


def verify_freeze(root, binding, expected_digest, *, development=False):
    """Use the independently retained digest from the completed calibration."""
    raw = (root/"frozen.json").read_bytes()
    lock = json.loads(raw)
    meta = json.loads((root/"manifest.json").read_bytes())
    phase = "smoke" if development else "calibrate"
    require(binding["mode"] == ("development" if development else "formal")
            and meta["phase"] == phase and type(meta["exit"]) is int and meta["exit"] == 0
            and meta["run_id"] == root.name == lock["run_id"]
            and digest(raw) == expected_digest == meta["freeze_sha256"]
            and encoded(lock["binding"]) == encoded(binding)
            and encoded(meta["binding"]) == encoded(binding)
            and meta["mode"] == binding["mode"] and meta["dataset"] == binding["dataset"]["id"]
            and lock["files"] == meta["files"] == checked_files(root, binding), "incompatible freeze or evidence")
    result = rescore(root, binding)
    require((root/"scores.json").read_bytes() == encoded(result)
            and type(lock["tenth"]) is int and lock["tenth"] == result["tenth"]
            and lock["threshold"] == result["tenth"]/10 and lock["rule"] == RULE,
            "inconsistent threshold or scores")
    return result["tenth"]
