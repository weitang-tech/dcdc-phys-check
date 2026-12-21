"""命令行入口：`python -m dcdc_phys_check.cli run --in cases.json --out results.json`。"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# 保证从源码目录直接运行时能找到 dcdc_phys_check 包
_SRC = Path(__file__).resolve().parent.parent
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.metrics import g1_hot_loop  # noqa: E402
from dcdc_phys_check.report import loop_svg  # noqa: E402


def _strip_expect(cases: list) -> list:
    cleaned = []
    for case in cases:
        c = {k: v for k, v in case.items() if k != "expect"}
        cleaned.append(c)
    return cleaned


def _safe_name(*parts: object) -> str:
    base = "_".join(str(p) for p in parts if p)
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", base) or "case"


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


def render_svg(in_path: str, out_path: str, layout: str = "case") -> int:
    data = json.loads(Path(in_path).read_text(encoding="utf-8"))
    results = data.get("results", data) if isinstance(data, dict) else data
    if layout == "case":
        # 一 case 一图：case =（板 id, 回路类型, 主电容），不承担跨板并排对照
        out_dir = Path(out_path) if out_path else Path(".")
        out_dir.mkdir(parents=True, exist_ok=True)
        n = 0
        for r in results:
            if not r.get("ok"):
                continue
            fname = _safe_name(r.get("id"), r.get("kind"), r.get("cap")) + ".svg"
            (out_dir / fname).write_text(loop_svg.render_loop(r), encoding="utf-8")
            n += 1
        sys.stdout.write(f"rendered {n} case svg → {out_dir}\n")
        return 0
    svg = loop_svg.render_results(results, layout=layout)
    if out_path:
        Path(out_path).write_text(svg, encoding="utf-8")
    sys.stdout.write(svg + "\n")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="dcdc_phys_check")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="跑 G1 热回路度量")
    p.add_argument("--in", dest="in_path", required=True)
    p.add_argument("--out", dest="out_path", default="")
    s = sub.add_parser("svg", help="从度量结果 JSON 生成示意 SVG")
    s.add_argument("--in", dest="in_path", required=True)
    s.add_argument("--out", dest="out_path", default="")
    s.add_argument("--layout", choices=["case", "vertical", "horizontal"], default="case",
                   help="case=一 case 一图（默认）；vertical/horizontal=多板并排堆叠")
    args = parser.parse_args()
    if args.cmd == "run":
        sys.exit(run(args.in_path, args.out_path))
    if args.cmd == "svg":
        sys.exit(render_svg(args.in_path, args.out_path, args.layout))


if __name__ == "__main__":
    main()
