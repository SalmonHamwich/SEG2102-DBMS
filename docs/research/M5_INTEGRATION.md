# Isolated development rehearsal

[Validation extract](../../evidence/M5_VALIDATION.json) · [Provisioning code](../../tests/m5_fixture.py) · [Reader checks](../../tests/check_m5_live.py)

This optional rehearsal exercises a fresh deployment on a separate host port. Use the [pinned environment](../../README.md), a local Docker daemon with the image already available, POSIX timers and a fresh project directory. The primary four-dataset workflow follows [M1 setup](M1_SETUP.md). A rehearsal freeze is valid only for development. Its namespace, configuration and mode differ from the formal runner.

## Preflight

Obtain authorization for a new local service, volume, temporary administrator, scoped users and writes to exactly two new 100K collections. Confirm adequate disk and memory, a local Unix Docker endpoint, no Docker host override, and unused names and port. Stop on any collision. These instructions assume one operator and a fresh directory.

```sh
docker context inspect --format '{{.Endpoints.docker.Host}}'
docker info --format '{{.ServerVersion}} {{.NCPU}} {{.MemTotal}}'
docker image inspect mongo:9.0.8 --format '{{.Id}}'
docker system df
docker container ls -a --filter name=seg2102-m5 --format '{{.Names}}'
docker volume ls --filter name=seg2102-m5-data --format '{{.Name}}'
.venv/bin/python -B - <<'PY'
import os, socket
from pathlib import Path
if os.getenv("DOCKER_HOST") or any(Path(p).exists() for p in (".private/m5", "data/m5")):
    raise SystemExit("Check Docker override and existing fixture paths")
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 27021))
PY
```

## Authorized one-time creation

Run each step from the repository root and check its exit before continuing. The new volume must be empty. If Docker lists either resource above, stop. Use a private directory owned by the operator. Keep the container ID and passwords local.

```sh
umask 077
mkdir -p .private
mkdir -m 700 .private/m5
docker volume create seg2102-m5-data
docker run --detach --pull=never --name seg2102-m5 --cidfile .private/m5/container-id \
  --memory=4g --cpus=2 --publish 127.0.0.1:27021:27017 \
  --mount type=volume,src=seg2102-m5-data,dst=/data/db \
  mongo:9.0.8 mongod --auth --bind_ip_all
```

Wait for the server to accept connections. The command below creates exclusive files and requires a fresh database. Inspect the setup record on any failure before deciding on recovery. In particular, verify the temporary account's removal status. Preserve all failed attempts.

```sh
.venv/bin/python -B -m tests.m5_fixture --create-fixtures seg2102-m5
```

The fixture tool regenerates D01 and D03 and checks both manifests against M1. It uses a temporary localhost administrator to create a scoped writer and reader in `seg2102_m5`, removes the administrator, checks rejected login code 18 and requires reader write denial code 13. It loads the two collections and creates the indexes. Inspect `runs/m5/setup-*/setup.json`. The process leaves the service and volume under the operator's control.

## Reader-only integration

```sh
.venv/bin/python -B -m tests.check_m5_live --approved-environment seg2102-m5
```

One sequential reader validates the local artifacts, live typed rows, index definitions and collection identities, and checks the bound sample against M2 scalar counts. Each dataset gets one warm-up and one measured observation per combination. C01–C18 supply the smoke calibration. The development freeze is verified before C01/C15 replay and checked again afterward. No E predicate is executed. The reader checks counts, sorted-ID digests, timings and plan summaries, then uses M4 metric functions to write per-dataset JSON reports. Record the printed manifest digest independently.

Inspect `runs/m5/integration-*/manifest.json` for exit 0, two results and file hashes. Under D01 and D03 inspect `report.json`, smoke scores, freeze and replay measurements. Expect 120 correct smoke reads per dataset and 22 replay reads, or 18 when the selected threshold equals 0.30 and shares the transfer calls. New timing, UUIDs, winners and digests can differ. A crash may leave only partial artifacts. Keep raw output local. For the full CSV and Markdown reporting workflow use the [analysis guide](M4_ANALYSIS.md).
