"""Single-client execution and separate diagnostics for the M3 runner."""
"""Executes the actual MongoDB query"""
"""Query execution, timing, timeout protection and result verification"""
from contextlib import contextmanager
import json
import signal
from time import perf_counter_ns as clock #high-resolution elapsed-time measurement in nanoseconds.

from bson import json_util

from .calibration import TRANSFER, action, overhead_schedule, save, strategies
from .selector import choose_hint
from .setup import Blocked, require
from .workloads import identity


class ClientDeadline(BaseException):
    """Keep the outer deadline distinct from driver and server timeouts."""


def interrupt(*_):
    raise ClientDeadline()


@contextmanager
def deadline(seconds):
    require(seconds > 0 and signal.getitimer(signal.ITIMER_REAL) == (0, 0),
            "invalid deadline or timer already in use")
    previous = signal.signal(signal.SIGALRM, interrupt)
    try:
        start = clock()
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
        if clock() - start >= seconds * 1e9:
            raise ClientDeadline()
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def failure(exc):
    result = dict(error=type(exc).__name__, code=getattr(exc, "code", None),
                  timeout=isinstance(exc, (ClientDeadline, TimeoutError))
                  or bool(getattr(exc, "timeout", False)))
    if isinstance(exc, Blocked):
        result["reason"] = str(exc)
    return result


def hint(choice):
    if choice == "native":
        return {}
    return {"hint": {"$natural": 1} if choice == "natural" else choice}

# Native, COLLSCAN and IXSCAN execution
def execute(collection, query, sample, config, method, tenth=None, options=None):
    """The options argument is for fallback probes, never a scheduled baseline."""
    proposed = method in ("proposed", "transfer")
    if not proposed:
        require(method in strategies(query) and not options, "invalid forced strategy")
    threshold = TRANSFER if method == "transfer" else tenth
    kwargs = dict(batch_size=config["batch_size"], max_time_ms=config["server_max_time_ms"])
    if options:
        kwargs.update(options)
    decision = None
    choice = method
    with deadline(config["client_deadline_seconds"]):
        start = clock()
        if proposed:
            decision = choose_hint(sample, query, threshold/10, options)
            choice = decision.action
            before_query = clock()
        else:
            before_query = start
        kwargs.update(hint(choice))
        # force collscan
        with collection.find(query, **kwargs) as cursor:
            docs = list(cursor)
            end = clock()
    return docs, dict(choice=choice, selection_ns=before_query-start, query_ns=end-before_query,
                      total_ns=end-start), decision


@contextmanager
def observation(stream, row):
    row["correct"] = False
    try:
        yield
        row["correct"] = True
    except BaseException as exc:
        row.update(failure(exc))
        raise
    finally:
        stream.write(json.dumps(row, allow_nan=False) + "\n")
        stream.flush()

# Latency recording and correctness validation
def measure(root, collection, sample, config, cases, truth, estimates, schedule, tenth):
    with (root/"measurements.jsonl").open("x") as stream:
        for spec in schedule:
            key, method = spec["case"], spec["strategy"]
            row = dict(spec, run_id=root.name, matches=estimates[key],
                       estimate=estimates[key]/len(sample.ids))
            with observation(stream, row):
                docs, timing, decision = execute(collection, cases[key], sample, config, method, tenth)
                row.update(timing)
                if decision is not None:
                    t = TRANSFER if method == "transfer" else tenth
                    row.update(tenth=t, matches=decision.matches, estimate=decision.estimate)
                    require(decision.matches == estimates[key] and decision.action ==
                            action(estimates[key], len(sample.ids), t), "policy mismatch")
                row["identity"] = identity(d["_id"] for d in docs)
                del docs
                require(row["identity"] == truth[key], "result mismatch")
                require(row["query_ns"] > 0 and (decision is None or row["selection_ns"] > 0),
                        "nonpositive latency")


def measure_overheads(root, sample, config, cases, counts):
    with (root/"overhead.jsonl").open("x") as stream:
        for spec in overhead_schedule(cases, config):
            row = dict(spec, run_id=root.name)
            with observation(stream, row):
                key, t = spec["case"], spec["tenth"]
                query = cases[key]
                start = clock()
                decision = choose_hint(sample, query, t/10)
                elapsed = clock() - start
                row.update(selection_ns=elapsed, matches=decision.matches,
                           estimate=decision.estimate, choice=decision.action)
                require(decision.matches == counts[key] and elapsed > 0, "invalid overhead")


def stages(node):
    if isinstance(node, dict):
        if "stage" in node:
            yield node["stage"], node.get("indexName")
        for value in node.values():
            yield from stages(value)
    elif isinstance(node, list):
        for value in node:
            yield from stages(value)


def diagnostics(root, collection, cases, truth, config, meta):
    """Explain each observed physical request separately from ordinary reads."""
    rows = [json.loads(line) for line in (root/"measurements.jsonl").read_text().splitlines()]
    requests = {(r["case"], r["strategy"]): r["choice"] for r in rows}
    output = {}
    for (key, method), choice in requests.items():
        meta["current_plan"] = [key, method]
        folder = root/"plans"/key
        folder.mkdir(parents=True, exist_ok=True)
        command = dict(find=collection.name, filter=cases[key], batchSize=config["batch_size"],
                       **hint(choice))
        with deadline(config["client_deadline_seconds"]):
            plan = collection.database.command("explain", command, verbosity="executionStats",
                                               maxTimeMS=config["server_max_time_ms"])
        with (folder/(method+".json")).open("x") as stream:
            stream.write(json_util.dumps(plan))
        stats = plan["executionStats"]
        winning = plan["queryPlanner"]["winningPlan"]
        observed = list(stages(winning.get("queryPlan", winning)))
        require(stats["executionSuccess"] and stats["nReturned"] == truth[key]["count"]
                and observed, "diagnostic incomplete")
        require(choice == "native" or (choice == "natural" and ("COLLSCAN", None) in observed)
                or any(index == choice for _, index in observed), "diagnostic hint mismatch")
        output.setdefault(key, {})[method] = dict(choice=choice, stages=observed,
            returned=stats["nReturned"], docs=stats["totalDocsExamined"],
            keys=stats["totalKeysExamined"], server_ms=stats["executionTimeMillis"])
    save(root/"diagnostics.json", output)
    del meta["current_plan"]
