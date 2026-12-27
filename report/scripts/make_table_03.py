import csv
from pathlib import Path

source = Path("evidence/formal/primary/cases.csv")
output = Path("report/tables/table_03_cases.csv")

with source.open(newline="") as f:
    data = list(csv.DictReader(f))

case_ids = ("D04-E06", "D04-E05", "D04-E09")
results = {}

for case_id in case_ids:
    strategies = {}

    for strategy in ("native", "natural", "proposed"):
        matched = [
            r for r in data
            if r["scope"] == "formal"
            and r["phase"] == "evaluate"
            and r["dataset"] == "D04"
            and r["case"] == case_id
            and r["strategy"] == strategy
            and r["sample_size"] == "1000"
        ]

        assert len(matched) == 1, (case_id, strategy)

        r = matched[0]
        assert int(r["observations"]) == 5

        strategies[strategy] = r

    native = strategies["native"]
    natural = strategies["natural"]
    proposed = strategies["proposed"]

    assert len({
        r["id_sha256"] for r in strategies.values()
    }) == 1

    assert len({
        r["returned"] for r in strategies.values()
    }) == 1

    assert float(proposed["threshold"]) == 0.1

    results[case_id] = {
        "Actual Selectivity (%)":
            f'{float(proposed["actual"]) * 100:.2f}',
        "Estimated Selectivity (%)":
            f'{float(proposed["estimate"]) * 100:.2f}',
        "Absolute Error (pp)":
            f'{float(proposed["absolute_pp"]):.2f}',
        "Threshold (%)":
            f'{float(proposed["threshold"]) * 100:.0f}',
        "Selected Strategy":
            proposed["choice"].capitalize(),
        "Fastest Binary Strategy":
            proposed["binary_fastest"].capitalize(),
        "Native Latency (ms)":
            f'{float(native["median_ms"]):.2f}',
        "Natural Latency (ms)":
            f'{float(natural["median_ms"]):.2f}',
        "Proposed Latency (ms)":
            f'{float(proposed["median_ms"]):.2f}',
        "Selection Overhead (ms)":
            f'{float(proposed["selection_ms"]):.3f}',
        "Reduction (%)":
            f'{float(proposed["reduction_pct"]):.2f}',
        "Serious Regression":
            "Yes" if proposed["serious"] == "True" else "No"
    }

headers = ["Metric", *case_ids]

rows = [
    [metric, *[results[c][metric] for c in case_ids]]
    for metric in results[case_ids[0]]
]

with output.open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(headers)
    writer.writerows(rows)

print("TABLE III: Performance of Representative Query Cases")
print(" | ".join(headers))

for row in rows:
    print(*row, sep=" | ")

print("\nGenerated:", output)
print("Validation: All three query cases verified.")
