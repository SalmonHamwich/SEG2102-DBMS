import csv
from pathlib import Path

source = Path("evidence/formal/primary/aggregates.csv")
output = Path("report/tables/table_02_performance.csv")

with source.open(newline="") as f:
    data = list(csv.DictReader(f))

datasets = ("D01", "D02", "D03", "D04")

strategies = {
    "native": "Native",
    "natural": "Natural",
    "a_1": "Forced a_1",
    "b_1": "Forced b_1",
    "proposed": "Proposed",
    "transfer": "Transfer (30%)"
}

headers = [
    "Dataset",
    "Strategy",
    "Query Cases",
    "Median Latency (ms)",
    "P95 Latency (ms)",
    "Mean Reduction (%)",
    "Serious Regressions"
]

rows = []

for dataset in datasets:
    for strategy, label in strategies.items():
        matched = [
            r for r in data
            if r["scope"] == "formal"
            and r["phase"] == "evaluate"
            and r["dataset"] == dataset
            and r["dimension"] == "dataset"
            and r["strategy"] == strategy
            and r["sample_size"] == "1000"
        ]

        assert len(matched) == 1, (dataset, strategy)

        r = matched[0]
        n_cases = int(r["n_cases"])

        expected = 8 if strategy in ("a_1", "b_1") else 12
        assert n_cases == expected, (dataset, strategy)
        assert int(r["measured"]) == n_cases * 5

        rows.append([
            dataset,
            label,
            n_cases,
            f'{float(r["median_case_median_ms"]):.2f}',
            f'{float(r["pooled_p95_ms"]):.2f}',
            f'{float(r["reduction_pct"]):.2f}',
            int(r["serious_count"])
        ])

assert len(rows) == 24

with output.open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(headers)
    writer.writerows(rows)

print("TABLE II: Detailed Performance Metrics")
print(" | ".join(headers))

for row in rows:
    print(*row, sep=" | ")

print("\nGenerated:", output)
print("Validation: 24 strategy-dataset combinations verified.")
