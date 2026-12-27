import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

source = Path("evidence/formal/calibration/calibration.csv")
output = Path("report/figures")

output.mkdir(parents=True, exist_ok=True)

with source.open(newline="") as f:
    data = list(csv.DictReader(f))

datasets = ["D01", "D02", "D03", "D04"]

labels = {
    "D01": "D01 - 100K Uniform",
    "D02": "D02 - 1M Uniform",
    "D03": "D03 - 100K Zipf",
    "D04": "D04 - 1M Zipf"
}

colors = {
    "D01": "#287E9B",
    "D02": "#65A48A",
    "D03": "#D29A42",
    "D04": "#9065A8"
}

markers = {
    "D01": "o",
    "D02": "s",
    "D03": "^",
    "D04": "D"
}

results = {}

for dataset in datasets:
    matched = [
        r for r in data
        if r["scope"] == "formal"
        and r["phase"] == "calibrate"
        and r["dataset"] == dataset
        and r["sample_size"] == "1000"
    ]

    assert len(matched) == 10, dataset

    matched.sort(key=lambda r: int(r["tenth"]))

    assert [
        int(r["tenth"]) for r in matched
    ] == list(range(1, 11))

    selected = [
        r for r in matched
        if r["selected"] == "True"
    ]

    assert len(selected) == 1, dataset

    thresholds = [
        int(r["tenth"]) * 10
        for r in matched
    ]

    reductions = [
        (1 - float(r["predicted_ratio"])) * 100
        for r in matched
    ]

    selected_threshold = int(selected[0]["tenth"]) * 10

    selected_reduction = (
        1 - float(selected[0]["predicted_ratio"])
    ) * 100

    fixed_reduction = reductions[2]

    results[dataset] = {
        "thresholds": thresholds,
        "reductions": reductions,
        "selected_threshold": selected_threshold,
        "selected_reduction": selected_reduction,
        "fixed_reduction": fixed_reduction
    }

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.labelsize": 11,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

fig, ax = plt.subplots(figsize=(8.5, 4.8))

for dataset in datasets:
    r = results[dataset]

    ax.plot(
        r["thresholds"],
        r["reductions"],
        marker=markers[dataset],
        markersize=5,
        linewidth=2,
        color=colors[dataset],
        label=labels[dataset]
    )

    ax.scatter(
        r["selected_threshold"],
        r["selected_reduction"],
        marker="*",
        s=220,
        color=colors[dataset],
        edgecolor="#333333",
        linewidth=0.8,
        zorder=5
    )

ax.axvline(
    30,
    color="#777777",
    linestyle="--",
    linewidth=1,
    label="Fixed 30% threshold"
)

ax.axhline(
    0,
    color="#444444",
    linewidth=0.8
)

ax.set_xticks(np.arange(10, 101, 10))
ax.set_xlim(5, 105)

ax.set_xlabel("Candidate threshold (%)")
ax.set_ylabel("Predicted mean latency reduction (%)")

ax.grid(axis="y", linestyle="--", alpha=0.25)
ax.set_axisbelow(True)

ax.legend(
    loc="upper center",
    bbox_to_anchor=(0.5, 1.22),
    ncol=3,
    frameon=False,
    fontsize=9
)

fig.tight_layout()

path = output / "figure_04_threshold_calibration.png"

fig.savefig(
    path,
    dpi=300,
    bbox_inches="tight",
    facecolor="white"
)

print("Generated:", path)

plt.close(fig)

print("\nThreshold Calibration Results")
print("Dataset | Selected Threshold (%) | Selected Reduction (%) | Fixed 30% Reduction (%) | Difference (pp)")

for dataset in datasets:
    r = results[dataset]

    difference = (
        r["selected_reduction"] - r["fixed_reduction"]
    )

    print(
        f'{dataset} | '
        f'{r["selected_threshold"]} | '
        f'{r["selected_reduction"]:.2f} | '
        f'{r["fixed_reduction"]:.2f} | '
        f'{difference:.2f}'
    )

print("\nValidation: All 40 calibration candidates verified.")
