"""标准化出口 builder / manifest / CSV 单测（stdlib unittest，兼容 pytest）。"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.metrics import export as ex  # noqa: E402


def _cand(cap="C7", area=17.3, err=None):
    return {
        "cap": cap, "cap_value": "100nF", "loop_path_mm": 15.8,
        "loop_area_mm2": area, "loop_via_count": 0, "copper_mm": 15.8,
        "area_err": err, "blocked_bodies": [],
        "segments": [{"label": "vout", "mm": 4.0}, {"label": "gnd", "mm": 6.0}],
        "bridges": [{"label": "ind", "mm": 1.2}, {"label": "cap", "mm": 0.7}],
    }


def _result(kind="output", cap="C6", loop=12.0, area=13.3, blocked=None,
            candidates=None, ok=True, error=None, note=None):
    r = {
        "ok": ok, "kind": kind, "cap": cap, "cap_value": "10uF",
        "loop_path_mm": loop, "loop_area_mm2": area, "loop_via_count": 0,
        "copper_mm": loop, "board_thickness_mm": 0.0,
        "via_vdrop_mm": 0.0, "thickness_missing": False,
        "blocked_bodies": blocked or [], "error": error, "note": note,
        "candidates": candidates or [],
    }
    if kind == "input":
        r.update(vin_mm=3.0, gnd_mm=5.0, ic_bridge_mm=1.0, cap_bridge_mm=0.6)
    else:
        r.update(vout_mm=3.0, gnd_mm=5.0, ind_bridge_mm=1.0, cap_bridge_mm=0.6)
    return r


class TestExport(unittest.TestCase):
    def test_rows_primary_plus_candidates(self):
        res = _result(candidates=[_cand(), _cand("C8", area=None, err="self_intersecting")])
        rows = ex.rows_from_result("OPT2", "OPT2", "U1", res)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["role"], "primary")
        self.assertEqual(rows[0]["cap"], "C6")
        self.assertEqual([r["role"] for r in rows[1:]], ["candidate", "candidate"])
        # 主回路分段/桥接从平铺字段取
        self.assertEqual(rows[0]["segments"], {"vout": 3.0, "gnd": 5.0})
        self.assertEqual(rows[0]["bridges"], {"ind": 1.0, "cap": 0.6})
        # 候选从结构化列表取
        self.assertEqual(rows[1]["segments"], {"vout": 4.0, "gnd": 6.0})
        self.assertEqual(rows[1]["bridges"], {"ind": 1.2, "cap": 0.7})
        # 面积留空候选 → error 侧
        self.assertEqual(rows[2]["status"], "error")
        self.assertEqual(rows[2]["area_err"], "self_intersecting")
        # 垂直段与缺失标记透传
        self.assertEqual(rows[0]["via_vdrop_mm"], 0.0)
        self.assertFalse(rows[0]["thickness_missing"])

    def test_attach_figures_primary_only(self):
        res = _result(candidates=[_cand()])
        rows = ex.rows_from_result("OPT2", "OPT2", "U1", res)
        ex.attach_figures(rows)
        # 文件名只含 DCDC/类型/电容，工程名由目录承载
        self.assertEqual(rows[0]["figure"], "U1_output_C6.svg")
        self.assertIsNone(rows[1]["figure"])  # 候选不出图

    def test_failed_side_still_row(self):
        res = _result(ok=False, cap=None, loop=None, area=None,
                      error="disconnected_loop", note="回路铜路径不连通")
        rows = ex.rows_from_result("REF", "REF", "U1", res)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["status"], "error")
        self.assertIsNone(row["loop_area_mm2"])
        self.assertEqual(row["error"], "disconnected_loop")
        self.assertEqual(row["note"], "回路铜路径不连通")
        self.assertIsNone(row["figure"])

    def test_manifest_keys_and_projects(self):
        res = _result(candidates=[_cand()])
        rows = ex.rows_from_result("OPT2", "OPT2", "U1", res)
        ex.attach_figures(rows)
        man = ex.build_manifest("OPT2", rows)
        self.assertEqual(man["schema_version"], ex.SCHEMA_VERSION)
        self.assertEqual(man["project"], "OPT2")
        self.assertEqual(len(man["rows"]), 2)
        m0 = man["rows"][0]
        self.assertEqual(m0["dcdc"], "U1")
        self.assertEqual(m0["role"], "primary")
        self.assertTrue(m0["figure"])

    def test_csv_flat_columns(self):
        res = _result(kind="input", candidates=[_cand()])
        rows = ex.rows_from_result("REF", "REF", "U1", res)
        ex.attach_figures(rows)
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "metrics.csv"
            ex.write_csv(rows, csv_path)
            with csv_path.open(encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                cols = reader.fieldnames
                data = list(reader)
        self.assertIn("segment_vin_mm", cols)
        self.assertIn("segment_gnd_mm", cols)
        self.assertIn("bridge_ic_mm", cols)
        self.assertIn("via_vdrop_mm", cols)
        self.assertIn("thickness_missing", cols)
        self.assertEqual(len(data), 2)
        # 空面积候选对应行面积列留空
        self.assertIn("loop_area_mm2", cols)

    def test_A9_csv_json_scalar_columns_match(self):
        # A9：metrics.csv 与 metrics.json 标量列一一对应，project_name 两处同值。
        res = _result(kind="output", candidates=[_cand()])
        rows = ex.rows_from_result("/path/to/OPT-BOARD", "OPT-BOARD", "U1", res)
        ex.attach_figures(rows)
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td) / "OPT-BOARD"
            pdir.mkdir()
            ex.write_project_outputs("/path/to/OPT-BOARD", rows, pdir)
            j = json.loads((pdir / "metrics.json").read_text(encoding="utf-8"))
            with (pdir / "metrics.csv").open(encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                cols = reader.fieldnames
                csv_rows = list(reader)
        jrow = j["rows"][0]
        self.assertEqual(jrow["project_name"], "OPT-BOARD")
        self.assertIn("project_name", cols)
        self.assertEqual(jrow["project_name"], csv_rows[0]["project_name"])
        for f in ex._CSV_FIELDS:
            self.assertIn(f, cols, f"CSV 缺列 {f}")

    def test_A10_group_by_display_name(self):
        # A10：目录分组用显示名，完整标识留在行表 project 字段。
        res = _result()
        rows = ex.rows_from_result("uuid-12345678", "OPT-BOARD", "U1", res)
        groups = ex.group_by_project(rows)
        self.assertEqual(list(groups.keys()), ["OPT-BOARD"])
        self.assertEqual(groups["OPT-BOARD"][0]["project"], "uuid-12345678")


if __name__ == "__main__":
    unittest.main()
