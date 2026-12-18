"""Explicit M1 reader integration checks on the approved local development instance."""
import argparse
from contextlib import ExitStack
import json
import sys

from optimizer.bootstrap import ADMIN, ADMIN_ROLE, connect, verify_user
from optimizer.setup import (
    CONTAINER, DB, HOST, MATRIX, PORT, PRIVATE, VOLUME, account, check_container,
    check_reader, credential, load_config, require,
)


def stages(node):
    if isinstance(node, dict):
        if "stage" in node:
            yield node["stage"], node.get("indexName")
        for child in node.values():
            yield from stages(child)
    elif isinstance(node, list):
        for child in node:
            yield from stages(child)


def check_collection(reader, name, size, limit):
    coll = reader[name]
    check_reader(coll)
    row = coll.find_one({"_id": 0}, max_time_ms=limit)
    require(row is not None, "missing probe row")
    count = coll.count_documents({}, maxTimeMS=limit)
    require(count == size, "unexpected count")
    # A unique a point and its matching b value identify one known full document.
    query = {f: {"$gte": row[f], "$lt": row[f] + 1} for f in ("a", "b")}
    probes = {}
    for label, hint in (("native", None), ("natural", {"$natural": 1}),
                        ("a_1", "a_1"), ("b_1", "b_1")):
        options = {} if hint is None else {"hint": hint}
        with coll.find(query, **options).max_time_ms(limit) as cursor:
            require(list(cursor) == [row], "reader find result mismatch")
        cmd = dict(find=name, filter=query, **options)
        plan = reader.command("explain", cmd, verbosity="queryPlanner", maxTimeMS=limit)
        winning = plan["queryPlanner"]["winningPlan"]
        observed = list(stages(winning.get("queryPlan", winning)))
        require(bool(observed), "no winning stages")
        if label == "natural":
            require(any(s == "COLLSCAN" for s, _ in observed), "missing natural scan")
        if label in ("a_1", "b_1"):
            require(any(i == label for _, i in observed), "missing forced index")
        probes[label] = {"exact_document": True, "diagnostic_stages": observed}
    return {"reader_write_denial": 13, "count": count, "probes": probes}


def verify():
    config = load_config(PRIVATE / "formal.json")
    cid = (PRIVATE / "container-id").read_text().strip()
    check_container(config, cid)
    result = {"phase": "M1 development permissions", "database": DB, "port": PORT,
              "host": HOST, "container": CONTAINER, "volume": VOLUME, "collections": {}}
    with connect(ADMIN, credential("bootstrap")) as admin:
        verify_user(admin, ADMIN, ADMIN_ROLE, config["mongodb_version"])
        result["admin"] = admin.admin.command("connectionStatus")["authInfo"]
    with ExitStack() as stack:
        reader = account(stack, config, "reader")
        writer = account(stack, config, "setup")
        for key, db in (("reader", reader), ("setup", writer)):
            result[key] = db.client.admin.command("connectionStatus")["authInfo"]
        result["server"] = reader.client.server_info()["version"]
        for key, (n, dist) in MATRIX.items():
            result["collections"][key] = check_collection(
                reader, f"{dist}_{n}", n, config["server_max_time_ms"])
        stats = reader.command("dbStats", scale=1)
        result["storage_bytes"] = {k: stats[k] for k in
                                   ("dataSize", "storageSize", "indexSize", "totalSize")}
    check_container(config, cid)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-environment", required=True, choices=[CONTAINER])
    parser.parse_args()
    try:
        print(json.dumps(verify(), sort_keys=True))
    except Exception as error:
        print("Verification stopped:", type(error).__name__, getattr(error, "code", None),
              file=sys.stderr)
        sys.exit(1)
