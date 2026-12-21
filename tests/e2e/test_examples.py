# -*- coding: utf-8 -*-
"""端到端复现：examples/ 真实板案例对 examples/expected/ 期望结果比对。

4 个可运行案例：参考板输入/输出、优化版输入/输出。
- 数值字段（loop_path_mm / copper_mm / loop_area_mm2 / loop_via_count）容差 1e-6；
- ok / error / cap / 候选数量精确相等；
- verdict 必须为 INFO、basis 必须为 uncalibrated（防后续误加 PASS）。
本用例不读 tests/fixtures/cases.json（合成样例）。
"""
import json
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.metrics import g1_hot_loop  # noqa: E402

EX_DIR = _ROOT / "examples"
EXP_DIR = EX_DIR / "expected"
TOL = 1e-6

# (板模型文件, 案例短名, 回路类型)
CASES = [
    ("ref_board.json", "ref-input", "input"),
    ("ref_board.json", "ref-output", "output"),
    ("opt_board.json", "opt-input", "input"),
    ("opt_board.json", "opt-output", "output"),
]

NUM_FIELDS = ("loop_path_mm", "copper_mm", "loop_area_mm2", "loop_via_count")


def _close(a, b) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= TOL


class TestExamplesReproduce(unittest.TestCase):
    def test_all_cases_match_expected(self):
        for board_file, case_name, kind in CASES:
            board_data = json.loads((EX_DIR / board_file).read_text(encoding="utf-8"))
            expected = json.loads((EXP_DIR / board_file).read_text(encoding="utf-8"))
            board = board_data["board"]
            roles = board_data["roles"][kind]

            actual = g1_hot_loop.analyze(board, roles)
            exp = expected[kind]

            with self.subTest(case=case_name):
                self.assertEqual(actual["ok"], exp["ok"], "ok 不一致")
                self.assertEqual(actual["error"], exp["error"], "error 不一致")
                self.assertEqual(actual["cap"], exp["cap"], "主电容不一致")
                self.assertEqual(len(actual["candidates"]), len(exp["candidates"]),
                                 "候选数量不一致")
                self.assertEqual(actual["verdict"], "INFO", "verdict 必须为 INFO")
                self.assertEqual(actual["basis"], "uncalibrated",
                                 "basis 必须为 uncalibrated")
                for field in NUM_FIELDS:
                    self.assertTrue(_close(actual[field], exp[field]),
                                    f"{case_name} {field} 偏差超 1e-6: "
                                    f"{actual[field]} vs {exp[field]}")

    def test_loop_paths_distinct(self):
        """四条回路长度互不相同，防止四份数据其实是同一块板。"""
        loops = []
        for board_file, _, kind in CASES:
            board_data = json.loads((EX_DIR / board_file).read_text(encoding="utf-8"))
            exp = json.loads((EXP_DIR / board_file).read_text(encoding="utf-8"))
            loops.append(exp[kind]["loop_path_mm"])
        self.assertEqual(len(loops), len(set(loops)), f"回路长度重复: {loops}")


if __name__ == "__main__":
    unittest.main()
