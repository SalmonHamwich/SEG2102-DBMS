# M1 authenticated development setup and validation

Use steps 1–3 once on a fresh local deployment. Existing validated deployments can use the verification command in step 4. Run from the project root with the pinned environment. Stop on an unexpected resource, identity, privilege or data mismatch and retain the evidence.

## Development environment

- MongoDB `9.0.8` matches the study target and the version recorded for feasibility. Verify the authenticated build. Bind `seg2102-formal` only to `127.0.0.1:27020` on the host. Use the new Docker volume `seg2102-formal-data` for `/data/db`. Leave ports 27018 and 27019 and all historical volumes and accounts alone.
- Development container limits are 2 CPUs and 4 GiB RAM. Allow at least 5 GiB free in Docker storage for documents, three indexes per collection, journal and temporary work. This is a planning allowance. Measure actual usage after setup. Allow roughly 150 MiB locally for the two offline generations and additional space for evidence. Confirm benchmark host, memory, CPU limits and warm-cache policy with the evaluation owner before formal timing.
- Use fresh independent credentials. A temporary user administrator in `admin` creates the permanent `formal_admin`, which manages users only for `seg2102_formal`. Use `formal_setup` with database-scoped `readWrite` for initial creation and `formal_reader` with `read` for validation. Local secrets belong in private files. The setup module never provisions Docker or creates users. See MongoDB's [localhost exception](https://www.mongodb.com/docs/manual/core/localhost-exception/) and [built-in roles](https://www.mongodb.com/docs/manual/reference/built-in-roles/).

## 1. Preflight after approval

Use the local Docker daemon. Confirm its endpoint is a local Unix socket, the image is present, the exact container and volume names are unused, and the proposed host port is free. If the image is absent, stop for a separate download decision. These checks read local state.

```sh
docker info --format '{{.ServerVersion}} {{.NCPU}} {{.MemTotal}}'
docker context inspect --format '{{.Endpoints.docker.Host}}'
docker image inspect mongo:9.0.8 --format '{{.Id}}'
docker container ls -a --filter name=seg2102-formal --format '{{.Names}}'
docker volume ls --filter name=seg2102-formal-data --format '{{.Name}}'
docker system df
.venv/bin/python -B - <<'PY'
import os, socket
from pathlib import Path
if os.environ.get("DOCKER_HOST") or Path(".private/m1").exists():
    raise SystemExit("Check Docker override or existing M1 directory")
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 27020))
PY
```

## 2. Prepare local secrets and launch a fresh service

Run this sequence only after preflight. It generates three independent private files and a local copy of the approved configuration. The Docker command uses the existing image and pins the new container ID locally. Check the name and volume again immediately before creation. Stop if either already exists. The image starts with authentication enabled.

```sh
umask 077
.venv/bin/python -B - <<'PY'
import json, secrets
from pathlib import Path
base = Path(".private")
base.mkdir(mode=0o700, exist_ok=True)
if base.is_symlink() or base.stat().st_mode & 0o077:
    raise SystemExit("Check private directory permissions")
folder = base / "m1"
folder.mkdir(mode=0o700)
for name in ("bootstrap", "setup", "reader"):
    with (folder / name).open("x") as stream:
        stream.write(secrets.token_urlsafe(32))
config = json.loads(Path("config/formal.json").read_bytes())
config.update(database="seg2102_formal", port=27020)
with (folder / "formal.json").open("x") as stream:
    json.dump(config, stream)
PY
docker volume create seg2102-formal-data
docker run --detach --pull=never --name seg2102-formal --cidfile .private/m1/container-id \
  --memory=4g --cpus=2 --publish 127.0.0.1:27020:27017 \
  --mount type=volume,src=seg2102-formal-data,dst=/data/db \
  mongo:9.0.8 mongod --auth --bind_ip_all
```

## 3. Verify isolation and bootstrap accounts

Wait for startup, then verify the container ID, port, image and volume. Check anonymous denial before creating the first administrator from inside the container. Passwords travel through standard input or driver parameters. Never print credentials or copy them into logs.

```sh
.venv/bin/python -B - <<'PY'
from optimizer.setup import PRIVATE, check_container, load_config
check_container(load_config(PRIVATE / "formal.json"), (PRIVATE / "container-id").read_text().strip())
PY
docker exec seg2102-formal mongosh --quiet --norc --eval 'try { const r=db.adminCommand({getCmdLineOpts:1}); quit(r.code===13 ? 0 : 1) } catch(e) { quit(e.code===13 ? 0 : 1) }'
.venv/bin/python -B -m optimizer.bootstrap --approved-environment seg2102-formal
```

The original attempt to create `formal_admin` with a role scoped to the study database returned authorization code 13. Creating a user requires permission on the authentication database and granting a role requires permission on the role's database. The first-user exception permits creating an initial administrator in `admin`. The denial is consistent with the cross-database grant requirement. See the [original failure record](../../evidence/M1_PROVISION_01.json), [localhost exception](https://www.mongodb.com/docs/manual/core/localhost-exception/) and [createUser access rules](https://www.mongodb.com/docs/manual/reference/command/createuser/#required-access).

The bootstrap command creates a fresh private secret for `m1_bootstrap` and creates that user on container localhost with `userAdminAnyDatabase`. It checks that this is the sole user, checks for custom roles in `admin` and `seg2102_formal`, then creates and independently authenticates `formal_admin` in `admin` using the permanent secret in the local `bootstrap` file. The permanent administrator creates the two database-local accounts. After checking all four accounts, the command removes only `m1_bootstrap`, requires a new login to fail with code 18 and verifies the permanent roles again. The invalidated temporary secret stays local and its exclusive file prevents accidental reruns. A partial failure requires inspecting the last successful step before any recovery.

| Identity | Authentication database | Sole role | Role scope |
|---|---|---|---|
| formal_admin | admin | userAdmin | seg2102_formal |
| formal_setup | seg2102_formal | readWrite | seg2102_formal |
| formal_reader | seg2102_formal | read | seg2102_formal |

## 4. Validate, load and check idempotency

The offline generation directory must be complete. Every invocation revalidates the generated source, workload, truth, manifest hashes, Docker identity, authenticated version and exact reader role. An impossible, non-upserting reader update must fail with authorization code 13. For an empty namespace, load checks the setup account and creates all four collections in ordered batches with ascending `a_1` and `b_1` indexes alongside `_id_`. Existing complete collections take the reader-only validation path. Any incomplete or unexpected collection set stops the operation, with no automatic repair. Keep the original evidence on failure.

```sh
.venv/bin/python -B -m optimizer.setup load --approved-environment seg2102-formal --directory data/m1-primary
.venv/bin/python -B -m optimizer.setup load --approved-environment seg2102-formal --directory data/m1-primary
.venv/bin/python -B -m optimizer.setup verify --approved-environment seg2102-formal --directory data/m1-primary
```

Review each exit and `runs/m1-setup/<run-id>/validation.json` before continuing. Require stable collection UUIDs, exact row contents and types, index definitions, and all 30 count and sorted-ID hashes per dataset. The ID-only queries validate identity outside timed runs. Review negative fixtures separately before any live destructive-failure simulation in a disposable namespace. Never simulate corruption on the formal datasets.


## 5. Confirm reader operations

```sh
.venv/bin/python -B -m tests.check_m1_live --approved-environment seg2102-formal
```

This checks the three permanent identities, counts documents on each collection and repeats the safe write-denial probe. For a known point on each collection it verifies the full document using native execution, forward natural order, `a_1` and `b_1`. Separate query-planner explains check each hint. The 120 workload checks in step 4 use ID projections for correctness. Neither procedure times formal benchmark queries. Record setup activity when defining later cache controls.
