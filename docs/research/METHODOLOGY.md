# External scan selection for MongoDB

## 4.1 Introduction to the Methodology

Can a small stored sample help choose a faster access path while preserving exact results? Reading many index entries and fetching documents can cost more than scanning a collection. The experiment asks when a simple client-side decision helps, how often it hurts and whether any benefit survives selection overhead. MongoDB executes every original filter on the full collection.

## 4.2 Research Design

This is a quantitative, controlled comparison of repeated requests on static synthetic datasets. Pair measurements by dataset and filter. Vary collection size, value distribution, field combination and range width. Compare actual native execution with forced candidates and a frozen two-action policy. Report adverse cases alongside averages. A fixed sample and predeclared candidate grid make the decision inspectable. They avoid an online learning step and permit exact replay of the sample and calibration score.

The team's literature review motivated forced comparisons and plan diagnostics (Tao et al., Ivanov), reusable random sampling (Mahin et al.), lightweight access decisions (Zhang et al., Kumar et al.), empirical crossover testing (Silva and Andrade), and charging overhead and recording experimental conditions (Lehmann et al., Taipalus). The team developed the aligned range estimator, binary rule and freeze procedure for this study using its own pilot. These links describe design inspiration from secondary reviews. Specific publication claims and bibliographic details await original-source verification.

## 4.3 Steps Involved in the Methodology

### Generate inputs and establish truth

| Dataset | Collection | Documents | Distribution of b | Distinct b values |
|---|---|---:|---|---:|
| D01 | uniform_100000 | 100,000 | Uniform | 100,000 |
| D02 | uniform_1000000 | 1,000,000 | Uniform | 1,000,000 |
| D03 | zipf_100000 | 100,000 | Zipf | 24,317 |
| D04 | zipf_1000000 | 1,000,000 | Zipf | 217,082 |

Restart NumPy default_rng with seed 43 per dataset. Sequential integer IDs run from 0 to N−1. Field a is a permutation of the same domain. Uniform b is a second permutation. Zipf b uses replacement with probability proportional to 1/(v+1) for value v. Pairing a at each size isolates the change in b. Each document has three int32 fields. Retain the default ID index and ordinary ascending a_1 and b_1 indexes. Compare two generations by SHA-256, check typed rows and inspect skew. Zero occurs 8,256 times in D03 and 69,660 times in D04. [Generator](../../optimizer/datasets.py) · [Offline evidence](../../evidence/M1_OFFLINE.json)

Generate two disjoint sets before measurement. For percentile p, use cut 0 at 0%, N at 100%, and one plus the value at one-based rank ceil(pN/100) otherwise. Translate the endpoints to inclusive lower and exclusive upper bounds. Ties in Zipf values can shift actual fractions. For each of 10, 20, 35, 50, 70 and 90%, construct three prefix filters on a, b and both (C01–C18). Reserve E01–E12 for evaluation after the formal freeze. Reject empty, collapsed and duplicate cases. Compare equal percentile targets across distributions and report realized fractions. [Exact intervals](../../optimizer/workloads.py)

Compute marginal and joint fractions by scalar comparisons on aligned rows. Sort matching IDs numerically, encode each as ASCII decimal followed by LF, and retain count and SHA-256. An independent NumPy mask check reads generated JSONL and reconstructs the cuts, counts, fractions and identities. The guarded loader compares all documents by type and value, verifies index definitions and checks query identities using ID projections outside performance measurement. [Independent checker](../../tests/check_m1.py) · [Live validation](../../evidence/M1_LIVE.json)

### Stored sample and scan selection

Verify dataset manifest, regenerated fields, source bytes, live values, collection UUID and indexes. Draw 1,000 distinct positions uniformly without replacement using seed 123. Retain the same positions for ID, a and b in immutable arrays. Ordered IDs and a row digest bind that sample to its population. Array payload is 12,000 bytes plus runtime storage. Equal-sized datasets share positions by design. [Sample preparation](../../optimizer/sample_source.py) · [Selector](../../optimizer/selector.py)

Eligible predicates contain only a, b or both, each with exactly a numeric `$gte` and `$lt` bound. For each sampled row, test every range, then count rows passing all tests. This directly estimates the joint matching fraction. For m matches among n sampled rows, ŝ = m/n. Request forward `{"$natural": 1}` only when ŝ > τ. Equality delegates to MongoDB. Unsupported shapes and nonempty caller options delegate with the original arguments, including any supplied hint. Supply options at the initial call. Unsorted output order can vary. Only the sample enters estimation. Exact output always comes from the original full-collection request.

The benchmark runner sets batch and time limits, preserving explicit options on fallback. The low-level Sample.find fallback passes options through directly. Use the managed runner for benchmark timing and deadlines. Verify the count and canonical ID digest for every measured call and warm-up. These checks establish membership for the static schema. Projection and order need separate checks when requested. [Development equivalence evidence](../../evidence/M2_VALIDATION.json)

### Calibrate and freeze

Measure native, forward natural and every applicable single-field index on calibration cases. Measure local selector cost over the same cases for t = 0.10, 0.20, …, 1.00. For case i let Nᵢ and Sᵢ be native and natural query medians and Hᵢ(t) the median selector cost. Exclude warm-ups. Compute the following in consistent units.

```text
Bᵢ(t) = Sᵢ if mᵢ/n > t, otherwise Nᵢ
score(t) = (1/18) × Σᵢ (Hᵢ(t) + Bᵢ(t)) / Nᵢ
τ = largest t attaining the exact minimum score
```

Compare rational scores exactly. The sum of two medians predicts cost. Actual policy timing measures selection and query on each request. Frozen calibration binds the successful run, sample, dataset, calibration filters, code, configuration, environment, identities, measurements and scores. Keep an independent copy of its digest. Before formal evaluation, verify the approved controls and formal phase, check inventories and reconstruct the schedule and scores. Development freezes permit calibration-case replay only. [Calibration](../../optimizer/calibration.py) · [Execution protocol](M3_RUNNER.md)

### Measure and compare

Use one sequential reader. Shuffle cases once and strategy order within each repetition reproducibly. Record plan-cache retention and ordinary warm data-cache conditions independently, including prior verification and explains. The provisional profile uses order seed 42, two warm-ups, five measured repeats, batch 1,000, server maxTimeMS 30,000 ms and a whole-operation client deadline of 60 s. The reader has a 60 s socket limit. The development smoke uses one warm-up and one measured call per combination. Formal operations require prior agreement on the protocol and a digest of confirmed controls.

Use monotonic client nanoseconds from policy selection through full list materialization. Record selection and execution separately. Exclude verification, construction, hashing, logging and subsequent diagnostic explains. Report construction/K for K uses when discussing amortization. Retain failures, timeouts and slow valid observations. Analyze partial runs as status counts with missing denominators flagged. Report successful runs only after checking all required identities and measurements.

For native median N and policy total median T on a case, speedup = N/T. Equal-case mean relative reduction = 100 × (1 − mean(T/N)). Report both the median of case medians and the pooled median with their populations. Report worst slowdown, serious cases, IQR and p95 using the agreed population and estimator. Compare the chosen baseline query median with the fastest binary and all-applicable baselines for exact and near-tie accuracy. Divide each by the appropriate fastest baseline to report chosen-path impact and actual end-to-end impact. Report signed percentage-point error 100(ŝ − s), mean absolute error, worst error and threshold flips. [Metric definitions, operational criteria and chart inputs](M4_ANALYSIS.md)

### Transfer and sensitivity

Include the earlier 0.30 policy on the same sample. If the frozen threshold is 0.30, alias the observations. Otherwise schedule separate calls and compare actual paired medians. On D02 and D04, vary size over 100, 1,000 and 10,000 and seed over 123, 124 and 125 offline, holding the reference threshold constant. Report all combinations. The development grid uses calibration filters and reference 0.30. The formal grid requires validated primary evaluations. Separately authorized timing would keep seed 123 and the frozen primary threshold, use fresh balanced baselines and retain a distinct sensitivity run linked to the primary evaluation. This timing path has mock coverage only. [Sensitivity code](../../analysis/sensitivity.py)

## 4.4 Tools and Technologies Used

The pinned Python environment uses NumPy for generation, masks and percentiles and PyMongo for authenticated execution. Docker isolates MongoDB 9.0.8 on loopback. Check the authenticated version, expected volume, roles and exact endpoint. Keep private credentials outside the release. The primary deployment separates user administration, scoped setup and read-only execution. The isolated rehearsal removes its temporary administrator after creating the two scoped roles. Verify denied reader writes. POSIX main-thread timers and file locking support sequential execution. Keep the full raw manifests, measurements and plans locally. Generate derived tables in new directories with checksums. [Environment and commands](../../README.md) · [Primary setup](M1_SETUP.md) · [Rehearsal](M5_INTEGRATION.md)

## 4.5 Flow Diagram or Architecture

The [research process](../diagrams/process.mmd) branches at freeze verification. The [system architecture](../diagrams/architecture.mmd) shows the client decision and the common MongoDB execution path. Both diagrams are editable Mermaid sources.

### Research process

```mermaid
flowchart TB
    A["Generate aligned uniform and Zipf rows<br/>Verify typed documents and indexes"] --> B["Fix disjoint C and E filters<br/>Compute scalar truth and check ID hashes"]
    B --> C["Draw and bind 1,000 complete rows<br/>Seed 123, without replacement"]
    C --> D["Measure C01–C18 baselines<br/>and local selector costs"]
    D --> E["Score ten thresholds per dataset<br/>Minimize mean predicted / native latency"]
    E --> F["Freeze threshold, sample and evidence<br/>Verify digest and recompute scores"]
    F --> G{"Confirmed formal run?"}
    G -->|Verified formal freeze| H["Measure E01–E12 once frozen<br/>Baselines, policy and 0.30 transfer"]
    G -->|Development| I["Replay C01 and C15 only"]
    H --> J["Validate schedule, times, counts and ID hashes<br/>Retain failures and incomplete runs"]
    I --> J
    J --> K["Report latency, accuracy, overhead<br/>and regressions for complete runs"]
    J -->|Validated primary evaluation| L["D02 and D04 sensitivity<br/>Offline grid and separately approved timing"]
    L --> K
    K --> M["Interpret access work, uncertainty<br/>and limits within each study phase"]
```

### Request path

```mermaid
flowchart TB
    Q["Original find filter and caller options"] --> A{"Supported half-open ranges<br/>with no caller options?"}
    A -->|Yes| B["Count aligned sample matches m<br/>Estimate fraction m / n"]
    S[("Stored sample of verified rows")] --> B
    B --> C{"Estimate strictly above<br/>dataset threshold?"}
    T["Frozen threshold"] --> C
    A -->|No| N["Delegate to MongoDB<br/>Preserve caller options and hints"]
    C -->|No, including equality| N
    C -->|Yes| F["Request forward natural scan<br/>with a natural-order hint"]
    N --> E["MongoDB executes original filter<br/>against full collection"]
    F --> E
    E --> R["Consume cursor and return exact results"]
    R --> V["Benchmark validation after timing<br/>Compare count and sorted-ID digest"]
```

## 4.6 Challenges and Limitations

Static arrays can become stale after writes even when the collection UUID persists. Reverify and rebuild after changes. The up-front check scans N rows. Online masks require O(kn) work for k ≤ 2 fields and O(n) temporary storage. Full document materialization can dominate client memory. The D02 probe measured cumulative process peaks. Signal delivery and cleanup can delay client interruption. A scoped reader leaves storage engine information unknown in the runner.

A single index may fetch according to one broad marginal range before applying the other condition. Compare E09 and E10 by both marginals, joint fraction, keys and documents examined per returned row. Explain describes its own execution. The cached native plan of a previous timed call remains unknown. The candidate set limits any claim about optimality. Shared samples, synthetic data, warm caches, sequential testing, coarse thresholds, fixed ascending overhead order and small repeat counts limit generalization. Keep original failures and slower cases visible.

## 4.7 Summary

The experiment connects estimation error to action choice and then to measured full-cursor cost while checking exact membership throughout. The earlier seed-42 uniform 100K feasibility run recorded 15.9963% equal-case reduction across 12 held-out cases with a 5.31% slowdown on E10. Those observations describe a separate pilot. On the seed-43 development smoke, D01 thresholds 0.40 and 0.50 made identical choices across all 18 cases. Their score gap of about 4.37 × 10⁻⁷ came from local selector jitter. D01 forced natural had −25.566% equal-case reduction and five serious regressions. The two-case replay matched 2/2 binary and 1/2 all-candidate rankings. [Development measurements](../../evidence/M3_VALIDATION.json) · [Analysis evidence](../../evidence/M4_VALIDATION.json)

The separate M5 rehearsal validated 280 full reads including warm-ups across two newly loaded 100K fixtures. D01 exercised separate transfer and D03 exercised aliasing. [Integration evidence](../../evidence/M5_VALIDATION.json)

Formal calibration and held-out evaluation are complete for D01–D04, and offline sample sensitivity analysis is complete for D02 and D04. The separate timed sensitivity path has mock-test coverage only. [Formal results](../../evidence/formal/primary/summary.md) · [Offline sensitivity results](../../evidence/formal/offline-grid/offline_samples.csv)
