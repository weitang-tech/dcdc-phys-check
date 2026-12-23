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
from dcdc_phys_check.metrics import export as export_mod  # noqa: E402
from dcdc_phys_check.report import loop_svg, board_svg  # noqa: E402
from dcdc_phys_check import adapters  # noqa: E402
from dcdc_phys_check.extract import role_infer  # noqa: E402


def _strip_expect(cases: list) -> list:
    cleaned = []
    for case in cases:
        c = {k: v for k, v in case.items() if k != "expect"}
        cleaned.append(c)
    return cleaned


def _expand_case(case: dict) -> list:
    """单条 case 归一化：roles 含 input/output 子 dict 时展开成两条，否则原样。"""
    roles = case.get("roles")
    if isinstance(roles, dict) and (isinstance(roles.get("input"), dict)
                                    or isinstance(roles.get("output"), dict)):
        expanded = []
        base_id = case.get("id", "board")
        for kind in ("input", "output"):
            if isinstance(roles.get(kind), dict):
                c = {k: v for k, v in case.items() if k != "roles"}
                inner = dict(roles[kind])
                inner["kind"] = kind  # 外层嵌套显式标注回路类型，免按键推断
                c["roles"] = inner
                c["id"] = f"{base_id}-{kind}"
                expanded.append(c)
        return expanded
    return [case]


def _expand_cases(data: dict) -> list:
    """归一化输入为平铺 case 列表 [{id, board, roles}, ...]。

    支持两种结构：
    - 旧平铺：{"cases": [{id, board, roles}, ...]}
    - examples 单板：{id, board, roles: {"input": {...}, "output": {...}}}
      混合 roles 按回路展开成两条，id 追加 -input / -output 后缀。
    """
    if isinstance(data, dict) and "cases" in data:
        cases = _strip_expect(data["cases"])
        return [c for case in cases for c in _expand_case(case)]
    if isinstance(data, dict) and "board" in data and "roles" in data:
        return _expand_case(data)
    return []


def _cases_from_file(in_path: str) -> tuple:
    """``--in`` 入口：读 case 文件，返回 (平铺 cases, 基准目录)。"""
    data = json.loads(Path(in_path).read_text(encoding="utf-8"))
    return _expand_cases(data), Path(in_path).resolve().parent


def _project_display_name(project: str, roles_data: dict) -> str:
    """目录显示名回退：roles.project → 工程路径 stem → uuid 前 8 位。"""
    if roles_data.get("project"):
        return str(roles_data["project"])
    p = Path(project)
    if p.suffix:
        return p.stem
    return str(project)[:8]


def _roles_from_group(group: dict) -> dict:
    """把 role_infer 推断分组装配为 metrics 契约的 input/output 位号 roles。

    网络名不写死，交由 metrics 现有反查链路兜底；缺 IC 则不出组，缺电感则只出输入组。
    """
    roles: dict = {}
    if not group.get("ic"):
        return roles
    roles["input"] = {"kind": "input", "ic": group["ic"],
                      "input_caps": list(group.get("input_caps") or [])}
    if group.get("inductor"):
        # 电感同时作为输入回路 sw_net 关系法反查参照（IC ∩ 电感）
        roles["input"]["inductor"] = group["inductor"]
        roles["output"] = {"kind": "output", "ic": group["ic"],
                           "inductor": group["inductor"],
                           "out_caps": list(group.get("output_caps") or [])}
    return roles


def _manual_role_digits(roles: dict) -> dict:
    """从手工嵌套 roles 提取统一位号结构（兼容旧键 caps）。"""
    inp = roles.get("input") or {}
    out = roles.get("output") or {}
    return {
        "ic": inp.get("ic") or out.get("ic"),
        "inductor": out.get("inductor"),
        "input_caps": list(inp.get("input_caps") or inp.get("caps") or []),
        "output_caps": list(out.get("out_caps") or out.get("caps") or []),
    }


def _cap_diff(manual: list, inferred: list) -> dict:
    ms, is_ = set(manual), set(inferred)
    return {"manual": list(manual), "inferred": list(inferred),
            "only_manual": sorted(ms - is_), "only_inferred": sorted(is_ - ms),
            "same": ms == is_}


def _diff_roles(manual: dict, group: dict) -> dict:
    """手工位号 vs 推断分组比对；无差异项也保留，供报告留痕。"""
    return {
        "ic": {"manual": manual.get("ic"), "inferred": group.get("ic"),
               "same": manual.get("ic") == group.get("ic")},
        "inductor": {"manual": manual.get("inductor"), "inferred": group.get("inductor"),
                    "same": manual.get("inductor") == group.get("inductor")},
        "input_caps": _cap_diff(manual.get("input_caps", []), group.get("input_caps", [])),
        "output_caps": _cap_diff(manual.get("output_caps", []), group.get("output_caps", [])),
    }


def _has_override_diff(diff: dict) -> bool:
    if not diff["ic"]["same"] or not diff["inductor"]["same"]:
        return True
    return not diff["input_caps"]["same"] or not diff["output_caps"]["same"]


def _format_override_diff(diff: dict) -> list:
    lines: list = []
    if not diff["ic"]["same"]:
        lines.append(f"ic 手工={diff['ic']['manual']} 推断={diff['ic']['inferred']}")
    if not diff["inductor"]["same"]:
        lines.append(f"inductor 手工={diff['inductor']['manual']} 推断={diff['inductor']['inferred']}")
    for key, label in (("input_caps", "输入电容"), ("output_caps", "输出电容")):
        d = diff[key]
        if not d["same"]:
            lines.append(f"{label} 仅手工={d['only_manual']} 仅推断={d['only_inferred']}")
    return lines


def _cases_from_project(project: str, roles_path: str) -> tuple:
    """``--project`` 入口：工程经注册后端转 board，装配 cases。

    给了 ``--roles`` 读手工位号 roles（调试覆盖口）；未给则由 ``role_infer`` 从
    板模型自动推断。返回 (平铺 cases, 基准目录)；工程后端缺失 / 返回非法时抛适配层错误。
    """
    board = adapters.load_project(project)

    # 推断先行：手工口用它做覆盖比对与留痕；推断口用它装配 roles。
    infer = role_infer.infer_roles(board)
    group = infer["groups"][0]
    infer_meta = {
        "confidence": group["confidence"],
        "ic": group["ic"],
        "inductor": group["inductor"],
        "input_caps": list(group.get("input_caps") or []),
        "output_caps": list(group.get("output_caps") or []),
    }

    data: dict = {}
    if roles_path:
        data = json.loads(Path(roles_path).read_text(encoding="utf-8"))
        roles = {k: v for k, v in (("input", data.get("input")),
                                    ("output", data.get("output"))) if v}
        # 手工位号覆盖自动推断；差异在 stderr 与 case.role_infer 留痕。
        diff = _diff_roles(_manual_role_digits(roles), group)
        infer_meta["override_diff"] = diff
        if _has_override_diff(diff):
            sys.stderr.write("[role_infer] 手工角色覆盖自动推断，差异：\n")
            for line in _format_override_diff(diff):
                sys.stderr.write(f"  - {line}\n")
        else:
            sys.stderr.write("[role_infer] 手工角色与自动推断一致\n")
    else:
        if group["confidence"] == "missing":
            raise ValueError("角色自动推断未覆盖必需角色：" + ", ".join(group["missing"]))
        for warn in infer["warnings"]:
            sys.stderr.write(f"[role_infer] {warn}\n")
        if group["confidence"] == "warn":
            sys.stderr.write("[role_infer] 弱证据候选，置信度 WARN，建议人工复核\n")
        roles = _roles_from_group(group)

    display = _project_display_name(project, data)
    case = {
        "project": project or data.get("project"),
        "project_name": display,
        "id": display,
        "board": board,
        "roles": roles,
        "role_infer": infer_meta,
    }
    # 板厚由后端从板叠层（stackup）换算带出，roles 不再填板厚
    base_dir = Path(roles_path).resolve().parent if roles_path else Path(".")
    return _expand_case(case), base_dir


def _load_board_file(path, base_dir, source=None, cache=None):
    """加载归一化 board 模型文件。

    公开仓不含平台适配层：文件只接受归一化 board dict；EDA dump 包装
    （``{ok, value: ...}``）需先经私有适配层转换，这里直接报错。
    同一路径在 run 内只加载一次。
    """
    p = Path(path)
    if not p.is_absolute():
        p = base_dir / p
    key = str(p.resolve())
    if cache is not None and key in cache:
        return cache[key]

    raw = json.loads(p.read_text(encoding="utf-8"))
    if source == "dump" or (isinstance(raw, dict) and "value" in raw):
        raise ValueError("公开仓只接受归一化 board 模型；EDA dump 包装需先经适配层转换")
    board = raw
    if cache is not None:
        cache[key] = board
    return board


def _resolve_board(ref, base_dir, cache):
    """归一化 case.board 入参：内嵌 dict / 路径字符串 / {file, source} 引用。"""
    if isinstance(ref, dict) and "file" in ref:
        return _load_board_file(ref["file"], base_dir, ref.get("source"), cache)
    if isinstance(ref, str):
        return _load_board_file(ref, base_dir, None, cache)
    return ref


def _safe_name(*parts: object) -> str:
    base = "_".join(str(p) for p in parts if p)
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", base) or "case"


def _svg_case_name(r: dict) -> str:
    """case 图文件名：id 已带 -kind 后缀时不再重复拼 kind。"""
    cid = str(r.get("id") or "case")
    kind = r.get("kind")
    cap = r.get("cap")
    parts = [cid]
    if kind and not re.search(rf"[-_]{re.escape(str(kind))}$", cid):
        parts.append(kind)
    parts.append(cap)
    return _safe_name(*parts)


def run_cases(cases: list, base_dir: Path, out_path: str) -> int:
    board_cache: dict = {}
    results = []
    all_ok = True
    for case in cases:
        board = _resolve_board(case["board"], base_dir, board_cache)
        thickness = case.get("board_thickness_mm") or case["roles"].get("board_thickness_mm")
        res = g1_hot_loop.analyze(board, case["roles"], thickness_mm=thickness)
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


def run(in_path: str, out_path: str) -> int:
    cases, base_dir = _cases_from_file(in_path)
    return run_cases(cases, base_dir, out_path)


def export_cases(cases: list, base_dir: Path, out_dir: str) -> int:
    """标准化出口：按工程自包含目录落盘（行表 JSON/CSV + manifest + 主回路单图）。"""
    board_cache: dict = {}
    out = Path(out_dir)
    rows: list = []
    fig_jobs: list = []
    for case in cases:
        board = _resolve_board(case["board"], base_dir, board_cache)
        roles = case["roles"]
        thickness = case.get("board_thickness_mm") or roles.get("board_thickness_mm")
        res = g1_hot_loop.analyze(board, roles, thickness_mm=thickness)
        project = case.get("project") or case.get("id") or "board"
        pname = case.get("project_name") or project
        dcdc = roles.get("ic")
        rows.extend(export_mod.rows_from_result(project, pname, dcdc, res))
        if res.get("ok"):
            fig = export_mod.figure_name(dcdc, res.get("kind"), res.get("cap"))
            fig_jobs.append((pname, fig, board, res, roles))
    export_mod.attach_figures(rows)
    manifest = export_mod.write_outputs(rows, out)
    for pname, fig, board, res, roles in fig_jobs:
        pdir = export_mod.project_dir(out, pname)
        pdir.mkdir(parents=True, exist_ok=True)
        svg = board_svg.render_board_loop(board, res, inductor=roles.get("inductor"))
        (pdir / fig).write_text(svg, encoding="utf-8")
    sys.stdout.write(f"exported {len(rows)} rows "
                     f"({len(manifest['projects'])} projects) → {out}\n")
    return 0


def export(in_path: str, out_dir: str) -> int:
    cases, base_dir = _cases_from_file(in_path)
    return export_cases(cases, base_dir, out_dir)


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
            fname = _svg_case_name(r) + ".svg"
            (out_dir / fname).write_text(loop_svg.render_loop(r), encoding="utf-8")
            n += 1
        sys.stdout.write(f"rendered {n} case svg → {out_dir}\n")
        return 0
    svg = loop_svg.render_results(results, layout=layout)
    if out_path:
        Path(out_path).write_text(svg, encoding="utf-8")
    sys.stdout.write(svg + "\n")
    return 0


def _load_source(args, parser):
    """装配 case 列表：``--in`` 读 case 文件；``--project`` 走注册后端 + roles.json。"""
    if args.in_path and args.project:
        parser.error("--in 与 --project 互斥，只能给一个")
    if args.project:
        return _cases_from_project(args.project, args.roles_path)
    if args.in_path:
        return _cases_from_file(args.in_path)
    parser.error("需提供 --in cases.json 或 --project <工程>")


def main() -> None:
    parser = argparse.ArgumentParser(prog="dcdc_phys_check")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="跑 G1 热回路度量")
    p.add_argument("--in", dest="in_path", default="")
    p.add_argument("--project", default="", help="工程路径 / uuid（经注册后端转板模型）")
    p.add_argument("--roles", dest="roles_path", default="", help="位号级 roles.json")
    p.add_argument("--out", dest="out_path", default="")
    s = sub.add_parser("svg", help="从度量结果 JSON 生成示意 SVG")
    s.add_argument("--in", dest="in_path", required=True)
    s.add_argument("--out", dest="out_path", default="")
    s.add_argument("--layout", choices=["case", "vertical", "horizontal"], default="case",
                   help="case=一 case 一图（默认）；vertical/horizontal=多板并排堆叠")
    e = sub.add_parser("export", help="标准化出口：汇总行表 + 单图 + manifest")
    e.add_argument("--in", dest="in_path", default="")
    e.add_argument("--project", default="", help="工程路径 / uuid（经注册后端转板模型）")
    e.add_argument("--roles", dest="roles_path", default="", help="位号级 roles.json")
    e.add_argument("--out", dest="out_dir", required=True)
    args = parser.parse_args()
    try:
        if args.cmd == "run":
            cases, base = _load_source(args, parser)
            sys.exit(run_cases(cases, base, args.out_path))
        if args.cmd == "svg":
            sys.exit(render_svg(args.in_path, args.out_path, args.layout))
        if args.cmd == "export":
            cases, base = _load_source(args, parser)
            sys.exit(export_cases(cases, base, args.out_dir))
    except adapters.BackendNotAvailableError as e:
        sys.stderr.write(str(e) + "\n")
        sys.exit(2)
    except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as e:
        sys.stderr.write(f"工程入口失败：{e}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
