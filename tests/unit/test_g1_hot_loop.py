"""G1 热回路度量单测（stdlib unittest，兼容 pytest）。"""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.metrics import g1_hot_loop  # noqa: E402

CASES = _ROOT / "tests" / "fixtures" / "cases.json"
TOL = 1e-3


def _r1_board(with_via: bool = False) -> dict:
    lines = [
        {"net": "GND", "layer": "1", "width": 1.0, "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 10.0},
    ]
    if with_via:
        lines += [
            {"net": "VIN", "layer": "1", "width": 1.0, "x1": 0.0, "y1": 10.0, "x2": 0.0, "y2": 5.0},
            {"net": "VIN", "layer": "1", "width": 1.0, "x1": 0.0, "y1": 5.0, "x2": 0.0, "y2": 0.0},
        ]
        vias = [{"net": "VIN", "x": 0.0, "y": 5.0}]
    else:
        lines.insert(0, {"net": "VIN", "layer": "1", "width": 1.0, "x1": 0.0, "y1": 10.0, "x2": 0.0, "y2": 0.0})
        vias = []
    return {
        "components": [
            {"designator": "U1", "pads": [
                {"number": "2", "net": "VIN", "x": 0.0, "y": 0.0},
                {"number": "3", "net": "SW", "x": 2.5, "y": 0.0},
                {"number": "4", "net": "GND", "x": 5.0, "y": 0.0},
            ]},
            {"designator": "C1", "pads": [
                {"number": "2", "net": "VIN", "x": 0.0, "y": 10.0},
                {"number": "1", "net": "GND", "x": 5.0, "y": 10.0},
            ]},
        ],
        "lines": lines,
        "vias": vias,
        "pours": [],
    }


ROLES = {"ic": "U1", "input_caps": ["C1"], "sw_net": "SW", "vin_net": "VIN", "gnd_net": "GND"}
ROLES_OUT = {"ic": "U1", "inductor": "L1", "out_caps": ["C1"], "sw_net": "SW",
             "vout_net": "VOUT", "gnd_net": "GND"}


def _multi_board() -> dict:
    """多脚芯片板：U1 除 VIN/SW/GND 外带 VCC/$1N4，模拟真板多脚情形。"""
    return {
        "components": [
            {"designator": "U1", "pads": [
                {"number": "2", "net": "VIN", "x": 0.0, "y": 0.0},
                {"number": "3", "net": "SW", "x": 2.5, "y": 0.0},
                {"number": "4", "net": "GND", "x": 5.0, "y": 0.0},
                {"number": "7", "net": "VCC", "x": 7.5, "y": 0.0},
                {"number": "1", "net": "$1N4", "x": 10.0, "y": 0.0}]},
            {"designator": "C1", "pads": [
                {"number": "2", "net": "VIN", "x": 0.0, "y": 10.0},
                {"number": "1", "net": "GND", "x": 5.0, "y": 10.0}]},
            {"designator": "L1", "pads": [
                {"number": "2", "net": "SW", "x": 2.5, "y": 2.5},
                {"number": "1", "net": "VOUT", "x": 5.0, "y": 2.5}]}],
        "lines": [
            {"net": "VIN", "layer": "1", "width": 1.0, "x1": 0.0, "y1": 10.0, "x2": 0.0, "y2": 0.0},
            {"net": "GND", "layer": "1", "width": 1.0, "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 10.0}],
        "vias": [], "pours": [],
    }


def _output_board() -> dict:
    return {
        "components": [
            {"designator": "U1", "pads": [
                {"number": "2", "net": "VIN", "x": -1.0, "y": 1.5},
                {"number": "3", "net": "SW", "x": -0.2, "y": 0.8},
                {"number": "4", "net": "GND", "x": 0.5, "y": 2.5}]},
            {"designator": "L1", "pads": [
                {"number": "2", "net": "SW", "x": 0.0, "y": 0.0},
                {"number": "1", "net": "VOUT", "x": 3.0, "y": 0.0}]},
            {"designator": "C1", "pads": [
                {"number": "2", "net": "VOUT", "x": 5.0, "y": 1.5},
                {"number": "1", "net": "GND", "x": 3.5, "y": 3.5}]},
        ],
        "lines": [
            {"net": "SW", "layer": "1", "width": 1.0, "x1": -0.2, "y1": 0.8, "x2": 0.0, "y2": 0.0},
            {"net": "VOUT", "layer": "1", "width": 1.0, "x1": 3.0, "y1": 0.0, "x2": 5.0, "y2": 1.5},
            {"net": "GND", "layer": "1", "width": 1.0, "x1": 0.5, "y1": 2.5, "x2": 3.5, "y2": 3.5},
        ],
        "vias": [], "pours": [],
    }


class TestG1HotLoop(unittest.TestCase):
    def test_samples(self) -> None:
        data = json.loads(CASES.read_text(encoding="utf-8"))
        for case in data["cases"]:
            expect = case["expect"]
            res = g1_hot_loop.analyze(case["board"], case["roles"])
            self.assertEqual(res["ok"], expect["ok"], case["id"])
            if not expect["ok"]:
                self.assertEqual(res["error"], expect["error"], case["id"])
                continue
            self.assertAlmostEqual(res["loop_path_mm"], expect["loop_path_mm"], delta=TOL, msg=case["id"])
            self.assertAlmostEqual(res["loop_area_mm2"], expect["loop_area_mm2"], delta=TOL, msg=case["id"])
            self.assertEqual(res["loop_via_count"], expect["loop_via_count"], case["id"])
            self.assertEqual(len(res["candidates"]), len(expect["candidates"]), case["id"])
            for got, exp in zip(res["candidates"], expect["candidates"]):
                self.assertEqual(got["cap"], exp["cap"])
                self.assertAlmostEqual(got["loop_path_mm"], exp["loop_path_mm"], delta=TOL)
                self.assertAlmostEqual(got["loop_area_mm2"], exp["loop_area_mm2"], delta=TOL)
                self.assertEqual(got["loop_via_count"], exp["loop_via_count"])

    def test_via_count(self) -> None:
        res = g1_hot_loop.analyze(_r1_board(with_via=True), ROLES)
        self.assertTrue(res["ok"])
        self.assertEqual(res["loop_via_count"], 1)
        self.assertAlmostEqual(res["loop_path_mm"], 25.0, delta=TOL)

    def test_thickness_missing_flag(self) -> None:
        # 有孔而板厚缺省 0：置缺失标记，垂直段不计。
        res = g1_hot_loop.analyze(_r1_board(with_via=True), ROLES)
        self.assertTrue(res["thickness_missing"])
        self.assertEqual(res["via_vdrop_mm"], 0.0)
        # 显式给板厚 1.6：不缺失，垂直段 = 1.6 × 1 孔。
        res = g1_hot_loop.analyze(_r1_board(with_via=True), ROLES, thickness_mm=1.6)
        self.assertFalse(res["thickness_missing"])
        self.assertAlmostEqual(res["via_vdrop_mm"], 1.6, delta=TOL)
        self.assertAlmostEqual(res["loop_path_mm"], 26.6, delta=TOL)
        # 无孔板不缺板厚。
        res0 = g1_hot_loop.analyze(_r1_board(with_via=False), ROLES)
        self.assertFalse(res0["thickness_missing"])

    def test_self_intersecting(self) -> None:
        # 锚点顺序围成蝴蝶结（对角线交叉），面积分支应判自交
        anchors = [
            {"x": 0.0, "y": 0.0}, {"x": 2.5, "y": 0.0}, {"x": 5.0, "y": 0.0},
            {"x": 0.0, "y": 10.0}, {"x": 5.0, "y": 10.0},
        ]
        area, err = g1_hot_loop._loop_area(anchors)
        self.assertIsNone(area)
        self.assertEqual(err, "self_intersecting")

    def _rect(self, cx: float, cy: float, w: float, h: float) -> list:
        return [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2),
                (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]

    def test_pad_by_net_prefers_perimeter_over_internal_pad(self) -> None:
        # 同网 GND：外围小引脚 + 内部大散热盘；锚点应取外围脚，不取中心盘。
        comp = {"pads": [
            {"number": "9", "net": "GND", "x": 21.7, "y": 16.7,
             "outline": self._rect(21.7, 16.7, 3.1, 2.3)},
            {"number": "5", "net": "GND", "x": 19.8, "y": 14.0,
             "outline": self._rect(19.8, 14.0, 0.63, 1.86)},
        ]}
        pad = g1_hot_loop._pad_by_net(comp, "GND")
        self.assertEqual(pad["number"], "5")

    def test_invalid_coordinate(self) -> None:
        board = _r1_board()
        board["components"][0]["pads"][0]["x"] = float("nan")
        res = g1_hot_loop.analyze(board, ROLES)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid_coordinate")

    def test_invalid_input(self) -> None:
        bad_roles = {"input_caps": ["C1"], "sw_net": "SW", "vin_net": "VIN", "gnd_net": "GND"}
        res = g1_hot_loop.analyze(_r1_board(), bad_roles)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid_input")

    def test_pour_covers_same_net(self) -> None:
        # VIN 段无走线，靠铺铜连通；铺铜内按可见性最短路计长度（矩形内垂直 10 mm）
        board = {
            "components": [
                {"designator": "U1", "pads": [
                    {"number": "2", "net": "VIN", "x": 0.0, "y": 0.0},
                    {"number": "3", "net": "SW", "x": 2.5, "y": 0.0},
                    {"number": "4", "net": "GND", "x": 5.0, "y": 0.0},
                ]},
                {"designator": "C1", "pads": [
                    {"number": "2", "net": "VIN", "x": 0.0, "y": 10.0},
                    {"number": "1", "net": "GND", "x": 5.0, "y": 10.0},
                ]},
            ],
            "lines": [
                {"net": "GND", "layer": "1", "width": 1.0, "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 10.0},
            ],
            "vias": [],
            "pours": [{
                "net": "VIN", "layer": "1",
                "polygon": {"outer": [[-1.0, -1.0], [1.0, -1.0], [1.0, 11.0], [-1.0, 11.0]]},
            }],
        }
        res = g1_hot_loop.analyze(board, ROLES)
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(res["loop_path_mm"], 25.0, delta=TOL)
        self.assertAlmostEqual(res["loop_area_mm2"], 50.0, delta=TOL)

    def test_cross_island_uses_via_bridge(self) -> None:
        # 顶层上下两块 GND 铜皮被槽隔开；底层大铜皮 + 2 过孔桥接。
        # 同层不可达，放开跨层桥接后经 2 孔连通。
        board = {
            "components": [
                {"designator": "U1", "pads": [
                    {"number": "2", "net": "VIN", "layer": "1", "x": 0.0, "y": 0.0},
                    {"number": "3", "net": "SW", "layer": "1", "x": 2.5, "y": 0.0},
                    {"number": "4", "net": "GND", "layer": "1", "x": 5.0, "y": 0.0},
                ]},
                {"designator": "C1", "pads": [
                    {"number": "2", "net": "VIN", "layer": "1", "x": 0.0, "y": 10.0},
                    {"number": "1", "net": "GND", "layer": "1", "x": 5.0, "y": 10.0},
                ]},
            ],
            "lines": [
                {"net": "VIN", "layer": "1", "width": 1.0, "x1": 0.0, "y1": 0.0, "x2": 0.0, "y2": 10.0},
            ],
            "vias": [{"net": "GND", "x": 5.0, "y": 1.0},
                     {"net": "GND", "x": 5.0, "y": 9.0}],
            "pours": [
                {"net": "GND", "layer": "1",
                 "polygon": {"outer": [[4.0, -1.0], [6.0, -1.0], [6.0, 1.0], [4.0, 1.0]]}},
                {"net": "GND", "layer": "1",
                 "polygon": {"outer": [[4.0, 9.0], [6.0, 9.0], [6.0, 11.0], [4.0, 11.0]]}},
                {"net": "GND", "layer": "2",
                 "polygon": {"outer": [[-2.0, -2.0], [7.0, -2.0], [7.0, 12.0], [-2.0, 12.0]]}},
            ],
        }
        res = g1_hot_loop.analyze(board, ROLES)
        self.assertTrue(res["ok"])
        self.assertEqual(res["loop_via_count"], 2)

    def test_same_layer_skips_via_bridge(self) -> None:
        # 同一顶层 GND 铜皮内两点连通：同层可达，不允许经底层换层绕行，过孔数为 0。
        board = {
            "components": [
                {"designator": "U1", "pads": [
                    {"number": "2", "net": "VIN", "layer": "1", "x": 0.0, "y": 0.0},
                    {"number": "3", "net": "SW", "layer": "1", "x": 2.5, "y": 0.0},
                    {"number": "4", "net": "GND", "layer": "1", "x": 5.0, "y": 0.0},
                ]},
                {"designator": "C1", "pads": [
                    {"number": "2", "net": "VIN", "layer": "1", "x": 0.0, "y": 10.0},
                    {"number": "1", "net": "GND", "layer": "1", "x": 5.0, "y": 10.0},
                ]},
            ],
            "lines": [
                {"net": "VIN", "layer": "1", "width": 1.0, "x1": 0.0, "y1": 0.0, "x2": 0.0, "y2": 10.0},
            ],
            "vias": [{"net": "GND", "x": 5.0, "y": 1.0},
                     {"net": "GND", "x": 5.0, "y": 9.0}],
            "pours": [
                {"net": "GND", "layer": "1",
                 "polygon": {"outer": [[4.0, -1.0], [6.0, -1.0], [6.0, 11.0], [4.0, 11.0]]}},
                {"net": "GND", "layer": "2",
                 "polygon": {"outer": [[-2.0, -2.0], [7.0, -2.0], [7.0, 12.0], [-2.0, 12.0]]}},
            ],
        }
        res = g1_hot_loop.analyze(board, ROLES)
        self.assertTrue(res["ok"])
        self.assertEqual(res["loop_via_count"], 0)

    def test_net_isolation(self) -> None:
        # VIN 走线缺失时，不得借 GND 网络的重合点连通
        board = _r1_board()
        board["lines"] = [l for l in board["lines"] if l["net"] == "GND"]
        res = g1_hot_loop.analyze(board, ROLES)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "disconnected_loop")

    def test_route_around_inductor(self) -> None:
        # 回流边穿电感禁区凸包：绕行到本体外后多边形应合法、面积为正
        from shapely.geometry import Polygon
        obstacle = [(1.0, -1.0), (1.0, 1.0), (4.0, 1.0), (4.0, -1.0)]
        anchors = [
            {"x": 1.5, "y": 0.0, "designator": "L1"},
            {"x": 3.5, "y": 0.0, "designator": "L1"},
            {"x": 6.0, "y": 1.0, "designator": "C1"},
            {"x": 6.0, "y": -2.0, "designator": "C1"},
            {"x": 0.0, "y": 2.0, "designator": "U1"},
        ]
        routed, _ = g1_hot_loop._route_envelope(anchors, obstacle)
        poly = Polygon(routed)
        self.assertTrue(poly.is_valid)
        self.assertGreater(poly.area, 0.0)

    def test_output_spec(self) -> None:
        # 输出回路规格：IC + 电感 + 输出电容，段/桥/面积字段映射正确
        res = g1_hot_loop.analyze(_output_board(), ROLES_OUT)
        self.assertTrue(res["ok"])
        self.assertEqual(res["kind"], "output")
        self.assertAlmostEqual(res["sw_mm"], 0.824621, delta=TOL)
        self.assertAlmostEqual(res["vout_mm"], 2.5, delta=TOL)
        self.assertAlmostEqual(res["gnd_mm"], 3.162278, delta=TOL)
        self.assertAlmostEqual(res["ind_bridge_mm"], 3.0, delta=TOL)
        self.assertAlmostEqual(res["cap_bridge_mm"], 2.5, delta=TOL)
        self.assertAlmostEqual(res["loop_path_mm"], 11.986899, delta=TOL)
        self.assertAlmostEqual(res["loop_area_mm2"], 12.325, delta=TOL)
        self.assertEqual(res["loop_via_count"], 0)

    def test_candidate_segments_balanced(self) -> None:
        # candidates 透传 segments/bridges；分段+桥+过孔垂直段 == 回路总长（容差 1e-6）
        def _primary_balance(r):
            seg = ((r.get("vin_mm") or 0.0) + (r.get("vout_mm") or 0.0)
                   + (r.get("gnd_mm") or 0.0) + (r.get("sw_mm") or 0.0))
            br = ((r.get("ind_bridge_mm") or 0.0)
                  + (r.get("cap_bridge_mm") or 0.0))
            return seg + br + r["via_vdrop_mm"], r["loop_path_mm"]

        for board, roles in ((_r1_board(), ROLES), (_output_board(), ROLES_OUT)):
            res = g1_hot_loop.analyze(board, roles)
            self.assertTrue(res["ok"])
            bal, loop = _primary_balance(res)
            self.assertAlmostEqual(bal, loop, delta=1e-4)
            for cand in res["candidates"]:
                self.assertIn("segments", cand)
                self.assertIn("bridges", cand)
                for s in cand["segments"]:
                    self.assertIn("label", s)
                    self.assertIn("mm", s)
                    self.assertIn("vias", s)
                for b in cand["bridges"]:
                    self.assertIn("label", b)
                    self.assertIn("mm", b)
                c_bal = (sum(s["mm"] for s in cand["segments"])
                         + sum(b["mm"] for b in cand["bridges"]) + cand["via_vdrop_mm"])
                self.assertAlmostEqual(c_bal, cand["loop_path_mm"], delta=1e-4)

    # ---- 023 P0：位号级 roles 归一化与网络反查 ----
    def _compare_fields(self, a, b, fields):
        for k in fields:
            self.assertAlmostEqual(a[k], b[k], delta=TOL, msg=k)

    def test_A1_designator_roles_match_network_roles(self) -> None:
        # A1 硬门槛：位号级 roles（不填网络名）与网络级结果逐位一致。
        in_fields = ["loop_path_mm", "loop_area_mm2", "copper_mm", "loop_via_count",
                     "vin_mm", "gnd_mm", "cap_bridge_mm"]
        net_in = g1_hot_loop.analyze(_r1_board(), ROLES)
        des_in = g1_hot_loop.analyze(_r1_board(), {"ic": "U1", "input_caps": ["C1"]})
        self.assertTrue(des_in["ok"])
        self._compare_fields(net_in, des_in, in_fields)

        # 新键 caps → input_caps 映射同口径。
        des_caps = g1_hot_loop.analyze(_r1_board(), {"ic": "U1", "caps": ["C1"]})
        self._compare_fields(net_in, des_caps, in_fields)

        out_fields = ["loop_path_mm", "loop_area_mm2", "copper_mm", "loop_via_count",
                      "sw_mm", "vout_mm", "gnd_mm", "ind_bridge_mm", "cap_bridge_mm"]
        net_out = g1_hot_loop.analyze(_output_board(), ROLES_OUT)
        des_out = g1_hot_loop.analyze(_output_board(),
                                      {"ic": "U1", "inductor": "L1", "out_caps": ["C1"]})
        self.assertTrue(des_out["ok"])
        self._compare_fields(net_out, des_out, out_fields)

    def test_A2_net_rename_lookup_survives_dead_net_name_breaks(self) -> None:
        # A2：SW 改名 SW_X，位号级反查仍跑通；写死旧网络名 SW 的旧 roles 断裂。
        # SW 脚归属输出/电感侧，按输出板验证。
        board = _output_board()
        for comp in board["components"]:
            for pad in comp["pads"]:
                if pad["net"] == "SW":
                    pad["net"] = "SW_X"
        for line in board["lines"]:
            if line["net"] == "SW":
                line["net"] = "SW_X"
        des = g1_hot_loop.analyze(board, {"ic": "U1", "inductor": "L1", "out_caps": ["C1"]})
        self.assertTrue(des["ok"], des.get("note"))
        dead = g1_hot_loop.analyze(board, ROLES_OUT)
        self.assertFalse(dead["ok"])
        self.assertEqual(dead["error"], "missing_anchor")

    def test_A3_unknown_ic_designator(self) -> None:
        # A3：ic 位号写错 → missing_anchor，报错点名，不抛栈。
        res = g1_hot_loop.analyze(_r1_board(), {"ic": "U9", "input_caps": ["C1"]})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "missing_anchor")
        self.assertIn("U9", res["note"])

    def test_A4_orphan_cap_skipped_with_note(self) -> None:
        # A4：混入一颗与芯片无网络交集的电容，跳过并提示，主回路仍出数。
        board = _r1_board()
        board["components"].append({
            "designator": "C2",
            "pads": [
                {"number": "2", "net": "VCC", "x": 8.0, "y": 0.0},
                {"number": "1", "net": "VCC", "x": 8.0, "y": 10.0},
            ],
        })
        res = g1_hot_loop.analyze(board, {"ic": "U1", "input_caps": ["C1", "C2"]})
        self.assertTrue(res["ok"], res.get("note"))
        self.assertIn("C2", res["note"])
        self.assertEqual(res["cap"], "C1")

    def test_input_sw_relation_via_inductor(self):
        # P0-1：input 带电感参照，关系法 IC∩L1 反查 SW；多脚芯片排除法不唯一也能过。
        des = g1_hot_loop.analyze(
            _multi_board(),
            {"kind": "input", "ic": "U1", "inductor": "L1", "input_caps": ["C1"]})
        self.assertTrue(des["ok"], des.get("note"))

    def test_input_sw_exclusion_not_unique_degrades(self):
        # A8：无电感参照、排除法剩余不唯一 → invalid_input，note 点名"补 inductor
        # 或显式 sw_net"，并列出候选网络。
        board = _multi_board()
        board["components"] = [c for c in board["components"] if c["designator"] != "L1"]
        res = g1_hot_loop.analyze(board, {"kind": "input", "ic": "U1", "input_caps": ["C1"]})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "invalid_input")
        self.assertIn("inductor", res["note"])
        self.assertIn("sw_net", res["note"])
        self.assertIn("VCC", res["note"])


if __name__ == "__main__":
    unittest.main()
