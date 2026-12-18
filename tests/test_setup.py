"""Offline mocks only. No Docker or MongoDB access."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from pymongo.errors import OperationFailure

from optimizer import setup
from optimizer.config import load_config
from optimizer.datasets import ROOT, INDEXES


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.config = dict(load_config(ROOT / "config/formal.json"), database=setup.DB, port=27020)

    def test_bad_target_before_driver(self):
        for change in ({"port": 27018}, {"port": 27019}, {"database": "seg2102_feasibility"},
                       {"database": "seg2102"}, {"database": None}, {"mongodb_version": "7.0.1"}):
            with patch.object(setup, "MongoClient") as client, self.assertRaises(setup.Blocked):
                setup.perform("load", Path("."), dict(self.config, **change), {})
            client.assert_not_called()

    @patch("optimizer.setup.subprocess.run")
    def test_container_binding(self, run):
        binding = 'a' * 64
        ports = {"27017/tcp": [{"HostIp": "127.0.0.1", "HostPort": "27020"}]}
        storage = [{"Name": setup.VOLUME, "Destination": "/data/db", "Type": "volume", "RW": True}]
        info = f"{binding} mongo:9.0.8 true {json.dumps(ports)}\n{json.dumps(storage)}"
        run.return_value.stdout = info
        setup.check_container(self.config, binding)
        for old, new in ((binding, "b" * 64), ("27020", "27018"), ("127.0.0.1", "0.0.0.0"),
                         ("9.0.8", "7.0.1"), (setup.VOLUME, "pilot")):
            run.return_value.stdout = info.replace(old, new)
            with self.assertRaises(setup.Blocked):
                setup.check_container(self.config, binding)

    @patch("optimizer.setup.credential", return_value="fake")
    @patch("optimizer.setup.MongoClient")
    def test_authenticated_identity(self, client, secret):
        conn = client.return_value.__enter__.return_value
        info = {"authenticatedUsers": [{"user": "formal_reader", "db": setup.DB}],
                "authenticatedUserRoles": [{"role": "read", "db": setup.DB}]}
        conn.admin.command.return_value = {"authInfo": info}
        conn.server_info.return_value = {"version": "9.0.8"}
        with ExitStack() as stack:
            setup.account(stack, self.config, "reader")
            info["authenticatedUserRoles"][0]["role"] = "readWrite"
            with self.assertRaises(setup.Blocked):
                setup.account(stack, self.config, "reader")
            info["authenticatedUserRoles"][0]["role"] = "read"
            conn.server_info.return_value = {"version": "7.0.1"}
            with self.assertRaises(setup.Blocked):
                setup.account(stack, self.config, "reader")

    def test_write_probe(self):
        collection = MagicMock()
        with self.assertRaises(setup.Blocked):
            setup.check_reader(collection)
        collection.update_one.side_effect = OperationFailure("denied", 13)
        setup.check_reader(collection)
        collection.update_one.side_effect = OperationFailure("other", 50)
        with self.assertRaises(OperationFailure):
            setup.check_reader(collection)
        self.assertFalse(collection.update_one.call_args.kwargs["upsert"])

    def test_existing_or_partial_sets(self):
        reader = MagicMock()
        expected = ["one", "two"]
        reader.list_collection_names.return_value = []
        self.assertTrue(setup.check_namespace(reader, expected, True))
        with self.assertRaises(setup.Blocked):
            setup.check_namespace(reader, expected, False)
        for actual in (["one"], ["one", "other"], expected + ["other"]):
            reader.list_collection_names.return_value = actual
            with self.assertRaises(setup.Blocked):
                setup.check_namespace(reader, expected, True)
        reader.list_collection_names.return_value = expected
        self.assertFalse(setup.check_namespace(reader, expected, True))

    def test_creation_and_indexes(self):
        writer = MagicMock()
        setup.create_collection(writer, "test", [2, 1, 0], [0, 0, 1], 2)
        collection = writer.create_collection.return_value
        self.assertEqual([len(c.args[0]) for c in collection.insert_many.call_args_list], [2, 1])
        self.assertEqual([c.kwargs["name"] for c in collection.create_index.call_args_list],
                         ["a_1", "b_1"])
        indexes = [dict(v=2, key=value, name=key) for key, value in INDEXES.items()]
        setup.check_indexes(indexes)
        for bad in (indexes[:-1], indexes + [indexes[1]], indexes[:2] + [dict(indexes[2], unique=True)],
                    indexes[:2] + [dict(indexes[2], key={"b": -1})]):
            with self.assertRaises(setup.Blocked):
                setup.check_indexes(bad)

    def test_typed_rows_and_query_identity(self):
        reader = MagicMock()
        reader.list_collections.return_value = [
            {"type": "collection", "options": {}, "info": {"uuid": bytes(16)}}]
        coll = reader.__getitem__.return_value
        coll.list_indexes.return_value = [dict(v=2, key=value, name=key)
                                          for key, value in INDEXES.items()]
        cursor = coll.find.return_value
        rows = cursor.sort.return_value.batch_size.return_value.max_time_ms.return_value
        projection = cursor.max_time_ms.return_value
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            args = (reader, "test", [0], [0], self.config, directory)
            for docs in ([], [{"_id": 0, "a": False, "b": 0}], [{"_id": 0, "a": 1, "b": 0}]):
                rows.__enter__.return_value = docs
                with self.assertRaises((setup.Blocked, ValueError)):
                    setup.verify_collection(*args)
            rows.__enter__.return_value = [{"_id": 0, "a": 0, "b": 0}]
            cases = {str(i): {"filter": {}} for i in range(30)}
            for phase, keys in (("calibration", range(18)), ("held_out", range(18, 30))):
                (directory / f"{phase}.json").write_text(json.dumps({str(i): cases[str(i)] for i in keys}))
            (directory / "truth.json").write_text(json.dumps({
                key: {"identity": setup.identity([0])} for key in cases}))
            projection.__enter__.return_value = [{"_id": 1}]
            with self.assertRaisesRegex(setup.Blocked, "truth"):
                setup.verify_collection(*args)
            projection.__enter__.return_value = [{"_id": 0}]
            observed = {}
            self.assertEqual(setup.verify_collection(*args, observed)["verified_cases"], 30)
            self.assertEqual(observed, {key: setup.identity([0]) for key in cases})

    def test_credentials_reject_public_files_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "private"
            folder.mkdir(mode=0o700)
            path = folder / "reader"
            path.write_text("x" * 40)
            with patch.object(setup, "PRIVATE", folder):
                path.chmod(0o644)
                with self.assertRaises(setup.Blocked):
                    setup.credential("reader")
                path.chmod(0o600)
                self.assertEqual(setup.credential("reader"), "x" * 40)
                (folder / "setup").symlink_to(path)
                with self.assertRaises(setup.Blocked):
                    setup.credential("setup")

    def test_existing_load_is_verify_only(self):
        names = [f"{dist}_{n}" for n, dist in setup.MATRIX.values()]
        reader = MagicMock()
        reader.list_collection_names.return_value = names
        reader.__getitem__.return_value.update_one.side_effect = OperationFailure("denied", 13)
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(setup, "PRIVATE", Path(tmp)),
              patch.object(setup, "check_container"),
              patch.object(setup, "materialize", return_value={}),
              patch.object(setup, "account", return_value=reader) as account,
              patch.object(setup, "make_fields", return_value=([], [])),
              patch.object(setup, "verify_collection") as verify,
              patch.object(setup, "create_collection") as create):
            (Path(tmp) / "container-id").write_text("a" * 64)
            record = {"collections": {}}
            setup.perform("load", Path(tmp), self.config, record)
            self.assertFalse(record["creation_required"])
            self.assertEqual(record["created"], [])
            self.assertEqual(verify.call_count, 4)
            account.assert_called_once()
            self.assertEqual(account.call_args.args[-1], "reader")
            create.assert_not_called()
            verify.side_effect = setup.Blocked("index mismatch")
            with self.assertRaises(setup.Blocked):
                setup.perform("load", Path(tmp), self.config, {"collections": {}})
            create.assert_not_called()
