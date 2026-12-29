"""Run from repository root with Python. No GPU needed."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import auto_lod as lod


class AutoLodTests(unittest.TestCase):
    def test_camera_limits(self):
        pose = [0,0,0,0,0,1,0,1,0,60]
        anchor = dict(pose=pose,winner="both",when=lod.time.time())
        with patch.object(lod,"read_profile",return_value=anchor):
            def choose(x=.01,target=.02,fov=60):
                return lod.nearby(dict(profile=None,pose=[x,0,0,target,0,1,0,1,0,fov]))
            self.assertEqual(choose(),"both")
            self.assertIsNone(choose(0,0))
            self.assertIsNone(choose(.06,.06))
            self.assertIsNone(choose(target=.2))
            self.assertIsNone(choose(fov=61))
            anchor["when"] -= lod.DAY
            self.assertIsNone(choose())

    def test_no_replay(self):
        from unittest.mock import Mock, call
        s = Mock()
        err = dict(mse=1,mae8=0,tail8=0)
        s.measure.side_effect = [8,10]
        s.prefix.return_value = 10
        s.extend.return_value = (30,err)
        s.metric.return_value = (8,err)
        self.assertEqual(lod.reuse_tune(s,"shader")["winner"],"shader")
        self.assertEqual(s.measure.call_args_list,[call("shader"),call("default",True)])
        s.metric.assert_called_once_with("shader",True)
        s.measure.side_effect = [8,10]
        s.metric.return_value = (8,dict(err,tail8=.02))
        self.assertEqual(lod.reuse_tune(s,"shader")["winner"],"default")
        s.measure.side_effect = [10]
        self.assertEqual(lod.reuse_tune(s,"default")["ref_passes"],0)
        s.probe.assert_not_called()

    def test_paired_move(self):
        from unittest.mock import Mock, call
        s = Mock()
        err = dict(mse=1,mae8=0,tail8=0)
        s.prefix.return_value = 10
        s.extend.return_value = (30,err)
        s.metric.return_value = (8,err)
        d = lod.paired_tune(s,"texture")
        self.assertEqual(d["winner"],"texture")
        self.assertEqual(s.method_calls,[call.prefix(True),call.extend(),call.metric("texture",True)])
        s.metric.return_value = (9.2,err)
        s.measure.side_effect = [10.1,10]
        self.assertEqual(lod.paired_tune(s,"texture")["winner"],"default")
        s.metric.return_value = (5,dict(err,mse=1.02))
        self.assertEqual(lod.paired_tune(s,"texture")["winner"],"default")
        s.measure.side_effect = [10]
        self.assertEqual(lod.paired_tune(s,"default")["ref_passes"],0)

    def test_paired_first_view(self):
        from unittest.mock import Mock
        s = Mock()
        s.probe.side_effect = [1,2,3,1,2]
        s.measure.side_effect = [11,12]
        s.prefix.return_value = 10
        d = lod.paired_tune(s)
        self.assertEqual(d["winner"],"default")
        self.assertEqual(d["opponent"],"shader")
        s.extend.assert_not_called()
        s.prefix.assert_called_once_with(True)
        s.api = "dxr"
        s.probe.side_effect = [1,2,3,1,2]
        s.measure.side_effect = [9.4,9.8]
        self.assertEqual(lod.paired_tune(s)["ref_passes"],0)
        s.extend.assert_not_called()

    def test_load_interpolation(self):
        # A 21% load rise over the bracket gives 10% at its midpoint.
        self.assertAlmostEqual(lod.drift_ratio((8,0),(11,1),(9.68,2)),.8)
        self.assertIsNone(lod.drift_ratio((8,0),(10,1),(11,2)))
        self.assertIsNone(lod.drift_ratio((8,0),(10,0),(8,2)))

    def test_sparse_guard(self):
        from unittest.mock import Mock
        s = Mock(api="vulkan")
        s.measure.return_value = 8
        s.prefix.return_value = 10
        s.classify.return_value = (8,dict(mae8=.3,tail8=.001,mse=.002))
        for lhs,expected in [(1.009,"both"),(1.01,"default")]:
            s.sparse.return_value = (20,dict(tiles=200,lhs=lhs,rhs=1))
            self.assertEqual(lod.tile_tune(s,"both")["winner"],expected)
        s.classify.assert_called_with("both",compact=True)
        s.sparse.assert_called_with(compact=True)
        lod.tile_tune(s,"both",compact=False)
        s.classify.assert_called_with("both",compact=False)
        s.sparse.assert_called_with(compact=False)
        s.classify.return_value = (8,dict(mae8=.3,tail8=.01,mse=.002))
        self.assertEqual(lod.tile_tune(s,"both")["ref_passes"],0)

    def test_skipped_pixel_bound(self):
        for x in (-100,-1,0,1,100):
            for d in (-1,-.005,0,.005,1):
                self.assertLessEqual((x+d)**2-1.01*x*x,101*d*d+1e-10)

    def test_selector(self):
        def choose(times, mse=1, mae8=0, p99=0):
            return lod.select({
                "default": dict(ms=[100,100], mse=1, mae8=0, p99=0),
                "texture": dict(ms=times, mse=mse, mae8=mae8, p99=p99),
            })
        self.assertEqual(choose([90,91]), "texture")
        for ms in ([97,99],[65,101],[0,0],[80],[float("nan"),80]):
            self.assertEqual(choose(ms), "default")
        for limit in (dict(mse=1.02),dict(mae8=1.1),dict(p99=9)):
            self.assertEqual(choose([70,70], **limit), "default")

    def test_screened_candidates_and_quality_gate(self):
        session = unittest.mock.Mock()
        probe = dict(zip(lod.MODES,(100,90,80,85,75,70)))
        session.probe.side_effect = probe.get
        session.measure.side_effect = probe.get
        def metric(mode):
            if mode=="ref":
                return 300,None
            return probe[mode],dict(mse=1,mae8=.1,tail8=.01 if mode=="combo" else 0)
        session.metric.side_effect = metric
        result = lod.fast_tune(session)
        self.assertEqual(session.probe.call_count,12)
        self.assertEqual([c.args[0] for c in session.metric.call_args_list],
                         ["ref","default","texture","combo"])
        self.assertEqual(result["winner"],"texture")
        self.assertFalse(result["metrics"]["combo"]["safe"])
        self.assertTrue(all(len(c.args)==1 and c.args[0]!="combo"
                            for c in session.measure.call_args_list))

    def test_resident_readbacks(self):
        with unittest.mock.patch.object(lod,"evaluate",return_value={"winner":"shader"}):
            session = unittest.mock.Mock()
            session.measure.side_effect = lambda m,copy=False: 90 if m=="shader" else 100
            result = lod.tune(session)
            self.assertEqual(result["winner"],"shader")
            calls = [(call.args+(False,))[:2] for call in session.measure.call_args_list]
            self.assertEqual([m for m,copy in calls if copy],["ref",*lod.MODES])
            self.assertEqual(len(calls),17)
            self.assertEqual([m for m,_ in calls[-4:]],["default","shader","shader","default"])

    def test_confirmation(self):
        for audit,expected in (([90,91],"shader"),([90,105],"default"),([98,99],"default")):
            data = {"winner":"shader"}
            lod.confirm(data,[100,100],audit)
            self.assertEqual(data["pilot"],"shader")
            self.assertEqual(data["winner"],expected)

    def test_no_reference_without_a_speed_win(self):
        session = unittest.mock.Mock()
        session.probe.return_value = session.measure.return_value = 50
        result = lod.deferred_tune(session)
        self.assertEqual((result["winner"],result["ref_passes"]),("default",0))
        session.extend.assert_not_called()
        session.metric.assert_not_called()

    def test_resume_and_reject_on_error(self):
        session = unittest.mock.Mock()
        timing = dict(zip(lod.MODES,(100,90,95,95,80,85)))
        session.probe.side_effect = session.measure.side_effect = timing.get
        session.prefix.return_value = 100
        session.extend.return_value = 300,dict(mse=1,mae8=0,tail8=0)
        session.metric.side_effect = lambda m:(timing[m],dict(mse=2 if m=="quality" else 1,mae8=0,tail8=0))
        result = lod.deferred_tune(session)
        self.assertEqual((result["winner"],result["ref_passes"]),("shader",6))
        session.extend.assert_called_once()

    def test_revisit_window(self):
        for reverse in (False,True):
            session = unittest.mock.Mock()
            data = dict(when=10,swept=10,winner="shader",opponent="default")
            for i in range(4):
                session.measure.side_effect = lambda m,*args: 100 if m=="default" else (
                    110 if reverse and i==3 else 85)
                result = lod.revisit(session,data,lod.DAY+10+i)
            self.assertEqual(session.measure.call_count,6)
            self.assertEqual(result is None,reverse)
            self.assertEqual(data["when"],10 if reverse else lod.DAY+13)
            self.assertFalse(lod.eligible(data,7*lod.DAY+10))

    def test_expired_profile_round_trip(self):
        # Exercise the actual file updates, without waiting a day or needing a GPU.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root/"fixture.json"
            target = root/"image.pfm"
            old = lod.time.time()-lod.DAY-60
            with patch.object(lod,"CACHE",root), patch.object(lod,"identity",return_value=entry), \
                 patch.object(lod,"Session") as factory, patch.object(lod,"draw") as draw, \
                 patch.object(lod,"read_pfm",return_value=lod.np.zeros((1,1,3))) as read:
                source = root/"frame.pfm"
                source.touch()
                session = factory.return_value.__enter__.return_value
                session.path.return_value = source
                session.measure.side_effect = lambda m,*args: 100 if m=="default" else 85
                draw.return_value = read.return_value,85
                lod.save(entry,dict(winner="shader",opponent="default",when=old,swept=old))
                events = [lod.render("dxr",root,target)["event"] for _ in range(5)]
                self.assertEqual(events,["audit","deferred","deferred","audit","hit"])
                self.assertEqual(factory.call_count,2)
                self.assertEqual(session.measure.call_count,4)
                self.assertEqual(lod.read_profile(entry)["swept"],old)
                session.probe.assert_not_called()

    def test_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root/"entry.json"
            with patch.object(lod,"CACHE",root):
                lod.save(path,dict(winner="texture"))
                self.assertEqual(lod.cached(path),"texture")
                profile = lod.read_profile(path)
                lod.save(path,profile)
                self.assertEqual(lod.read_profile(path)["when"],profile["when"])
                path.write_text(json.dumps(dict(when=0,winner="shader")))
                self.assertIsNone(lod.cached(path))
                path.write_text("{")
                self.assertIsNone(lod.cached(path))

    def test_identity(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                lod.subprocess,"check_output",return_value="adapter1") as device:
            scene = Path(directory)/"scene.rt"
            asset = Path(directory)/"model.obj"
            asset.write_text("v 1 2 3")
            scene.write_text("obj wood model.obj")
            with patch.object(Path,"read_bytes",return_value=b"fixture"):
                key = lod.identity("dxr",scene)
                self.assertNotEqual(key,lod.identity("vulkan",scene))
                asset.write_text("v 1 2 333")
                self.assertNotEqual(key,lod.identity("dxr",scene))
                key = lod.identity("dxr",scene)
                device.return_value = "adapter2"
                self.assertNotEqual(key,lod.identity("dxr",scene))
                device.return_value = "adapter1\nadapter2"
                self.assertIsNone(lod.identity("dxr",scene))


if __name__ == "__main__":
    unittest.main()
