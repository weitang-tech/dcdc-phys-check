"""A/B 同口径 diff 算子单测（stdlib unittest，兼容 pytest）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.metrics import g1_diff  # noqa: E402


def _result(kind="input", cap="C1", ok=True, loop=10.0, copper=8.0, area=5.0, vias=0,
            vin=3.0, gnd=5.0, vout=None, ic_br=1.0, ind_br=None, cap_br=0.6,
            thick=1.6, blocked=None, candidates=None):
    r = {
        "ok": ok, "kind": kind, "cap": cap, "board_thickness_mm": thick,
        "blocked_bodies": blocked or [],
        "loop_path_mm": loop, "copper_mm": copper, "loop_area_mm2": area,
        "loop_via_count": vias, "gnd_mm": gnd, "cap_bridge_mm": cap_br,
        "candidates": candidates or [],
    }
    if kind == "input":
        r["vin_mm"] = vin
        r["ic_bridge_mm"] = ic_br
    else:
        r["vout_mm"] = vout if vout is not None else vin
        r["ind_bridge_mm"] = ind_br if ind_br is not None else ic_br
    return r


class TestG1Diff(unittest.TestCase):

    def test_comparable_delta_and_direction(self):
        a = _result(loop=10.0, copper=8.0, area=5.0, vias=0, vin=3.0, gnd=5.0)
        b = _result(loop=8.0, copper=6.5, area=4.0, vias=2, vin=2.5, gnd=4.0)
        out = g1_diff.diff(a, b)

        self.assertTrue(out["comparable"])
        self.assertFalse(out["partial"])
        self.assertEqual(out["mismatches"], [])

        p = out["primary"]
        self.assertEqual(p["delta"]["loop_path_mm"], -2.0)
        self.assertEqual(p["direction"]["loop_path_mm"], "shorter")
        self.assertEqual(p["delta"]["copper_mm"], -1.5)
        self.assertEqual(p["direction"]["copper_mm"], "shorter")
        self.assertEqual(p["delta"]["loop_area_mm2"], -1.0)
        self.assertEqual(p["direction"]["loop_area_mm2"], "smaller")
        self.assertEqual(p["delta"]["loop_via_count"], 2)
        self.assertEqual(p["direction"]["loop_via_count"], "more")
        self.assertEqual(p["delta"]["segments"]["vin"], -0.5)
        self.assertEqual(p["delta"]["segments"]["gnd"], -1.0)
        self.assertEqual(p["delta"]["bridges"]["cap"], 0.0)
        # 百分比：分母取 A 侧原值；A 为 0（孔数）留空
        self.assertEqual(p["delta_pct"]["loop_path_mm"], -0.2)
        self.assertEqual(p["delta_pct"]["loop_area_mm2"], -0.2)
        self.assertIsNone(p["delta_pct"]["loop_via_count"])

    def test_thickness_missing_blocks(self):
        # 一侧 2 孔但板厚 0（缺板厚）：物理不可能组合，判不可比；两侧同时缺也触发。
        a = _result(vias=2, thick=0.0, loop=15.7)
        b = _result(vias=2, thick=0.0, loop=12.0)
        out = g1_diff.diff(a, b)
        self.assertFalse(out["comparable"])
        self.assertIn("thickness_missing", out["mismatches"])
        self.assertIsNone(out["primary"]["delta"]["loop_path_mm"])
        self.assertIsNone(out["primary"]["delta_pct"]["loop_path_mm"])

    def test_thickness_missing_one_side(self):
        a = _result(vias=0, thick=1.6)
        b = _result(vias=2, thick=0.0)
        out = g1_diff.diff(a, b)
        self.assertFalse(out["comparable"])
        self.assertIn("thickness_missing", out["mismatches"])

    def test_area_larger_and_same(self):
        a = _result(area=4.0, loop=7.0)
        b = _result(area=6.0, loop=7.0)
        out = g1_diff.diff(a, b)
        self.assertEqual(out["primary"]["direction"]["loop_area_mm2"], "larger")
        self.assertEqual(out["primary"]["direction"]["loop_path_mm"], "same")

    def test_mismatch_cap_not_comparable(self):
        a = _result(cap="C1")
        b = _result(cap="C2")
        out = g1_diff.diff(a, b)

        self.assertFalse(out["comparable"])
        self.assertTrue(any("cap" in m for m in out["mismatches"]))
        p = out["primary"]
        self.assertIsNone(p["delta"]["loop_path_mm"])
        self.assertIsNone(p["delta"]["loop_area_mm2"])
        self.assertIsNone(p["direction"]["loop_path_mm"])
        # 原值保留
        self.assertEqual(p["a"]["loop_path_mm"], 10.0)
        self.assertEqual(p["b"]["loop_path_mm"], 10.0)

    def test_mismatch_thickness_blocking(self):
        a = _result(thick=1.6)
        b = _result(thick=1.0)
        out = g1_diff.diff(a, b)
        self.assertFalse(out["comparable"])
        self.assertTrue(any("board_thickness" in m for m in out["mismatches"]))
        self.assertIsNone(out["primary"]["delta"]["loop_path_mm"])

    def test_blocked_body_diff_is_warning_not_blocking(self):
        c = _result(blocked=[{"blocker": "L1"}], loop=12.0, area=13.0)
        d = _result(blocked=None, loop=9.0, area=11.0)
        out = g1_diff.diff(c, d)
        # 绕本体状态不同只作提示，不阻断出数。
        self.assertTrue(out["comparable"])
        self.assertEqual(out["mismatches"], [])
        self.assertTrue(any("blocked_bodies" in w for w in out["warnings"]))
        self.assertEqual(out["primary"]["delta"]["loop_path_mm"], -3.0)
        self.assertEqual(out["primary"]["delta"]["loop_area_mm2"], -2.0)
        self.assertEqual(out["primary"]["direction"]["loop_path_mm"], "shorter")

    def test_mismatch_kind(self):
        a = _result(kind="input")
        b = _result(kind="output", vout=3.0)
        out = g1_diff.diff(a, b)
        self.assertFalse(out["comparable"])
        self.assertTrue(any("kind" in m for m in out["mismatches"]))

    def test_partial_one_side_failed(self):
        a = _result(ok=False, loop=None, area=None)
        b = _result(ok=True)
        out = g1_diff.diff(a, b)
        self.assertTrue(out["partial"])
        # 口径仍一致，可比；失败侧量留空
        self.assertTrue(out["comparable"])
        self.assertIsNone(out["primary"]["delta"]["loop_path_mm"])

    def test_candidate_pairing(self):
        ca = {"cap": "C2", "cap_value": "10uF", "loop_path_mm": 13.0, "copper_mm": 11.0,
              "loop_area_mm2": 7.0, "loop_via_count": 0, "via_vdrop_mm": 0.0,
              "segments": [{"label": "vin", "mm": 4.0, "vias": 0},
                           {"label": "gnd", "mm": 7.0, "vias": 0}],
              "bridges": [{"label": "ic", "mm": 1.0}, {"label": "cap", "mm": 0.6}]}
        cb = {"cap": "C2", "cap_value": "10uF", "loop_path_mm": 11.0, "copper_mm": 9.0,
              "loop_area_mm2": 6.0, "loop_via_count": 0, "via_vdrop_mm": 0.0,
              "segments": [{"label": "vin", "mm": 3.5, "vias": 0},
                           {"label": "gnd", "mm": 5.5, "vias": 0}],
              "bridges": [{"label": "ic", "mm": 1.0}, {"label": "cap", "mm": 0.6}]}
        a = _result(candidates=[ca])
        b = _result(candidates=[cb])
        out = g1_diff.diff(a, b)
        self.assertEqual(len(out["candidates"]), 1)
        c = out["candidates"][0]
        self.assertEqual(c["cap"], "C2")
        self.assertEqual(c["delta"]["loop_path_mm"], -2.0)
        self.assertEqual(c["delta"]["segments"]["gnd"], -1.5)

    def test_missing_candidate_one_side(self):
        ca = {"cap": "C2", "loop_path_mm": 13.0, "copper_mm": 11.0, "loop_area_mm2": 7.0,
              "loop_via_count": 0, "segments": [], "bridges": []}
        a = _result(candidates=[ca])
        b = _result(candidates=[])
        out = g1_diff.diff(a, b)
        self.assertEqual(len(out["candidates"]), 1)
        c = out["candidates"][0]
        self.assertIsNone(c["delta"]["loop_path_mm"])
        self.assertEqual(c["a"]["loop_path_mm"], 13.0)
        self.assertIsNone(c["b"]["loop_path_mm"])


if __name__ == "__main__":
    unittest.main()
