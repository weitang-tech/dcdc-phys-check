"""A/B 同口径 diff 算子。

消费两份 :mod:`g1_hot_loop.analyze` 结果，按回路类型 + 主电容位号配对，校验口径
一致性，计算逐量差值（delta = b - a）与方向。纯标准库，不重算几何、不访问板模型。

口径原则（与纪要-002 突破 2 一致）：
- 只给数和方向，不评好坏；方向只描述数值变化，不等同优劣。
- 阻断项（回路类型 / 主电容 / 板厚不同）不可比，Δ 留空，仅保留原值。
- 提示项（绕本体状态不同）不阻断：两侧仍出数值与差值，差异写入 warnings，是否可比交人判断。
- 某一侧量为 null（自交 / 本体穿越 / 缺失），该量 delta 留空，不参与方向判定。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

TOL = 1e-3  # mm，差值方向判定容差

_PRIMARY_FIELDS = ("loop_path_mm", "copper_mm", "loop_area_mm2", "loop_via_count")

# 段 / 桥 label 按回路类型取；gnd 段两种类型共用。
_SEG_LABELS: Dict[str, tuple] = {"input": ("vin", "gnd"), "output": ("sw", "vout", "gnd")}
_BRIDGE_LABELS: Dict[str, tuple] = {"input": ("cap",), "output": ("ind", "cap")}

# 方向语义：面积 → smaller/larger；孔数 → fewer/more；长度类 → shorter/longer。
_COUNT_FIELDS = {"loop_via_count"}
_AREA_FIELDS = {"loop_area_mm2"}


def _num(v: Any) -> Optional[float]:
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def _label_map(items: Optional[List[Dict[str, Any]]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for it in items or []:
        lab = it.get("label")
        mm = _num(it.get("mm"))
        if lab is not None and mm is not None:
            out[lab] = mm
    return out


def _view(result: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """从 analyze 结果（主回路或候选）抽主量 + 段/桥视图。

    兼容两种结构：顶层平铺字段（vin_mm/gnd_mm/...），与候选列表里的
    segments/bridges 结构化列表。
    """
    if not result:
        return {"loop_path_mm": None, "copper_mm": None, "loop_area_mm2": None,
                "loop_via_count": None, "segments": {}, "bridges": {}}

    kind = result.get("kind")
    view: Dict[str, Any] = {f: _num(result.get(f)) for f in _PRIMARY_FIELDS}

    seg: Dict[str, float] = {}
    for lab in _SEG_LABELS.get(kind, ()):
        flat = _num(result.get(f"{lab}_mm"))
        if flat is not None:
            seg[lab] = flat
    if not seg:
        seg = _label_map(result.get("segments"))
    view["segments"] = seg

    br: Dict[str, float] = {}
    for lab in _BRIDGE_LABELS.get(kind, ()):
        flat = _num(result.get(f"{lab}_bridge_mm"))
        if flat is not None:
            br[lab] = flat
    if not br:
        br = _label_map(result.get("bridges"))
    view["bridges"] = br
    return view


def _direction(field: str, delta: Optional[float]) -> Optional[str]:
    if delta is None:
        return None
    if abs(delta) <= TOL:
        return "same"
    if field in _COUNT_FIELDS:
        return "fewer" if delta < 0 else "more"
    if field in _AREA_FIELDS:
        return "smaller" if delta < 0 else "larger"
    return "shorter" if delta < 0 else "longer"


def _delta(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None:
        return None
    return round(b - a, 6)


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    """相对 A 侧原值的变化率：(b - a) / a；A 为 0 / 空 / 非有限时留空。"""
    if a is None or b is None:
        return None
    if not isinstance(a, (int, float)) or not math.isfinite(a) or a == 0:
        return None
    return round((b - a) / a, 6)


def _thickness_missing(result: Optional[Dict[str, Any]]) -> bool:
    """孔数 > 0 而板厚缺失（None 或 <= 0）：物理不可能组合，板厚未接入。"""
    if not result:
        return False
    th = _num(result.get("board_thickness_mm"))
    vias = _num(result.get("loop_via_count"))
    return (vias is not None and vias > 0) and (th is None or th <= 0)


def _map_delta(a: Dict[str, float], b: Dict[str, float], count: bool) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for lab in sorted(set(a) | set(b)):
        out[lab] = _delta(a.get(lab), b.get(lab))
    return out


def _map_direction(a: Dict[str, float], b: Dict[str, float], area: bool) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for lab in sorted(set(a) | set(b)):
        d = _delta(a.get(lab), b.get(lab))
        out[lab] = _direction("loop_area_mm2" if area else "loop_path_mm", d)
    return out


def _pair(cap: Any, va: Optional[Dict[str, Any]], vb: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    va = va or _view(None)
    vb = vb or _view(None)
    delta: Dict[str, Any] = {}
    delta_pct: Dict[str, Any] = {}
    direction: Dict[str, Any] = {}
    for f in _PRIMARY_FIELDS:
        delta[f] = _delta(va.get(f), vb.get(f))
        direction[f] = _direction(f, delta[f])
        delta_pct[f] = _pct(va.get(f), vb.get(f))
    delta["segments"] = _map_delta(va["segments"], vb["segments"], False)
    delta["bridges"] = _map_delta(va["bridges"], vb["bridges"], False)
    direction["segments"] = _map_direction(va["segments"], vb["segments"], False)
    direction["bridges"] = _map_direction(va["bridges"], vb["bridges"], False)
    return {"cap": cap, "a": va, "b": vb, "delta": delta,
            "delta_pct": delta_pct, "direction": direction}


def diff(result_a: Dict[str, Any], result_b: Dict[str, Any]) -> Dict[str, Any]:
    """对比同一 DCDC 段的两版度量结果。

    :param result_a: 改前 analyze 结果。
    :param result_b: 改后 analyze 结果。
    :return: ``comparable / partial / mismatches / warnings / kind / primary / candidates``。
        阻断项不可比时 ``primary.delta`` 整组留空，仅保留原值与原因；
        提示项（warnings）不阻断，两侧原值、Δ 与方向照常给出。
    """
    kind_a, kind_b = result_a.get("kind"), result_b.get("kind")
    cap_a, cap_b = result_a.get("cap"), result_b.get("cap")
    th_a, th_b = result_a.get("board_thickness_mm"), result_b.get("board_thickness_mm")
    block_a = bool(result_a.get("blocked_bodies"))
    block_b = bool(result_b.get("blocked_bodies"))

    # 阻断项：回路类型 / 主电容 / 板厚不同，对象或长度口径不可比，Δ 留空。
    mismatches: List[str] = []
    # 提示项：绕本体状态不同，两侧仍出数值与差值，口径差异交人判断。
    warnings: List[str] = []
    if kind_a != kind_b:
        mismatches.append(f"kind: {kind_a} != {kind_b}")
    if cap_a != cap_b:
        mismatches.append(f"cap: {cap_a} != {cap_b}")
    if _num(th_a) is not None and _num(th_b) is not None and abs(th_a - th_b) > TOL:
        mismatches.append(f"board_thickness_mm: {th_a} != {th_b}")
    # 孔数 > 0 而板厚缺失（两侧同时缺也触发）：物理不可能组合，不可比。
    if _thickness_missing(result_a) or _thickness_missing(result_b):
        mismatches.append("thickness_missing")
    if block_a != block_b:
        warnings.append(f"blocked_bodies: {block_a} != {block_b}")

    comparable = not mismatches
    partial = not (result_a.get("ok") and result_b.get("ok"))

    primary = _pair(cap_a, _view(result_a), _view(result_b))
    if not comparable:
        # 阻断项不可比：清空差值与方向，仅保留两侧原值。
        primary["delta"] = {f: None for f in _PRIMARY_FIELDS}
        primary["delta"]["segments"] = {}
        primary["delta"]["bridges"] = {}
        primary["delta_pct"] = {f: None for f in _PRIMARY_FIELDS}
        primary["direction"] = {f: None for f in _PRIMARY_FIELDS}
        primary["direction"]["segments"] = {}
        primary["direction"]["bridges"] = {}

    b_cands = {c.get("cap"): c for c in result_b.get("candidates", [])}
    candidates: List[Dict[str, Any]] = []
    for ca in result_a.get("candidates", []):
        cb = b_cands.pop(ca.get("cap"), None)
        candidates.append(_pair(ca.get("cap"), _view(ca), _view(cb)))
    for cb in b_cands.values():
        candidates.append(_pair(cb.get("cap"), None, _view(cb)))

    return {
        "comparable": comparable,
        "partial": partial,
        "mismatches": mismatches,
        "warnings": warnings,
        "kind": kind_a or kind_b,
        "primary": primary,
        "candidates": candidates,
    }
