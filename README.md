# SEG2102 Database Management Systems — MongoDB Scan Selection

## Project overview

MongoDB uses indexes to find documents faster. However, when a query returns a large number of documents, using an index may be slower than scanning the whole collection. We tested whether a lightweight Python selector could reduce query latency while preserving exact results on stock MongoDB 9.0.8.

## Proposed method

1. Draw 1,000 documents uniformly at random without replacement from each verified dataset. Store their aligned field values and reuse the sample across queries.
2. For numeric `$gte`/`$lt` ranges on `a`, `b` or both, estimate the matching fraction as the share of sampled documents that satisfy every condition.
3. If the estimated selectivity is higher than the calibrated threshold, the program forces a collection scan with `{"$natural": 1}`. Otherwise, MongoDB selects its own execution plan. Unsupported filters and requests with caller-supplied options also delegate, preserving the original filter and explicit options.
4. Run the original query against the full collection. During benchmarking, check the count and SHA-256 of sorted document IDs against independent ground truth.

[Research methodology](docs/research/METHODOLOGY.md) · [Research process](docs/diagrams/process.mmd) · [System architecture](docs/diagrams/architecture.mmd)

## Experimental design

| Dataset | Documents | Field `a` | Field `b` |
| --- | ---: | --- | --- |
| D01 | 100,000 | Uniform | Uniform |
| D02 | 1,000,000 | Uniform | Uniform |
| D03 | 100,000 | Uniform | Zipf-skewed |
| D04 | 1,000,000 | Uniform | Zipf-skewed |

Each document has integer fields `_id`, `a` and `b`. Each collection uses the default `_id_` index and ascending `a_1` and `b_1` indexes. The generation, sample and execution-order seeds are 43, 123 and 42. Zipf generation uses exponent 1.0.

For each dataset, 18 calibration queries score thresholds from 0.10 to 1.00 in steps of 0.10 using baseline latencies and selector overhead. The lowest score wins, with exact ties favoring the higher threshold. The threshold is frozen before 12 separate held-out queries compare native execution, forced collection scans, applicable forced index scans, the calibrated policy and the fixed 0.30 policy from the feasibility pilot.

The formal benchmark used MongoDB 9.0.8 in Docker under Ubuntu on WSL 2. The experimenter reported 2 CPUs and 4 GiB for the container, one sequential client, ordinary warm data without a cache flush, two warm-ups and five measured repetitions. The implementation defaults are a batch size of 1,000, a 30-second server limit, and 60-second whole-operation and socket limits. The exact formal controls file remains unavailable for independent verification.

## Formal experimental results

| Dataset | Frozen threshold | Mean held-out latency reduction | Native p95 (ms) | Proposed p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| D01 | 0.10 | 25.33% | 166.50 | 93.55 |
| D02 | 0.10 | 35.29% | 2,156.67 | 1,078.12 |
| D03 | 0.20 | 20.80% | 222.95 | 137.27 |
| D04 | 0.10 | 30.55% | 3,657.08 | 1,761.34 |

Across the 48 held-out queries, our proposed method reduced the average end-to-end latency by **27.99%, giving each query equal weight.** The selector picked the fastest measured strategy in **41/48** cases when comparing native execution with forced collection scans, and **38/48** when applicable forced indexes were included.

All 32 collection-scan overrides were faster than native execution, with a mean reduction of 43.51% in that subset. Eight of the 16 delegated cases ran slower than the separately timed native baseline, including serious regressions on **D04-E01 (39.93% slower)** and **D04-E05 (26.90% slower)**. Forcing collection scans for every query increased mean relative latency on all four datasets. The calibrated and fixed 0.30 policies made identical decisions on all 48 held-out cases, so the experiment found no routing advantage from dataset-specific calibration.

The formal schedule included 3,472 ordinary reads, comprising 2,480 measured reads and 992 warm-ups. All 256 published held-out case–strategy summaries matched independent result counts and ID hashes. The p95 values above use NumPy's `linear` estimator over 60 measured reads per dataset and strategy. In the D02/D04 offline sensitivity grid, routing flips relative to applying the same threshold to true selectivity fell from 4 to 2 to 0 out of 72 comparisons as sample size increased from 100 to 1,000 to 10,000.

![Mean held-out latency reduction by dataset and strategy](report/figures/figure_01_performance.png)

[Formal results summary](evidence/formal/primary/summary.md) · [Formal evidence](evidence/formal/) · [Report tables](report/tables/) · [Calibration plot](report/figures/figure_04_threshold_calibration.png) · [P95 plot](report/figures/figure_02_p95_latency.png) · [Sensitivity plot](report/figures/figure_03_sample_sensitivity.png)

### Formal experiment provenance

Member C identified `ddef396c23b092d765de3687df2650a594bff508` from the original source ZIP's archive comment for the 22 December 2026 runs. Repository inspection confirmed that this commit and the development reproduction revision have identical implementation, test, configuration and dependency files. All eight formal run IDs match the published CSVs and execution screenshots. The four reported calibration freeze digests match the values displayed in the calibration screenshots. [Calibration records](evidence/formal/calibration/calibration.csv) · [Evaluation records](evidence/formal/primary/cases.csv) · [Execution screenshots](docs/screenshots/experimental_evaluation/)

The source ZIP and controls checksums come from Member C's provenance note. She reports that the original ZIP, controls file, raw run directories and receipts were retained privately. Independent verification of their contents, including the source hashes recorded at execution and the digests of the original freeze files, requires access to those files.

### Earlier experiments and development checks

- **Historical gap test.** Forced collection scans had lower median server diagnostic times in 9 of 18 cases. These timings came from `explain`.
- **Feasibility pilot.** A separate seed-42 dataset produced a mean end-to-end reduction of 15.9963% across 12 held-out cases. All 560 measured result identities matched, and E10 was 5.31% slower.
- **Development validation.** Two offline generations matched 21 artifact hashes and the independent checker verified 120 queries. The 64 automated tests passed. The isolated M5 integration rehearsal checked 280 full-document reads, including warm-ups, and 140 diagnostic plans.

[Pilot and development summary](docs/research/METHODOLOGY.md#47-summary) · [Dataset validation](evidence/M1_OFFLINE.json) · [Integration evidence](evidence/M5_VALIDATION.json)

## Execution screenshots

The development captures show offline generation, tests and reports, along with saved records from live validation. The formal captures show calibration, evaluation and analysis execution.

| Evidence | Screenshot |
| --- | --- |
| Development dataset reproduction | [Dataset output](docs/screenshots/Development/02_dataset_reproducibility.png) |
| Development stored sample and result checks | [Sample verification](docs/screenshots/Development/05_stored_sample_verification.png) · [Conjunctive query](docs/screenshots/Development/08_conjunctive_query_and_result_equivalence.png) |
| Development automated tests | [Test output](docs/screenshots/Development/10b_automated_test_results.png) |
| Formal calibration and held-out evaluation | [Calibration execution](docs/screenshots/experimental_evaluation/01_Calibration_D01_Execution.png) · [Evaluation execution](docs/screenshots/experimental_evaluation/05_Evaluation_D01.png) |
| Formal analysis and metrics | [Analysis execution](docs/screenshots/experimental_evaluation/10_Primary_Analysis_Execution.png) · [Performance summary](docs/screenshots/experimental_evaluation/13_Performance_Summary.png) |
| Offline sensitivity | [Sensitivity execution](docs/screenshots/experimental_evaluation/11_Offline_Sensitivity_Execution.png) |

[All development screenshots](docs/screenshots/Development/) · [All formal experimental screenshots](docs/screenshots/experimental_evaluation/)

## Installation and offline reproduction

The final submission branch is `main`. For dataset generation and verified development evidence replay, use revision `e2efa1112a4338442b0d1d343db1c0d9eeb433c4`. The archived checks require exact source bytes, and later source annotations on `main` changed those bytes. [Pinned development reproduction ZIP](https://github.com/SalmonHamwich/SEG2102-DBMS/archive/e2efa1112a4338442b0d1d343db1c0d9eeb433c4.zip)

Extract the ZIP into a fresh directory and run the commands from its root. Use Python **3.14.7**. The requirements pin NumPy 2.5.5, PyMongo 4.20.2 and dnspython 2.9.2. After installation, the checks run offline without MongoDB.

```sh
python3.14 --version
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -B -m optimizer.config config/formal.json
.venv/bin/python -B -m unittest discover -s tests -v
```

Generate the datasets twice in separate directories. The independent checker compares 21 artifact hashes, verifies 120 query cases and writes a new validation JSON. A successful `cmp` is silent.

```sh
.venv/bin/python -B -m optimizer.datasets generate data/m1-primary
.venv/bin/python -B -m optimizer.datasets generate data/m1-replay
.venv/bin/python -B -m optimizer.datasets verify data/m1-primary
.venv/bin/python -B tests/check_m1.py \
  data/m1-primary data/m1-replay data/m1-validation.json
cmp data/m1-validation.json evidence/M1_OFFLINE.json

.venv/bin/python -B tests/check_m2.py
.venv/bin/python -B tests/check_m3.py
.venv/bin/python -B -m tests.check_m4
```

M2–M4 replay the stored-sample checks, recorded calibration and archived development analysis. Stop on a failed check and use fresh output paths.

## Running a new formal benchmark

Use the same compatible source tree, deployment and verified inputs throughout calibration and evaluation. Complete the installation and generation steps above first. This procedure collects new measurements under the approved protocol. Hardware, cache state and timing variation can affect the results.

### 1. Set up authenticated MongoDB

Use a local authenticated MongoDB 9.0.8 Docker container named `seg2102-formal`, with database `seg2102_formal`, endpoint `127.0.0.1:27020` and volume `seg2102-formal-data`. On Windows, use Linux Python within Ubuntu on WSL 2 with Docker integration. The runner uses POSIX interval timers and file locking.

For a fresh approved service, use sections 1–3 of the [MongoDB setup guide](docs/research/M1_SETUP.md) to complete preflight, private configuration, credentials, launch and isolation checks. Then run the bootstrap command below once to create separate administrator, setup and read-only benchmark accounts, and load the verified data.

```sh
.venv/bin/python -B -m optimizer.bootstrap \
  --approved-environment seg2102-formal
.venv/bin/python -B -m optimizer.setup load \
  --approved-environment seg2102-formal --directory data/m1-primary
```

For a newly loaded or existing approved deployment, verify data, indexes, roles and result identities before timing. Record this activity in the cache protocol.

```sh
.venv/bin/python -B -m optimizer.setup verify \
  --approved-environment seg2102-formal --directory data/m1-primary
.venv/bin/python -B -m tests.check_m1_live \
  --approved-environment seg2102-formal
```

### 2. Prepare approved controls

Record the qualified host, resource limits, cache policy, execution order, repetitions, deadlines and percentile method. After approval, copy the complete private M1 configuration to a new file. Keep private files outside Git.

```sh
umask 077
mkdir -p .private/m3
( set -C; cat .private/m1/formal.json > .private/m3/controls.json )
```

Edit the new file using the approved controls. For the reported profile, set `measured_repeats` to `5` and `p95_aggregation` to `"pooled_by_dataset_and_strategy"`. Record the `linear` estimator separately. Check the file and retain its approved SHA-256 independently as `CONTROLS_SHA`.

```sh
.venv/bin/python -B -m optimizer.config .private/m3/controls.json
sha256_file() {
  shasum -a 256 "$1" | cut -d ' ' -f 1
}
sha256_file .private/m3/controls.json
```

### 3. Calibrate and evaluate each dataset

Set `DATASET` to `D01`, `D02`, `D03` or `D04` and run the phases sequentially in the approved order. Set `CONTROLS_SHA` from the retained approval record. Confirm that it matches the local file before each phase.

```sh
.venv/bin/python -B -m optimizer.runner calibrate "$DATASET" \
  --approved-environment seg2102-formal --confirmed-controls "$CONTROLS_SHA"
```

After exit `0`, save the printed run ID as `CAL_ID` and the printed freeze SHA-256 as `FREEZE_SHA`. The run creates `scores.json` and `frozen.json` under `runs/m3/$CAL_ID/`. Check that the freeze file matches the printed digest and record the manifest digest at completion. Keep the console output and digests independently of the run directory.

```sh
sha256_file "runs/m3/$CAL_ID/frozen.json"
sha256_file "runs/m3/$CAL_ID/manifest.json"
```

Use the same dataset with its retained calibration ID and freeze digest. Evaluation verifies the freeze before issuing held-out queries.

```sh
.venv/bin/python -B -m optimizer.runner evaluate "$DATASET" \
  --approved-environment seg2102-formal --confirmed-controls "$CONTROLS_SHA" \
  --calibration-id "$CAL_ID" --freeze-sha256 "$FREEZE_SHA"
```

Save the evaluation run ID as `EVAL_ID` and record its own manifest digest with `sha256_file "runs/m3/$EVAL_ID/manifest.json"` after success. Retain both run directories and their receipts. Preserve failed runs and keep the threshold fixed throughout evaluation. [Runner details](docs/research/M3_RUNNER.md)

### 4. Generate reports and offline sensitivity analysis

Reporting requires the raw run directories and trusted receipts. The public CSVs are sufficient for plotting. Each `--run` takes a run directory, the trusted SHA-256 of that run's manifest, and the trusted freeze SHA-256 of its calibration.

```sh
.venv/bin/python -B -m analysis.report \
  --run "runs/m3/$EVAL_ID" "$EVAL_SHA" "$FREEZE_SHA" \
  --p95-method linear --output formal-primary
```

Set `EVAL_SHA` from the saved evaluation receipt. Repeat `--run` for each dataset in a combined report. For calibration reports, supply the calibration directory and its own manifest and freeze digests. Keep calibration and evaluation in separate reports and use a fresh output name under `runs/m4/`.

To reproduce the offline sensitivity grid, use only the D02 and D04 evaluation directories and add `--offline-grid`. Set the variables for each dataset from its evaluation and calibration receipts.

```sh
.venv/bin/python -B -m analysis.report \
  --run "runs/m3/$EVAL_D02" "$EVAL_SHA_D02" "$FREEZE_D02" \
  --run "runs/m3/$EVAL_D04" "$EVAL_SHA_D04" "$FREEZE_D04" \
  --p95-method linear --offline-grid --output formal-offline-grid
```

The grid compares sample sizes 100, 1,000 and 10,000 across seeds 123, 124 and 125 at the frozen thresholds. [Analysis details](docs/research/M4_ANALYSIS.md)

## Replot the published results

From the root of a scratch copy with the dependencies installed, run the commands below. The scripts read the published CSVs and write PNGs into `report/figures/`. The original Matplotlib version is unavailable, so rendering can vary.

```sh
.venv/bin/python -m pip install matplotlib
.venv/bin/python -B report/scripts/make_figure_01.py
.venv/bin/python -B report/scripts/make_figure_02.py
.venv/bin/python -B report/scripts/make_figure_03.py
.venv/bin/python -B report/scripts/make_figure_04.py
```

## Repository structure

| Path | Contents |
| --- | --- |
| `optimizer/`, `analysis/` | Dataset generation, selector, benchmark runner, metrics and reporting |
| `config/`, `tests/` | Public settings, automated tests and evidence replay checks |
| `evidence/`, `evidence/formal/` | Development validation and published formal results |
| `docs/research/`, `docs/diagrams/`, `docs/screenshots/` | Setup, methods, diagrams and execution evidence |
| `report/` | Plotting and table scripts, published tables and figures |

## Limitations

- The formal study covers static synthetic data, simple numeric range queries, two sizes, two distributions and one sequential client. The stored sample may not always represent the whole dataset accurately. Query characteristics can also affect which execution strategy is faster.
- Sample construction has a separate up-front cost. Online latency includes selection and full cursor consumption. Diagnostic explains describe their own requests. The physical plans for earlier ordinary reads remain unknown.
- Five measured repetitions and a single host limit generalization. The published p95 values can be checked against tables and screenshots. Independent recalculation requires the original per-read logs.
- Alternate sample sizes were evaluated offline. The separate timed sensitivity path has mock-test coverage only.

## Research Attribution

The group directed the research question, methodology and interpretation. The implementation extends the team's feasibility prototype. The literature review informed the forced access-path comparisons, reuse of random samples and end-to-end measurements. Verify specific literature claims and citation details against the original publications. [Methodology and design attribution](docs/research/METHODOLOGY.md)
