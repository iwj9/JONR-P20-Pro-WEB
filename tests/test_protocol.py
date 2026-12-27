"""Unit tests for protocol, 4-point doorsill geometry, carpets, and 10-zone encoding."""
from __future__ import annotations

import base64
import unittest

from jonr_app import protocol as proto


class TestDoorsillGeometry(unittest.TestCase):
    def test_horizontal_gatestone_20cm_rect(self):
        # Horizontal segment (371, 330) -> (393, 330), type=2 (20cm -> 4 units at 5cm/px)
        rect = proto.doorsill_rect_from_segment([371, 330], [393, 330], dtype=2, resolution_cm=5)
        self.assertEqual(rect, [[371, 330], [393, 330], [393, 334], [371, 334]])
        self.assertEqual(
            proto.point_list_to_str(rect),
            "371,330,393,330,393,334,371,334",
        )

    def test_vertical_pushpull_10cm_rect(self):
        # Vertical segment (100, 200) -> (100, 240), type=1 (10cm -> 2 units at 5cm/px)
        rect = proto.doorsill_rect_from_segment([100, 200], [100, 240], dtype=1, resolution_cm=5)
        # angle = +90 deg -> ox = -2, oy = 0
        self.assertEqual(rect, [[100, 200], [100, 240], [98, 240], [98, 200]])

    def test_diagonal_45_deg_rect(self):
        rect = proto.doorsill_rect_from_segment([100, 100], [120, 120], dtype=2, resolution_cm=5)
        self.assertEqual(len(rect), 4)
        # ox = -4*sin(45) = -2.83 -> -3, oy = +4*cos(45) = +2.83 -> +3
        self.assertEqual(rect[2], [117, 123])
        self.assertEqual(rect[3], [97, 103])

    def test_detects_legacy_broken_doorsills_and_preserves_raw_point(self):
        raw_str = "0,2,371,330,393,330,0,0,0,0;1,2,483,340,501,340,0,0,0,0;"
        b64 = base64.b64encode(raw_str.encode()).decode()
        entries = proto.decode_wall_field(b64, leading=2)
        self.assertEqual(len(entries), 2)
        self.assertTrue(proto.is_legacy_broken_doorsill(entries[0]["points"]))
        self.assertEqual(entries[0]["raw_point"], "371,330,393,330,0,0,0,0")

        valid_rect = [[371, 330], [393, 330], [393, 334], [371, 334]]
        self.assertFalse(proto.is_legacy_broken_doorsill(valid_rect))


class TestCarpetsAndZones(unittest.TestCase):
    def test_carpet_overlap_detection(self):
        r1 = proto.rect_from_corners(10, 10, 50, 50)
        r2 = proto.rect_from_corners(40, 40, 80, 80)
        r3 = proto.rect_from_corners(60, 10, 90, 50)
        self.assertFalse(proto.are_carpets_non_overlapping([r1, r2]))
        self.assertTrue(proto.are_carpets_non_overlapping([r1, r3]))

    def test_encode_10_zones(self):
        rects = [[10 + i, 20 + i, 30 + i, 40 + i] for i in range(10)]
        encoded = proto.encode_zones(rects)
        self.assertEqual(len(encoded), 80)
        with self.assertRaises(ValueError):
            proto.encode_zones(rects + [[0, 0, 10, 10]])

    def test_coord_roundtrip(self):
        meta = {"scale": 4, "width": 100, "height": 80, "x_min": 200, "y_max": 300, "ox": 40, "oy": 40}
        px, py = proto.scene_to_px(350, 420, meta)
        sx, sy = proto.px_to_scene(px, py, meta)
        self.assertAlmostEqual(sx, 350.0, places=6)
        self.assertAlmostEqual(sy, 420.0, places=6)


if __name__ == "__main__":
    unittest.main()
