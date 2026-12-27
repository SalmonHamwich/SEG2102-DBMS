import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

source = Path("evidence/formal/offline-grid/offline_samples.csv")
output = Path("report/figures")

output.mkdir(parents=True, exist_ok=True)

with source.open(newline="") as f:
    data = list(csv.DictReader(f))

datasets = ["D02", "D04"]
sample_sizes = [100, 1000, 10000]
seeds = {123, 124, 125}
  
labels = {
    "D02": "D02 - Uniform",
    "D04": "D04 - Zipf"
}

colors = {
    "D02": "#287E9B",
    "D04": "#D29A42"
}

results = {}

assert len(data) == 18

for dataset in datasets:
    results[dataset] = {}

    for size in sample_sizes:
        matched = [
            r for r in data
            if r["scope"] == "formal"
            and r["dataset"] == dataset
            and int(r["sample_size"]) == size
        ]

        assert len(matched) == 3
        assert {int(r["seed"]) for r in matched} == seeds
        assert all(int(r["n_cases"]) == 12 for r in matched)
        assert all(float(r["threshold"]) == 0.1 for r in matched)

        errors = [
            float(r["mae_pp"]) for r in matched
        ]

        results[dataset][size] = {
            "mean_mae": np.mean(errors),
            "min_mae": min(errors),
            "max_mae": max(errors),
            "flips": sum(int(r["flips"]) for r in matched),
            "changed": sum(
                int(r["changed_from_primary"])
                for r in matched
            )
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
    means = np.array([
        results[dataset][s]["mean_mae"]
        for s in sample_sizes
    ])

    minimums = np.array([
        results[dataset][s]["min_mae"]
        for s in sample_sizes
    ])

    maximums = np.array([
        results[dataset][s]["max_mae"]
        for s in sample_sizes
    ])

    ax.errorbar(
        sample_sizes,
        means,
        yerr=[means - minimums, maximums - means],
        marker="o" if dataset == "D02" else "s",
        markersize=6,
        linewidth=2,
        capsize=4,
        color=colors[dataset],
        label=labels[dataset]
    )

ax.axvline(
    1000,
    color="#777777",
    linestyle="--",
    linewidth=1,
    label="Primary sample size"
)

ax.set_xscale("log")
ax.set_xticks(sample_sizes)
ax.set_xticklabels(["100", "1,000", "10,000"])

ax.set_xlabel("Sample size (documents)")
ax.set_ylabel("Mean absolute error (percentage points)")
ax.set_ylim(bottom=0)

ax.grid(axis="y", linestyle="--", alpha=0.25)
ax.set_axisbelow(True)

ax.legend(
    loc="upper center",
    bbox_to_anchor=(0.5, 1.12),
    ncol=3,
    frameon=False,
    fontsize=9
)

fig.tight_layout()

path = output / "figure_03_sample_sensitivity.png"

fig.savefig(
    path,
    dpi=300,
    bbox_inches="tight",
    facecolor="white"
)

print("Generated:", path)

plt.close(fig)

print("\nSample Size Sensitivity Results")
print("Dataset | Sample Size | Mean MAE (pp) | Flips | Changed")

for dataset in datasets:
    for size in sample_sizes:
        r = results[dataset][size]

        print(
            f'{dataset} | {size} | '
            f'{r["mean_mae"]:.4f} | '
            f'{r["flips"]} | {r["changed"]}'
        )

print("\nCombined Results")
print("Sample Size | Mean MAE (pp) | Flips | Cases")

for size in sample_sizes:
    mean_mae = np.mean([
        results[d][size]["mean_mae"]
        for d in datasets
    ])

    flips = sum(
        results[d][size]["flips"]
        for d in datasets
    )

    print(f"{size} | {mean_mae:.4f} | {flips} | 72")

print("\nValidation: All 18 offline configurations verified.")
