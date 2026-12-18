# SEG2102 Research Project · MongoDB Scan Selection

## Project Overview

An index can help MongoDB find a small result quickly. When a query matches a large share of a collection, reading many index entries and fetching the corresponding documents can take longer than scanning the collection directly.

This project evaluates whether a lightweight client-side policy can make better scan choices while preserving exact query results. The study varies dataset size, data distribution and query selectivity. It compares the policy with native MongoDB execution and forced access paths, measures the cost of making the decision and records cases where the policy slows execution. Its primary scope is range queries on static synthetic data in MongoDB 9.0.8.

## Proposed Optimization Algorithm

Draw a random sample of **1,000 complete documents without replacement** and reuse it across queries. For a supported range predicate, estimate selectivity as the fraction of sampled documents that satisfy every condition. Calibrate a separate threshold for each dataset using only calibration cases and freeze it before evaluation.

If the estimate **strictly exceeds** the threshold, request a forward collection scan with `{"$natural": 1}`. At or below the threshold, delegate to MongoDB. Unsupported predicates and requests with caller-supplied options also delegate, preserving their original arguments.

The selector runs in the client and leaves the MongoDB engine unchanged. The sample determines the access path. MongoDB always executes the original filter against the full collection. Validation checks exact result membership using counts and SHA-256 digests of sorted document IDs. [Research methodology](docs/research/METHODOLOGY.md) · [System architecture](docs/diagrams/architecture.mmd)

## Experimental Design

| Dataset | Documents | Distribution of field `b` |
|---|---:|---|
| D01 | 100,000 | Uniform |
| D02 | 1,000,000 | Uniform |
| D03 | 100,000 | Zipf-skewed |
| D04 | 1,000,000 | Zipf-skewed |

All datasets use integer fields `_id`, `a` and `b`, with the default ID index and ascending single-field indexes `a_1` and `b_1`. Generation uses seed **43**. Field `a` is a uniform permutation in all four datasets. Field `b` is a second permutation in D01 and D02 and uses Zipf draws with exponent 1.0 in D03 and D04. The stored sample uses seed **123**.

Each dataset has **18 calibration queries** and **12 disjoint held-out evaluation queries**. Calibration scores thresholds from 0.10 through 1.00 in increments of 0.10 using measured baseline latencies and selector cost. The frozen policy is evaluated on held-out queries alongside native execution, forced natural scans, applicable index scans and the preliminary feasibility threshold of 0.30. If the calibrated threshold is also 0.30, both policy labels share the same observations.

For D02 and D04, the offline sensitivity design varies sample size over 100, 1,000 and 10,000 and sample seed over 123, 124 and 125 while holding the threshold fixed. Timing sensitivity is a separate experiment. The dataset, workload and calibration design is fixed. Operational settings for formal timing still require confirmation. [Research process](docs/diagrams/process.mmd) · [Measurement and analysis definitions](docs/research/M4_ANALYSIS.md)

## Implementation Milestones

| Milestone | Description | Status |
|---|---|---|
| M0 | Research foundation and environment configuration | Completed |
| M1 | Dataset generation and workload validation | Completed |
| M2 | Stored-sample selectivity estimation and scan selection | Completed |
| M3 | Offline threshold calibration and benchmark framework | Completed |
| M4 | Experimental metrics and automated analysis | Completed |
| M5 | End-to-end integration and reproducibility | Completed |

All six milestones received independent scientific and technical approval.

## Preliminary Findings and Implementation Validation

| Evidence scope | Verified observations |
|---|---|
| Historical gap test | Forced collection scans had lower median **server diagnostic execution times** than default execution in **9 of 18** cases on a 100,000-document uniform dataset. |
| Preliminary feasibility | On a separate seed-42 uniform 100,000-document dataset, the equal-query mean end-to-end latency reduction versus native was **15.9963%** across 12 held-out cases. **All 560 measured result identities matched** across calibration and evaluation. E10 was **5.31% slower** with the proposed policy. [Methodology summary](docs/research/METHODOLOGY.md#47-summary) |
| Implementation correctness | Two deterministic generations matched all **21** artifact hashes across four datasets totaling **2.2 million documents** per generation. All **120** dataset-qualified query workloads matched independent ground truth, and all 120 returned the expected result identities in each authenticated validation pass. Stored-sample and selector validation also passed. [Offline data](evidence/M1_OFFLINE.json) · [Live correctness](evidence/M1_LIVE.json) · [Selector validation](evidence/M2_VALIDATION.json) |
| Development integration | The M5 rehearsal verified **280 full-document reads**, including warm-ups, and **140 diagnostic plans** across fresh uniform and Zipf 100,000-document fixtures. A clean copy containing only public release files passed **64 unit tests** and reproduced the published M2–M4 evidence. [Integration evidence](evidence/M5_VALIDATION.json) · [Benchmark development](evidence/M3_VALIDATION.json) · [Analysis replay](evidence/M4_VALIDATION.json) |

The historical and feasibility results describe their own workloads and measurement procedures. The seed-43 validation establishes correctness and reproducibility. Performance across the four primary datasets remains to be measured in the formal benchmark.

## Formal Benchmark Environment

Development validation used **macOS arm64**, Python **3.14.7**, pinned dependencies and authenticated MongoDB **9.0.8** in Docker. The development MongoDB container used **2 CPUs and 4 GiB RAM**. On a Windows laptop, the recommended starting point is **Ubuntu under WSL 2 with Docker Desktop WSL integration**. Compatibility on the intended benchmark laptop remains unverified.

Run formal calibration and comparative benchmarks on the **same qualified host**, using a local deployment and agreed controls. Record the actual hardware and OS, MongoDB build and resource limits, plan-cache and data-cache policies, workload order, warm-ups, measured repetitions, p95 method and timeout settings before timing. These formal settings await confirmation. [Setup and calibration controls](docs/research/M3_RUNNER.md)

## Formal Experimental Results

Formal benchmarking across D01–D04 remains pending. Update this section after experimental evaluation with the calibrated thresholds, paired native and policy latencies, strategy-selection accuracy, performance impact ratios, size and distribution comparisons, transferability, sample sensitivity and observed regressions. Detailed results can be linked here once available.

## Repository Structure

```text
optimizer/       Data generation, workload validation, scan selection and benchmarking
analysis/        Evidence validation, metrics, reporting and sensitivity analysis
config/          Public experiment configuration
tests/           Regression tests and reproduction checks
evidence/        Sanitized validation records
docs/
  research/      Methodology and reproducible setup, execution and analysis guides
  diagrams/      Editable Mermaid research process and system architecture diagrams
requirements.txt Pinned Python dependencies
README.md        Project overview and reproduction instructions
```

## Environment Setup

Use **Python 3.14.7** in a fresh virtual environment. The dependency pins are **NumPy 2.5.5**, **PyMongo 4.20.2** and **dnspython 2.9.2**. The public configuration leaves the database and port unset. Live setup creates local settings and separate administrator, setup and read-only credentials. Keep authentication data out of source and published evidence.

The live runner requires a POSIX main-thread interval timer and file locking. On Windows, use Linux Python inside Ubuntu on WSL 2 and qualify the pinned environment before timing. Native Windows Python lacks the required Unix timer and locking interfaces. Offline reproduction requires no MongoDB service. Live validation requires an explicitly authorized, isolated Docker deployment with MongoDB 9.0.8. [Public setup guide](docs/research/M1_SETUP.md)

## Reproduction Instructions

Run commands from the repository root and check each exit status before continuing. Keep failed attempts for diagnosis. Use fresh generation and report paths to preserve previous outputs.

### 1. Install and validate the offline environment

```sh
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -B -m optimizer.config config/formal.json
.venv/bin/python -B -m unittest discover -s tests -v
```

Ensure `python3 --version` reports 3.14.7 before creating the environment.

### 2. Generate and verify the datasets

```sh
.venv/bin/python -B -m optimizer.datasets generate data/m1-primary
.venv/bin/python -B -m optimizer.datasets generate data/m1-replay
.venv/bin/python -B -m optimizer.datasets verify data/m1-primary
.venv/bin/python -B tests/check_m1.py data/m1-primary data/m1-replay data/m1-validation.json
cmp data/m1-validation.json evidence/M1_OFFLINE.json
```

The independent check reconstructs all query results and verifies the two generated inventories. Investigate any mismatch before live setup. Generator source or runtime changes can affect manifest hashes.

### 3. Set up and verify authenticated MongoDB

Follow the [authenticated setup guide](docs/research/M1_SETUP.md) for the approved isolated deployment. It covers version and namespace checks, account provisioning, role denial, collection and index verification, and exact-result validation. Use explicit approval before provisioning or loading. Leave existing and unrelated services and data intact. Review any failed attempt before retrying.

### 4. Verify the stored sample and selector

```sh
.venv/bin/python -B tests/check_m2.py
```

For an approved live correctness run on the verified development instance with a scoped reader and the primary inputs, use the calibration-only check below. Inspect the generated validation record. A fresh collection UUID is expected on a separate deployment. Compare the ordered sample IDs, row hashes and result identities on matching data.

```sh
.venv/bin/python -B -m tests.check_m2_live --approved-environment seg2102-formal
```

### 5. Reproduce the calibration and execution evidence

```sh
.venv/bin/python -B tests/check_m3.py
```

The [runner guide](docs/research/M3_RUNNER.md) gives the commands for development timeout probes, smoke calibration and replay. Formal calibration and held-out evaluation require separate authorization and confirmed controls. Keep the formal freeze digest independently and use the matching calibration run, data, sample and environment. Development freezes support calibration-case replay only.

### 6. Reproduce the analysis and reports

Choose an unused output name. This offline command regenerates the archived development CSV, JSON and Markdown outputs from public evidence.

```sh
.venv/bin/python -B -m tests.check_m4 --output public-replay
```

See the [analysis guide](docs/research/M4_ANALYSIS.md) for validating new runs against retained digests, analyzing complete results and inspecting failures.

### 7. Rehearse integration on isolated fixtures

The [integration guide](docs/research/M5_INTEGRATION.md) documents an optional, separately authorized rehearsal on fresh uniform and Zipf fixtures, with development calibration, protected replay and metric reports. It uses a separate service and scoped accounts. The harness also reads Docker resource metadata from the primary container. Keep both definitions available and run the checks sequentially. The rehearsal leaves the formal datasets intact and its development freeze cannot authorize formal evaluation.

## Research Limitations

- **Estimation and scan costs.** A finite sample can misclassify queries near the threshold and can become stale after writes. Similar joint selectivities can have different single-index marginal costs. The threshold and candidate set limit which access paths can be chosen.
- **Scope and overhead.** The policy applies to supported numeric range filters. Verification and sample creation have up-front costs, and online estimation adds per-query work. Findings from synthetic static data have limited applicability to production workloads.
- **Measurement and portability.** Hardware, OS, cache state and execution order affect timings and may change the calibrated threshold. Diagnostic explains describe their own requests. The physical plan of a previously timed native request cannot be inferred from them. Single-repetition smoke results support integration checks.
- **Sensitivity.** Offline sensitivity analysis is implemented. The timed sensitivity path has mock-test coverage only.

## Research Status and Conclusion

The research implementation, exact-result validation, preliminary feasibility testing and development integration are complete. Formal performance evaluation and the final research conclusions depend on the approved held-out comparisons, including negative results.

## Research Attribution

The group directed the research question, methodology and interpretation. The implementation extends the team's feasibility prototype. The team's literature review informed the use of forced access-path comparisons, reusable samples and end-to-end measurements. Specific literature claims and citation details require verification against the original publications. [Methodology and design attribution](docs/research/METHODOLOGY.md)
