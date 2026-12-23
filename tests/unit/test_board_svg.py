"""board_svg 整板全貌纯图渲染单测：真实底图 + 主候选叠加 + 位号去重 + 无文字标注。"""
import re
import unittest

from dcdc_phys_check.report import board_svg


def _board() -> dict:
    return {
        "pours": [{"net": "GND", "polygon": {
            "outer": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
            "holes": []}}],
        "lines": [{"net": "VIN", "width": 1.0, "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 10.0}],
        "vias": [{"x": 2.0, "y": 2.0, "net": "GND"}],
        "components": [{"designator": "L1", "pads": [
            {"outline": [[4.0, 4.0], [5.0, 4.0], [5.0, 5.0], [4.0, 5.0]],
             "x": 4.5, "y": 4.5, "net": "SW"}]}],
    }


def _result() -> dict:
    return {
        "ok": True,
        "kind": "input",
        "cap": "C1",
        "cap_value": "10uF ±10% 25V",
        "loop_path_mm": 7.030249,
        "loop_area_mm2": 4.003992,
        "loop_via_count": 0,
        "blocked_bodies": [],
        "loop_anchors": [
            {"designator": "U1", "pin": "2", "net": "VIN", "role": "ic_vin", "x": 0.0, "y": 0.0},
            {"designator": "U1", "pin": "4", "net": "GND", "role": "ic_gnd", "x": 5.0, "y": 0.0},
            {"designator": "C1", "pin": "1", "net": "GND", "role": "cap_neg", "x": 5.0, "y": 10.0},
            {"designator": "C1", "pin": "2", "net": "VIN", "role": "cap_pos", "x": 0.0, "y": 10.0},
        ],
        "loop_area_polygon": [[0.0, 0.0], [5.0, 0.0], [5.0, 10.0], [0.0, 10.0]],
        "edge_paths": [
            [[0.0, 0.0], [5.0, 0.0]],
            [[5.0, 0.0], [5.0, 10.0]],
            [[5.0, 10.0], [0.0, 10.0]],
            [[0.0, 10.0], [0.0, 0.0]],
        ],
        "candidates": [{
            "cap": "C2", "cap_value": "22uF", "loop_path_mm": 11.04, "loop_area_mm2": 5.91,
            "loop_via_count": 0, "anchors": [
                {"designator": "U1", "pin": "2", "net": "VIN", "role": "ic_vin", "x": 0.0, "y": 0.0},
                {"designator": "C2", "pin": "1", "net": "GND", "role": "cap_neg", "x": 8.0, "y": 10.0},
            ],
            "area_polygon": [[0.0, 0.0], [8.0, 0.0], [8.0, 10.0], [0.0, 10.0]],
            "edge_paths": [
                [[0.0, 0.0], [8.0, 10.0]],
                [[8.0, 10.0], [0.0, 0.0]],
            ],
        }],
    }


class TestBoardSvg(unittest.TestCase):
    def test_render_has_real_board_background_no_title(self):
        svg = board_svg.render_board_loop(_board(), _result(), inductor="L1")
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn('width="800"', svg)
        # 纯图：不含标题
        self.assertNotIn("输入回路", svg)
        # 底图：铺铜多边形、走线、过孔圆点
        self.assertIn("<polygon", svg)
        self.assertIn("<line", svg)
        self.assertIn("<circle", svg)

    def test_no_metrics_info_line(self):
        svg = board_svg.render_board_loop(_board(), _result())
        # 数值/状态信息行由行表提供，图上不写
        self.assertNotIn("回路 7.03", svg)
        self.assertNotIn("面积 4.00", svg)
        self.assertNotIn("孔 0", svg)

    def test_anchor_label_dedup_across_primary_and_candidate(self):
        svg = board_svg.render_board_loop(_board(), _result())
        # U1 同时出现在主回路与候选锚点，标签只画一次
        self.assertEqual(len(re.findall(r">U1<", svg)), 1)
        # 主/候选电容位号都在
        self.assertIn(">C1<", svg)
        self.assertIn(">C2<", svg)

    def test_blocked_tag_not_drawn_obstacle_kept(self):
        res = _result()
        res["kind"] = "output"
        res["blocked_bodies"] = [{"blocker": "L1"}]
        svg = board_svg.render_board_loop(_board(), res, inductor="L1")
        # 绕本体状态不上图；输出回路电感禁区凸包（虚线框）仍保留
        self.assertNotIn("绕 L1", svg)
        self.assertIn("stroke-dasharray=\"6,4\"", svg)

    def test_input_loop_does_not_draw_inductor_obstacle(self):
        # 输入回路 ind=None，即使 roles 带 inductor 也不画电感禁区凸包。
        res = _result()
        svg = board_svg.render_board_loop(_board(), res, inductor="L1")
        self.assertNotIn("stroke-dasharray=\"6,4\"", svg)


if __name__ == "__main__":
    unittest.main()
