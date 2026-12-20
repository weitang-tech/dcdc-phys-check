"""loop_svg 示意渲染单测。"""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.report import loop_svg


def _ok_result(rid: str = "R1") -> dict:
    return {
        "ok": True,
        "id": rid,
        "loop_path_mm": 30.0,
        "loop_area_mm2": 50.0,
        "loop_via_count": 0,
        "cap_value": "10uF ±10% 25V",
        "vin_mm": 2.83,
        "gnd_mm": 4.94,
        "copper_mm": 7.77,
        "ic_bridge_mm": 1.3,
        "cap_bridge_mm": 2.0,
        "loop_anchors": [
            {"designator": "U1", "pin": "2", "net": "VIN", "role": "ic_vin", "x": 0.0, "y": 0.0},
            {"designator": "U1", "pin": "3", "net": "SW", "role": "ic_sw", "x": 2.5, "y": 0.0},
            {"designator": "U1", "pin": "4", "net": "GND", "role": "ic_gnd", "x": 5.0, "y": 0.0},
            {"designator": "C1", "pin": "1", "net": "GND", "role": "cap_neg", "x": 5.0, "y": 10.0},
            {"designator": "C1", "pin": "2", "net": "VIN", "role": "cap_pos", "x": 0.0, "y": 10.0},
        ],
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


if __name__ == "__main__":
    unittest.main()
