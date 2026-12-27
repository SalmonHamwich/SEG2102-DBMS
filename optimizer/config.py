"""Validate the research configuration offline. Null fields await approval."""
"""Configuration parameters"""
import argparse
import json
import re
import sys
from pathlib import Path


class ConfigError(ValueError):
    """A validation error whose message excludes input values."""


_POSITIVE_INTEGERS = (
    "sample_size", "batch_size", "server_max_time_ms", "client_deadline_seconds",
)
_NONNEGATIVE_INTEGERS = ("data_seed", "sample_seed", "order_seed", "warmups")
_POLICIES = {
    "plan_cache_policy": ("retain_across_cases_and_phases",),
    "data_cache_policy": ("ordinary_warm_no_explicit_flush",),
    "p95_aggregation": (None, "per_case", "pooled_by_dataset_and_strategy"),
}
_RESERVED_DATABASES = {"admin", "config", "local", "seg2102", "seg2102_feasibility"}
_FIELDS = {
    *_POSITIVE_INTEGERS, *_NONNEGATIVE_INTEGERS, *_POLICIES,
    "dataset_ids", "mongodb_version", "database", "port", "zipf_exponent",
    "measured_repeats",
}


def _require(condition, message):
    if not condition:
        raise ConfigError(message)


def _unique_object(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "duplicate configuration key")
    return result


def validate_config(config):
    _require(type(config) is dict and config.keys() == _FIELDS,
             "missing or unknown configuration fields")
    _require(config["dataset_ids"] == ["D01", "D02", "D03", "D04"],
             "dataset IDs must match the required matrix")
    _require(config["mongodb_version"] == "9.0.8", "unexpected MongoDB version target")
    for key in _POSITIVE_INTEGERS + _NONNEGATIVE_INTEGERS:
        value = config[key]
        minimum = 1 if key in _POSITIVE_INTEGERS else 0
        _require(type(value) is int and value >= minimum, f"invalid {key}")
    exponent = config["zipf_exponent"]
    _require(type(exponent) in (int, float) and 0 < exponent <= sys.float_info.max,
             "invalid zipf_exponent")
    repeats = config["measured_repeats"]
    _require(repeats is None or (type(repeats) is int and repeats > 0),
             "invalid measured_repeats")
    for key, options in _POLICIES.items():
        _require(config[key] in options, f"invalid {key}")
    database, port = config["database"], config["port"]
    _require((database is None) == (port is None), "database and port must be set together")
    if database is not None:
        _require(type(database) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", database)
                 and database not in _RESERVED_DATABASES, "invalid formal database")
        _require(type(port) is int and 0 < port <= 65535 and port not in (27018, 27019),
                 "invalid formal port")
    return config


def load_config(path):
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"),
                            object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, ValueError):
        raise ConfigError("unable to read a valid configuration JSON object") from None
    return validate_config(config)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        load_config(args.config)
    except ConfigError as exc:
        parser.exit(2, f"Configuration error: {exc}\n")
    print("Offline configuration validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
