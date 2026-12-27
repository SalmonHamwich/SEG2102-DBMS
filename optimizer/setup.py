"""Explicit, guarded setup for the proposed local formal MongoDB instance."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import stat
import subprocess
import sys
from uuid import uuid4

from pymongo import MongoClient
from pymongo.errors import OperationFailure

from .config import load_config
from .datasets import INDEXES, MATRIX, ROOT, documents, make_fields, materialize
from .workloads import identity

HOST = "127.0.0.1"
PORT = 27020
DB = "seg2102_formal"
CONTAINER = "seg2102-formal"
VOLUME = "seg2102-formal-data"
PRIVATE = ROOT / ".private/m1"
ACCOUNTS = {"reader": ("formal_reader", "read"), "setup": ("formal_setup", "readWrite")}


class Blocked(Exception):
    """Only fixed, non-sensitive messages are suitable for the run record."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def target(config):
    require(config["database"] == DB and config["port"] == PORT
            and config["mongodb_version"] == "9.0.8", "unapproved target")


def check_container(config, expected_id):
    target(config)
    template = ("{{.Id}} {{.Config.Image}} {{.State.Running}} "
                "{{json .NetworkSettings.Ports}}\n{{json .Mounts}}")
    result = subprocess.run(["docker", "inspect", "--type", "container", "--format",
                             template, CONTAINER], check=True, capture_output=True,
                            text=True, timeout=10)
    header, mounts = result.stdout.splitlines()
    actual_id, image, running, ports = header.split(" ", 3)
    require(len(expected_id) == 64 and actual_id == expected_id and running == "true"
            and image == "mongo:" + config["mongodb_version"], "container identity mismatch")
    require(json.loads(ports) == {"27017/tcp": [{"HostIp": HOST, "HostPort": str(PORT)}]},
            "container port mismatch")
    storage = [m for m in json.loads(mounts) if m["Destination"] == "/data/db"]
    require(len(storage) == 1 and storage[0].get("Name") == VOLUME
            and storage[0]["Type"] == "volume" and storage[0]["RW"], "unexpected volume")


def credential(key):
    path = PRIVATE / key
    for item, kind in ((PRIVATE.parent, stat.S_ISDIR), (PRIVATE, stat.S_ISDIR),
                       (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and not info.st_mode & 0o077, "unsafe credential path")
    secret = path.read_text(encoding="ascii").strip()
    require(len(secret) >= 32, "invalid credential file")
    return secret


def account(stack, config, key):
    target(config)
    user, role = ACCOUNTS[key]
    client = stack.enter_context(MongoClient(
        HOST, PORT, username=user, password=credential(key), authSource=DB,
        directConnection=True, serverSelectionTimeoutMS=5000, socketTimeoutMS=60000,
        retryReads=False, retryWrites=False))
    require(client.server_info()["version"] == config["mongodb_version"], "build mismatch")
    info = client.admin.command("connectionStatus")["authInfo"]
    require(info["authenticatedUsers"] == [{"user": user, "db": DB}]
            and info["authenticatedUserRoles"] == [{"role": role, "db": DB}],
            "unexpected identity or role")
    return client[DB]


def check_reader(collection):
    # Impossible condition, no upsert. Only an authorization denial is a pass.
    try:
        collection.update_one({"_id": {"$gt": 1, "$lt": 0}}, {"$set": {"a": 0}},
                              upsert=False)
    except OperationFailure as exc:
        if exc.code == 13:
            return
        raise
    raise Blocked("reader write was not denied")


def check_indexes(indexes):
    require(len(indexes) == len(INDEXES), "incorrect index count")
    for index in indexes:
        require(set(index) == {"v", "key", "name"} and index["v"] == 2
                and index["name"] in INDEXES and dict(index["key"]) == INDEXES[index["name"]],
                "unexpected index definition")
    require({i["name"] for i in indexes} == set(INDEXES), "missing required index")

# Load documents and create indexes in MongoDB
def create_collection(writer, name, a, b, batch_size):
    coll = writer.create_collection(name)
    batch = []
    for row in documents(a, b):
        batch.append(row)
        if len(batch) == batch_size:
            coll.insert_many(batch, ordered=True)
            batch = []
    if batch:
        coll.insert_many(batch, ordered=True)
    for field in ("a", "b"):
        coll.create_index([(field, 1)], name=field + "_1")

# Verify loaded contents, indexes and query results
def verify_collection(reader, name, a, b, config, folder, observed=None):
    info, = reader.list_collections(filter={"name": name})
    require(info["type"] == "collection" and not info["options"], "unexpected collection")
    coll = reader[name]
    indexes = list(coll.list_indexes())
    check_indexes(indexes)
    limit = config["server_max_time_ms"]
    with coll.find({}).sort("_id", 1).batch_size(config["batch_size"]).max_time_ms(limit) as cursor:
        for doc, row in zip(cursor, documents(a, b), strict=True):
            require(doc == row and all(type(v) is int for v in doc.values()),
                    "typed collection content mismatch")
    truth = json.loads((folder / "truth.json").read_bytes())
    checked = 0
    for phase in ("calibration", "held_out"):
        cases = json.loads((folder / (phase + ".json")).read_bytes())
        for case, definition in cases.items():
            # Validation only. No timings or plan measurements are collected.
            with coll.find(definition["filter"], {"_id": 1}).max_time_ms(limit) as cursor:
                actual = identity(doc["_id"] for doc in cursor)
            if observed is not None:
                observed[case] = actual
            require(actual == truth[case]["identity"], f"database truth mismatch for {case}")
            checked += 1
    require(checked == len(truth) == 30, "incomplete truth verification")
    return {"uuid": bytes(info["info"]["uuid"]).hex(), "count": len(a),
            "indexes": indexes, "verified_cases": checked}


def check_namespace(reader, names, load):
    existing = set(reader.list_collection_names())
    if not existing and load:
        return True
    require(existing == set(names), "missing, partial or unexpected collection set")
    return False


def perform(action, directory, config, record):
    target(config)
    approved = load_config(ROOT / "config/formal.json")
    require(config == dict(approved, database=DB, port=PORT), "configuration drift")
    record["inventory"] = materialize(directory, config, create=False)
    container_id = (PRIVATE / "container-id").read_text().strip()
    check_container(config, container_id)
    names = {key: f"{dist}_{n}" for key, (n, dist) in MATRIX.items()}
    with ExitStack() as stack:
        reader = account(stack, config, "reader")
        record["version"] = config["mongodb_version"]
        check_reader(reader[names["D01"]])
        record["reader_write_denied"] = True
        fresh = check_namespace(reader, names.values(), action == "load")
        record["creation_required"] = fresh
        record["created"] = []
        record["observed_identities"] = {}
        if fresh:
            require(credential("reader") != credential("setup"), "shared role credentials")
            writer = account(stack, config, "setup")
        for key, (n, dist) in MATRIX.items():
            record["current"] = key
            a, b = make_fields(n, dist, config["data_seed"], config["zipf_exponent"])
            if fresh:
                create_collection(writer, names[key], a, b, config["batch_size"])
                record["created"].append(key)
            record["collections"][key] = verify_collection(
                reader, names[key], a, b, config, directory / key, record["observed_identities"])
        check_namespace(reader, names.values(), False)
        check_container(config, container_id)
        require(materialize(directory, config, create=False) == record["inventory"],
                "input change during validation")
        record.pop("current")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("load", "verify"))
    parser.add_argument("--approved-environment", required=True, choices=[CONTAINER])
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    run = ROOT / "runs/m1-setup" / (now.strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex)
    run.mkdir(parents=True)
    record = {"phase": "setup-validation", "started": now.isoformat(), "action": args.action,
              "run_id": run.name, "collections": {}, "exit": 1}
    try:
        perform(args.action, args.directory, load_config(PRIVATE / "formal.json"), record)
        record["exit"] = 0
    except BaseException as exc:
        record["error"] = type(exc).__name__
        record["code"] = getattr(exc, "code", None)
        if isinstance(exc, Blocked):
            record["reason"] = str(exc)
    finally:
        record["finished"] = datetime.now(timezone.utc).isoformat()
        with (run / "validation.json").open("x") as stream:
            json.dump(record, stream, indent=2)
    print("Validation record:", run.name, "exit", record["exit"])
    return record["exit"]


if __name__ == "__main__":
    sys.exit(main())
