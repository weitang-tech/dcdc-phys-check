"""角色自动推断（通用层，平台无关）。

输入归一化 board（components / lines / vias / pours），输出角色分组 + 证据 +
置信度；不接触 EDA 原始字段，不写死具体芯片位号 / 网络名 / 库 uuid。

置信度三档（req-005 v1.1 §九）：
- ``high``：位号前缀 + 网络归属双证据命中；
- ``warn``：仅前缀或仅网络归属单一证据，仍进候选并标 WARN；
- ``missing``：推不出该角色，记 ``missing_role``，不在全板凑回路。

metrics 接口不变：本层产出的位号角色经现有契约装配为
``input.{ic, inductor, caps}`` / ``output.{ic, inductor, caps}``。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

#: 内置默认归一表（规则即数据，Python 数据，不引外部配置依赖）。
#: 角色网络 → 匹配关键字（精确相等优先，包含兜底；归一后大写）。
NET_RULES: Dict[str, List[str]] = {
    "GND": ["GND", "PGND", "AGND", "EGND", "DGND", "SGND", "0V"],
    "SW": ["SW", "SWITCH", "BST"],
    "VIN": ["VIN", "PVIN", "VBAT", "VBUS", "IN"],
    "VOUT": ["VOUT", "OUT", "VCC"],
    "FB": ["FB", "VSENSE", "VFB", "SENSE"],
    "EN": ["EN", "SS", "ON"],
}

#: 位号前缀 → 器件类。
IC_PREFIXES = ("U", "Q")
INDUCTOR_PREFIX = "L"
CAP_PREFIX = "C"

#: bulk 电容容值下限（µF）；低于此值的 VIN/VOUT-GND 电容判为去耦，不进 bulk 候选。
#: 阈值未标定，证据标 ``uncalibrated``，仅作辅助判据。
BULK_MIN_UF = 1.0

#: 后缀剥离：电压档 _3V3 / _1V2，通道档 _CH1 / _CH2。
_SUFFIX_RE = re.compile(r"_(?:\d+V\d*|CH\d+|CH[A-Z])$", re.I)
_PREFIX_RE = re.compile(r"^([A-Za-z]+)")
_CAP_VALUE_RE = re.compile(r"([\d.]+)\s*(u|µ|n|p)\s*[fF]")


def _norm_net(name: str) -> str:
    """网络名归一：去后缀 → 大写 → 连接符统一为下划线。"""
    s = str(name or "").strip().upper()
    s = _SUFFIX_RE.sub("", s)
    return s.replace("-", "_").replace(" ", "_")


def _role_net(net: str) -> Optional[str]:
    """归一网络名 → 角色网络；无名网络 ``$1Nxx`` 与未知名返回 None。"""
    n = _norm_net(net)
    if not n or n.startswith("$"):
        return None
    for role, keys in NET_RULES.items():
        if n in keys:
            return role
    for role, keys in NET_RULES.items():
        if any(k in n for k in keys):
            return role
    return None


def _prefix(designator: str) -> str:
    m = _PREFIX_RE.match(str(designator or ""))
    return m.group(1).upper() if m else ""


def _comp_nets(comp: Dict[str, Any]) -> List[str]:
    return [str(p.get("net") or "") for p in (comp.get("pads") or [])]


def _comp_role_nets(comp: Dict[str, Any]) -> Dict[str, List[str]]:
    """器件焊盘网络按角色归组：{role: [原始网络名]}。"""
    roles: Dict[str, List[str]] = {}
    for net in _comp_nets(comp):
        role = _role_net(net)
        if role:
            roles.setdefault(role, []).append(net)
    return roles


def _cap_uf(value: Any) -> Optional[float]:
    """解析电容容值字符串为 µF；解析不出返回 None。"""
    m = _CAP_VALUE_RE.search(str(value or ""))
    if not m:
        return None
    v = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("u", "µ"):
        return v
    if unit == "n":
        return v / 1000.0
    if unit == "p":
        return v / 1e6
    return None


def _evidence(designator: str, basis: str, nets: List[str],
              extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ev: Dict[str, Any] = {"designator": designator, "basis": basis, "nets": nets}
    if extra:
        ev.update(extra)
    return ev


def _infer_ic(comps: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """选主控 IC：前缀 U/Q 且同时挂 VIN/SW/GND；双证据优先，引脚数最多。"""
    candidates: List[Tuple[Dict[str, Any], bool, bool, Dict[str, List[str]]]] = []
    for comp in comps:
        des = str(comp.get("designator") or "")
        if not des:
            continue
        pre_hit = _prefix(des) in IC_PREFIXES
        role_nets = _comp_role_nets(comp)
        net_hit = all(k in role_nets for k in ("VIN", "SW", "GND"))
        if not (pre_hit or net_hit):
            continue
        candidates.append((comp, pre_hit, net_hit, role_nets))

    if not candidates:
        return None, ["missing_role:ic"]

    candidates.sort(
        key=lambda c: (c[1] and c[2], len(c[0].get("pads") or [])),
        reverse=True,
    )
    comp, pre_hit, net_hit, role_nets = candidates[0]
    des = str(comp["designator"])
    confidence = "high" if pre_hit and net_hit else "warn"
    evidence = _evidence(
        des, "prefix+net" if pre_hit and net_hit else "single",
        sorted({n for ns in role_nets.values() for n in ns}),
        {"role_nets": {k: sorted(v) for k, v in role_nets.items()}},
    )
    return {"designator": des, "confidence": confidence, "evidence": evidence}, []


def _infer_inductor(comps: List[Dict[str, Any]], ic_nets: Dict[str, List[str]]
                    ) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """选电感：前缀 L，一脚 SW、一脚 VOUT。"""
    candidates: List[Tuple[Dict[str, Any], bool, bool, Dict[str, List[str]]]] = []
    for comp in comps:
        des = str(comp.get("designator") or "")
        if not des:
            continue
        pre_hit = _prefix(des) == INDUCTOR_PREFIX
        role_nets = _comp_role_nets(comp)
        net_hit = "SW" in role_nets and "VOUT" in role_nets
        if not (pre_hit or net_hit):
            continue
        candidates.append((comp, pre_hit, net_hit, role_nets))

    if not candidates:
        return None, ["missing_role:inductor"]

    candidates.sort(key=lambda c: (c[1] and c[2],), reverse=True)
    comp, pre_hit, net_hit, role_nets = candidates[0]
    des = str(comp["designator"])
    confidence = "high" if pre_hit and net_hit else "warn"
    evidence = _evidence(
        des, "prefix+net" if pre_hit and net_hit else "single",
        sorted({n for ns in role_nets.values() for n in ns}),
        {"role_nets": {k: sorted(v) for k, v in role_nets.items()}},
    )
    return {"designator": des, "confidence": confidence, "evidence": evidence}, []


def _classify_caps(comps: List[Dict[str, Any]]) -> Dict[str, Any]:
    """电容按两端网络归组：VIN-GND 输入 / VOUT-GND 输出；nF 级判去耦不进 bulk。"""
    input_caps: List[Dict[str, Any]] = []
    output_caps: List[Dict[str, Any]] = []
    decoupling: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for comp in comps:
        des = str(comp.get("designator") or "")
        if not des or _prefix(des) != CAP_PREFIX:
            continue
        role_nets = _comp_role_nets(comp)
        has = lambda r: r in role_nets  # noqa: E731
        uf = _cap_uf(comp.get("value"))
        bulk = uf is None or uf >= BULK_MIN_UF

        if has("VIN") and has("GND"):
            ev = _evidence(des, "net", sorted({n for ns in role_nets.values() for n in ns}),
                           {"uf": uf, "uncalibrated": uf is not None})
            if bulk:
                input_caps.append({"designator": des, "evidence": ev,
                                   "confidence": "high" if uf is not None else "warn"})
            else:
                decoupling.append(ev)
        elif has("VOUT") and has("GND"):
            ev = _evidence(des, "net", sorted({n for ns in role_nets.values() for n in ns}),
                           {"uf": uf, "uncalibrated": uf is not None})
            if bulk:
                output_caps.append({"designator": des, "evidence": ev,
                                    "confidence": "high" if uf is not None else "warn"})
            else:
                decoupling.append(ev)

    if not input_caps:
        warnings.append("missing_role:input_caps")
    if not output_caps:
        warnings.append("missing_role:output_caps")
    return {"input_caps": input_caps, "output_caps": output_caps,
            "decoupling": decoupling, "warnings": warnings}


def infer_roles(board: Dict[str, Any]) -> Dict[str, Any]:
    """从 board 推断角色分组（第一版单路 buck，单组）。

    返回 ``{groups: [...], warnings: [...]}``；每组含 ``ic / inductor /
    input_caps / output_caps / confidence / missing / evidence``。
    """
    comps = list(board.get("components") or [])
    warnings: List[str] = []

    ic, ic_missing = _infer_ic(comps)
    ind, ind_missing = _infer_inductor(comps, {})
    caps = _classify_caps(comps)
    warnings.extend(caps.pop("warnings"))

    missing: List[str] = []
    missing.extend(ic_missing)
    missing.extend(ind_missing)

    group: Dict[str, Any] = {
        "ic": ic["designator"] if ic else None,
        "inductor": ind["designator"] if ind else None,
        "input_caps": [c["designator"] for c in caps["input_caps"]],
        "output_caps": [c["designator"] for c in caps["output_caps"]],
        "confidence": "high",
        "missing": missing,
        "evidence": {
            "ic": ic["evidence"] if ic else None,
            "inductor": ind["evidence"] if ind else None,
            "input_caps": [c["evidence"] for c in caps["input_caps"]],
            "output_caps": [c["evidence"] for c in caps["output_caps"]],
            "decoupling": caps["decoupling"],
        },
    }

    confs = [x["confidence"] for x in (ic, ind) if x]
    confs += [c["confidence"] for c in caps["input_caps"] + caps["output_caps"]]
    if missing:
        group["confidence"] = "missing"
    elif "warn" in confs:
        group["confidence"] = "warn"

    return {"groups": [group], "warnings": warnings}
