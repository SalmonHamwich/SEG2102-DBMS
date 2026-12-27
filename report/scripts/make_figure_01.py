import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

source = Path("evidence/formal/primary/aggregates.csv")
output = Path("report/figures")

output.mkdir(parents=True, exist_ok=True)

with source.open(newline="") as f:
    data = list(csv.DictReader(f))

datasets = ["D01", "D02", "D03", "D04"]

strategies = {
    "native": "Native",
    "natural": "Natural",
    "proposed": "Proposed",
    "transfer": "Transfer (30%)"
}

colors = {
    "native": "#8B929C",
    "natural": "#D29A42",
    "proposed": "#287E9B",
    "transfer": "#65A48A"
}

values = {}

for strategy in strategies:
    values[strategy] = []

    for dataset in datasets:
        matched = [
            r for r in data
            if r["scope"] == "formal"
            and r["phase"] == "evaluate"
            and r["dimension"] == "dataset"
            and r["dataset"] == dataset
            and r["strategy"] == strategy
            and r["sample_size"] == "1000"
        ]

        assert len(matched) == 1, (dataset, strategy)

        r = matched[0]

        assert int(r["n_cases"]) == 12
        assert int(r["measured"]) == 60

        values[strategy].append(
            float(r["reduction_pct"])
        )

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.labelsize": 11,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

fig, ax = plt.subplots(figsize=(8.5, 4.8))

x = np.arange(len(datasets))
width = 0.19

for i, (strategy, label) in enumerate(strategies.items()):
    bars = ax.bar(
        x + (i - 1.5) * width,
        values[strategy],
        width,
        label=label,
        color=colors[strategy],
        edgecolor="#333333",
        linewidth=0.5
    )

    if strategy != "native":
        ax.bar_label(
            bars,
            fmt="%.1f",
            padding=3,
            fontsize=8
        )

ax.axhline(0, color="#444444", linewidth=0.9)

ax.set_xticks(x)
ax.set_xticklabels([
    "D01\n100K Uniform",
    "D02\n1M Uniform",
    "D03\n100K Zipf",
    "D04\n1M Zipf"
])

ax.set_ylabel("Mean latency reduction (%)")
ax.set_xlabel("Dataset")
ax.set_ylim(-55, 50)

ax.grid(axis="y", linestyle="--", alpha=0.25)
ax.set_axisbelow(True)

ax.legend(
    loc="upper center",
    bbox_to_anchor=(0.5, 1.12),
    ncol=4,
    frameon=False,
    fontsize=9
)

fig.tight_layout()

path = output / "figure_01_performance.png"

fig.savefig(
    path,
    dpi=300,
    bbox_inches="tight",
    facecolor="white"
)

print("Generated:", path)

plt.close(fig)

print("\nPerformance data (%):")

for strategy, label in strategies.items():
    print(label, [round(v, 2) for v in values[strategy]])

print(
    "\nOverall proposed mean reduction:",
    f'{np.mean(values["proposed"]):.2f}%'
)

print("Validation: 16 strategy-dataset combinations verified.")
