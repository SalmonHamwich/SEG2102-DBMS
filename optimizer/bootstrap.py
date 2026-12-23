"""One-time administrator bootstrap on the isolated, authenticated M1 instance."""
import argparse
from contextlib import ExitStack
import json
import os
import secrets
import subprocess
import sys

from pymongo import MongoClient
from pymongo.errors import OperationFailure

from .setup import (ACCOUNTS, CONTAINER, DB, HOST, PORT, PRIVATE, Blocked,
                    account, check_container, credential, load_config, require)

TEMPORARY = "m1_bootstrap"
ADMIN = "formal_admin"
TEMP_ROLE = {"role": "userAdminAnyDatabase", "db": "admin"}
ADMIN_ROLE = {"role": "userAdmin", "db": DB}


def connect(user, secret):
    return MongoClient(HOST, PORT, username=user, password=secret, authSource="admin",
                       directConnection=True, serverSelectionTimeoutMS=5000,
                       socketTimeoutMS=30000, retryReads=False, retryWrites=False)


def verify_user(client, user, role, version):
    actual = client.server_info()["version"]
    require(actual == version, "unexpected build")
    auth = client.admin.command("connectionStatus")["authInfo"]
    require(auth["authenticatedUsers"] == [{"user": user, "db": "admin"}]
            and auth["authenticatedUserRoles"] == [role], "administrator role mismatch")
    print("Authenticated", user, "on admin", role, "server", actual, flush=True)


def verify_inventory(client, expected):
    users = client.admin.command("usersInfo", {"forAllDBs": True})["users"]
    roles = {(u["user"], u["db"]): u["roles"] for u in users}
    require(len(users) == len(expected) and roles == expected, "unexpected user inventory")
    for database in ("admin", DB):
        require(client[database].command("rolesInfo", 1, showBuiltinRoles=False)["roles"] == [],
                "unexpected custom role")
    print("Exact account inventory verified:", len(users), "accounts, no custom roles in admin or",
          DB, flush=True)


def bootstrap():
    os.umask(0o077)
    config = load_config(PRIVATE / "formal.json")
    cid = (PRIVATE / "container-id").read_text().strip()
    endpoint = subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True)
    require(not os.getenv("DOCKER_HOST") and endpoint.startswith("unix://"), "nonlocal Docker")
    check_container(config, cid)
    command = subprocess.check_output(
        ["docker", "inspect", "--format", "{{json .Config.Cmd}}", cid], text=True)
    require(json.loads(command) == ["mongod", "--auth", "--bind_ip_all"], "authentication settings")
    require(len({credential(k) for k in ("bootstrap", "reader", "setup")}) == 3,
            "duplicate permanent credentials")
    with (PRIVATE / "temporary").open("x") as stream:
        stream.write(secrets.token_urlsafe(32))
    password = credential("temporary")
    # The server authorizes this unauthenticated loopback request only for a first user.
    script = """
    try {
        const admin = db.getSiblingDB("admin");
        const status = admin.runCommand({connectionStatus: 1});
        if (status.authInfo.authenticatedUsers.length !== 0) quit(2);
        admin.createUser({user: "m1_bootstrap", pwd: require("fs").readFileSync(0, "utf8"),
                          roles: [{role: "userAdminAnyDatabase", db: "admin"}]});
    } catch (e) { quit(1); }
    """
    subprocess.run(["docker", "exec", "-i", cid, "mongosh", "--host", "127.0.0.1",
                    "--port", "27017", "--quiet", "--norc", "--eval", script],
                   input=password, text=True, check=True, timeout=30, capture_output=True)
    print("First-user creation accepted on container localhost", flush=True)
    expected = {(TEMPORARY, "admin"): [TEMP_ROLE]}
    with connect(TEMPORARY, password) as temporary:
        verify_user(temporary, TEMPORARY, TEMP_ROLE, config["mongodb_version"])
        verify_inventory(temporary, expected)
        temporary.admin.command("createUser", ADMIN, pwd=credential("bootstrap"), roles=[ADMIN_ROLE])
        expected[ADMIN, "admin"] = [ADMIN_ROLE]
        with connect(ADMIN, credential("bootstrap")) as admin:
            verify_user(admin, ADMIN, ADMIN_ROLE, config["mongodb_version"])
            require(admin[DB].command("usersInfo", 1)["users"] == [], "unexpected target users")
            for key, (user, role) in ACCOUNTS.items():
                roles = [{"role": role, "db": DB}]
                admin[DB].command("createUser", user, pwd=credential(key), roles=roles)
                expected[user, DB] = roles
        with ExitStack() as stack:
            for key in ACCOUNTS:
                account(stack, config, key)
                print("Authenticated", ACCOUNTS[key][0], "on", DB, ACCOUNTS[key][1], flush=True)
        verify_inventory(temporary, expected)
        check_container(config, cid)
        temporary.admin.command("dropUser", TEMPORARY)
        print("Removed temporary account", flush=True)

    with connect(TEMPORARY, password) as rejected:
        try:
            rejected.admin.command("ping")
        except OperationFailure as exc:
            require(exc.code == 18, "unexpected authentication error")
            print("Fresh temporary login rejected, code 18", flush=True)
        else:
            raise Blocked("temporary account still active")
    with connect(ADMIN, credential("bootstrap")) as admin:
        verify_user(admin, ADMIN, ADMIN_ROLE, config["mongodb_version"])
        users = admin[DB].command("usersInfo", 1)["users"]
        require(len(users) == 2 and all(
            u["roles"] == expected[u["user"], u["db"]] for u in users
        ), "permanent accounts changed")
    with ExitStack() as stack:
        for key in ACCOUNTS:
            account(stack, config, key)
    print("All three permanent identities and scoped roles verified after removal")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-environment", required=True, choices=[CONTAINER])
    parser.parse_args()
    try:
        bootstrap()
    except Exception as error:
        print("Bootstrap stopped:", type(error).__name__, getattr(error, "code", None),
              str(error) if isinstance(error, Blocked) else "", file=sys.stderr)
        sys.exit(1)
