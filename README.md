# SEG2102 MongoDB scan selection

This project studies whether a fixed stored-sample selector can improve scan choice while preserving exact MongoDB query results. The offline workflow generates and verifies four static datasets, disjoint query workloads and their exact result identities. On the authenticated MongoDB 9.0.8 development instance, all 120 workload counts and sorted-ID hashes matched across initial loading, repeat loading and verification. See the [research methodology](docs/research/METHODOLOGY.md) and the [offline validation record](evidence/M0_VALIDATION.txt).

## Offline setup

The verified environment is Python 3.14.7 on macOS arm64.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -B -m optimizer.config config/formal.json
.venv/bin/python -B -m unittest discover -s tests -v
```

The commands validate the project without a MongoDB service. The config contains non-secret settings. The public database and port fields stay null. The setup procedure creates a local configuration for the development target. Repetition count and p95 aggregation await formal protocol confirmation.

## Generate and verify M1 inputs

Use new directories for each generation. Outputs include JSONL documents, dataset manifests, calibration and held-out filters, scalar truth and a hash inventory. The checker compares two generations and independently reconstructs result sets using NumPy. It writes a fresh report. Run from the repository root.

```sh
.venv/bin/python -B -m optimizer.datasets generate data/m1-primary
.venv/bin/python -B -m optimizer.datasets generate data/m1-replay
.venv/bin/python -B -m optimizer.datasets verify data/m1-primary
.venv/bin/python -B tests/check_m1.py data/m1-primary data/m1-replay data/m1-validation.json
```

Compare the output with [M1 offline evidence](evidence/M1_OFFLINE.json) under the recorded runtime and generator versions. Changing the generator source changes manifest hashes. Use fresh output paths after any interrupted generation.

## Authenticated development validation

Follow the [setup and recovery procedure](docs/research/M1_SETUP.md) only on an isolated development host. The [initial provisioning record](evidence/M1_PROVISION_01.json) captures the first administrator denial. The [live validation report](evidence/M1_LIVE.json) contains the approved recovery, account checks, three complete passes and per-case identities. The first pass created four collections. The repeat and verification passes performed reader validation against the same collections. The evidence covers correctness and permissions. Formal performance evaluation remains pending.

## Academic disclosure

Member B directed the research and approved the scope and publication. Codex assisted with repository analysis, the configuration validator, dataset and workload generators, guarded database setup, authentication recovery, live validation, tests and documentation. Gemini and Antigravity independently reviewed the foundation and the M1 scientific and technical validation. Historical feasibility observations and the corresponding limitations are described in the methodology.
