"""G1 输入热回路度量（hot loop）。

输入：已归一化（mm）的板模型 + 上游 F-03 给出的角色清单。
输出：回路长度、围合面积、回路过孔数、锚点清单与候选回路。

只做板级铜几何与网络连通性判定；不读手册、不算器件参数、不做瞬态/场求解。
标准库 + shapely；无内部包依赖，可在私有仓与公开仓之间原样复制。
"""
from __future__ import annotations

import heapq
import math
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import Polygon, Point
from shapely.errors import GEOSException

TOL = 1e-3  # mm，坐标重合容差

ROLE_FIELDS = ("ic", "input_caps", "sw_net", "vin_net", "gnd_net")
BOARD_FIELDS = ("components", "lines", "vias", "pours")

# 错误码
E_MISSING_ANCHOR = "missing_anchor"
E_DISCONNECTED = "disconnected_loop"
E_SELF_INTERSECT = "self_intersecting"
E_INVALID_COORD = "invalid_coordinate"
E_INVALID_INPUT = "invalid_input"


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(v)


def _dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _pt_key(x: float, y: float) -> str:
    return f"{round(x, 6)}:{round(y, 6)}"


def _near(p: Tuple[float, float], q: Tuple[float, float]) -> bool:
    return abs(p[0] - q[0]) <= TOL and abs(p[1] - q[1]) <= TOL


def _on_segment(p: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> bool:
    """p 是否落在线段 ab 上（容差 TOL）。"""
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    if abs(cross) > TOL:
        return False
    dot = (p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])
    if dot < -TOL:
        return False
    len2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    return dot <= len2 + TOL


def _proj_t(p: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> float:
    len2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    if len2 <= TOL:
        return 0.0
    return ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / len2


class _CopperGraph:
    """按网络建铜图：焊盘 / 线段端点 / 过孔 / 铺铜连通域。"""

    def __init__(self, board: Dict[str, Any]):
        self.board = board
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.adj: Dict[str, List[Tuple[str, float]]] = {}
        self._build()

    def _node(self, nid: str, kind: str, x: float, y: float,
             net: str, via: bool = False) -> str:
        self.nodes.setdefault(nid, {"kind": kind, "x": x, "y": y, "net": net, "via": via})
        self.adj.setdefault(nid, [])
        return nid

    def _add_edge(self, a: str, b: str, weight: float) -> None:
        if a == b:
            return
        self.adj[a].append((b, weight))
        self.adj[b].append((a, weight))

    def _build(self) -> None:
        lines = self.board.get("lines") or []
        vias = self.board.get("vias") or []
        pads: List[Dict[str, Any]] = []
        for comp in self.board.get("components") or []:
            for pad in comp.get("pads") or []:
                pads.append({"designator": comp.get("designator", ""), **pad})

        via_nodes: List[Tuple[str, Tuple[float, float], str]] = []
        for v in vias:
            vnet = v.get("net", "")
            vp = (float(v["x"]), float(v["y"]))
            vid = self._node(f"via:{vnet}:" + _pt_key(*vp), "via", *vp, vnet, via=True)
            via_nodes.append((vid, vp, vnet))

        # 线段：落在线段上的过孔插入链路，路径必须穿过过孔节点；只在同网络内连边
        for line in lines:
            lnet = line.get("net", "")
            a = (float(line["x1"]), float(line["y1"]))
            b = (float(line["x2"]), float(line["y2"]))
            ka = self._node(f"pt:{lnet}:" + _pt_key(*a), "pt", *a, lnet)
            kb = self._node(f"pt:{lnet}:" + _pt_key(*b), "pt", *b, lnet)
            on = [vd for vd in via_nodes if vd[2] == lnet and _on_segment(vd[1], a, b)]
            on.sort(key=lambda vd: _proj_t(vd[1], a, b))
            chain = [ka] + [vd[0] for vd in on] + [kb]
            coords = [a] + [vd[1] for vd in on] + [b]
            for i in range(len(chain) - 1):
                self._add_edge(chain[i], chain[i + 1], _dist(coords[i], coords[i + 1]))

        # 焊盘节点，接到重合端点 / 过孔（同网络）
        for pad in pads:
            pnet = pad.get("net", "")
            p = (float(pad["x"]), float(pad["y"]))
            pid = self._node(
                f"pad:{pad['designator']}:{pad.get('number', '')}",
                "pad", *p, pnet,
            )
            for nid, nd in self.nodes.items():
                if nd["kind"] in ("pt", "via") and nd["net"] == pnet and _near(p, (nd["x"], nd["y"])):
                    self._add_edge(pid, nid, 0.0)

        # 铺铜：同网络、点在铜内的焊盘/端点并入同一连通域（v1 连通域内距离记 0，
        # 沿铜边中心线精修列入后续版本）。
        for pour in self.board.get("pours") or []:
            pnet = pour.get("net", "")
            poly = pour.get("polygon") or {}
            try:
                geom = Polygon([(float(x), float(y)) for x, y in poly.get("outer", [])])
            except (GEOSException, ValueError, KeyError):
                continue
            pn = f"pour:{pnet}"
            self._node(pn, "pour", 0.0, 0.0, pnet)
            for nid, nd in self.nodes.items():
                if nd["kind"] in ("pad", "pt") and nd["net"] == pnet:
                    pt = (nd["x"], nd["y"])
                    if geom.covers(Point(pt)):
                        self._add_edge(pn, nid, 0.0)

    def shortest(self, net: str, src: str, dst: str) -> Optional[Tuple[float, int]]:
        """同网络最短路。返回 (长度, 不同过孔数)；不连通返回 None。"""
        if src not in self.adj or dst not in self.adj:
            return None
        if src == dst:
            return (0.0, 0)
        dist: Dict[str, float] = {src: 0.0}
        prev: Dict[str, Optional[str]] = {src: None}
        pq: List[Tuple[float, str]] = [(0.0, src)]
        while pq:
            d, cur = heapq.heappop(pq)
            if d > dist.get(cur, math.inf):
                continue
            if cur == dst:
                break
            for nxt, w in self.adj[cur]:
                nd = d + w
                if nd < dist.get(nxt, math.inf):
                    dist[nxt] = nd
                    prev[nxt] = cur
                    heapq.heappush(pq, (nd, nxt))
        if dst not in dist:
            return None
        path: List[str] = []
        cur: Optional[str] = dst
        while cur is not None:
            path.append(cur)
            cur = prev.get(cur)
        via_count = sum(1 for n in path if self.nodes[n]["via"])
        return (dist[dst], via_count)


def _validate_input(board: Dict[str, Any], roles: Dict[str, Any]) -> Optional[str]:
    if not isinstance(board, dict) or not isinstance(roles, dict):
        return E_INVALID_INPUT
    for f in BOARD_FIELDS:
        if f not in board:
            return E_INVALID_INPUT
    for f in ROLE_FIELDS:
        if f not in roles:
            return E_INVALID_INPUT
    if not isinstance(roles["input_caps"], list) or not roles["input_caps"]:
        return E_INVALID_INPUT
    # 坐标有限性
    for comp in board["components"]:
        for pad in comp.get("pads") or []:
            if not (_finite(pad.get("x")) and _finite(pad.get("y"))):
                return E_INVALID_COORD
    for line in board["lines"]:
        for k in ("x1", "y1", "x2", "y2"):
            if not _finite(line.get(k)):
                return E_INVALID_COORD
    for v in board["vias"]:
        if not (_finite(v.get("x")) and _finite(v.get("y"))):
            return E_INVALID_COORD
    return None


def _find_comp(board: Dict[str, Any], des: str) -> Optional[Dict[str, Any]]:
    for comp in board["components"]:
        if comp.get("designator") == des:
            return comp
    return None


def _pad_by_net(comp: Dict[str, Any], net: str) -> Optional[Dict[str, Any]]:
    for pad in comp.get("pads") or []:
        if pad.get("net") == net:
            return pad
    return None


def _loop_area(anchors: List[Dict[str, float]]) -> Tuple[Optional[float], Optional[str]]:
    outer = [(float(a["x"]), float(a["y"])) for a in anchors]
    try:
        geom = Polygon(outer)
    except (GEOSException, ValueError):
        return None, E_SELF_INTERSECT
    if not geom.is_valid:
        return None, E_SELF_INTERSECT
    return float(geom.area), None


def analyze(board: Dict[str, Any], roles: Dict[str, Any]) -> Dict[str, Any]:
    """对单块板跑 G1 热回路分析，返回结果 dict。"""
    result: Dict[str, Any] = {
        "ok": False,
        "loop_path_mm": None,
        "loop_area_mm2": None,
        "loop_via_count": None,
        "loop_anchors": [],
        "candidates": [],
        "verdict": "INFO",
        "basis": "uncalibrated",
        "note": None,
        "error": None,
    }

    err = _validate_input(board, roles)
    if err:
        result["error"] = err
        result["note"] = "输入契约不合法" if err == E_INVALID_INPUT else "坐标含非有限值"
        return result

    ic = _find_comp(board, roles["ic"])
    if ic is None:
        result["error"] = E_MISSING_ANCHOR
        result["note"] = f"找不到主控 IC：{roles['ic']}"
        return result

    ic_vin = _pad_by_net(ic, roles["vin_net"])
    ic_sw = _pad_by_net(ic, roles["sw_net"])
    ic_gnd = _pad_by_net(ic, roles["gnd_net"])
    if ic_vin is None or ic_sw is None or ic_gnd is None:
        result["error"] = E_MISSING_ANCHOR
        result["note"] = "IC 缺 VIN / SW / GND 锚点焊盘"
        return result

    graph = _CopperGraph(board)
    candidates: List[Dict[str, Any]] = []

    for cap_des in roles["input_caps"]:
        cap = _find_comp(board, cap_des)
        if cap is None:
            result["error"] = E_MISSING_ANCHOR
            result["note"] = f"找不到输入电容：{cap_des}"
            return result
        cap_pos = _pad_by_net(cap, roles["vin_net"])
        cap_neg = _pad_by_net(cap, roles["gnd_net"])
        if cap_pos is None or cap_neg is None:
            result["error"] = E_MISSING_ANCHOR
            result["note"] = f"输入电容 {cap_des} 缺 VIN/GND 焊盘"
            return result

        src_pos = f"pad:{cap_des}:{cap_pos.get('number', '')}"
        dst_vin = f"pad:{roles['ic']}:{ic_vin.get('number', '')}"
        dst_gnd = f"pad:{roles['ic']}:{ic_gnd.get('number', '')}"
        src_neg = f"pad:{cap_des}:{cap_neg.get('number', '')}"

        path_a = graph.shortest(roles["vin_net"], src_pos, dst_vin)
        path_b = graph.shortest(roles["gnd_net"], dst_gnd, src_neg)
        if path_a is None or path_b is None:
            result["error"] = E_DISCONNECTED
            broken = roles["vin_net"] if path_a is None else roles["gnd_net"]
            result["note"] = f"回路在 {broken} 段铜路径不连通"
            return result

        bridge_ic = _dist((ic_vin["x"], ic_vin["y"]), (ic_sw["x"], ic_sw["y"])) + \
            _dist((ic_sw["x"], ic_sw["y"]), (ic_gnd["x"], ic_gnd["y"]))
        bridge_cap = _dist((cap_neg["x"], cap_neg["y"]), (cap_pos["x"], cap_pos["y"]))
        loop_path = path_a[0] + path_b[0] + bridge_ic + bridge_cap
        via_count = path_a[1] + path_b[1]

        anchors = [
            {"designator": roles["ic"], "pin": str(ic_vin.get("number", "")), "net": roles["vin_net"], "role": "ic_vin", "x": float(ic_vin["x"]), "y": float(ic_vin["y"])},
            {"designator": roles["ic"], "pin": str(ic_sw.get("number", "")), "net": roles["sw_net"], "role": "ic_sw", "x": float(ic_sw["x"]), "y": float(ic_sw["y"])},
            {"designator": roles["ic"], "pin": str(ic_gnd.get("number", "")), "net": roles["gnd_net"], "role": "ic_gnd", "x": float(ic_gnd["x"]), "y": float(ic_gnd["y"])},
            {"designator": cap_des, "pin": str(cap_neg.get("number", "")), "net": roles["gnd_net"], "role": "cap_neg", "x": float(cap_neg["x"]), "y": float(cap_neg["y"])},
            {"designator": cap_des, "pin": str(cap_pos.get("number", "")), "net": roles["vin_net"], "role": "cap_pos", "x": float(cap_pos["x"]), "y": float(cap_pos["y"])},
        ]
        area, area_err = _loop_area(anchors)
        if area_err:
            result["error"] = area_err
            result["note"] = "回路锚点多边形自交"
            return result

        candidates.append({
            "cap": cap_des,
            "loop_path_mm": round(loop_path, 6),
            "loop_area_mm2": round(area, 6),
            "loop_via_count": via_count,
            "anchors": anchors,
        })

    # 主回路取围合面积最小
    primary = min(candidates, key=lambda c: c["loop_area_mm2"])
    result["ok"] = True
    result["loop_path_mm"] = primary["loop_path_mm"]
    result["loop_area_mm2"] = primary["loop_area_mm2"]
    result["loop_via_count"] = primary["loop_via_count"]
    result["loop_anchors"] = primary["anchors"]
    result["candidates"] = [
        {"cap": c["cap"], "loop_path_mm": c["loop_path_mm"],
         "loop_area_mm2": c["loop_area_mm2"], "loop_via_count": c["loop_via_count"]}
        for c in candidates
        if c["cap"] != primary["cap"]
    ]
    return result
