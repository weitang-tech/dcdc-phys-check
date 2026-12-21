# -*- coding: utf-8 -*-
"""由当前 HEAD 代码实跑 examples/ 案例，生成 examples/expected/ 期望结果。

用法（公开仓根目录）：

    python tools/gen_expected.py

- 读 ``examples/<board>.json``（单板双 roles：input / output）。
- 对每个回路调 ``g1_hot_loop.analyze``，完整返回 dict 落盘到
  ``examples/expected/<board>.json``，结构 ``{id, input: <result>, output: <result>}``。
- 禁止手改 expected 数字迁就实现；若度量口径变更，重新跑本脚本覆盖。

本脚本只依赖标准库与仓内 ``dcdc_phys_check`` 包，不含 EDA 适配器或探针。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.metrics import g1_hot_loop  # noqa: E402

EX_DIR = _ROOT / "examples"
EXP_DIR = EX_DIR / "expected"


def main() -> int:
    EXP_DIR.mkdir(parents=True, exist_ok=True)
    board_files = sorted(p for p in EX_DIR.glob("*.json") if p.is_file())
    if not board_files:
        print("no examples/*.json found", file=sys.stderr)
        return 1

    for board_file in board_files:
        data = json.loads(board_file.read_text(encoding="utf-8"))
        board = data["board"]
        roles = data["roles"]
        result: dict = {"id": data["id"]}
        for kind in ("input", "output"):
            if kind not in roles:
                continue
            result[kind] = g1_hot_loop.analyze(board, roles[kind])
        out = EXP_DIR / board_file.name
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True),
                       encoding="utf-8")
        print(f"{board_file.name} -> {out.name}")
        for kind in ("input", "output"):
            r = result[kind]
            print(f"  {kind}: ok={r['ok']} cap={r.get('cap')} "
                  f"loop={r.get('loop_path_mm')} copper={r.get('copper_mm')} "
                  f"area={r.get('loop_area_mm2')} vias={r.get('loop_via_count')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
