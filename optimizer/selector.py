"""Fixed aligned sample adapted from the team's feasibility selector."""
"""Constructs the sample, estimates selectivity and selects the execution strategy"""
from dataclasses import dataclass, field
from hashlib import sha256
import math
from time import perf_counter_ns

import numpy as np


@dataclass(frozen=True, slots=True)
class Binding:
    dataset: str
    population: int
    manifest_sha256: str
    namespace: str
    uuid_sha256: str

    def __post_init__(self):
        if (not self.dataset or not self.namespace or type(self.population) is not int
                or not 0 < self.population <= 2**31):
            raise ValueError("invalid dataset binding")
        for digest in (self.manifest_sha256, self.uuid_sha256):
            if (type(digest) is not str or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest)):
                raise ValueError("invalid binding digest")


@dataclass(frozen=True, slots=True, eq=False, init=False)
class Sample:
    """Build once from verified full columns in sequential _id order."""
    binding: Binding
    seed: int
    ids: np.ndarray
    a: np.ndarray
    b: np.ndarray
    rows_sha256: str
    initialization_ns: int
    _collection: object = field(repr=False)

    def __init__(self, collection, binding, a, b, *, size, seed):
        start = perf_counter_ns()
        n = binding.population
        if collection.full_name != binding.namespace:
            raise ValueError("wrong collection")
        if type(size) is not int or not 1 <= size <= n or type(seed) is not int or seed < 0:
            raise ValueError("invalid sample size or seed")
        for column in (a, b):
            if (type(column) is not np.ndarray or column.shape != (n,)
                    or column.dtype.kind not in "iu"):
                raise ValueError("expected aligned integer columns")
        # select 1000 sampple
        positions = np.random.default_rng(seed).choice(n, size, replace=False)
        if len(set(positions.tolist())) != size or positions.shape != (size,):
            raise ValueError("duplicate or missing sample IDs")
        object.__setattr__(self, "_collection", collection)
        object.__setattr__(self, "binding", binding)
        object.__setattr__(self, "seed", seed)
        for name, values in (("ids", positions), ("a", a[positions]), ("b", b[positions])):
            if values.min() < 0 or values.max() >= n:
                raise ValueError("sample outside dataset domain")
            # Immutable bytes prevent re-enabling writes on the arrays.
            array = np.frombuffer(values.astype("<i4", copy=False).tobytes(), dtype="<i4")
            object.__setattr__(self, name, array)
        digest = sha256()
        for i, x, y in zip(self.ids, self.a, self.b, strict=True):
            digest.update(b"%d,%d,%d\n" % (i, x, y))
        object.__setattr__(self, "rows_sha256", digest.hexdigest())
        object.__setattr__(self, "initialization_ns", perf_counter_ns() - start)

    @property
    def payload_bytes(self):
        return self.ids.nbytes + self.a.nbytes + self.b.nbytes

    def find(self, query, threshold, *, options=None, batch_size=1000, max_time_ms=30000):
        """Return (cursor, decision). Pass caller find options through verbatim."""
        decision = choose_hint(self, query, threshold, options)
        if decision.matches is None:
            return self._collection.find(query, **({} if options is None else options)), decision
        if any(type(v) is not int or v <= 0 for v in (batch_size, max_time_ms)):
            raise ValueError("invalid cursor controls")
        kwargs = dict(batch_size=batch_size, max_time_ms=max_time_ms)
        if decision.action == "natural":
            kwargs["hint"] = {"$natural": 1}
        return self._collection.find(query, **kwargs), decision


@dataclass(frozen=True, slots=True)
class Decision:
    action: str
    matches: int | None
    estimate: float | None


def eligible(query, options=None):
    if options is not None and (type(options) is not dict or options):
        return False
    if type(query) is not dict or not query or not query.keys() <= {"a", "b"}:
        return False
    for bounds in query.values():
        if type(bounds) is not dict or bounds.keys() != {"$gte", "$lt"}:
            return False
        for value in bounds.values():
            if type(value) is int and -(2**63) <= value < 2**63:
                continue
            if type(value) is not float or not math.isfinite(value):
                return False
    return True

# Selectivity estimation
def choose_hint(sample, query, threshold, options=None):
    """Pure selection, with no inspection of the database or full-data truth."""
    if type(threshold) not in (float, int) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be in [0, 1]")
    if not eligible(query, options):
        return Decision("native", None, None)
    mask = np.ones(len(sample.ids), dtype=bool) #initialize
    for name, bounds in query.items():
        # Widen for valid BSON int64 bounds outside the stored int32 domain.
        values = getattr(sample, name).astype(np.int64)
        mask &= (values >= bounds["$gte"]) & (values < bounds["$lt"]) # get the query conditions
    matches = int(np.count_nonzero(mask))
    estimate = matches / len(mask) #calculate the selectivity estimate
    return Decision("natural" if estimate > threshold else "native", matches, estimate)
