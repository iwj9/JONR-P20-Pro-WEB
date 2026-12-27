"""Zero-spam invariants, service orchestration, and Flask API guard tests."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from jonr_app import config, spec
from jonr_app.local_miio import SafeLocalMiio
from jonr_app.service import VacuumService
from server import create_app


class _DummyCloud:
    def __init__(self):
        self.cached_calls = 0
        self.actions = []

    def get_properties_cached(self, did, props, prefer_server=None):
        self.cached_calls += 1
        vals = {
            (2, 2): 9,
            (16, 1): 100,
            (17, 10): 0,
            (17, 13): 1,
            (17, 12): 1,
            (17, 36): 2006,
            (17, 32): json.dumps([{"type": "rollBrush", "used": 100, "mode": 2}]),
            (1, 4): "4.5.6_0805",
        }
        return vals, {(17, 11): -704220043}, "tw"

    def call_action(self, did, siid, aiid, in_params, prefer_server=None):
        self.actions.append((did, siid, aiid, in_params))
        return {"code": 0, "result": {"code": 0}}, "tw"


class _DummyLocal:
    def __init__(self, ip, token, did=""):
        self.calls = 0

    def get_safe_properties(self, props):
        self.calls += 1
        for p in props:
            assert p not in spec.FORBIDDEN_DIRECT_PROPS
        return {(17, 11): 0, (17, 21): True}


class TestZeroSpamAndApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = os.environ.get("JONR_DATA_DIR")
        os.environ["JONR_DATA_DIR"] = self._tmp.name
        config.save_config({"ip": "192.168.0.10", "token": "a" * 32, "did": "123456", "server": "tw"})

    def tearDown(self):
        if self._old_env is None:
            os.environ.pop("JONR_DATA_DIR", None)
        else:
            os.environ["JONR_DATA_DIR"] = self._old_env
        self._tmp.cleanup()

    def test_safe_local_miio_blocks_forbidden_props(self):
        dev = SafeLocalMiio("192.168.0.10", "a" * 32, "123456")
        with self.assertRaises(ValueError):
            dev.get_safe_properties([(2, 2), (17, 36)])
        with self.assertRaises(ValueError):
            dev.get_safe_properties([(17, 32)])

    def test_service_steady_state_polling_zero_local_calls(self):
        cloud = _DummyCloud()
        local_instances = []

        def make_local(ip, token, did=""):
            inst = _DummyLocal(ip, token, did)
            local_instances.append(inst)
            return inst

        svc = VacuumService(cloud_mod=cloud, local_factory=make_local)
        s1 = svc.get_status()
        s2 = svc.get_status()
        s3 = svc.get_status()

        self.assertEqual(cloud.cached_calls, 3)
        self.assertEqual(len(local_instances), 1)
        # Missing safe config props are fetched locally at most once, then cached!
        self.assertEqual(local_instances[0].calls, 1)
        self.assertEqual(s1["telemetry_source"], "cloud_cache")
        self.assertFalse(s1["is_moving"])
        self.assertTrue(any(a["code"] == 2006 for a in s3["alerts"]))

    def test_save_walls_thres_sends_4point_rect_json(self):
        cloud = _DummyCloud()
        svc = VacuumService(cloud_mod=cloud, local_factory=_DummyLocal)
        fake_map = {
            "meta": {"map_id": 1, "resolution": 5, "scale": 4, "width": 100, "height": 100, "x_min": 0, "y_max": 0, "ox": 40, "oy": 40},
            "data": {"map_id": 1, "resolution": 5, "walls": {"thres": [{"id": 0, "type": 2, "points": [[371, 330], [393, 330], [0, 0], [0, 0]], "raw_point": "371,330,393,330,0,0,0,0"}], "carpet": [], "virtualWalls": [], "mopWalls": []}},
            "walls_px": {},
        }
        with mock.patch.object(svc, "get_map", return_value=fake_map):
            svc.save_walls("thres", updates=[{"id": 0, "type": 2, "a": [371, 330], "b": [393, 330]}], deletes=[], wait_sec=0)
        did, siid, aiid, params = cloud.actions[-1]
        self.assertEqual((siid, aiid), (17, 54))
        body = json.loads(params[0])
        self.assertEqual(body["carpetlist"][0]["mode"], 2)
        self.assertEqual(body["carpetlist"][0]["point"], "371,330,393,330,393,334,371,334")

    def test_save_walls_thres_rect_mode_sends_custom_4point_rect(self):
        cloud = _DummyCloud()
        svc = VacuumService(cloud_mod=cloud, local_factory=_DummyLocal)
        fake_map = {
            "meta": {"map_id": 1, "resolution": 5, "scale": 4, "width": 100, "height": 100, "x_min": 0, "y_max": 0, "ox": 40, "oy": 40},
            "data": {"map_id": 1, "resolution": 5, "walls": {"thres": [], "carpet": [], "virtualWalls": [], "mopWalls": []}},
            "walls_px": {},
        }
        with mock.patch.object(svc, "get_map", return_value=fake_map):
            svc.save_walls("thres", adds=[{"type": 2, "shape": "rect", "pts": [100, 200, 140, 215]}], wait_sec=0)
        did, siid, aiid, params = cloud.actions[-1]
        self.assertEqual((siid, aiid), (17, 54))
        body = json.loads(params[0])
        self.assertEqual(body["carpetlist"][0]["mode"], 2)
        self.assertEqual(body["carpetlist"][0]["point"], "100,200,140,200,140,215,100,215")

    def test_flask_security_headers_and_status(self):
        cloud = _DummyCloud()
        svc = VacuumService(cloud_mod=cloud, local_factory=_DummyLocal)
        app = create_app(service=svc, port=5050)
        client = app.test_client()

        r_ok = client.get("/api/status", headers={"Host": "127.0.0.1:5050"})
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.get_json()["ok"])

        # Missing X-Requested-With on POST must be blocked (403)
        r_csrf = client.post(
            "/api/action",
            json={"name": "start"},
            headers={"Host": "127.0.0.1:5050"},
        )
        self.assertEqual(r_csrf.status_code, 403)


if __name__ == "__main__":
    unittest.main()
