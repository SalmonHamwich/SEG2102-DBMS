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

## M2 stored-sample checks

The [selector](optimizer/selector.py) estimates range selectivity locally. A development threshold of 0.30 exercises both branches. Formal thresholds await an agreed benchmark protocol. Replay the [recorded evidence](evidence/M2_VALIDATION.json) offline with the pinned environment. This command regenerates the fields in memory and checks the original M1 collection identities, all 72 sampled calibration estimates and 24 pairs of live observations. It performs no database operations.

```sh
.venv/bin/python -B tests/check_m2.py
```

For a fresh read-only correctness run, use the existing verified M1 deployment, private configuration and reader credential with the primary M1 inputs at `data/m1-primary`. Run from the repository root with access to Docker inspect and the local service. Do not rerun provisioning on an existing instance.

```sh
.venv/bin/python -B -m tests.check_m2_live --approved-environment seg2102-formal
```

Inspect `runs/m2/<run-id>/validation.json` and the exit status. The check revalidates every source and collection row and each index, then reads calibration cases only. It uses one reader and never performs a write probe. An independently provisioned copy has new UUIDs. Compare its collection hashes with its own M1 verification and expect identical ordered IDs, sample hashes and result identities on identical inputs. Run timestamps and initialization costs will vary. Keep the published evidence unchanged. The [methodology](docs/research/METHODOLOGY.md#stored-sample-and-scan-selection) describes the API, fallback rules and limitations.

## M3 calibration and benchmark runner

The [runner guide](docs/research/M3_RUNNER.md) covers the development checks and the separate calibration and evaluation interfaces. To replay the recorded development evidence offline, run the following from the repository root.

```sh
.venv/bin/python -B tests/check_m3.py
```

The [M3 evidence](evidence/M3_VALIDATION.json) covers a D01 calibration-only smoke run, a two-case development replay and D02 resource and timeout probes. Formal benchmarking awaits agreement on controls.

## M4 offline analysis

Rebuild the chart-ready CSV tables, JSON summary and Markdown report from the sanitized development evidence. Choose a fresh output name under `runs/m4/`.

```sh
.venv/bin/python -B -m tests.check_m4 --output public-replay
```

See the [analysis guide](docs/research/M4_ANALYSIS.md) for definitions, raw evidence checks, sensitivity controls and formal reporting requirements. The [M4 validation extract](evidence/M4_VALIDATION.json) records the development summaries and report digests. Formal performance results remain pending.

## Integrated development rehearsal

The [isolated rehearsal](docs/research/M5_INTEGRATION.md) covers fresh 100K uniform and Zipf loads, development calibration, protected replay and per-dataset metric reports on a separate service. [Integration evidence](evidence/M5_VALIDATION.json) records both fixtures. Set up the primary four-dataset environment separately for the [formal runner](docs/research/M3_RUNNER.md) and [analysis](docs/research/M4_ANALYSIS.md) after authorization. Timed sensitivity has only been mock-tested. The [research process](docs/diagrams/process.mmd) and [architecture](docs/diagrams/architecture.mmd) render in the [methodology](docs/research/METHODOLOGY.md#45-flow-diagram-or-architecture).

## Academic disclosure

Member B directed the research and approved the scope and publication. Codex assisted with repository analysis, the configuration validator, dataset and workload generators, guarded database setup, authentication recovery, live validation, tests and documentation. Codex also adapted the team’s prototype into the M2 selector and implemented and ran its correctness checks and evidence replay. Codex assisted with the M3 calibration and execution framework, development probes, tests and evidence checks. Codex also implemented and tested the M4 analysis, reporting and sensitivity interfaces. Codex assisted with M5 integration, isolated development validation, diagrams and documentation. Member B is responsible for reviewing the work and meeting course disclosure requirements. Gemini and Antigravity independently reviewed the foundation and the M1 through M4 scientific and technical validation. Gemini's M4 review covered the scientific implementation and representative metrics within a truncated attachment. Antigravity reviewed the complete matching archive. Historical feasibility observations and the corresponding limitations are described in the methodology.
