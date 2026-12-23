"""标准化度量出口：汇总行表 + manifest 构造。纯标准库，不重算几何。

把 :mod:`g1_hot_loop.analyze` 的单版结果（主回路 + 候选）展开为扁平行记录，
供下游跨版筛选 / 加工对照；本模块只交单版事实，不出 Δ、不做对照编排。
"""
from __future__ import annotations

import csv
import datetime
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1.0"
METHOD_VERSION = "g1-1.0"
METHOD_NOTE = (
    "面积走焊盘边沿 A 方案；板厚缺省 0.0，过孔垂直段按板厚×孔数计入回路长度；"
    "回路禁区由电感焊盘几何凸包计算，不依赖 bodyBBox；"
    "分段为输入 vin/gnd、输出 sw/vout/gnd，桥接为 ind 桥 + cap 桥；IC 两脚间只作闭合边，不量桥长。"
)

_SEG_LABELS = {"input": ("vin", "gnd"), "output": ("sw", "vout", "gnd")}
_BRIDGE_LABELS = {"input": ("cap",), "output": ("ind", "cap")}

# CSV 标量列（segments/bridges 另行展开成列）。
_CSV_FIELDS = [
    "project", "project_name", "dcdc", "kind", "cap", "role", "cap_value",
    "loop_path_mm", "loop_area_mm2", "loop_via_count", "copper_mm",
    "via_vdrop_mm", "board_thickness_mm", "thickness_missing",
    "status", "error", "note", "area_err",
    "figure",
]


def _safe(part: Any) -> str:
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(part or ""))
    return base.strip("_") or "x"


def _seg_dict(kind: Optional[str], result: Dict[str, Any]) -> Dict[str, float]:
    seg: Dict[str, float] = {}
    for lab in _SEG_LABELS.get(kind or "", ()):
        v = result.get(f"{lab}_mm")
        if v is not None:
            seg[lab] = v
    if not seg:
        seg = {s["label"]: s["mm"] for s in result.get("segments", []) if s.get("mm") is not None}
    return seg


def _bridge_dict(kind: Optional[str], result: Dict[str, Any]) -> Dict[str, float]:
    br: Dict[str, float] = {}
    for lab in _BRIDGE_LABELS.get(kind or "", ()):
        v = result.get(f"{lab}_bridge_mm")
        if v is not None:
            br[lab] = v
    if not br:
        br = {b["label"]: b["mm"] for b in result.get("bridges", []) if b.get("mm") is not None}
    return br


def _row(project: str, project_name: str, dcdc: str, kind: Optional[str], role: str,
         cap: Optional[str], cap_value: Optional[str], result: Dict[str, Any],
         area_err: Optional[str], status: str) -> Dict[str, Any]:
    return {
        "project": project,
        "project_name": project_name,
        "dcdc": dcdc,
        "kind": kind,
        "cap": cap,
        "role": role,
        "cap_value": cap_value,
        "loop_path_mm": result.get("loop_path_mm"),
        "loop_area_mm2": result.get("loop_area_mm2"),
        "loop_via_count": result.get("loop_via_count"),
        "copper_mm": result.get("copper_mm"),
        "via_vdrop_mm": result.get("via_vdrop_mm"),
        "board_thickness_mm": result.get("board_thickness_mm"),
        "thickness_missing": bool(result.get("thickness_missing", False)),
        "segments": _seg_dict(kind, result),
        "bridges": _bridge_dict(kind, result),
        "status": status,
        "error": result.get("error"),
        "note": result.get("note"),
        "area_err": area_err,
        # 原始穿禁区明细保留给 diff / 内部排查；不导出"绕/不绕"展示文字列。
        "blocked_bodies": result.get("blocked_bodies") or [],
        "figure": None,
    }


def rows_from_result(project: str, project_name: str, dcdc: str,
                     result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把一条 analyze 结果展开为 primary 行 + 候选行。

    失败侧也出行记录，数值字段置 null，error/note 标明。
    """
    kind = result.get("kind")
    status = "ok" if result.get("ok") else "error"
    rows: List[Dict[str, Any]] = [
        _row(project, project_name, dcdc, kind, "primary", result.get("cap"),
             result.get("cap_value"), result, None, status)
    ]
    for c in result.get("candidates", []):
        c_status = "ok" if c.get("loop_area_mm2") is not None else "error"
        rows.append(_row(project, project_name, dcdc, kind, "candidate", c.get("cap"),
                         c.get("cap_value"), c, c.get("area_err"), c_status))
    return rows


def figure_name(dcdc: Optional[str], kind: Optional[str], cap: Optional[str]) -> str:
    """SVG 文件名：<dcdc>_<kind>_<cap>.svg（工程名由所在目录承载，不进文件名）。"""
    parts = [_safe(p) for p in (dcdc, kind, cap) if p]
    return "_".join(parts) + ".svg"


def project_dir(out_dir: Path, project: str) -> Path:
    return Path(out_dir) / _safe(project)


def attach_figures(rows: List[Dict[str, Any]]) -> None:
    """按关联键回填主回路行 figure 文件名（相对工程目录）；候选行不出图，置 null。"""
    for r in rows:
        if r["role"] != "primary" or r["status"] != "ok":
            r["figure"] = None
            continue
        r["figure"] = figure_name(r["dcdc"], r["kind"], r["cap"])


def group_by_project(rows: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(r["project_name"], []).append(r)
    return groups


def new_timestamp() -> str:
    """归档目录时间戳：YYYYMMDDHHMMSS，无短横线。"""
    return datetime.datetime.now().strftime("%Y%m%d%H%M%S")


def prepare_project(out_dir: Path, project: str, timestamp: str) -> Path:
    """归档工程根目录上一套产物，再建好空工程目录。

    根目录现有文件（不含已有归档子目录）整体移入 ``<project>/<timestamp>/``；
    新产物随后写到工程根目录。
    """
    project_dir = Path(out_dir) / _safe(project)
    if project_dir.exists():
        archive_dir = project_dir / timestamp
        archive_dir.mkdir(parents=True, exist_ok=True)
        for item in project_dir.iterdir():
            if item.is_dir():
                continue  # 已有归档子目录保留
            shutil.move(str(item), str(archive_dir / item.name))
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir


def build_manifest(project: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """单工程清单：行 ↔ 本目录 SVG 关联 + 口径版本；全量数值在 metrics.json。"""
    mrows = [
        {k: r[k] for k in ("dcdc", "kind", "cap", "role")} | {"figure": r["figure"]}
        for r in rows
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "method_version": METHOD_VERSION,
        "method_note": METHOD_NOTE,
        "project": project,
        "rows": mrows,
    }


def _csv_columns(rows: List[Dict[str, Any]]) -> List[str]:
    seg = sorted({lab for r in rows for lab in r["segments"]})
    br = sorted({lab for r in rows for lab in r["bridges"]})
    return (_CSV_FIELDS
            + [f"segment_{lab}_mm" for lab in seg]
            + [f"bridge_{lab}_mm" for lab in br])


def write_csv(rows: List[Dict[str, Any]], path: Path) -> None:
    cols = _csv_columns(rows)
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            flat = {k: r.get(k) for k in _CSV_FIELDS}
            for lab, v in r["segments"].items():
                flat[f"segment_{lab}_mm"] = v
            for lab, v in r["bridges"].items():
                flat[f"bridge_{lab}_mm"] = v
            writer.writerow(flat)


def write_project_outputs(project: str, rows: List[Dict[str, Any]],
                         project_dir: Path) -> Dict[str, Any]:
    """写单工程目录的 metrics.json / metrics.csv / manifest.json。"""
    project_dir = Path(project_dir)
    (project_dir / "metrics.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "project": project, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(rows, project_dir / "metrics.csv")
    manifest = build_manifest(project, rows)
    (project_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def write_outputs(rows: List[Dict[str, Any]], out_dir: Path) -> Dict[str, Any]:
    """按工程分组落盘：各工程自包含目录，旧套产物归档到时间戳子目录。

    目录名取 ``project_name``（短名 / stem / uuid 前 8 位）；行表与 manifest
    保留完整 ``project`` 标识（路径 / uuid），不进目录名。
    """
    out = Path(out_dir)
    timestamp = new_timestamp()
    groups = group_by_project(rows)
    for pname, prows in groups.items():
        project = prows[0]["project"]
        pdir = prepare_project(out, pname, timestamp)
        write_project_outputs(project, prows, pdir)
    return {"projects": sorted(groups.keys())}
