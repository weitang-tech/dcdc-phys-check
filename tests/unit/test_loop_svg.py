"""loop_svg 示意渲染单测。"""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.report import loop_svg


def _ok_result(rid: str = "R1", kind: str = "input") -> dict:
    if kind == "output":
        anchors = [
            {"designator": "L1", "pin": "1", "net": "SW", "role": "ind_sw", "x": 2.5, "y": 0.0},
            {"designator": "L1", "pin": "2", "net": "VOUT", "role": "ind_vout", "x": 5.0, "y": 0.0},
            {"designator": "C6", "pin": "2", "net": "VOUT", "role": "cap_pos", "x": 5.0, "y": 10.0},
            {"designator": "C6", "pin": "1", "net": "GND", "role": "cap_neg", "x": 0.0, "y": 10.0},
            {"designator": "U1", "pin": "4", "net": "GND", "role": "ic_gnd", "x": 0.0, "y": 0.0},
        ]
    else:
        anchors = [
            {"designator": "U1", "pin": "2", "net": "VIN", "role": "ic_vin", "x": 0.0, "y": 0.0},
            {"designator": "U1", "pin": "4", "net": "GND", "role": "ic_gnd", "x": 5.0, "y": 0.0},
            {"designator": "C1", "pin": "1", "net": "GND", "role": "cap_neg", "x": 5.0, "y": 10.0},
            {"designator": "C1", "pin": "2", "net": "VIN", "role": "cap_pos", "x": 0.0, "y": 10.0},
        ]
    return {
        "ok": True,
        "id": rid,
        "kind": kind,
        "loop_path_mm": 30.0,
        "loop_area_mm2": 50.0,
        "loop_via_count": 0,
        "cap_value": "10uF ±10% 25V",
        "vin_mm": 2.83,
        "gnd_mm": 4.94,
        "copper_mm": 7.77,
        "ic_bridge_mm": 1.3,
        "cap_bridge_mm": 2.0,
        "loop_anchors": anchors,
        "candidates": [],
        "note": None,
        "error": None,
    }


class TestLoopSvg(unittest.TestCase):
    def test_render_ok_has_polygon_and_labels(self):
        svg = loop_svg.render_loop(_ok_result())
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("<polygon", svg)
        self.assertIn("U1.2", svg)
        self.assertIn("C1.1", svg)
        self.assertIn("30.0 mm", svg)
        self.assertIn("50.0", svg)
        # 容值与分段距离标注
        self.assertIn("10uF", svg)
        self.assertIn("2.83", svg)
        self.assertIn("4.94", svg)
        self.assertIn("桥 1.3", svg)

    def test_horizontal_layout(self):
        svg = loop_svg.render_results([_ok_result("R1"), _ok_result("R2")], layout="horizontal")
        self.assertIn(f'width="{2 * loop_svg.PANEL_W}"', svg)
        self.assertIn(f'height="{loop_svg.PANEL_H}"', svg)

    def test_render_error_shows_note(self):
        bad = {"ok": False, "id": "E1", "loop_anchors": [], "note": "找不到输入电容：C1",
               "error": "missing_anchor"}
        svg = loop_svg.render_loop(bad)
        self.assertIn("找不到输入电容：C1", svg)
        self.assertNotIn("<polygon", svg)

    def test_render_results_stacked(self):
        svgs = loop_svg.render_results([_ok_result("R1"), _ok_result("R2")])
        self.assertIn("R1", svgs)
        self.assertIn("R2", svgs)
        # 两块面板纵向堆叠
        self.assertIn(f'height="{2 * loop_svg.PANEL_H}"', svgs)

    def test_text_escaped(self):
        bad = {"ok": False, "id": "E2", "loop_anchors": [], "note": "<b>x</b>", "error": None}
        svg = loop_svg.render_loop(bad)
        self.assertNotIn("<b>x</b>", svg)
        self.assertIn("&lt;b&gt;", svg)

    def test_kind_label_and_blocked_tag(self):
        r = _ok_result("OPT", "output")
        r["cap"] = "C6"
        r["blocked_bodies"] = [{"edge": 3, "blocker": "L1"}]
        svg = loop_svg.render_loop(r)
        self.assertIn("输出回路", svg)
        self.assertIn("绕L1", svg)
        self.assertIn("C6", svg)

    def test_auto_net_suppressed(self):
        r = _ok_result("R2")
        for a in r["loop_anchors"]:
            if a["role"] == "ic_gnd":
                a["net"] = "$1N14"
        svg = loop_svg.render_loop(r)
        self.assertNotIn("$1N14", svg)
        self.assertIn("U1.4", svg)

    def test_labels_within_panel(self):
        r = _ok_result("R3")
        # 极端贴右锚点：标签必须回视翻到左侧，不得越出右界
        r["loop_anchors"][1] = {"designator": "U1", "pin": "4", "net": "GND",
                                "role": "ic_gnd", "x": 9.0, "y": 0.0}
        svg = loop_svg.render_loop(r)
        self.assertNotIn("360,", svg)
        # 所有 text 标签 x 坐标落在安全区内
        import re
        xs = [float(m) for m in re.findall(r'<text x="([-\d.]+)"', svg)]
        self.assertTrue(all(loop_svg.LABEL_SAFE - 1 <= x <= loop_svg.PANEL_W - loop_svg.LABEL_SAFE + 1 for x in xs))

    def test_split_envelope_straight(self):
        anchors = [(0.0, 0.0), (2.5, 0.0), (5.0, 0.0), (5.0, 10.0), (0.0, 10.0)]
        paths = loop_svg._split_envelope(anchors, anchors)
        self.assertIsNotNone(paths)
        self.assertEqual(len(paths), 5)
        self.assertTrue(all(len(p) == 2 for p in paths))

    def test_split_envelope_routed_edge(self):
        anchors = [(10.866, 8.918), (13.866, 8.918), (15.692, 8.966),
                   (15.692, 6.967), (9.507, 10.937)]
        # 边 3（cap_neg → ic_gnd）绕本体外插入两个顶点
        env = [anchors[0], anchors[1], anchors[2], anchors[3],
               (14.616, 6.768), (10.116, 6.768), anchors[4]]
        paths = loop_svg._split_envelope(anchors, env)
        self.assertIsNotNone(paths)
        # 绕行边保留两个插入顶点，其余边两端直连
        self.assertEqual(len(paths[3]), 4)
        self.assertEqual(paths[3][1], (14.616, 6.768))
        self.assertEqual(paths[3][2], (10.116, 6.768))
        for i in (0, 1, 2, 4):
            self.assertEqual(len(paths[i]), 2)

    def test_render_routed_polyline(self):
        r = _ok_result("OPT", "output")
        r["cap"] = "C6"
        r["blocked_bodies"] = [{"edge": 3, "blocker": "L1"}]
        anchors = r["loop_anchors"]
        env = [[a["x"], a["y"]] for a in anchors]
        # 在 cap_neg(索引3) → ic_gnd(索引4) 之间插入两个绕行顶点
        env.insert(4, [14.616, 6.768])
        env.insert(5, [10.116, 6.768])
        r["loop_area_polygon"] = env
        svg = loop_svg.render_loop(r)
        # 5 条边 + 2 个绕行插入顶点 = 7 段线
        self.assertEqual(svg.count("<line"), 7)


if __name__ == "__main__":
    unittest.main()
