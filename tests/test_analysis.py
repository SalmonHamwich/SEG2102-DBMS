"""Offline integrity, sensitivity and reporting tests using temporary fixtures."""
from argparse import Namespace
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analysis import evidence, report, sensitivity
from optimizer.calibration import digest, inventory, save
from optimizer.datasets import ROOT
from optimizer.setup import Blocked, CONTAINER


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.folder/("20261218T055300Z-"+"a"*32)
        self.root.mkdir()
        self.spec = dict(order=1,case="D01-C01",strategy="native",warmup=False,repetition=1)
        self.truth = {"D01-C01":dict(matches=1,truth=dict(identity=dict(count=2,sha256="a"*64)))}
        self.row = dict(self.spec, run_id=self.root.name, choice="native", correct=True,
                        identity=self.truth["D01-C01"]["truth"]["identity"],
                        matches=1,estimate=.1,selection_ns=0,query_ns=10,total_ns=10)
        self.raw = self.root/"measurements.jsonl"

    def test_corrupt_and_missing_rows(self):
        for change in (dict(estimate=.2),dict(matches=2),dict(query_ns=0),dict(total_ns=11),
                       dict(query_ns=float("nan")),dict(warmup=True),dict(timeout=True),
                       dict(order=2),dict(identity=dict(count=2,sha256="b"*64)),dict(correct=False)):
            self.raw.write_text(json.dumps(dict(self.row,**change))+"\n")
            with self.assertRaises(Blocked):
                evidence.check_rows(self.root,[self.spec],self.truth,10,3)
        for n in (0,2):
            self.raw.write_text((json.dumps(self.row)+"\n")*n)
            with self.assertRaises(ValueError):
                evidence.check_rows(self.root,[self.spec],self.truth,10,3)

    def test_incomplete_redacted_output(self):
        save(self.root/"schedule.json",[self.spec,dict(self.spec,order=2),dict(self.spec,order=3)])
        failed = dict(self.row,order=2,correct=False,timeout=True,error="hidden-sentinel")
        self.raw.write_text(json.dumps(self.row)+"\n"+json.dumps(failed)+"\n{")
        partial = report.diagnose(self.root)
        self.assertEqual([partial[k] for k in ("missing_reads","reported_successes","timed_out_rows",
                                               "unsuccessful_reads","malformed_rows")],[1,1,1,1,1])
        self.assertNotIn("hidden-sentinel",json.dumps(partial))
        self.assertIsNone(partial["inventory_matches"])
        save(self.root/"manifest.json",dict(exit=1,run_id=self.root.name,files=inventory(self.root),
                                            failure=dict(timeout=True)))
        self.assertTrue(report.diagnose(self.root)["manifest_timeout"])
        with self.assertRaises(Blocked):
            evidence.validate(self.root,digest((self.root/"manifest.json").read_bytes()),"a"*64)

    def test_tampered_artifact_and_anchor(self):
        self.raw.write_text("test")
        meta = dict(phase="smoke",mode="development",run_id=self.root.name,
                    dataset="D01",exit=0,files=inventory(self.root))
        save(self.root/"manifest.json",meta)
        sha = digest((self.root/"manifest.json").read_bytes())
        with self.assertRaises(Blocked):
            evidence.validate(self.root,"0"*64,"0"*64)
        self.raw.write_text("drift")
        with self.assertRaises(Blocked):
            evidence.validate(self.root,sha,"0"*64)

    def test_cross_protocol_and_sensitivity_parent(self):
        m = dict(phase="sensitivity",mode="formal",config={},environment={},sources={},
                 binding=dict(controls_sha256="b"*64),dataset="D04",evaluation_sha256="e"*64)
        a = dict(meta=m,size=100,freeze_sha256="a"*64)
        b = dict(a,size=10000)
        evidence.compatible([a,b])
        for other in (a,dict(b,freeze_sha256="b"*64),dict(b,meta=dict(m,mode="development")),
                      dict(b,meta=dict(m,evaluation_sha256="c"*64)),
                      dict(b,meta=dict(m,config={"warmups":5})),dict(b,meta=dict(m,phase="evaluate"))):
            with self.assertRaises(Blocked):
                evidence.compatible([a,other])

    def test_offline_grid_alignment_and_identity(self):
        rows, groups = sensitivity.offline("D04")
        self.assertEqual(len(groups),9)
        self.assertEqual(len(rows),162)
        self.assertEqual(len({r["sample_sha256"] for r in groups}),9)
        expected = evidence.read(ROOT/"evidence/M2_VALIDATION.json")["datasets"]["D04"]["estimates"]
        primary = [r for r in rows if r["sample_size"]==1000 and r["seed"]==123]
        self.assertEqual(len(primary),18)
        for row in primary:
            self.assertFalse(row["changed_from_primary"])
            self.assertEqual(row["matches"],expected[row["case"]]["scalar_matches"])
        with self.assertRaises(Blocked):
            sensitivity.offline("D01")

    def test_timing_requires_formal_primary(self):
        args = Namespace(dataset="D04",approved_environment=CONTAINER,authorized_timed_sensitivity=True,
                         size=100,evaluation_id=self.root.name,confirmed_controls="a"*64,
                         manifest_sha256="b"*64,freeze_sha256="c"*64)
        with patch.object(sensitivity.runner,"controls",return_value={}), \
             patch.object(sensitivity,"validate",return_value=dict(meta=dict(phase="replay"))), \
             patch.object(sensitivity,"account") as client:
            with self.assertRaises(Blocked):
                sensitivity.timed_phase(args,self.root,{})
            args.authorized_timed_sensitivity=False
            with self.assertRaises(Blocked):
                sensitivity.timed_phase(args,self.root,{})
            client.assert_not_called()

    def test_deterministic_output_and_no_overwrite(self):
        data = {k:[] for k in report.TABLES}
        data.update(scope="incomplete",failures=[report.diagnose(self.root)])
        first,second = self.folder/"one",self.folder/"two"
        report.write_report(first,data)
        report.write_report(second,deepcopy(data))
        self.assertEqual(inventory(first),inventory(second))
        self.assertEqual(evidence.read(first/"manifest.json")["files"],inventory(first))
        with self.assertRaises(FileExistsError):
            report.write_report(first,data)

    def test_timed_path_retains_primary_threshold_and_uses_distinct_sample(self):
        from contextlib import ExitStack
        from unittest.mock import MagicMock
        from optimizer.datasets import encoded
        from optimizer.selector import Binding

        dataset, phases, a, b = evidence.reference("D02", held=True)
        saved = evidence.read(ROOT/"evidence/M2_VALIDATION.json")["datasets"]["D02"]["binding"]
        frame = Binding(**saved)
        primary = evidence.rebuild(frame,a,b)
        variant = evidence.rebuild(frame,a,b,100)
        cfg = dict(sample_size=1000, sample_seed=123, measured_repeats=1, warmups=0, order_seed=42)
        args = Namespace(dataset="D02", approved_environment=CONTAINER, authorized_timed_sensitivity=True,
                         size=100, evaluation_id=self.root.name, confirmed_controls="a"*64,
                         manifest_sha256="b"*64, freeze_sha256="c"*64)
        sample_hash = digest(encoded(evidence.sample_record(primary)))
        parent = dict(phase="evaluate",dataset="D02",environment={},config=cfg,calibration_id="fixture",
                      binding=dict(dataset=dataset["manifest"],controls_sha256=args.confirmed_controls),
                      files={"sample.json":sample_hash})
        meta = {}
        (self.folder/"container-id").write_text("fixture")
        with ExitStack() as stack:
            def fake(module, name, **kwargs):
                return stack.enter_context(patch.object(module,name,**kwargs))
            stack.enter_context(patch.object(sensitivity,"PRIVATE",self.folder))
            fake(sensitivity.runner,"controls",return_value=cfg)
            fake(sensitivity.runner,"environment",return_value={})
            fake(sensitivity.runner,"workloads",return_value=(phases["C"],phases["E"]))
            fake(sensitivity,"validate",return_value=dict(meta=parent,tenth=5))
            fake(sensitivity,"account",return_value=MagicMock())
            fake(sensitivity,"check_container")
            fake(sensitivity,"prepare_sample",side_effect=[(primary,1),(variant,2)])
            gate = fake(sensitivity,"verify_freeze",return_value=5)
            measure = fake(sensitivity,"measure")
            fake(sensitivity,"diagnostics")
            fake(sensitivity,"collection_digest",return_value=frame.uuid_sha256)
            sensitivity.timed_phase(args,self.root,meta)
            gate.assert_called_once()
            self.assertIs(measure.call_args.args[2],variant)
            self.assertEqual(measure.call_args.args[-1],5)
            self.assertEqual(len(measure.call_args.args[-2]),52)
            self.assertNotEqual(digest((self.root/"sample.json").read_bytes()),sample_hash)
            self.assertEqual(meta["sensitivity_size"],100)
            self.assertEqual(meta["binding"],parent["binding"])
            self.assertFalse((self.root/"frozen.json").exists())
