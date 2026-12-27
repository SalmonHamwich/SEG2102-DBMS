# M3 calibration and execution

[Methodology](METHODOLOGY.md) · [Runner](../../optimizer/runner.py) · [Execution](../../optimizer/execution.py) · [Calibration](../../optimizer/calibration.py) · [Development evidence](../../evidence/M3_VALIDATION.json)

## Reproduce the recorded checks offline

Use the pinned project environment and working directory described in the [README](../../README.md).

```sh
.venv/bin/python -B -m unittest discover -s tests -v
.venv/bin/python -B tests/check_m3.py
.venv/bin/python -B -m optimizer.runner --help
```

The independent checker uses the saved M1 ground truth and M2 scalar sample counts. It reconstructs the two shuffled read schedules, exact ordered timing rows and selector overhead rows, recomputes their SHA-256 digests, verifies diagnostic summaries, and recomputes ten candidate scores. It checks recorded observations offline. Live reads are necessary to collect new measurements.

## Development checks on an existing M1 instance

Use the approved isolated MongoDB instance, reader credential and private M1 configuration from [M1 setup](M1_SETUP.md). The four primary input folders belong under `data/m1-primary/`. The runner checks Docker identity, volume, port, server build, scoped role and collection set. Each invocation verifies the selected dataset's source, live documents, index definitions and collection UUID before sampling. Keep data static and use one sequential client. The runner uses a POSIX main-thread timer and an exclusive local file lock. Start each command from the repository root and check its exit status.

```sh
.venv/bin/python -B -m optimizer.runner probe D02 --approved-environment seg2102-formal
.venv/bin/python -B -m optimizer.runner smoke D01 --approved-environment seg2102-formal
```

The first command intentionally exercises both timeout mechanisms, then checks a 900,000-document result from the 1M collection and two fallback requests. The second uses the 18 D01 calibration cases, one warm-up and one measured repetition per strategy. Retain the printed run ID and freeze SHA-256 independently. Set shell variables `CALIBRATION_ID` and `FREEZE_SHA256` to those values for the following development replay.

```sh
.venv/bin/python -B -m optimizer.runner replay D01 --approved-environment seg2102-formal \
  --calibration-id "$CALIBRATION_ID" --freeze-sha256 "$FREEZE_SHA256"
```

Replay uses only C01 and C15. Each invocation creates `runs/m3/<UTC>-<uuid>/`. A failed or interrupted run must be retained. Check `manifest.json` for the outcome and `measurements.jsonl` for failed rows. Expect new run IDs, timings and freeze hashes. New timings can also select a different threshold.

## Formal calibration and evaluation

Formal calibration and held-out evaluation are complete for D01–D04. The commands below apply to separately authorized runs. [Formal results](../../evidence/formal/primary/summary.md)

Formal runs require agreement on host and resources, cache state and preceding validation activity, repetitions, percentile method and workload controls. The public settings retain the provisional values. After agreement, place a separate copy of the complete configuration in `.private/m3/controls.json`. Use the approved M1 database and port, set a positive measured repetition count and specify `per_case` or `pooled_by_dataset_and_strategy` for p95 aggregation. Document the precise estimator separately. Keep the primary sample at 1,000 and seed 123. The supported cache policies retain plans and use ordinary warm data without flushing. Use the SHA-256 of the confirmed file bytes with `--confirmed-controls`. A digest detects changes. Human approval remains an external decision.

| Stage | Arguments after the module name | Scope |
|---|---|---|
| Calibration | `calibrate DATASET --approved-environment seg2102-formal --confirmed-controls DIGEST` | One of D01–D04, exactly C01–C18 |
| Evaluation | `evaluate DATASET --approved-environment seg2102-formal --confirmed-controls DIGEST --calibration-id ID --freeze-sha256 SHA` | Same dataset, E01–E12 only after verification |

Keep the original run directories and independently retained freeze digests. The runner refuses another successful formal calibration for the same dataset and controls within this run store. Preserve the same implementation, environment and inputs across phases. A development run cannot authorize formal evaluation. Tests exercise the formal gates and schedule shapes offline. Development validation used the three commands above.

## Measurement sequence

1. Check inputs and prepare one aligned sample. Record source and collection verification time, sample construction time and array payload separately. Record the ordered sample, manifest and UUID digests, code and configuration hashes, server and resource information. The server storage engine is recorded as unknown with the scoped account.
2. Shuffle qualified case IDs once using the configured order seed. Within each case shuffle strategy order afresh for every warm-up and repetition. Use native, forward natural and each applicable single-field index. Evaluation adds the actual frozen policy and the separate 0.30 transfer policy whenever the thresholds differ. When both are 0.30 the proposed row represents both policies.
3. Start the client deadline before selection. For a policy call measure the M2 selector from the original predicate on every invocation. For each strategy time hint application, cursor construction and full list materialization in monotonic nanoseconds. End timing immediately after list consumption. The policy total equals selection plus query time. Baselines have zero selection time. Baseline estimates are metadata computed outside execution. Reported selection time combines estimation and decision.
4. Close the cursor, compare the count and canonical sorted-ID SHA-256 against independent scalar truth, then write and flush the record. Each paired native read must also match the same truth. Keep warm-ups in the raw file and exclude them from scoring. Unsupported shapes and caller-option probes use native delegation. Apply default batch and server time limits where absent. Caller-specified options take precedence. Supported benchmark cases always use the same controls.
5. For calibration, measure the selector locally for every case and every grid threshold with the same warm-up and repetition counts. Reuse the measured database baselines. Run separate executionStats explains for each case and observed strategy after ordinary reads, checking returned counts and forced access paths. Diagnostics can affect caches and cannot identify the physical plan used by a prior cached request.
6. Recheck collection identity and indexes, environment, source and controls. Verify the complete calibration schedule, identities and sample decisions before scoring. Record all candidate predictions and the selected threshold. Evaluation verifies the successful phase, independent digest, binding, evidence inventory, exact schedule and recomputed scores before issuing any held-out workload request.

The server limit and client deadline are independent. SIGALRM covers selection through complete consumption. An elapsed-time check also detects a late return. Signal delivery, native code and cleanup can delay termination. The M1 client also has a 60 s socket timeout. A timeout or result mismatch stops a benchmark phase and preserves the failure. The development probe alone treats the two designated timeout outcomes as successful checks.

## Evidence handoff

| Local artifact | Contents |
|---|---|
| `manifest.json` | Run identity, timestamps, command, scope, controls, environment, source hashes, verification and initialization, exit, failures and file hashes |
| `sample.json`, `workload.json`, `schedule.json` | Aligned sample provenance, qualified predicates, scalar reference, estimates and intended order |
| `measurements.jsonl`, `overhead.jsonl` | Ordinary observations and local calibration selector calls, including warm-ups |
| `plans/<case>/<strategy>.json`, `diagnostics.json` | Full local explain responses and diagnostic summaries |
| `validation.json`, `scores.json`, `frozen.json` | Successful read counts, candidate details, scoring rule, selected threshold and evidence digests |
| `probes.jsonl` | Development-only memory, fallback and timeout observations |

The sanitized extract uses tables with named columns and ordered values. It preserves every observed read and overhead duration from the smoke and replay stages. The full plans, private deployment files and raw directories stay local. Digest checks depend on trusted inputs and preservation of the original digest outside the run directory.
