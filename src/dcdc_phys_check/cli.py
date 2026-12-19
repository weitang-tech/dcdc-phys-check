"""命令行入口：`python -m dcdc_phys_check.cli run --in cases.json --out results.json`。

当前 G1 阶段输入为已归一化（mm）的板模型 JSON；`.eprj3` 适配层在后续接入。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent.parent
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.metrics import g1_hot_loop  # noqa: E402


def _strip_expect(cases: list) -> list:
    return [{k: v for k, v in c.items() if k != "expect"} for c in cases]


def run(in_path: str, out_path: str) -> int:
    data = json.loads(Path(in_path).read_text(encoding="utf-8"))
    cases = _strip_expect(data.get("cases", []))
    results = []
    all_ok = True
    for case in cases:
        res = g1_hot_loop.analyze(case["board"], case["roles"])
        res["id"] = case["id"]
        results.append(res)
        if not res["ok"]:
            all_ok = False

    payload = {"results": results}
    if out_path:
        Path(out_path).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if all_ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="dcdc-check", description="DCDC 布局体检器")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="跑 G1 热回路度量")
    p.add_argument("--in", dest="in_path", required=True)
    p.add_argument("--out", dest="out_path", default="")
    args = parser.parse_args()
    if args.cmd == "run":
        sys.exit(run(args.in_path, args.out_path))


if __name__ == "__main__":
    main()
