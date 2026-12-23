"""CLI 入口单测：run 度量、svg case 级单图出口。"""
import argparse
import json
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check import cli, adapters


def _good_result(rid: str, kind: str = "input", cap: str = "C1") -> dict:
    if kind == "output":
        anchors = [
            {"designator": "U1", "pin": "3", "net": "SW", "role": "ic_sw", "x": 1.0, "y": 2.0},
            {"designator": "L1", "pin": "1", "net": "SW", "role": "ind_sw", "x": 2.5, "y": 0.0},
            {"designator": "L1", "pin": "2", "net": "VOUT", "role": "ind_vout", "x": 5.0, "y": 0.0},
            {"designator": cap, "pin": "2", "net": "VOUT", "role": "cap_pos", "x": 5.0, "y": 10.0},
            {"designator": cap, "pin": "1", "net": "GND", "role": "cap_neg", "x": 0.0, "y": 10.0},
            {"designator": "U1", "pin": "4", "net": "GND", "role": "ic_gnd", "x": 0.0, "y": 0.0},
        ]
    else:
        anchors = [
            {"designator": "U1", "pin": "2", "net": "VIN", "role": "ic_vin", "x": 0.0, "y": 0.0},
            {"designator": "U1", "pin": "4", "net": "GND", "role": "ic_gnd", "x": 5.0, "y": 0.0},
            {"designator": cap, "pin": "1", "net": "GND", "role": "cap_neg", "x": 5.0, "y": 10.0},
            {"designator": cap, "pin": "2", "net": "VIN", "role": "cap_pos", "x": 0.0, "y": 10.0},
        ]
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
        "loop_anchors": anchors,
        "candidates": [],
    }


class TestCliSvg(unittest.TestCase):
    def test_case_mode_writes_one_file_per_result(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        data = {"results": [
            _good_result("OPT", "input", "C1"),
            _good_result("REF", "output", "C7"),
            {"ok": False, "id": "BAD", "error": "missing_anchor"},
        ]}
        in_json = tmp / "results.json"
        in_json.write_text(json.dumps(data), encoding="utf-8")
        out_dir = tmp / "cases"
        rc = cli.render_svg(str(in_json), str(out_dir), layout="case")
        self.assertEqual(rc, 0)
        files = sorted(p.name for p in out_dir.glob("*.svg"))
        self.assertEqual(files, ["OPT_input_C1.svg", "REF_output_C7.svg"])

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


def _norm_board(cap: str = "C1") -> dict:
    """归一化板模型（mm）：U1 + 单个输入电容，R1 形状。"""
    return {
        "components": [
            {"designator": "U1", "pads": [
                {"number": "2", "net": "VIN", "x": 0.0, "y": 0.0},
                {"number": "3", "net": "SW", "x": 2.5, "y": 0.0},
                {"number": "4", "net": "GND", "x": 5.0, "y": 0.0},
            ]},
            {"designator": cap, "pads": [
                {"number": "2", "net": "VIN", "x": 0.0, "y": 10.0},
                {"number": "1", "net": "GND", "x": 5.0, "y": 10.0},
            ]},
        ],
        "lines": [
            {"net": "VIN", "layer": "1", "width": 1.0, "x1": 0.0, "y1": 10.0, "x2": 0.0, "y2": 0.0},
            {"net": "GND", "layer": "1", "width": 1.0, "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 10.0},
        ],
        "vias": [], "pours": [], "fills": [],
    }


def _roles(caps) -> dict:
    return {"ic": "U1", "input_caps": caps, "sw_net": "SW",
            "vin_net": "VIN", "gnd_net": "GND"}


def _full_buck_board() -> dict:
    """完整单路 buck：U1 + L1 + 输入/输出 bulk 电容（供自动推断装配校验）。"""
    def pad(n, net, x, y):
        return {"number": n, "net": net, "x": x, "y": y}
    return {
        "components": [
            {"designator": "U1", "pads": [pad("2", "VIN", 0, 0), pad("3", "SW", 2.5, 0),
                                          pad("4", "GND", 5, 0)]},
            {"designator": "L1", "value": "10uH", "pads": [pad("1", "VOUT", 7.5, 0),
                                                            pad("2", "SW", 2.5, 0)]},
            {"designator": "C1", "value": "10uF", "pads": [pad("2", "VIN", 0, 10),
                                                            pad("1", "GND", 5, 10)]},
            {"designator": "C2", "value": "10uF", "pads": [pad("2", "VIN", 0, 12),
                                                            pad("1", "GND", 5, 12)]},
            {"designator": "C6", "value": "22uF", "pads": [pad("2", "VOUT", 7.5, 10),
                                                            pad("1", "GND", 5, 10)]},
            {"designator": "C7", "value": "22uF", "pads": [pad("2", "VOUT", 7.5, 12),
                                                            pad("1", "GND", 5, 12)]},
        ],
        "lines": [], "vias": [], "pours": [],
    }


class TestCliBoardRef(unittest.TestCase):
    def _run(self, tmp: Path, cases: list) -> list:
        import tempfile
        in_json = tmp / "cases.json"
        in_json.write_text(json.dumps({"cases": cases}), encoding="utf-8")
        out_json = tmp / "results.json"
        rc = cli.run(str(in_json), str(out_json))
        self.assertEqual(rc, 0)
        return json.loads(out_json.read_text(encoding="utf-8"))["results"]

    def test_inline_dict_board_compatible(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        res = self._run(tmp, [{"id": "A", "board": _norm_board(), "roles": _roles(["C1"])}])
        self.assertTrue(res[0]["ok"])
        self.assertEqual(res[0]["cap"], "C1")

    def test_string_path_board_file_relative(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / "boards").mkdir()
        (tmp / "boards" / "b.json").write_text(json.dumps(_norm_board()), encoding="utf-8")
        res = self._run(tmp, [{"id": "A", "board": "boards/b.json", "roles": _roles(["C1"])}])
        self.assertTrue(res[0]["ok"])

    def test_file_object_board_source(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / "b.json").write_text(json.dumps(_norm_board()), encoding="utf-8")
        res = self._run(tmp, [{"id": "A", "board": {"file": "b.json", "source": "board"},
                               "roles": _roles(["C1"])}])
        self.assertTrue(res[0]["ok"])

    def test_rejects_dump_package(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        dump = {"ok": True, "value": {"components": [], "pads": [], "lines": [],
                                      "vias": [], "pours": []}}
        (tmp / "d.json").write_text(json.dumps(dump), encoding="utf-8")
        with self.assertRaises(ValueError):
            cli._load_board_file("d.json", tmp)


class TestCliExport(unittest.TestCase):
    def test_export_writes_table_manifest_figure(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        case = {"id": "A", "project": "REF", "board": _norm_board("C1"),
                "roles": _roles(["C1"])}
        in_json = tmp / "cases.json"
        in_json.write_text(json.dumps({"cases": [case]}), encoding="utf-8")
        out_dir = tmp / "out"
        rc = cli.export(str(in_json), str(out_dir))
        self.assertEqual(rc, 0)
        proj_dir = out_dir / "REF"
        metrics = json.loads((proj_dir / "metrics.json").read_text(encoding="utf-8"))
        self.assertEqual(len(metrics["rows"]), 1)
        row = metrics["rows"][0]
        self.assertEqual(row["project"], "REF")
        self.assertEqual(row["role"], "primary")
        self.assertTrue(row["figure"])
        man = json.loads((proj_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["project"], "REF")
        self.assertTrue((proj_dir / man["rows"][0]["figure"]).exists())
        self.assertTrue((proj_dir / "metrics.csv").exists())


class TestCliProjectEntry(unittest.TestCase):
    """023 P2：--project 骨架 + 加载器协议注册点。"""

    def tearDown(self) -> None:
        adapters._PROJECT_LOADERS.clear()

    def _roles_file(self, tmp: Path, data: dict) -> Path:
        p = tmp / "roles.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def test_A7_empty_registry_rejects_project(self):
        # 公开仓注册表为空：--project 给可读后端缺失报错，不抛栈。
        with self.assertRaises(adapters.BackendNotAvailableError):
            adapters.load_project("OPT")

    def test_project_entry_runs_with_registered_loader(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        board = _norm_board("C1")
        adapters.register_project_loader("test", lambda proj: board)
        roles_path = self._roles_file(
            tmp, {"project": "OPT", "input": {"ic": "U1", "caps": ["C1"]}})
        cases, base = cli._cases_from_project("OPT", str(roles_path))
        self.assertEqual(len(cases), 1)
        out = tmp / "results.json"
        rc = cli.run_cases(cases, base, str(out))
        self.assertEqual(rc, 0)
        res = json.loads(out.read_text(encoding="utf-8"))["results"]
        self.assertTrue(res[0]["ok"], res[0].get("note"))
        self.assertEqual(res[0]["cap"], "C1")

    def test_roles_project_name_without_thickness(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        board = _norm_board("C1")
        adapters.register_project_loader("test", lambda proj: board)
        roles_path = self._roles_file(tmp, {
            "project": "OPT-BOARD",
            "input": {"ic": "U1", "caps": ["C1"]},
            "output": {"ic": "U1", "inductor": "L1", "caps": ["C6"]}})
        cases, _ = cli._cases_from_project("", str(roles_path))
        self.assertEqual(cases[0]["project"], "OPT-BOARD")
        for c in cases:
            self.assertNotIn("board_thickness_mm", c)
            self.assertNotIn("board_thickness_mm", c["roles"])

    def test_A6_in_and_project_mutex(self):
        # A6：--in 与 --project 同时给 → 参数错误（退出码 2）。
        class _Parser:
            def error(self, msg):
                raise SystemExit(2)

        args = argparse.Namespace(in_path="cases.json", project="OPT", roles_path="r.json")
        with self.assertRaises(SystemExit):
            cli._load_source(args, _Parser())

    def test_project_without_roles_infers(self):
        # --project 缺 --roles：由 role_infer 从板模型自动推断，装配 input/output 两条。
        adapters.register_project_loader("t", lambda p: _full_buck_board())
        cases, base = cli._cases_from_project("OPT3", "")
        self.assertEqual(len(cases), 2)
        kinds = [c["roles"]["kind"] for c in cases]
        self.assertEqual(kinds, ["input", "output"])
        inp = next(c for c in cases if c["roles"]["kind"] == "input")
        out = next(c for c in cases if c["roles"]["kind"] == "output")
        self.assertEqual(inp["roles"]["ic"], "U1")
        self.assertEqual(inp["roles"]["input_caps"], ["C1", "C2"])
        self.assertEqual(inp["roles"]["inductor"], "L1")
        self.assertEqual(out["roles"]["inductor"], "L1")
        self.assertEqual(out["roles"]["out_caps"], ["C6", "C7"])
        for c in cases:
            self.assertNotIn("board_thickness_mm", c["roles"])
        # 推断口带推断摘要，但无手工覆盖差异
        self.assertIn("role_infer", cases[0])
        self.assertNotIn("override_diff", cases[0]["role_infer"])

    def test_manual_override_diff_recorded(self):
        # 手工覆盖推断：差异进 case.role_infer.override_diff，标 only_manual / only_inferred。
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        adapters.register_project_loader("t", lambda p: _full_buck_board())
        roles_data = {"input": {"ic": "U1", "input_caps": ["C1", "C9"]},
                      "output": {"ic": "U1", "inductor": "L1", "out_caps": ["C6"]}}
        rp = tmp / "roles.json"
        rp.write_text(json.dumps(roles_data), encoding="utf-8")
        cases, _ = cli._cases_from_project("OPT3", str(rp))
        diff = cases[0]["role_infer"]["override_diff"]
        self.assertTrue(diff["ic"]["same"])
        self.assertTrue(diff["inductor"]["same"])
        self.assertFalse(diff["input_caps"]["same"])
        self.assertEqual(diff["input_caps"]["only_manual"], ["C9"])
        self.assertEqual(diff["input_caps"]["only_inferred"], ["C2"])
        self.assertFalse(diff["output_caps"]["same"])
        self.assertEqual(diff["output_caps"]["only_inferred"], ["C7"])

    def test_manual_roles_match_infer(self):
        # 手工与推断一致：override_diff 各项 same，无单向差异。
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        adapters.register_project_loader("t", lambda p: _full_buck_board())
        roles_data = {"input": {"ic": "U1", "input_caps": ["C1", "C2"]},
                      "output": {"ic": "U1", "inductor": "L1", "out_caps": ["C6", "C7"]}}
        rp = tmp / "roles.json"
        rp.write_text(json.dumps(roles_data), encoding="utf-8")
        cases, _ = cli._cases_from_project("OPT3", str(rp))
        diff = cases[0]["role_infer"]["override_diff"]
        self.assertTrue(diff["ic"]["same"])
        self.assertTrue(diff["inductor"]["same"])
        self.assertTrue(diff["input_caps"]["same"])
        self.assertTrue(diff["output_caps"]["same"])
        self.assertEqual(diff["input_caps"]["only_manual"], [])
        self.assertEqual(diff["output_caps"]["only_inferred"], [])

    def test_roles_from_group_assembles_contract(self):
        group = {"ic": "U1", "inductor": "L1", "input_caps": ["C1"], "output_caps": ["C6"]}
        roles = cli._roles_from_group(group)
        self.assertEqual(roles["input"]["ic"], "U1")
        self.assertEqual(roles["input"]["input_caps"], ["C1"])
        self.assertEqual(roles["input"]["inductor"], "L1")
        self.assertEqual(roles["output"]["inductor"], "L1")
        self.assertEqual(roles["output"]["out_caps"], ["C6"])
        # 缺 IC 不出组
        self.assertEqual(cli._roles_from_group({"ic": None}), {})
        # 缺电感只出输入组
        roles2 = cli._roles_from_group(
            {"ic": "U1", "inductor": None, "input_caps": ["C1"], "output_caps": []})
        self.assertIn("input", roles2)
        self.assertNotIn("output", roles2)

    def test_project_display_name_fallback(self):
        # 目录名回退：roles.project → 路径 stem → uuid 前 8 位；完整标识保留进 project。
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        board = _norm_board("C1")
        adapters.register_project_loader("t", lambda p: board)
        rp = tmp / "roles1.json"
        rp.write_text(json.dumps({"project": "OPT3", "input": {"ic": "U1", "caps": ["C1"]},
                                  "output": {"ic": "U1", "inductor": "L1", "caps": ["C6"]}}),
                      encoding="utf-8")
        cases, _ = cli._cases_from_project("D:\\WTIT\\x\\opt3.eprj", str(rp))
        self.assertEqual(cases[0]["project_name"], "OPT3")
        self.assertEqual(cases[0]["id"], "OPT3-input")
        self.assertEqual(cases[0]["project"], "D:\\WTIT\\x\\opt3.eprj")
        # A10：output 分支 id 为 <显示名>-output，不出现固定 board-output
        self.assertTrue(any(c["id"] == "OPT3-output" for c in cases))
        self.assertFalse(any(c["id"].startswith("board-") for c in cases))

        rp2 = tmp / "roles2.json"
        rp2.write_text(json.dumps({"input": {"ic": "U1", "caps": ["C1"]}}), encoding="utf-8")
        cases2, _ = cli._cases_from_project("D:\\WTIT\\x\\opt3.eprj", str(rp2))
        self.assertEqual(cases2[0]["project_name"], "opt3")

        cases3, _ = cli._cases_from_project("74ad278c29f4444d924957c9415bdab8", str(rp2))
        self.assertEqual(cases3[0]["project_name"], "74ad278c")


if __name__ == "__main__":
    unittest.main()
