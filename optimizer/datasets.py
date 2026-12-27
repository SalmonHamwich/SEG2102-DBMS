"""Generate or verify the four static datasets without a database connection."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
from importlib.metadata import version

import numpy as np

from .config import load_config
from .workloads import build_workloads

# dataset definition
MATRIX = {
    "D01": (100_000, "uniform"), "D02": (1_000_000, "uniform"),
    "D03": (100_000, "zipf"), "D04": (1_000_000, "zipf"),
}
INDEXES = {"_id_": {"_id": 1}, "a_1": {"a": 1}, "b_1": {"b": 1}}
ROOT = Path(__file__).resolve().parents[1]


def check_environment(config):
    if config["data_seed"] != 43 or config["zipf_exponent"] != 1.0:
        raise ValueError("generation settings differ from the approved design")
    pins = {}
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        package, expected = line.split("==")
        pins[package] = version(package)
        if pins[package] != expected:
            raise ValueError(f"dependency mismatch for {package}")
    return {"python": platform.python_version(), **pins}


# main dataset generation function
# Generate the a and b arrays
def make_fields(n, distribution, seed, exponent):
    """Adapted from the team's historical generator, restarting the RNG per dataset."""
    rng = np.random.default_rng(seed)
    a = rng.permutation(n)
    if distribution == "uniform":
        b = rng.permutation(n)
    elif distribution == "zipf":
        # Zipf distribution
        weights = 1.0 / np.power(np.arange(1, n + 1, dtype=np.float64), exponent)
        weights /= weights.sum()
        b = rng.choice(n, size=n, replace=True, p=weights)
    else:
        raise ValueError("unknown distribution")
    return a, b

# Validate distributions and numerical domains
def diagnostics(values, n, skewed=False):
    if (values.shape != (n,) or values.dtype.kind not in "iu"
            or values.min() < 0 or values.max() >= n):
        raise ValueError("invalid integer domain or length")
    counts = np.bincount(values, minlength=n)
    mode = int(counts.argmax())
    distinct = int(np.count_nonzero(counts))
    if skewed:
        if distinct == n or mode != 0 or counts[:n // 10].sum() <= n // 2:
            raise ValueError("expected repeated, low-rank-concentrated Zipf values")
    elif distinct != n:
        raise ValueError("expected a permutation")
    return {"min": int(values.min()), "max": int(values.max()), "distinct": distinct,
            "mode": mode, "frequency": int(counts[mode]),
            "lowest_decile_count": int(counts[:n // 10].sum())}

# load to json format
def documents(a, b):
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        yield {"_id": i, "a": int(x), "b": int(y)}


def jsonl_bytes(a, b):
    for i, (x, y) in enumerate(zip(a, b, strict=True)):
        yield ('{"_id":%d,"a":%d,"b":%d}\n' % (i, x, y)).encode("ascii")


def check_rows(path, a, b):
    digest = sha256()
    with path.open("rb") as stream:
        for raw, expected in zip(stream, documents(a, b), strict=True):
            row = json.loads(raw)
            if row != expected or any(type(v) is not int for v in row.values()):
                raise ValueError("source schema or aligned data mismatch")
            digest.update(raw)
    return digest.hexdigest()


def write_or_verify(path, chunks, create):
    """Compare every byte with deterministic reconstruction, including on setup."""
    digest = sha256()
    with path.open("xb" if create else "rb") as stream:
        for chunk in chunks:
            if create:
                stream.write(chunk)
            elif stream.read(len(chunk)) != chunk:
                raise ValueError(f"{path.name}: artifact mismatch")
            digest.update(chunk)
        if not create and stream.read(1):
            raise ValueError(f"{path.name}: trailing data")
    return digest.hexdigest()


def encoded(obj):
    return (json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()

# Write documents, workloads, hashes and manifests
def materialize(root, config, *, create):
    runtime = check_environment(config)
    if create:
        root.mkdir(parents=True, exist_ok=False)
    uniforms = {}
    inventory = {}
    for key in config["dataset_ids"]:
        n, distribution = MATRIX[key]
        folder = root / key
        if create:
            folder.mkdir()
        a, b = make_fields(n, distribution, config["data_seed"], config["zipf_exponent"])
        # make same a value for DO1 and D03
        # This allows us to investigate the effect of changing the distribution of b 
        # while keeping a identical for each pair of equally sized datasets.
        if distribution == "uniform":
            uniforms[n] = a
        elif not np.array_equal(a, uniforms[n]):
            raise ValueError(f"{key}: paired a differs")
        fields = {
            "_id": diagnostics(np.arange(n), n),
            "a": diagnostics(a, n),
            "b": diagnostics(b, n, distribution == "zipf"),
        }
        calibration, held_out, truth = build_workloads(key, a, b)
        path = folder / "documents.jsonl"
        hashes = {path.name: write_or_verify(path, jsonl_bytes(a, b), create)}
        if check_rows(path, a, b) != hashes[path.name]:
            raise ValueError(f"{key}: hash mismatch")
        for name, data in (("calibration.json", calibration), ("held_out.json", held_out),
                           ("truth.json", truth)):
            hashes[name] = write_or_verify(folder / name, [encoded(data)], create)
        manifest = {
            "id": key, "collection": f"{distribution}_{n}", "size": n,
            "seed": config["data_seed"], "distribution": distribution,
            "zipf_s": config["zipf_exponent"] if distribution == "zipf" else None,
            "algorithm": "v1 default_rng PCG64 permutation then permutation or weighted choice",
            "source_sha256": {name: sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                              for name in ("datasets.py", "workloads.py")},
            "runtime": runtime, "schema": {"_id": "int32", "a": "int32", "b": "int32"},
            "indexes": INDEXES, "fields": fields, "sha256": hashes,
        }
        inventory[key] = write_or_verify(folder / "manifest.json", [encoded(manifest)], create)
        print(key, n, distribution, hashes[path.name], "18 calibration, 12 held-out", flush=True)
    write_or_verify(root / "inventory.json", [encoded(inventory)], create)
    return inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "verify"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    config = load_config(ROOT / "config/formal.json")
    materialize(args.directory, config, create=args.action == "generate")


if __name__ == "__main__":
    main()
