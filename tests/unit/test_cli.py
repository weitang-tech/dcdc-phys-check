"""CLI 入口单测：run 度量、svg case 级单图出口。"""
import json
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check import cli


def _good_result(rid: str, kind: str = "input", cap: str = "C1") -> dict:
    return {
        "ok": True,
        "id": rid,
        "kind": kind,
        "cap": cap,
        "cap_value": "10uF",
        "loop_path_mm": 7.12,
        "copper_mm": 5.95,
        "loop_area_mm2": 4.41,
        "loop_via_count": 0,
        "blocked_bodies": [],
        "loop_anchors": [
            {"designator": "U1", "pin": "2", "net": "VIN", "role": "ic_vin", "x": 0.0, "y": 0.0},
            {"designator": "U1", "pin": "3", "net": "SW", "role": "ic_sw", "x": 2.5, "y": 0.0},
            {"designator": "U1", "pin": "4", "net": "GND", "role": "ic_gnd", "x": 5.0, "y": 0.0},
            {"designator": "C1", "pin": "1", "net": "GND", "role": "cap_neg", "x": 5.0, "y": 10.0},
            {"designator": "C1", "pin": "2", "net": "VIN", "role": "cap_pos", "x": 0.0, "y": 10.0},
        ],
        "candidates": [],
    }


class TestCliSvg(unittest.TestCase):
    def test_case_mode_writes_one_file_per_result(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        data = {"results": [
            _good_result("OPT", "input", "C1"),
            _good_result("OSWHUB", "output", "C7"),
            {"ok": False, "id": "BAD", "error": "missing_anchor"},
        ]}
        in_json = tmp / "results.json"
        in_json.write_text(json.dumps(data), encoding="utf-8")
        out_dir = tmp / "cases"
        rc = cli.render_svg(str(in_json), str(out_dir), layout="case")
        self.assertEqual(rc, 0)
        files = sorted(p.name for p in out_dir.glob("*.svg"))
        self.assertEqual(files, ["OPT_input_C1.svg", "OSWHUB_output_C7.svg"])

    def test_panel_mode_writes_single_svg(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        data = {"results": [_good_result("R1"), _good_result("R2")]}
        in_json = tmp / "results.json"
        in_json.write_text(json.dumps(data), encoding="utf-8")
        out_svg = tmp / "panel.svg"
        rc = cli.render_svg(str(in_json), str(out_svg), layout="vertical")
        self.assertEqual(rc, 0)
        svg = out_svg.read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertIn("R1", svg)
        self.assertIn("R2", svg)


if __name__ == "__main__":
    unittest.main()
