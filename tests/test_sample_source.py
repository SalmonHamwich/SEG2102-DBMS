"""Negative source checks using an in-memory reader and tiny local files."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from optimizer.datasets import INDEXES, documents, encoded, jsonl_bytes, make_fields
from optimizer.sample_source import prepare_sample
from optimizer.setup import Blocked, DB


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict("optimizer.sample_source.MATRIX", {"test": (9, "uniform")}))
        self.config = dict(data_seed=43, zipf_exponent=1, batch_size=3, server_max_time_ms=100,
                           sample_size=5, sample_seed=123)
        a, b = make_fields(9, "uniform", 43, 1)
        raw = b"".join(jsonl_bytes(a, b))
        self.source = self.folder / "documents.jsonl"
        self.source.write_bytes(raw)
        manifest = encoded(dict(id="test", size=9, collection="uniform_9",
                                sha256={"documents.jsonl": sha256(raw).hexdigest()}))
        (self.folder / "manifest.json").write_bytes(manifest)
        self.digest = sha256(manifest).hexdigest()
        self.reader = MagicMock()
        self.reader.name = DB
        self.coll = self.reader.__getitem__.return_value
        self.coll.name = "uniform_9"
        self.coll.full_name = DB + ".uniform_9"
        self.coll.database = self.reader
        self.info = dict(type="collection", options={}, info={"uuid": bytes(16)})
        self.reader.list_collections.return_value = [self.info]
        self.coll.list_indexes.return_value = [dict(name=name, key=key, v=2)
                                               for name, key in INDEXES.items()]
        self.rows = list(documents(a, b))
        self.coll.find.return_value.__enter__.return_value = self.rows

    def prepare(self):
        return prepare_sample(self.reader, self.folder, "test", self.digest, self.config)

    def test_bound_once(self):
        sample, _ = self.prepare()
        self.assertEqual(sample.binding.manifest_sha256, self.digest)
        self.assertEqual(sample.binding.uuid_sha256, sha256(b"0"*32).hexdigest())
        self.assertEqual(self.coll.find.call_count, 1)
        self.coll.find.reset_mock()
        sample.find({"a": {"$gte": 0, "$lt": 9}}, .3)
        self.coll.find.assert_called_once_with({"a": {"$gte": 0, "$lt": 9}},
                                               batch_size=1000, max_time_ms=30000,
                                               hint={"$natural": 1})

    def test_source_drift_before_read(self):
        with self.assertRaises(Blocked):
            prepare_sample(self.reader, self.folder, "test", "0"*64, self.config)
        lines = self.source.read_bytes().splitlines(keepends=True)
        self.source.write_bytes(b"".join(reversed(lines)))
        with self.assertRaises(ValueError):
            self.prepare()
        self.coll.find.assert_not_called()

    def test_collection_identity_change(self):
        self.reader.list_collections.side_effect = [[self.info], [dict(self.info, info={"uuid": b"x"*16})]]
        with self.assertRaises(Blocked):
            self.prepare()

    def test_misaligned_duplicate_or_wrong_type(self):
        for key, value in (("b", self.rows[1]["b"]), ("_id", 1), ("a", float(self.rows[0]["a"]))):
            with self.subTest(key=key), patch.dict(self.rows[0], {key: value}), self.assertRaises(Blocked):
                self.prepare()
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.prepare()
