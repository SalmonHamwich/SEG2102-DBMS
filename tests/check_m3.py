"""Reconstruct M3 development scores and raw row digests without a server."""
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT/"evidence"/name).read_bytes())


def check(condition, label):
    if not condition:
        raise ValueError(label)


def unpack(table):
    return [dict(zip(table["columns"], row, strict=True)) for row in table["values"]]


def lines_digest(rows):
    return sha256("".join(json.dumps(row) + "\n" for row in rows).encode()).hexdigest()


def verify_reads(entry, keys, truth, estimates, tenth=None):
    rng = random.Random(42)
    rng.shuffle(keys)
    order = []
    for key in keys:
        for warm in (True, False):
            methods = ["native", "natural"] + [k+"_1" for k in sorted(truth[key]["marginal_counts"])]
            if tenth:
                methods.append("proposed")
                if tenth != 3:
                    methods.append("transfer")
            rng.shuffle(methods)
            order.extend((key, warm, method) for method in methods)
    elapsed, commands, raw = {}, {}, []
    for i, (row, spec) in enumerate(zip(unpack(entry["reads"]), order, strict=True), 1):
        key, warm, method = spec
        check((row["case"], row["warmup"], row["strategy"]) == spec and row["order"] == i
              and row["repetition"] == 1 and row["identity"] == truth[key]["identity"], "schedule or ID")
        matches = estimates[key]["scalar_matches"]
        t = {"proposed": tenth, "transfer": 3}.get(method)
        choice = method if t is None else ("natural" if matches > 100*t else "native")
        check(row["tenth"] == t and row["choice"] == choice and row["matches"] == matches
              and row["estimate"] == matches/1000, "decision")
        check(row["query_ns"] > 0 and row["total_ns"] == row["query_ns"] + row["selection_ns"]
              and (row["selection_ns"] > 0 if t else row["selection_ns"] == 0), "latency")
        record = dict(order=i, case=key, strategy=method, warmup=warm, repetition=1,
                      run_id=entry["run_id"], matches=matches, estimate=matches/1000, correct=True,
                      choice=choice, selection_ns=row["selection_ns"], query_ns=row["query_ns"],
                      total_ns=row["total_ns"])
        if t:
            record["tenth"] = t
        raw.append(dict(record, identity=row["identity"]))
        if not warm:
            elapsed[key, method] = row["query_ns"]
            commands[key, method] = choice
    check(lines_digest(raw) == entry["reads_sha256"], "raw read digest")
    plans = {}
    for plan in unpack(entry["plans"]):
        key, method = plan.pop("case"), plan.pop("strategy")
        choice = commands.pop((key, method))
        check(plan["choice"] == choice and plan["returned"] == truth[key]["identity"]["count"]
              and plan["stages"], "diagnostic result")
        check(choice == "native" or (choice == "natural" and ["COLLSCAN", None] in plan["stages"])
              or any(index == choice for _, index in plan["stages"]), "forced diagnostic")
        plans.setdefault(key, {})[method] = plan
    data = (json.dumps(plans, indent=2, sort_keys=True)+"\n").encode()
    check(not commands and sha256(data).hexdigest() == entry["diagnostics_sha256"], "plans")
    print(entry["run_id"], len(raw), "read identities, order and timing digest matched")
    return elapsed


def verify_scores(entry, times, estimates):
    ratios = {t: [] for t in range(1, 11)}
    expected = [(key, t, warm) for key in sorted(estimates) for t in ratios for warm in (True, False)]
    raw = []
    for row, spec in zip(unpack(entry["overheads"]), expected, strict=True):
        key, t, warm = spec
        matches = estimates[key]["scalar_matches"]
        choice = "natural" if matches > t*100 else "native"
        ns = row["selection_ns"]
        check((row["case"], row["tenth"], row["warmup"]) == spec and row["repetition"] == 1
              and row["matches"] == matches and row["estimate"] == matches/1000
              and row["choice"] == choice and ns > 0, "selector evidence")
        raw.append(dict(case=key, tenth=t, warmup=warm, repetition=1, run_id=entry["run_id"],
                        correct=True, selection_ns=ns, matches=matches, estimate=matches/1000, choice=choice))
        if not warm:
            ratios[t].append(Fraction(times[key, choice]+ns, times[key, "native"]))
    check(lines_digest(raw) == entry["overheads_sha256"], "overhead digest")
    scores = {t: sum(values)/18 for t, values in ratios.items()}
    check(entry["scores"] == [dict(tenth=t, mean_ratio=float(s), exact=str(s))
                              for t,s in scores.items()], "candidate scores")
    best = min(scores, key=lambda t: (scores[t], -t))
    check(best == entry["tenth"], "winner")
    print("360 selector observations and ten scores reproduced. Development tenth", best)
    return best


def main():
    data = read("M3_VALIDATION.json")
    offline = read("M1_OFFLINE.json")["datasets"]
    samples = read("M2_VALIDATION.json")["datasets"]
    check(data["scope"] == "development only" and data["environment"]["role"] == "read"
          and data["environment"]["server"]["version"] == "9.0.8", "scope")
    cfg = data["config"]
    check((cfg["warmups"], cfg["measured_repeats"], cfg["order_seed"],
           cfg["sample_seed"], cfg["sample_size"]) == (1, 1, 42, 123, 1000), "controls")
    required = {"optimizer/"+name+".py" for name in ("runner","execution","calibration","selector",
                "sample_source","datasets","workloads","config","setup","bootstrap","__init__")}
    check(set(data["sources"]) == required | {"config/formal.json","requirements.txt",
                                               "evidence/M1_OFFLINE.json"}, "source inventory")
    for name, digest in data["sources"].items():
        check(sha256((ROOT/name).read_bytes()).hexdigest() == digest, name)
    for phase, key in (("probe", "D02"), ("smoke", "D01"), ("replay", "D01")):
        entry = data[phase]
        sample = samples[key]
        check(entry["exit"] == 0 and entry["dataset"] == key and entry["collection"] == sample["binding"]
              and entry["row_hash"] == sample["rows_sha256"] and entry["sample_bytes"] == 12000
              and min(entry["initialization_ns"], entry["verification_ns"]) > 0, phase)
    server, client, memory, shape, options = data["probe"]["checks"]
    check(server["code"] == 50 and server["expected_timeout"] and client["expected_timeout"]
          and client["error"] == "ClientDeadline", "timeouts")
    for row in (memory, shape, options):
        check(row["identity"] == offline["D02"]["verified_cases"][row["case"]]["identity"],
              "D02 identity")
    check(memory["identity"]["count"] == 900000 and shape["decision"]["matches"] is None
          and options["decision"]["matches"] is None, "probe behavior")
    print("D02 timeout, memory and fallback records matched")
    truth = offline["D01"]["verified_cases"]
    estimates = samples["D01"]["estimates"]
    smoke, replay = data["smoke"], data["replay"]
    times = verify_reads(smoke, sorted(estimates), truth, estimates)
    winner = verify_scores(smoke, times, estimates)
    check(replay["parent_freeze_sha256"] == smoke["freeze_sha256"] and replay["tenth"] == winner
          and smoke["sample_sha256"] == replay["sample_sha256"], "parent")
    verify_reads(replay, ["D01-C01", "D01-C15"], truth, estimates, winner)


if __name__ == "__main__":
    main()
