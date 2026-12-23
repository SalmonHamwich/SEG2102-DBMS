import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from optimizer.config import ConfigError, load_config, validate_config


ROOT = Path(__file__).resolve().parents[1]


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(ROOT / "config/formal.json")

    def test_draft(self):
        for key in ("database", "port", "measured_repeats", "p95_aggregation"):
            self.assertIsNone(self.config[key])

    def test_configurable_measurement_policy(self):
        for repeats, policy in ((5, None), (20, "per_case"),
                                (5, "pooled_by_dataset_and_strategy")):
            self.assertEqual(validate_config(dict(self.config, measured_repeats=repeats,
                                                  p95_aggregation=policy))["measured_repeats"],
                             repeats)

    def test_bad_values(self):
        for changes in (
            {"sample_size": True}, {"sample_seed": -1}, {"zipf_exponent": float("nan")},
            {"zipf_exponent": 10**400}, {"warmups": -1}, {"measured_repeats": 0},
            {"p95_aggregation": "unknown"}, {"plan_cache_policy": "warm"},
            {"data_cache_policy": "retain_across_cases_and_phases"},
            {"dataset_ids": ["D01", "D02", "D03", "D04", "D05"]},
            {"mongodb_version": "7.0.1"}, {"database": "seg2102_formal"},
            {"password": "synthetic-sentinel"},
        ):
            with self.subTest(fields=list(changes)), self.assertRaises(ConfigError):
                validate_config(dict(self.config, **changes))

    def test_isolated_target(self):
        self.assertEqual(validate_config(dict(self.config, database="seg2102_formal",
                                              port=27020))["port"], 27020)
        for database, port in (("seg2102", 27020), ("seg2102_feasibility", 27020),
                               ("admin", 27020), ("seg2102_formal", 27018),
                               ("seg2102_formal", 27019), ("seg2102_formal", True)):
            with self.subTest(database=database, port=port), self.assertRaises(ConfigError):
                validate_config(dict(self.config, database=database, port=port))

    def test_invalid_json_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            for data in ("{", "null", '{"sample_size":1,"sample_size":2}'):
                path.write_text(data, encoding="utf-8")
                with self.subTest(data=data), self.assertRaises(ConfigError):
                    load_config(path)

    def test_cli_redacts_invalid_values_and_unknown_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            for config in (dict(self.config, database="mongodb://sentinel:sentinel@localhost",
                                port=27020), dict(self.config, sentinel="sentinel")):
                path.write_text(json.dumps(config), encoding="utf-8")
                result = subprocess.run([sys.executable, "-B", "-m", "optimizer.config", str(path)],
                                        cwd=ROOT, capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("sentinel", result.stdout + result.stderr)
