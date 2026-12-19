"""G1 热回路度量单测（stdlib unittest，兼容 pytest）。"""
from __future__ import annotations

import json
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
        self.assertAlmostEqual(res["loop_path_mm"], 30.0, delta=TOL)

    def test_self_intersecting(self) -> None:
        anchors = [
            {"x": 0.0, "y": 0.0}, {"x": 2.5, "y": 0.0}, {"x": 5.0, "y": 0.0},
            {"x": 0.0, "y": 10.0}, {"x": 5.0, "y": 10.0},
        ]
        area, err = g1_hot_loop._loop_area(anchors)
        self.assertIsNone(area)
        self.assertEqual(err, "self_intersecting")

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
        self.assertAlmostEqual(res["loop_path_mm"], 20.0, delta=TOL)
        self.assertAlmostEqual(res["loop_area_mm2"], 50.0, delta=TOL)

    def test_net_isolation(self) -> None:
        board = _r1_board()
        board["lines"] = [l for l in board["lines"] if l["net"] == "GND"]
        res = g1_hot_loop.analyze(board, ROLES)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "disconnected_loop")


if __name__ == "__main__":
    unittest.main()
