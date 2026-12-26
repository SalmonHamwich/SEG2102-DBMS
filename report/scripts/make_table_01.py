import csv
from pathlib import Path

def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))

calibration = read_csv(
    "evidence/formal/calibration/calibration.csv"
)

evaluation = read_csv(
    "evidence/formal/primary/aggregates.csv"
)

rows = []

for dataset in ("D01", "D02", "D03", "D04"):
    selected = [
        r for r in calibration
        if r["scope"] == "formal"
        and r["phase"] == "calibrate"
        and r["dataset"] == dataset
        and r["selected"] == "True"
        and r["sample_size"] == "1000"
    ]

    measured = [
        r for r in evaluation
        if r["scope"] == "formal"
        and r["phase"] == "evaluate"
        and r["dataset"] == dataset
        and r["dimension"] == "dataset"
        and r["strategy"] == "proposed"
        and r["sample_size"] == "1000"
    ]

    assert len(selected) == 1, dataset
    assert len(measured) == 1, dataset
    assert int(measured[0]["n_cases"]) == 12

    threshold = int(selected[0]["tenth"]) * 10
    predicted = (
        1 - float(selected[0]["predicted_ratio"])
    ) * 100
    actual = float(measured[0]["reduction_pct"])

    rows.append([
        dataset,
        threshold,
        f"{predicted:.2f}",
        f"{actual:.2f}"
    ])

output = Path(
    "report/tables/table_01_calibration.csv"
)

headers = [
    "Dataset",
    "Selected Threshold (%)",
    "Predicted Reduction (%)",
    "Held-out Reduction (%)"
]

with output.open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(headers)
    writer.writerows(rows)

print("TABLE I: Threshold Calibration and Evaluation Results")
print(" | ".join(headers))

for row in rows:
    print(*row, sep=" | ")

print("\nGenerated:", output)
print("Validation: All four datasets verified.")
