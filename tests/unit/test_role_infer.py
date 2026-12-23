"""角色自动推断单测（stdlib unittest，兼容 pytest）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.extract import role_infer  # noqa: E402


def _pad(num: str, net: str) -> dict:
    return {"number": num, "net": net, "x": 0.0, "y": 0.0}


def _comp(des: str, pads: list, value: str = "") -> dict:
    return {"designator": des, "value": value, "pads": pads}


def _buck_board(ic_nets=None, ind_net: str = "SW", decoupling: bool = True) -> dict:
    """单路 buck 基线板：U1 + L1 + 输入/输出 bulk 电容 + 去耦 + 反馈电阻。"""
    ic_nets = ic_nets or ["VIN", "SW", "GND"]
    comps = [
        _comp("U1", [_pad("2", "VIN"), _pad("3", ind_net), _pad("4", "GND")]),
        _comp("L1", [_pad("1", "VOUT"), _pad("2", ind_net)], "10uH"),
        _comp("C1", [_pad("2", "VIN"), _pad("1", "GND")], "10uF"),
        _comp("C2", [_pad("2", "VIN"), _pad("1", "GND")], "10uF"),
        _comp("C6", [_pad("2", "VOUT"), _pad("1", "GND")], "22uF"),
        _comp("C7", [_pad("2", "VOUT"), _pad("1", "GND")], "22uF"),
        _comp("R4", [_pad("1", "VOUT"), _pad("2", "FB")], "41.2kΩ"),
        _comp("R5", [_pad("1", "GND"), _pad("2", "FB")], "7.68kΩ"),
    ]
    if decoupling:
        comps.append(_comp("C3", [_pad("2", "VIN"), _pad("1", "GND")], "100nF"))
    return {"components": comps, "lines": [], "vias": [], "pours": []}


class TestInferRoles(unittest.TestCase):
    def test_single_buck_infers_roles(self):
        res = role_infer.infer_roles(_buck_board())
        g = res["groups"][0]
        self.assertEqual(g["ic"], "U1")
        self.assertEqual(g["inductor"], "L1")
        self.assertEqual(g["input_caps"], ["C1", "C2"])
        self.assertEqual(g["output_caps"], ["C6", "C7"])
        self.assertEqual(g["confidence"], "high")
        self.assertEqual(g["missing"], [])

    def test_decoupling_excluded_from_bulk(self):
        res = role_infer.infer_roles(_buck_board())
        g = res["groups"][0]
        self.assertNotIn("C3", g["input_caps"])
        decoupling = [e["designator"] for e in g["evidence"]["decoupling"]]
        self.assertIn("C3", decoupling)

    def test_missing_ic_reports_role(self):
        board = _buck_board()
        board["components"] = [c for c in board["components"] if c["designator"] != "U1"]
        res = role_infer.infer_roles(board)
        g = res["groups"][0]
        self.assertIsNone(g["ic"])
        self.assertIn("missing_role:ic", g["missing"])
        self.assertEqual(g["confidence"], "missing")

    def test_net_name_suffix_normalized(self):
        # 带电压后缀的网络名应归一到角色网络
        board = {
            "components": [
                _comp("U1", [_pad("2", "TPS62_3V3_VIN"), _pad("3", "SW_CH1"),
                            _pad("4", "PGND")]),
                _comp("L1", [_pad("1", "VOUT"), _pad("2", "SW_CH1")], "10uH"),
                _comp("C1", [_pad("2", "TPS62_3V3_VIN"), _pad("1", "PGND")], "10uF"),
            ],
            "lines": [], "vias": [], "pours": [],
        }
        res = role_infer.infer_roles(board)
        g = res["groups"][0]
        self.assertEqual(g["ic"], "U1")
        self.assertEqual(g["inductor"], "L1")
        self.assertEqual(g["input_caps"], ["C1"])
        self.assertEqual(g["confidence"], "high")

    def test_unknown_sw_net_falls_back_to_warn(self):
        # SW 走无名网络 $1Nxx（无命名线索）：位号仍选出，置信度降 warn，不凑回路
        res = role_infer.infer_roles(_buck_board(ind_net="$1N14"))
        g = res["groups"][0]
        self.assertEqual(g["ic"], "U1")
        self.assertEqual(g["inductor"], "L1")
        self.assertEqual(g["confidence"], "warn")


if __name__ == "__main__":
    unittest.main()
