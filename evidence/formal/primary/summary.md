# Formal Held-out Evaluation Results

## Experimental Notes
- Latency reduction is calculated against the Native strategy. Negative values indicating slowdowns
- Each query case is measured five times per applicable strategy
- The sample size is 1,000 documents per dataset in the primary evaluation.


| Dataset | Query Strategy | Query Cases | Measured Executions | Median of Case Medians (ms) | Mean Latency Reduction (%) | Serious Regressions |
|---|---|---:|---:|---:|---:|---:|
| D01  | Forced a_1 | 8 | 40 | 67.3457 | 15.944 | 0 |
| D01  | Forced b_1 | 8 | 40 | 82.0136 | 1.688 | 0 |
| D01  | Native | 12 | 60 | 82.7497 | 0.000 | 0 |
| D01  | Natural | 12 | 60 | 47.5337 | -24.321 | 2 |
| D01  | Proposed | 12 | 60 | 59.6941 | 25.332 | 0 |
| D01  | Transfer | 12 | 60 | 61.5302 | 25.993 | 0 |
| D02  | Forced a_1 | 8 | 40 | 1063.5188 | 12.280 | 0 |
| D02  | Forced b_1 | 8 | 40 | 1230.8266 | 0.592 | 0 |
| D02  | Native | 12 | 60 | 1247.0089 | 0.000 | 0 |
| D02  | Natural | 12 | 60 | 545.6677 | -7.186 | 2 |
| D02  | Proposed | 12 | 60 | 634.2409 | 35.289 | 0 |
| D02  | Transfer | 12 | 60 | 643.9553 | 34.605 | 0 |
| D03  | Forced a_1 | 8 | 40 | 111.0294 | -2.878 | 1 |
| D03  | Forced b_1 | 8 | 40 | 115.1197 | -41.416 | 1 |
| D03  | Native | 12 | 60 | 99.9733 | 0.000 | 0 |
| D03  | Natural | 12 | 60 | 72.4963 | -44.776 | 3 |
| D03  | Proposed | 12 | 60 | 73.8956 | 20.798 | 0 |
| D03  | Transfer | 12 | 60 | 72.1500 | 21.319 | 0 |
| D04  | Forced a_1 | 8 | 40 | 1778.7408 | 0.763 | 1 |
| D04  | Forced b_1 | 8 | 40 | 1853.9658 | 2.893 | 0 |
| D04  | Native | 12 | 60 | 1863.5377 | 0.000 | 0 |
| D04  | Natural | 12 | 60 | 774.1459 | -10.043 | 2 |
| D04  | Proposed | 12 | 60 | 963.9693 | 30.546 | 2 |
| D04  | Transfer | 12 | 60 | 910.1355 | 32.140 | 2 |


