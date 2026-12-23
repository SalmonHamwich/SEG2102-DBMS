"""One-time authenticated setup for the two isolated M5 development fixtures."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from uuid import uuid4

from pymongo import MongoClient
from pymongo.errors import OperationFailure

from optimizer.bootstrap import verify_user
from optimizer.calibration import digest, save
from optimizer.datasets import MATRIX, ROOT, make_fields, materialize
from optimizer.execution import failure
from optimizer.runner import PUBLIC, load_config, utc
from optimizer.setup import check_namespace, check_reader, create_collection, require

NAME = "seg2102-m5"
DB = "seg2102_m5"
PORT = 27021
PRIVATE = ROOT / ".private/m5"
FIXTURES = ("D01", "D03")
DATA = ROOT / "data/m5"
RUNS = ROOT / "runs/m5"
ROLES = {"setup": "readWrite", "reader": "read"}


def settings():
    return dict(load_config(PUBLIC), database=DB, port=PORT, dataset_ids=list(FIXTURES),
                warmups=1, measured_repeats=1)


def check_service():
    endpoint = subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True)
    require(not os.getenv("DOCKER_HOST") and endpoint.startswith("unix://"), "local Docker required")
    cid = (PRIVATE / "container-id").read_text().strip()
    info, = json.loads(subprocess.check_output(["docker", "inspect", "--type", "container", NAME]))
    require(len(cid) == 64 and info["Id"] == cid and info["State"]["Running"]
            and info["Config"]["Image"] == "mongo:9.0.8"
            and info["Config"]["Cmd"] == ["mongod", "--auth", "--bind_ip_all"]
            and info["HostConfig"]["NanoCpus"] == 2_000_000_000
            and info["HostConfig"]["Memory"] == 4 * 1024**3
            and info["NetworkSettings"]["Ports"] == {
                "27017/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORT)}]},
            "M5 container or endpoint mismatch")
    mount, = [m for m in info["Mounts"] if m["Destination"] == "/data/db"]
    require(mount.get("Name") == NAME+"-data" and mount["Type"] == "volume" and mount["RW"],
            "M5 storage mismatch")
    return cid


def connect(key):
    path = PRIVATE / key
    for item in (PRIVATE.parent, PRIVATE, path):
        require(not item.is_symlink() and not item.stat().st_mode & 0o077, "unsafe secret path")
    password = path.read_text()
    require(path.is_file() and len(password) >= 32, "invalid secret")
    source = "admin" if key == "bootstrap" else DB
    return MongoClient("127.0.0.1", PORT, username="m5_"+key, password=password, authSource=source,
                       directConnection=True, serverSelectionTimeoutMS=5000,
                       socketTimeoutMS=60000, retryReads=False, retryWrites=False)


def scoped(stack, key):
    client = stack.enter_context(connect(key))
    auth = client.admin.command("connectionStatus")["authInfo"]
    require(auth["authenticatedUsers"] == [{"user": "m5_"+key, "db": DB}]
            and auth["authenticatedUserRoles"] == [{"role": ROLES[key], "db": DB}]
            and client.server_info()["version"] == "9.0.8", "M5 account or version mismatch")
    return client[DB]


def bootstrap(cid, record):
    for key in ("bootstrap", *ROLES):
        with (PRIVATE/key).open("x") as stream:
            stream.write(secrets.token_urlsafe(32))
    script = """
    const a = db.getSiblingDB("admin");
    a.createUser({user:"m5_bootstrap", pwd:require("fs").readFileSync(0,"utf8"),
                  roles:[{role:"userAdminAnyDatabase",db:"admin"}]});
    """
    subprocess.run(["docker", "exec", "-i", cid, "mongosh", "--host", "127.0.0.1", "--quiet",
                    "--norc", "--eval", script], input=(PRIVATE/"bootstrap").read_text(),
                   text=True, capture_output=True, check=True, timeout=30)
    record["bootstrap_created"] = True
    with connect("bootstrap") as admin:
        verify_user(admin, "m5_bootstrap", {"role": "userAdminAnyDatabase", "db": "admin"}, "9.0.8")
        users = admin.admin.command("usersInfo", {"forAllDBs": True})["users"]
        require(len(users) == 1 and users[0]["user"] == "m5_bootstrap", "unexpected users")
        try:
            for key, role in ROLES.items():
                admin[DB].command("createUser", "m5_"+key, pwd=(PRIVATE/key).read_text(),
                                  roles=[{"db": DB, "role": role}])
            with ExitStack() as stack:
                for key in ROLES:
                    scoped(stack, key)
        finally:
            require(check_service() == cid, "M5 container changed")
            admin.admin.command("dropUser", "m5_bootstrap")
            record["bootstrap_removed"] = True
    with connect("bootstrap") as rejected:
        try:
            rejected.admin.command("ping")
        except OperationFailure as exc:
            require(exc.code == 18, "unexpected login failure")
            record["revoked_login_code"] = exc.code
        else:
            raise ValueError("temporary login still active")


def provision(record):
    cfg = settings()
    expected = json.loads((ROOT/"evidence/M1_OFFLINE.json").read_bytes())["inventory"]
    observed = materialize(DATA, cfg, create=True)
    require(observed == {k: expected[k] for k in FIXTURES}, "M5 inputs differ from M1")
    record["inputs"] = observed
    cid = check_service()
    record["container_sha256"] = digest(cid.encode())
    bootstrap(cid, record)
    record["created"] = []
    with ExitStack() as stack:
        reader = scoped(stack, "reader")
        writer = scoped(stack, "setup")
        names = [f"{MATRIX[k][1]}_{MATRIX[k][0]}" for k in FIXTURES]
        require(check_namespace(reader, names, True), "empty database required")
        check_reader(reader[names[0]])
        record["reader_denial_code"] = 13
        for key, name in zip(FIXTURES, names, strict=True):
            require(check_service() == cid, "M5 service drift")
            a, b = make_fields(*MATRIX[key], cfg["data_seed"], cfg["zipf_exponent"])
            create_collection(writer, name, a, b, cfg["batch_size"])
            record["created"].append(name)
        check_namespace(reader, names, False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create-fixtures", required=True, choices=[NAME])
    parser.parse_args()
    os.umask(0o077)
    root = RUNS / ("setup-"+uuid4().hex)
    root.mkdir(parents=True)
    record = dict(mode="development", started=utc(), command=sys.argv[1:], exit=1,
                  source_sha256=digest(Path(__file__).read_bytes()))
    try:
        provision(record)
        record["exit"] = 0
    except BaseException as error:
        record["failure"] = failure(error)
        print(record["failure"])
    finally:
        record["finished"] = utc()
        save(root/"setup.json", record)
        print(root.name, "exit", record["exit"])
    return record["exit"]


if __name__ == "__main__":
    sys.exit(main())
