# Research methodology

## Objective and current implementation

Test whether an external scan selector can reduce suboptimal MongoDB scan choices while preserving exact results. M1 generated and validated four datasets and 120 query cases, then verified their exact results on an isolated, authenticated MongoDB 9.0.8 development instance. The setup writer and experiment reader use separate database-scoped roles. This milestone establishes dataset integrity and query correctness. Optimizer performance remains unmeasured.

## Dataset and selection design

The controlled matrix uses 100K and 1M documents with uniform or Zipf-distributed values. Each document has integer fields `_id`, `a` and `b`, with sequential IDs. Field `a` is a permutation in both distributions. Field `b` is a second permutation for uniform data and takes weighted draws with replacement for Zipf data. Retain the default ID index and the two ordinary single-field indexes. M1 uses seed 43 and Zipf exponent 1.0 with NumPy 2.5.5. Verify deterministic regeneration under the pinned NumPy version and record the generator and artifact hashes.

The planned selector uses the following rule. For a supported half-open numeric range on either field or both, count matching rows in a fixed aligned random sample drawn without replacement. Estimate selectivity as matches divided by sample size. Force forward natural order only above the frozen threshold. Execute the original query over the full collection, delegating unsupported requests to MongoDB unchanged. Joint selectivity describes output volume. The marginal range on a single-field index can determine how many keys and documents must be examined.

## M1 offline generation and validation

For each dataset restart NumPy's default generator with seed 43. Draw a permutation for field `a`, then either a second permutation or an aligned vector of draws weighted by the reciprocal of the one-based rank. The paired uniform and skewed datasets at each size share exactly the same `a`. Verify sequential IDs and full typed JSONL contents against the generated fields, compare all artifact hashes across two runs and retain per-field distribution diagnostics. For these four fixed inputs the Zipf checks require repeated values, mode zero and over half of all rows in the lowest tenth of the value domain. These are implementation checks for the approved inputs.

| Dataset | Documents | Distinct values of `b` | Most frequent value count | Rows with `b` in the lowest tenth of its domain |
|---|---:|---:|---:|---:|
| D01 uniform | 100,000 | 100,000 | 1 | 10,000 |
| D02 uniform | 1,000,000 | 1,000,000 | 1 | 100,000 |
| D03 Zipf | 100,000 | 24,317 | 8,256 | 81,198 |
| D04 Zipf | 1,000,000 | 217,082 | 69,660 | 840,042 |

In both Zipf datasets the most frequent value is zero.

The percentile cut for an interior percentile p is one plus the value at one-based rank ceil(p × N / 100). The endpoint cuts are 0 and N. Convert each interval to a half-open numeric range. The one-past-rank upper cut includes all rows tied at the upper rank value. The one-past-rank lower cut excludes all rows tied at the lower rank value. The endpoint cuts allow the full integer domain. Ties can shift the realized interval fraction in either direction. Use the actual marginal and joint fractions for analysis. Calibration uses 10, 20, 35, 50, 70 and 90 percent upper endpoints on each single field and both together. The twelve held-out intervals are explicit in [the workload definitions](../../optimizer/workloads.py). Stop on collapsed intervals, duplicate predicates within a dataset or empty results.

Scalar comparisons compute each predicate's exact marginal and joint fractions from aligned rows. Encode matching IDs in ascending numeric order as ASCII decimal values with one LF after every ID and hash with SHA-256. A separate checker reads the JSONL and cross-checks the recorded counts, fractions and hashes using vector masks. Zipf ties can change the realized fractions. For example, the 10th-percentile upper cut on `b` matched 12.401% of D03 and 10.4524% of D04. All 21 generated artifacts matched across the two pinned-environment runs. See [offline evidence](../../evidence/M1_OFFLINE.json).

## M1 live validation

The first grant failed during account creation. After controlled recovery the verified permanent administrator had only database-scoped user administration. The temporary administrator was removed and its fresh login was rejected. Each permanent identity was authenticated again. The application checks its expected container, volume, loopback binding, version and roles before use.

The first pass compared the generated inputs with the pinned source and inserted the corresponding aligned values. Each pass streamed every full document in ID order for typed equality and checked the exact index definitions. For each of the 72 calibration and 48 held-out filters, the validation query projected IDs and compared the count and canonical digest with scalar truth. All 120 matched on every pass. The repeat load and explicit verification retained the same collection UUIDs. UUIDs in the shared evidence are hashed for comparison.

A separate reader check used one known full-document point query per collection with four access strategies. All 16 returned the expected document. Each corresponding diagnostic explain succeeded. All four safe reader update probes were denied. The same development host and cache state can affect later runs. These checks provide no latency measurements. [Live evidence](../../evidence/M1_LIVE.json)

## Evaluation design

Use 18 distinct calibration cases and 12 held-out cases per dataset. Keep calibration and held-out cases in separate files, with distinct filters within each dataset. Reserve held-out measurements for evaluation after calibration is frozen. Compare native execution, a forced collection scan, applicable forced indexes and the actual selector. Calibrate per dataset using the grid 0.10 through 1.00 in increments of 0.10. Estimate relative end-to-end latency using median selector overhead plus the median latency of the selected baseline, divided by native median latency. Prefer the larger threshold on an exact tie. Freeze calibration inputs and decisions before evaluation. Treat the offline scores as predictions and report actual held-out latency separately. Include the feasibility threshold of 0.30 as a predeclared transfer comparison where it differs.

Measure consistent full cursor consumption and record end-to-end, query-only and selection overhead separately. Validate exact result identity with count and a deterministic SHA-256 of sorted IDs, with hashing outside timing. Record errors, timeouts, raw measurements and separate explain diagnostics. The draft retains the plan cache across cases and phases and uses ordinary warm data-cache operation without explicit flushes. Record the two policies separately. Repeat count and p95 reporting require confirmation before formal timing. Report scalability across the required dataset sizes, with limitations from client memory, cache reuse and static sample staleness.

## Attribution and evidence

The design draws on workbook reviews of Tao et al. (#2) for forced-scan comparisons, Mahin et al. (#4) for stored sampling, Zhang et al. (#10) and Kumar et al. (#14) for lightweight access-path choice, Ivanov (#11) for diagnostics, and Silva and Andrade (#16) for empirical crossover motivation. Lehmann et al. (#17) and Taipalus (#20) inform end-to-end timing and reproducible disclosure. Verify original publications before citing specific findings.

A historical feasibility run used a separate seed-42 100K uniform dataset and five measured repetitions. The recorded mean relative end-to-end reduction across 12 held-out cases was 16.00%, with exact result identity across 560 measured calibration and evaluation executions combined. One held-out case slowed by 5.31%. The archived snapshot is retained locally. These figures are preliminary and describe only that run. The public validation record covers the offline foundation and can be reproduced using the repository files and commands in the [README](../../README.md).
