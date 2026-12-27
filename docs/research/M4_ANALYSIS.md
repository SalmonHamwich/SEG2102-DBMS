# M4 experimental analysis

The stored-sample policy delegates to native execution unless the estimated fraction strictly exceeds the frozen threshold. M4 analyzes saved observations offline. The only live entry point added in this milestone is the gated sensitivity runner for future authorized use. [M3 measurement protocol](M3_RUNNER.md) · [Sanitized development extract](../../evidence/M4_VALIDATION.json)

## Reproduce the development reports

Run from the repository root with the [pinned environment](../../README.md). Use a fresh output name for each command. Output directories under `runs/m4/` are exclusive. A complete report has a final manifest. The first two commands work with the public repository alone.

```sh
.venv/bin/python -B -m unittest discover -s tests -v
.venv/bin/python -B -m tests.check_m4 --output public-replay
```

The public checker replays the M3 read and overhead digests, schedule, diagnostic summaries and calibration scores. It rebuilds the M4 report from the sanitized M1–M3 observations and checks its bytes against the M4 extract. Omit the output argument to verify in a temporary directory. Full original explain responses and the run store are local.

On the original development host, use the recorded M3 probe, smoke and replay directories to validate the raw evidence and produce the same report.

```sh
.venv/bin/python -B -m analysis.report --development --offline-grid --output development-replay
```

The development option refers specifically to the three manifest hashes recorded in M3_VALIDATION.json. The development grid uses D02 and D04 C01–C18, the declared three sizes and seeds, and 0.30 solely as a development reference. P95 is omitted by default. For a calculation check, both `--p95-method linear` and `--development-p95-scope per_case` can be supplied. With one measured observation the percentile equals that one value.

## Formal analysis and offline sensitivity

Formal analysis is complete for D01–D04, including the offline sensitivity grid for D02 and D04. [Formal results](../../evidence/formal/primary/summary.md) · [Offline sensitivity results](../../evidence/formal/offline-grid/offline_samples.csv)

Member C must confirm the measurement and analysis protocol before use. Retain the original M3 run store and record the manifest digest independently at completion, alongside the primary freeze digest. The following template uses shell variables for an existing successful run, its trusted manifest digest, the separately retained calibration digest and the agreed percentile method.

```sh
.venv/bin/python -B -m analysis.report \
  --run "$RUN_DIRECTORY" "$MANIFEST_SHA256" "$FREEZE_SHA256" \
  --p95-method "$P95_METHOD" --output reviewed-run
```

Repeat the three-value `--run` argument for compatible datasets of one phase. Each dataset and sample size has its own denominator. Compare uniform and Zipf at the same size, or 100K and 1M at the same distribution, using the dataset rows. Preserve pairing by dataset and case. Compare alternative timed sizes only within a shared primary freeze and primary evaluation. Config, source, environment and controls digest must match across submitted runs. Use the exact recorded code and pinned runtime for replay. Keep primary calibration directories next to their evaluations under `runs/m3/`. A formal calibration report uses its own freeze digest. Add `--offline-grid` to validated D02/D04 primary evaluation reports for estimation sensitivity on the same E cases at their frozen thresholds.

For an incomplete or failed run, use a separate diagnostic command.

```sh
.venv/bin/python -B -m analysis.report --diagnose "$RUN_DIRECTORY" --output incomplete-review
```

This counts recorded statuses, timeouts, malformed rows and missing scheduled positions. A missing schedule leaves the expected and missing counts unknown. Manifest-level timeout flags and row timeouts may describe the same event. Count them separately. Partial diagnostics carry no performance statistics. Investigate raw errors locally by run ID. Retain failed attempts, outliers and adverse findings. Use the frozen protocol for any approved repeat.

## Evidence checks and scope

[Validation](../../analysis/evidence.py) checks the supplied manifest digest, run ID, successful exit, phase, mode, code, config and file inventory. It reconstructs approved percentile filters from aligned fields, matches M1 hashes and independent scalar truth, and replays sampled positions and row digests. It verifies the primary freeze, complete C schedule and rescore, sample binding, workload, expected repetitions and order, successful identity checks, positive durations and timing sums. It checks each recorded diagnostic against the corresponding explain request, stages, work counters and returned count. Digests depend on a trusted original. Offline replay cannot establish a past server observation independently.

Warm-ups receive identity checks but contribute zero statistical weight. The unit of comparison is a dataset-qualified query under one phase and sample. The applicable measured baselines are native, forward natural, and a_1 or b_1 when the filter references that field. Native denotes delegation. The choice and intended hint describe the requested strategy. Separate executionStats explains can show an index or a scan for that diagnostic request. Cached physical plans during ordinary reads remain unknown.

## Metric definitions

[Metrics implementation](../../analysis/metrics.py) · [Report generation](../../analysis/report.py)

- **Times.** Input durations are integer ns. Divide by 1,000,000 for ms. Per case and strategy report the median end-to-end time T, median query time Q and median online selection time H. M3 records combined estimation and decision overhead. Baselines record H = 0. On each call total = query + selection. Medians of these components need not add to the median total. Verification, initialization, hashing, logging and diagnostics lie outside T.
- **Percentiles.** Use NumPy percentile at 95 on measured total durations. The formal config sets the population. Per-case groups use a single query and strategy. Pooled groups use all observations for that dataset and strategy, giving one vote to each observation. The explicit method is one of linear, inverted_cdf (empirical inverse CDF), nearest, higher, lower or midpoint. No pooling of per-case percentiles. Record population, method, interpolation and weighting before timing. With few repeats, interpret the upper tail descriptively.
- **Variability.** Report total min, max and inclusive linear IQR (75th minus 25th percentile), plus query IQR. The provisional instability flag requires IQR above both 20% of the corresponding median and 2 ms. Flag a case-strategy pair if either series qualifies. A singleton yields missing IQR and instability, with zero assessed pairs.
- **Performance.** For native median N and strategy median T on the same case, ratio = T/N, reduction = 100(1 − T/N) percent and speedup = N/T. Equal-case reduction is 100(1 − mean of the case ratios). The dataset summary gives the median and mean of case medians with one vote per case. The pooled median uses every measured call for that strategy. These differ even for a balanced schedule. A ratio of overall medians would weight cases differently. Restrict each strategy to its applicable cases and report n_cases and measured counts. Worst ratio is max(T/N), worst slowdown percent is max(0, 100(worst ratio − 1)). A serious regression requires both T > 1.2N and T − N > 2 ms. Retain all slower case IDs and exact serious counts. Comparisons use the half-ns precision of integer-duration medians.
- **Accuracy.** For binary accuracy use native and natural. For all-candidate accuracy add applicable forced indexes. Let F be the smallest measured baseline Q in the set, and A the median Q of the baseline selected by the policy. Exact success means A = F, including tied minima. Near success means A − F ≤ max(0.1 ms, 0.02F). Average the indicators over applicable cases for a fraction in [0,1]. Forced indexes have no binary denominator. Query-only impact is A/F. End-to-end impact is the actual policy T divided by the fastest baseline total median. Baseline total and query durations coincide in M3. Independently measured calls can give end-to-end impact below one. Interpret noise together with the denominator and variability.
- **Estimation.** True fraction s comes from M1 scalar truth. Estimate ŝ = matching sampled rows / sample size. Signed error is 100(ŝ − s) percentage points. Report mean signed error (bias), mean absolute error (MAE) and maximum absolute error with equal query weights. One case estimate repeats across its strategy rows. Aggregate within each strategy or deduplicate by query and sample. A flip compares ŝ > t with s > t. Rank boundary cases by 100|ŝ − t|. This describes estimation sensitivity at a threshold, independent of which scan is fastest.
- **Breakdowns.** Split by dataset, field shape a/b/ab and true fraction above or at/below the dataset's selected threshold. That shared split keeps policies comparable. Transfer flip and distance use 0.30. Examine E09 and E10 together using joint and marginal fractions, docs and keys examined and counts per returned document. A single-field index can fetch according to its marginal range before testing the other field. Similar joint output can thus require different work. Zero-result work ratios are unavailable.
- **Calibration and transfer.** For each tenth, average (median local selector cost + median of chosen baseline) / median native across 18 cases. Exact ties favor the higher tenth. Compare predicted ratios, override counts and action changes between successive candidates. Report actual frozen-policy and 0.30 transfer T values on the same cases. Relative reduction versus transfer uses 100(1 − Tcalibrated/Ttransfer), averaged equally over cases. If thresholds coincide, flag an alias and reference the one set of calls. The zero difference is structural.
- **Sampling and memory.** Report verification and sample initialization in ns and array payload in bytes, separately from per-call selection. For K uses the amortized construction cost is initialization/K. D02 memory records are cumulative process high-water marks including earlier activity. Subtraction does not isolate a query allocation. Timed variants record both primary and variant initialization and combined verification.

## Report files and chart inputs

| File | Use |
|---|---|
| summary.json, summary.md, manifest.json | Complete tables, concise interpretation, input and output hashes |
| runs.csv | Run identity, config, environment, hashes, setup cost, matched and expected counts, failures and timeouts |
| cases.csv, aggregates.csv | Individual case-strategy medians, work, error, choice, accuracy and impact, plus dataset, shape and selectivity summaries |
| exceptions.csv | Slower, unstable or all-candidate suboptimal pairs, with serious flags |
| calibration.csv, calibration_cases.csv | Grid scores, decisions and predicted latency components |
| transfer.csv | Paired calibrated and transfer measurements and alias status |
| contrasts.csv | E09/E10 diagnostic rows when available |
| offline_samples.csv, offline_cases.csv | Seed and size summaries and each estimate with sample digest and decision |
| probes.csv, failures.csv | Development resource and timeout probes or incomplete-run diagnostic counts |

CSV files are emitted for populated tables. Blank fields represent unavailable or inapplicable values. Join by run ID, phase, dataset, case and strategy where applicable. Use the offline origin, sample size, seed and case for estimation grids. Preserve scope labels when preparing charts. Source commands and per-call errors remain in the matching original manifest and JSONL. Full original evidence stays local.

## Sensitivity execution boundaries

The [sensitivity module](../../analysis/sensitivity.py) estimates every combination of sizes 100, 1,000 and 10,000 with seeds 123, 124 and 125. Each grid retains the primary threshold. The primary reference is size 1,000 and seed 123. Report changes from the primary decision separately from flips relative to true selectivity. Every sample uses aligned rows drawn without replacement. Samples can overlap. The grid supports descriptive variability without selecting a best seed.

The future timed command is `python -B -m analysis.sensitivity --help` for interface details. Running it requires explicit authorization, approved environment, confirmed controls digest, D02 or D04, size, a successful formal primary evaluation ID and manifest digest, and the primary calibration digest. It rechecks the primary evaluation and live collection, acquires the shared M3 lock, and uses seed 123 with the original frozen threshold. Each separately authorized size gets a balanced schedule with fresh applicable baselines and one proposed policy. M3's single-policy schedule shape is reused. The measurement receives the actual calibrated threshold. The runner writes a separate sensitivity phase in `runs/m4-sensitivity/` with its own sample and provenance, and produces no calibration freeze. Use the formal reporting interface with the sensitivity manifest digest and original primary freeze digest. Predeclare size order, repetitions, cache handling and pairing before timing.

## Development interpretation

The D01 smoke run used one measured repetition per combination. The 0.40 and 0.50 candidate actions matched on all 18 cases. Their predicted ratio gap of about 4.37 × 10⁻⁷ came entirely from local overhead jitter. Fixed ascending order can interact with warm-up and scheduling noise. The hot loop differs from selection between database calls. D01 replay covers two calibration filters and both policies chose the same action in each. Reported differences on these single observations support checking computations only. Formal inference requires the agreed protocol and independently measured evaluation.

Workbook reviews #2 and #11 motivate forced comparisons and diagnostics, #4 and #14 sampling and access choice, #10 and #17 overhead and end-to-end evaluation, #16 empirical crossover and #20 reproducibility. These links are secondary. Check original papers before citing specific findings in assessed work.
