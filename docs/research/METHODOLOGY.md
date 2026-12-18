# Research methodology

## Objective and current implementation

Test whether an external scan selector can reduce suboptimal MongoDB scan choices while preserving exact results. M1 generated and validated four datasets and 120 query cases, then verified their exact results on an isolated, authenticated MongoDB 9.0.8 development instance. The setup writer and experiment reader use separate database-scoped roles. This milestone establishes dataset integrity and query correctness. Optimizer performance remains unmeasured.

## Dataset and selection design

The controlled matrix uses 100K and 1M documents with uniform or Zipf-distributed values. Each document has integer fields `_id`, `a` and `b`, with sequential IDs. Field `a` is a permutation in both distributions. Field `b` is a second permutation for uniform data and takes weighted draws with replacement for Zipf data. Retain the default ID index and the two ordinary single-field indexes. M1 uses seed 43 and Zipf exponent 1.0 with NumPy 2.5.5. Verify deterministic regeneration under the pinned NumPy version and record the generator and artifact hashes.

The implemented selector uses the following rule. For a supported half-open numeric range on either field or both, count matching rows in a fixed aligned random sample drawn without replacement. Estimate selectivity as matches divided by sample size. Force forward natural order only above the supplied threshold. Execute the original query over the full collection, delegating unsupported requests to MongoDB unchanged. Joint selectivity describes output volume. The marginal range on a single-field index can determine how many keys and documents must be examined.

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

## M2 stored sample and scan selection

### From verified rows to a decision

1. [`prepare_sample`](../../optimizer/sample_source.py) checks the accepted M1 manifest hash and regenerates the two columns. It compares every typed JSONL row and its file digest, verifies the live indexes and streams all documents by ascending ID for exact typed equality. It checks the collection UUID before and after that pass. The binding combines the dataset ID, population, manifest digest, database and collection name, and SHA-256 of the lowercase hexadecimal UUID in ASCII. Retain the same collection handle for execution.
2. [`Sample`](../../optimizer/selector.py) restarts NumPy’s default generator with sample seed 123. It draws 1,000 distinct positions uniformly without replacement from 0 through N−1. IDs are sequential, so a single position identifies the entire row. Gather both fields at those positions, preserving the draw order in three immutable little-endian int32 arrays. The arrays include every field in the M1 schema. Record ordered IDs and SHA-256 over ASCII `_id,a,b` decimal triples, comma-separated with LF after each row and no header. Equal-sized datasets share positions and field a by design. Distinct dataset bindings and row hashes distinguish them.
3. `choose_hint(sample, query, threshold, options)` accepts plain dictionaries of the form `{"a": {"$gte": L, "$lt": U}}`, the analogous b range or both keys together. Bounds are signed BSON-range Python integers or finite floats. For each sampled row i, let Iᵢ equal one when every supplied range contains its field value, and zero otherwise. Intersect the range masks by position. The estimated fraction is **ŝ = m/n**, where **m = Σ Iᵢ** and n is sample size. This preserves correlations and repeated values. No marginal independence assumption, full-data truth or database call enters selection.
4. `cursor, decision = sample.find(query, threshold, options=options)` applies `{"$natural": 1}` only if **ŝ > τ**. A tie or smaller estimate delegates without a hint. The threshold is a required number in [0, 1]. Consume the returned cursor to obtain the original filter’s full-collection results. A decision records action, matches and estimate. Unsupported shapes or any nonempty caller options go directly to `find` with null matches and estimate. Native delegation preserves a caller hint. Supply all query options up front, including sort, limit, skip and projection. Adding options to a returned cursor bypasses eligibility checking. Unsorted result order can vary with the access path.

The managed query controls are batch size 1,000 and server maxTimeMS 30,000. Pass caller controls inside `options` for unchanged fallback. For a shape-only fallback the validation harness sets the same limits on the returned cursor as on the reference. M1 supplies the socket timeout. M3 adds an overall client deadline and explicit server-timeout tests in the runner. A read role does not secure local artifacts.

### Initialization and limits

Verification includes regeneration, source parsing, live reads in indexed ID order and index and identity checks. It visits N rows and uses O(N) client working storage for reconstructed columns. Server index work and I/O are additional. The separate monotonic sample timer covers input checks, NumPy choice, uniqueness, gathering, array construction and hashing from verified columns. Gathering and hashing take O(n) work for this fixed schema. NumPy’s sampling workspace depends on its implementation and sampling fraction. Online selection uses O(kn) work for k ≤ 2 predicates and O(n) temporary storage. Reuse the stored sample until the dataset changes. Later writes can make it stale even with unchanged UUID. Reverify and rebuild after any change.

| Dataset | Verification (ms) | Sample initialization (ms) | Array payload (bytes) | Distinct sampled b |
|---|---:|---:|---:|---:|
| D01 | 289.209 | 4.569 | 12,000 | 1,000 |
| D02 | 3,270.207 | 0.736 | 12,000 | 1,000 |
| D03 | 277.089 | 0.562 | 12,000 | 616 |
| D04 | 3,524.097 | 1.416 | 12,000 | 694 |

These are single initialization observations in dataset order, with no warm-up correction. Payload is the sum of three array byte counts, excluding Python objects, transient masks and process memory. Initialization is paid once per sample. For Q requests sharing a sample, the construction contribution per request is initialization time divided by Q. Report verification separately. Sizes 100 and 10,000 have offline construction tests only.

### Development correctness

[Live validation](../../tests/check_m2_live.py) used the scoped reader on MongoDB 9.0.8. All four sample replays matched. Scalar sample counts agreed with vector masks for all 72 calibration filters. At the development-only threshold 0.30, 40 estimates selected natural and 32 delegated. The live subset was fixed in the checker. Per dataset C01 and C12 delegated, while C08 and C15 requested forward natural. A C13 filter wrapped in `$and` exercised shape fallback. A second C13 request retained the caller’s a_1 hint, sort, projection, skip and limit. Compare its five projected rows in order against the positions of a values 2 through 6 in the permutation.

All 24 pairs of ordinary reads agreed with each other and independent truth by count and canonical sorted-ID hash. The 16 supported pairs and four shape fallbacks consumed full documents. Only the four caller-option pairs used projection. The command listener recorded the requested hints and filters. A command alone cannot establish the physical plan chosen for native execution. [Offline replay](../../tests/check_m2.py) reconstructs calibration cuts, checks the recorded M1 UUID digests and regenerates sample and result identities independently of the selector. See the [M2 evidence](../../evidence/M2_VALIDATION.json).

The sample introduces estimation error near any threshold. Conjunctions with similar joint fractions may have different single-index marginal costs, document fetches and cache effects. The rule models none of these separately. Development reads may warm both data and plan caches. No cache flush, threshold fitting, held-out selector execution or query latency comparison took place in M2.

### Research contribution

The team adapted its own feasibility implementation. Workbook review #4 motivated reusable random samples, #10 motivated a lightweight rule with accountable overhead, and #14 motivated choosing an access path from estimated query characteristics. The team independently implemented the aligned range count, fixed pre-execution decision and exact identity checks for this MongoDB design. The method does not implement distinct-cardinality estimation, learned or adaptive joins, vector search or mid-query switching. These are design links from secondary reviews. Verify specific paper claims against the originals before assessed citation. No performance or novelty claim follows from correctness.

## Evaluation design

Use 18 distinct calibration cases and 12 held-out cases per dataset. Keep calibration and held-out cases in separate files, with distinct filters within each dataset. Reserve held-out measurements for evaluation after calibration is frozen. Compare native execution, a forced collection scan, applicable forced indexes and the actual selector. Calibrate per dataset using the grid 0.10 through 1.00 in increments of 0.10. Estimate relative end-to-end latency using median selector overhead plus the median latency of the selected baseline, divided by native median latency. Prefer the larger threshold on an exact tie. Freeze calibration inputs and decisions before evaluation. Treat the offline scores as predictions and report actual held-out latency separately. Include the feasibility threshold of 0.30 as a predeclared transfer comparison where it differs.

Measure consistent full cursor consumption and record end-to-end, query-only and selection overhead separately. Validate exact result identity with count and a deterministic SHA-256 of sorted IDs, with hashing outside timing. Record errors, timeouts, raw measurements and separate explain diagnostics. The draft retains the plan cache across cases and phases and uses ordinary warm data-cache operation without explicit flushes. Record the two policies separately. Repeat count and p95 reporting require confirmation before formal timing. Report scalability across the required dataset sizes, with limitations from client memory, cache reuse and static sample staleness.

## Attribution and evidence

The design draws on workbook reviews of Tao et al. (#2) for forced-scan comparisons, Mahin et al. (#4) for stored sampling, Zhang et al. (#10) and Kumar et al. (#14) for lightweight access-path choice, Ivanov (#11) for diagnostics, and Silva and Andrade (#16) for empirical crossover motivation. Lehmann et al. (#17) and Taipalus (#20) inform end-to-end timing and reproducible disclosure. Verify original publications before citing specific findings.

A historical feasibility run used a separate seed-42 100K uniform dataset and five measured repetitions. The recorded mean relative end-to-end reduction across 12 held-out cases was 16.00%, with exact result identity across 560 measured calibration and evaluation executions combined. One held-out case slowed by 5.31%. The archived snapshot is retained locally. These figures are preliminary and describe only that run. The public validation record covers the offline foundation and can be reproduced using the repository files and commands in the [README](../../README.md).

## M3 offline calibration and execution

The [runner guide](M3_RUNNER.md) describes the implemented phase controls, timing boundaries, inputs and outputs. For a dataset, let Nᵢ and Sᵢ be the medians of fully consumed native and forced natural cursor times for calibration case i. Let Hᵢ(t) be the median local selector time at threshold t, including eligibility, sample estimation and the decision. Use measured repetitions only. For t in 0.10, 0.20, …, 1.00, set Bᵢ(t) to Sᵢ when mᵢ/n > t and Nᵢ otherwise. Compute

```text
predicted_ratio(t) = (1/18) × Σᵢ (Hᵢ(t) + Bᵢ(t)) / Nᵢ
```

Minimize this equal-case mean using exact rational arithmetic. An exact tie selects the larger threshold. The forced index runs provide comparisons for later analysis. The binary rule can choose only natural or delegation. Using ten local overhead measurements per case per repetition avoids repeating the entire database workload for each candidate. The sum of medians is a prediction. A measured policy call selects its strategy online and includes the entire cursor read in the same end-to-end interval.

The team adapted the scheduling, client timer and scoring logic from its feasibility work. Workbook reviews #2 and #11 motivate the controlled candidate set and separate diagnostics. Reviews #4, #10 and #14 inform stored sampling, overhead and access-path choice. Review #16 motivates testing empirical crossover, while #17 and #20 inform end-to-end measurement and reproducibility. The scoring and freeze procedure is the team's implementation. Verify original publications before making specific literature claims.

### Development observations

The [development evidence](../../evidence/M3_VALIDATION.json) covers MongoDB 9.0.8 on the existing reader-only connection. D01 produced 120 correct baseline reads and 360 local selector observations with one warm-up and one measured observation per combination. The smoke run chose 0.50. Scores at 0.40 and 0.50 differed by less than one millionth in mean ratio. With a single measured observation, small variations in overhead can determine the winner. The D01 C01/C15 replay verified 22 further read identities including both actual policies. Both policies delegated on C01 and requested natural on C15. Separate diagnostics returned matching counts for all 71 case-strategy pairs across the two phases.

On D02 C16 a 1 ms server limit produced code 50. A 50 ms client deadline interrupted another call, with about 58.9 ms elapsed including exception handling. A subsequent complete 900,000-document read matched ground truth. The client process peak reached 369.55 MiB at materialization and 379.56 MiB after hashing. These are process high-water marks, including prior activity. Both D02 C01 fallback probes returned the expected 100,000 identities.

Development verification, timeout probes, warm-ups and explains may warm both caches. The single-repetition scores and calibration-only replay serve framework validation. Formal per-dataset thresholds, held-out latency, strategy comparisons and sensitivity results remain open.
