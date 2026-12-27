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
values = {"native": [], "proposed": []}

for strategy in values:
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
            float(r["pooled_p95_ms"])
        )

native = np.array(values["native"])
proposed = np.array(values["proposed"])

reduction = (1 - proposed / native) * 100

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.labelsize": 11,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

fig, ax = plt.subplots(figsize=(8.5, 4.8))

x = np.arange(len(datasets))
width = 0.32

bars_native = ax.bar(
    x - width / 2,
    native,
    width,
    label="Native",
    color="#8B929C",
    edgecolor="#333333",
    linewidth=0.5
)

bars_proposed = ax.bar(
    x + width / 2,
    proposed,
    width,
    label="Proposed",
    color="#287E9B",
    edgecolor="#333333",
    linewidth=0.5
)

ax.bar_label(
    bars_native,
    fmt="%.1f",
    padding=3,
    fontsize=8
)

ax.bar_label(
    bars_proposed,
    fmt="%.1f",
    padding=3,
    fontsize=8
)

ax.set_xticks(x)

ax.set_xticklabels([
    "D01\n100K Uniform",
    "D02\n1M Uniform",
    "D03\n100K Zipf",
    "D04\n1M Zipf"
])

ax.set_ylabel("P95 latency (ms)")
ax.set_xlabel("Dataset")
ax.set_ylim(0, max(native.max(), proposed.max()) * 1.18)

ax.grid(axis="y", linestyle="--", alpha=0.25)
ax.set_axisbelow(True)

ax.legend(
    loc="upper center",
    bbox_to_anchor=(0.5, 1.12),
    ncol=2,
    frameon=False
)

fig.tight_layout()

path = output / "figure_02_p95_latency.png"

fig.savefig(
    path,
    dpi=300,
    bbox_inches="tight",
    facecolor="white"
)

print("Generated:", path)

plt.close(fig)

print("\nP95 Latency Comparison")
print("Dataset | Native (ms) | Proposed (ms) | Reduction (%)")

for i, dataset in enumerate(datasets):
    print(
        f"{dataset} | {native[i]:.2f} | "
        f"{proposed[i]:.2f} | {reduction[i]:.2f}"
    )

print("\nValidation: 8 strategy-dataset combinations verified.")
