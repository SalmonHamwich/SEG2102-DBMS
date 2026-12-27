"""Read-only initialization for the static M1 collections."""
"""Verifies the dataset and prepares the sample source """
"""
Before constructing the sample, our program verifies:
- The dataset matches the approved specification.
- The dataset manifest and hashes are correct.
- The MongoDB collection contains the expected documents.
- The expected indexes exist.
- The sample is associated with the correct collection.
"""
from hashlib import sha256
import json
from time import perf_counter_ns

from .datasets import MATRIX, check_rows, documents, make_fields
from .selector import Binding, Sample
from .setup import DB, check_indexes, require


def collection_digest(collection):
    info, = collection.database.list_collections(filter={"name": collection.name})
    require(info["type"] == "collection" and not info["options"], "unexpected collection")
    check_indexes(list(collection.list_indexes()))
    return sha256(bytes(info["info"]["uuid"]).hex().encode("ascii")).hexdigest()


def prepare_sample(reader, folder, key, manifest_sha256, config):
    """Validate against an accepted M1 manifest before drawing positions."""
    start = perf_counter_ns()
    n, distribution = MATRIX[key]
    raw = (folder / "manifest.json").read_bytes()
    require(sha256(raw).hexdigest() == manifest_sha256, "unexpected dataset manifest")
    manifest = json.loads(raw)
    name = f"{distribution}_{n}"
    require(reader.name == DB and manifest["id"] == key and manifest["size"] == n
            and manifest["collection"] == name, "dataset binding mismatch")
    a, b = make_fields(n, distribution, config["data_seed"], config["zipf_exponent"])
    require(check_rows(folder / "documents.jsonl", a, b) == manifest["sha256"]["documents.jsonl"],
            "source digest mismatch")
    collection = reader[name]
    before = collection_digest(collection)
    with collection.find({}, sort=[("_id", 1)], batch_size=config["batch_size"],
                         max_time_ms=config["server_max_time_ms"]) as cursor:
        for actual, expected in zip(cursor, documents(a, b), strict=True):
            require(actual == expected and all(type(v) is int for v in actual.values()),
                    "typed collection content mismatch")
    require(collection_digest(collection) == before, "collection changed during verification")
    binding = Binding(key, n, manifest_sha256, collection.full_name, before)
    verification_ns = perf_counter_ns() - start
    sample = Sample(collection, binding, a, b, size=config["sample_size"], seed=config["sample_seed"])
    return sample, verification_ns
