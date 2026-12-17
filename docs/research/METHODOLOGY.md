# Research methodology

## Objective and current implementation

Test whether an external scan selector can reduce suboptimal MongoDB scan choices while preserving exact results. This release contains the offline configuration validator, pinned dependencies and tests for settings, target restrictions and error-message redaction. The target version is MongoDB 9.0.8. Future database runs will record the server-reported version and use an isolated authenticated namespace with separate setup and read-only roles.

## Dataset and selection design

The controlled matrix uses 100K and 1M documents with uniform or Zipf-distributed values. Each document has integer fields `_id`, `a` and `b`, with sequential IDs. Field `a` is a permutation in both distributions. Field `b` is a second permutation for uniform data and takes weighted draws with replacement for Zipf data. Retain the default ID index and the two ordinary single-field indexes. Proposed generation settings are seed 43 and Zipf exponent 1.0. Verify deterministic regeneration under the pinned NumPy version and record the generator and artifact hashes.

For a supported half-open numeric range on either field or both, count matching rows in a fixed aligned random sample drawn without replacement. Estimate selectivity as matches divided by sample size. Force forward natural order only above the frozen threshold. Execute the original query over the full collection, delegating unsupported requests to MongoDB unchanged. Joint selectivity describes output volume. The marginal range on a single-field index can determine how many keys and documents must be examined.

## Evaluation design

Use 18 distinct calibration cases and 12 held-out cases per dataset. Compare native execution, a forced collection scan, applicable forced indexes and the actual selector. Calibrate per dataset using the grid 0.10 through 1.00 in increments of 0.10. Estimate relative end-to-end latency using median selector overhead plus the median latency of the selected baseline, divided by native median latency. Prefer the larger threshold on an exact tie. Freeze calibration inputs and decisions before evaluation. Treat the offline scores as predictions and report actual held-out latency separately. Include the feasibility threshold of 0.30 as a predeclared transfer comparison where it differs.

Measure consistent full cursor consumption and record end-to-end, query-only and selection overhead separately. Validate exact result identity with count and a deterministic SHA-256 of sorted IDs, with hashing outside timing. Record errors, timeouts, raw measurements and separate explain diagnostics. The draft retains the plan cache across cases and phases and uses ordinary warm data-cache operation without explicit flushes. Record the two policies separately. Repeat count and p95 reporting require confirmation before formal timing. Report scalability across the required dataset sizes, with limitations from client memory, cache reuse and static sample staleness.

## Attribution and evidence

The design draws on workbook reviews of Tao et al. (#2) for forced-scan comparisons, Mahin et al. (#4) for stored sampling, Zhang et al. (#10) and Kumar et al. (#14) for lightweight access-path choice, Ivanov (#11) for diagnostics, and Silva and Andrade (#16) for empirical crossover motivation. Lehmann et al. (#17) and Taipalus (#20) inform end-to-end timing and reproducible disclosure. Verify original publications before citing specific findings.

A historical feasibility run used a separate seed-42 100K uniform dataset and five measured repetitions. The recorded mean relative end-to-end reduction across 12 held-out cases was 16.00%, with exact result identity across 560 measured calibration and evaluation executions combined. One held-out case slowed by 5.31%. The archived snapshot is retained locally. These figures are preliminary and describe only that run. The public validation record covers the offline foundation and can be reproduced using the repository files and commands in the [README](../../README.md).
