"""G1 热回路度量（hot loop）。

输入：已归一化（mm）的板模型 + 上游 F-03 给出的角色清单。
输出：回路长度、围合面积、回路过孔数、锚点清单与候选回路。

度量底座（铜图、可见性最短路、几何工具）与输入/输出无关；输入、输出的差异
只体现在"回路规格"上：铜段、器件桥、锚点集合由规格构造器给出，通用度量按规格
求解。第一版先落地输入规格，输出规格随后接入。

只做板级铜几何与网络连通性判定；不读手册、不算器件参数、不做瞬态/场求解。
标准库 + shapely；无内部包依赖，可在私有仓与公开仓之间原样复制。
"""
from __future__ import annotations

import heapq
import math
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import Polygon
from shapely.errors import GEOSException

from dcdc_phys_check.geom.geodesic import VisibilitySolver
from dcdc_phys_check.geom import primitives

TOL = 1e-3  # mm，坐标重合容差

# 过孔垂直段（板厚）折算：默认 0.0 即不计板厚，保持历史平面投影口径；
# 调用方可显式传入板厚（mm），按 板厚 × 孔数 计入回路总长。
DEFAULT_THICKNESS_MM = 0.0

INPUT_ROLE_FIELDS = ("ic", "input_caps", "sw_net", "vin_net", "gnd_net")
OUTPUT_ROLE_FIELDS = ("ic", "inductor", "out_caps", "sw_net", "vout_net", "gnd_net")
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


def _edge_point(pad: Dict[str, Any], toward: Tuple[float, float]) -> Tuple[float, float]:
    """焊盘朝 toward 一侧的边沿交点；无外形/无交点回退中心。"""
    cx, cy = float(pad["x"]), float(pad["y"])
    outline = pad.get("outline")
    if not outline:
        return (cx, cy)
    pt = primitives.ray_polygon_intersect((cx, cy), toward, outline)
    return pt if pt is not None else (cx, cy)


def _edge_inset(pad: Dict[str, Any], toward: Tuple[float, float]) -> float:
    """中心到朝 toward 侧边沿的距离（焊盘内部扣减量）；无外形返回 0。"""
    cx, cy = float(pad["x"]), float(pad["y"])
    ex, ey = _edge_point(pad, toward)
    return _dist((cx, cy), (ex, ey))


def _norm_layer(v: Any) -> Optional[str]:
    """归一板层编号；空/跨层编码(12)返回 None（跨层，两层都参与）。"""
    if v is None:
        return None
    s = str(v).strip()
    if s == "" or s == "12":
        return None
    return s


def _layer_match(node_layer: Optional[str], pour_layer: Any) -> bool:
    """节点层与铜皮层是否同层；未标注/跨层节点兼容落任意层。"""
    if node_layer is None:
        return True
    pl = _norm_layer(pour_layer)
    if pl is None:
        return True
    return node_layer == pl


def _point_in_poly(poly: Dict[str, Any], pt: Tuple[float, float]) -> bool:
    try:
        return primitives.point_in_polygon((float(pt[0]), float(pt[1])), poly)
    except (GEOSException, ValueError, KeyError, TypeError):
        return False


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
        # adj 边存 (邻接节点, 权重, 是否跨层桥接)；bridge 边只在同层不可达时兜底
        self.adj: Dict[str, List[Tuple[str, float, bool]]] = {}
        self._build()

    def _node(self, nid: str, kind: str, x: float, y: float,
             net: str, via: bool = False, layer: Optional[str] = None) -> str:
        self.nodes.setdefault(nid, {"kind": kind, "x": x, "y": y, "net": net,
                                   "via": via, "layer": layer})
        self.adj.setdefault(nid, [])
        return nid

    def _add_edge(self, a: str, b: str, weight: float, bridge: bool = False) -> None:
        if a == b:
            return
        self.adj[a].append((b, weight, bridge))
        self.adj[b].append((a, weight, bridge))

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
            # 过孔天然跨层：无单一层，作为层间桥节点
            vid = self._node(f"via:{vnet}:" + _pt_key(*vp), "via", *vp, vnet,
                             via=True, layer=None)
            via_nodes.append((vid, vp, vnet))

        # 线段：落在线段上的过孔插入链路，路径必须穿过过孔节点；只在同网络、同层连边
        for line in lines:
            lnet = line.get("net", "")
            llayer = _norm_layer(line.get("layer"))
            a = (float(line["x1"]), float(line["y1"]))
            b = (float(line["x2"]), float(line["y2"]))
            ka = self._node(f"pt:{lnet}:" + _pt_key(*a), "pt", *a, lnet, layer=llayer)
            kb = self._node(f"pt:{lnet}:" + _pt_key(*b), "pt", *b, lnet, layer=llayer)
            on = [vd for vd in via_nodes if vd[2] == lnet and _on_segment(vd[1], a, b)]
            on.sort(key=lambda vd: _proj_t(vd[1], a, b))
            chain = [ka] + [vd[0] for vd in on] + [kb]
            coords = [a] + [vd[1] for vd in on] + [b]
            for i in range(len(chain) - 1):
                self._add_edge(chain[i], chain[i + 1], _dist(coords[i], coords[i + 1]))

        # 焊盘节点，接到重合端点（同网络同层）/ 过孔（同网络，跨层桥接）
        for pad in pads:
            pnet = pad.get("net", "")
            player = _norm_layer(pad.get("layer"))
            p = (float(pad["x"]), float(pad["y"]))
            pid = self._node(
                f"pad:{pad['designator']}:{pad.get('number', '')}",
                "pad", *p, pnet, layer=player,
            )
            for nid, nd in self.nodes.items():
                if nd["net"] != pnet:
                    continue
                if not _near(p, (nd["x"], nd["y"])):
                    continue
                if nd["kind"] == "via":
                    self._add_edge(pid, nid, 0.0, bridge=True)
                elif nd["kind"] == "pt" and _layer_match(player, nd.get("layer")):
                    self._add_edge(pid, nid, 0.0, bridge=False)

        # 铺铜：同网络、同层、点在铜域内的终端两两按铜域内可见性最短路连边。
        # 过孔跨层，始终落域作为层间桥；不同层铜皮互不连通，杜绝底层大铜皮平面直穿。
        # 同一铜域的可见性图只构建一次，再对终端对做 Dijkstra 查询。
        for pour in self.board.get("pours") or []:
            pnet = pour.get("net", "")
            poly = pour.get("polygon") or {}
            covered: List[Tuple[str, Dict[str, Any]]] = []
            for nid, nd in self.nodes.items():
                if nd["kind"] not in ("pad", "pt", "via") or nd["net"] != pnet:
                    continue
                if not nd["via"] and not _layer_match(nd.get("layer"), pour.get("layer")):
                    continue
                pt = (nd["x"], nd["y"])
                if _point_in_poly(poly, pt):
                    covered.append((nid, nd))
            if len(covered) < 2:
                continue
            solver = VisibilitySolver(poly, [(nd["x"], nd["y"]) for _, nd in covered])
            for i in range(len(covered)):
                ni, di = covered[i]
                for j in range(i + 1, len(covered)):
                    nj, dj = covered[j]
                    length, _ = solver.query((di["x"], di["y"]), (dj["x"], dj["y"]))
                    if length is not None:
                        # 任一端是过孔的铜域边属于跨层桥接，同层连通时不走
                        bridge = di["via"] or dj["via"]
                        self._add_edge(ni, nj, length, bridge=bridge)

    def _dijkstra(self, src: str, dst: str,
                  allow_bridge: bool) -> Optional[Tuple[Dict[str, float], Dict[str, Optional[str]]]]:
        dist: Dict[str, float] = {src: 0.0}
        prev: Dict[str, Optional[str]] = {src: None}
        pq: List[Tuple[float, str]] = [(0.0, src)]
        while pq:
            d, cur = heapq.heappop(pq)
            if d > dist.get(cur, math.inf):
                continue
            if cur == dst:
                break
            for nxt, w, bridge in self.adj[cur]:
                if bridge and not allow_bridge:
                    continue
                nd = d + w
                if nd < dist.get(nxt, math.inf):
                    dist[nxt] = nd
                    prev[nxt] = cur
                    heapq.heappush(pq, (nd, nxt))
        if dst not in dist:
            return None
        return dist, prev

    def shortest(self, net: str, src: str, dst: str) -> Optional[Tuple[float, int]]:
        """同网络最短路。返回 (长度, 不同过孔数)；不连通返回 None。

        两阶段：先只走同层边；同层不可达才放开跨层桥接（过孔 + 底层铜皮）。
        同块内已有同层铜皮连通时，不允许经底层换层绕行。
        """
        if src not in self.adj or dst not in self.adj:
            return None
        if src == dst:
            return (0.0, 0)
        res = self._dijkstra(src, dst, allow_bridge=False)
        if res is None:
            res = self._dijkstra(src, dst, allow_bridge=True)
        if res is None:
            return None
        dist, prev = res
        path: List[str] = []
        cur: Optional[str] = dst
        while cur is not None:
            path.append(cur)
            cur = prev.get(cur)
        via_count = sum(1 for n in path if self.nodes[n]["via"])
        return (dist[dst], via_count)


def _validate_input(board: Dict[str, Any], roles: Dict[str, Any], kind: str) -> Optional[str]:
    if not isinstance(board, dict) or not isinstance(roles, dict):
        return E_INVALID_INPUT
    for f in BOARD_FIELDS:
        if f not in board:
            return E_INVALID_INPUT
    fields = INPUT_ROLE_FIELDS if kind == "input" else OUTPUT_ROLE_FIELDS
    for f in fields:
        if f not in roles:
            return E_INVALID_INPUT
    cap_key = "input_caps" if kind == "input" else "out_caps"
    if not isinstance(roles[cap_key], list) or not roles[cap_key]:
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


# ---------------------------------------------------------------------------
# 回路规格：把"铜段 / 器件桥 / 锚点"从度量逻辑里剥离。
# 锚点 ref 取值：ic=主控，ind=电感，cap=当前候选电容。
# ---------------------------------------------------------------------------

def _build_input_spec(roles: Dict[str, Any]) -> Dict[str, Any]:
    """输入热回路规格：IC + 输入电容。

    铜段：VIN 段（电容+ → IC-VIN）+ GND 段（IC-GND → 电容-）。
    器件桥：IC 桥（VIN-SW-GND 两段距离之和）+ 电容桥（- ↔ +）。
    """
    return {
        "kind": "input",
        "ic": roles["ic"],
        "caps": roles["input_caps"],
        "ind": None,
        "anchors": [
            {"ref": "ic", "net": roles["vin_net"], "role": "ic_vin"},
            {"ref": "ic", "net": roles["sw_net"], "role": "ic_sw"},
            {"ref": "ic", "net": roles["gnd_net"], "role": "ic_gnd"},
            {"ref": "cap", "net": roles["gnd_net"], "role": "cap_neg"},
            {"ref": "cap", "net": roles["vin_net"], "role": "cap_pos"},
        ],
        "segments": [
            {"label": "vin", "net": roles["vin_net"], "a": "cap_pos", "b": "ic_vin"},
            {"label": "gnd", "net": roles["gnd_net"], "a": "ic_gnd", "b": "cap_neg"},
        ],
        "bridges": [
            {"label": "ic", "pairs": [["ic_vin", "ic_sw"], ["ic_sw", "ic_gnd"]]},
            {"label": "cap", "pairs": [["cap_neg", "cap_pos"]]},
        ],
    }


def _build_output_spec(roles: Dict[str, Any]) -> Dict[str, Any]:
    """输出热回路规格：IC + 电感 + 输出电容。

    铜段：VOUT 段（电感-OUT → 电容+）+ GND 段（IC-GND → 电容-）。
    器件桥：电感桥（SW ↔ VOUT）+ 电容桥（- ↔ +）。
    """
    return {
        "kind": "output",
        "ic": roles["ic"],
        "caps": roles["out_caps"],
        "ind": roles["inductor"],
        "anchors": [
            {"ref": "ind", "net": roles["sw_net"], "role": "ind_sw"},
            {"ref": "ind", "net": roles["vout_net"], "role": "ind_vout"},
            {"ref": "cap", "net": roles["vout_net"], "role": "cap_pos"},
            {"ref": "cap", "net": roles["gnd_net"], "role": "cap_neg"},
            {"ref": "ic", "net": roles["gnd_net"], "role": "ic_gnd"},
        ],
        "segments": [
            {"label": "vout", "net": roles["vout_net"], "a": "ind_vout", "b": "cap_pos"},
            {"label": "gnd", "net": roles["gnd_net"], "a": "ic_gnd", "b": "cap_neg"},
        ],
        "bridges": [
            {"label": "ind", "pairs": [["ind_sw", "ind_vout"]]},
            {"label": "cap", "pairs": [["cap_neg", "cap_pos"]]},
        ],
    }


def _resolve_anchors(board: Dict[str, Any], spec: Dict[str, Any], cap_des: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    resolved: Dict[str, Any] = {}
    ref_des = {"ic": spec["ic"], "ind": spec["ind"], "cap": cap_des}
    for a in spec["anchors"]:
        des = ref_des[a["ref"]]
        if des is None:
            return None, E_MISSING_ANCHOR
        comp = _find_comp(board, des)
        if comp is None:
            return None, E_MISSING_ANCHOR
        pad = _pad_by_net(comp, a["net"])
        if pad is None:
            return None, E_MISSING_ANCHOR
        resolved[a["role"]] = {"des": des, "pad": pad}
    return resolved, None


def _anchor_out(resolved: Dict[str, Any], role: str) -> Dict[str, Any]:
    r = resolved[role]
    pad = r["pad"]
    return {"designator": r["des"], "pin": str(pad.get("number", "")),
            "net": pad.get("net", ""), "role": role,
            "x": float(pad["x"]), "y": float(pad["y"])}


def _measure_candidate(board: Dict[str, Any], spec: Dict[str, Any],
                       cap_des: str, cap: Dict[str, Any],
                       thickness_mm: float = DEFAULT_THICKNESS_MM
                       ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    resolved, err = _resolve_anchors(board, spec, cap_des)
    if err:
        return None, err

    graph = _CopperGraph(board)
    seg_len: Dict[str, float] = {}
    seg_via: Dict[str, int] = {}
    for seg in spec["segments"]:
        ra, rb = resolved[seg["a"]], resolved[seg["b"]]
        a_id = f"pad:{ra['des']}:{ra['pad'].get('number', '')}"
        b_id = f"pad:{rb['des']}:{rb['pad'].get('number', '')}"
        path = graph.shortest(seg["net"], a_id, b_id)
        if path is None:
            return None, E_DISCONNECTED
        # 做法 A：中心到中心测地线，两端各扣「中心→朝向对方边沿」的焊盘内部段。
        pa = (float(ra["pad"]["x"]), float(ra["pad"]["y"]))
        pb = (float(rb["pad"]["x"]), float(rb["pad"]["y"]))
        inset_a = _edge_inset(ra["pad"], pb)
        inset_b = _edge_inset(rb["pad"], pa)
        seg_len[seg["label"]] = max(0.0, path[0] - inset_a - inset_b)
        seg_via[seg["label"]] = path[1]

    bridge_len: Dict[str, float] = {}
    for br in spec["bridges"]:
        total = 0.0
        for r1, r2 in br["pairs"]:
            p1, p2 = resolved[r1]["pad"], resolved[r2]["pad"]
            c1 = (float(p1["x"]), float(p1["y"]))
            c2 = (float(p2["x"]), float(p2["y"]))
            # 相对侧边沿交点间距：p1 朝 p2、p2 朝 p1 各取边界点。
            e1 = _edge_point(p1, c2)
            e2 = _edge_point(p2, c1)
            total += _dist(e1, e2)
        bridge_len[br["label"]] = total

    copper = sum(seg_len.values())
    vias = sum(seg_via.values())
    # 过孔垂直段：板厚 × 孔数，计入回路总长；铜段 / 桥仍为平面投影长度。
    via_vdrop = thickness_mm * vias
    loop = copper + sum(bridge_len.values()) + via_vdrop

    anchors = [_anchor_out(resolved, a["role"]) for a in spec["anchors"]]
    area, area_err = _loop_area(anchors)

    result: Dict[str, Any] = {
        "cap": cap_des,
        "cap_value": str(cap.get("value", "") or ""),
        "loop_path_mm": round(loop, 6),
        "loop_area_mm2": None if area_err else round(area, 6),
        "area_err": area_err,
        "loop_via_count": vias,
        "via_vdrop_mm": round(via_vdrop, 6),
        "copper_mm": round(copper, 6),
        "anchors": anchors,
        "segments": [{"label": k, "mm": round(seg_len[k], 6), "vias": seg_via[k]} for k in seg_len],
        "bridges": [{"label": k, "mm": round(bridge_len[k], 6)} for k in bridge_len],
    }
    # 旧版平铺字段，兼容既有 SVG / 结果消费方
    if spec["kind"] == "input":
        result["vin_mm"] = round(seg_len["vin"], 6)
        result["gnd_mm"] = round(seg_len["gnd"], 6)
        result["ic_bridge_mm"] = round(bridge_len["ic"], 6)
        result["cap_bridge_mm"] = round(bridge_len["cap"], 6)
    else:
        result["vout_mm"] = round(seg_len["vout"], 6)
        result["gnd_mm"] = round(seg_len["gnd"], 6)
        result["ind_bridge_mm"] = round(bridge_len["ind"], 6)
        result["cap_bridge_mm"] = round(bridge_len["cap"], 6)
    return result, None


def _detect_kind(roles: Dict[str, Any]) -> str:
    if "out_caps" in roles or "inductor" in roles or "vout_net" in roles:
        return "output"
    return "input"


def analyze(board: Dict[str, Any], roles: Dict[str, Any],
            thickness_mm: Optional[float] = None) -> Dict[str, Any]:
    """对单块板跑 G1 热回路分析，返回结果 dict。

    thickness_mm：板厚（mm），过孔垂直段按 板厚 × 孔数 计入回路总长；
    缺省取 roles["board_thickness_mm"]，再缺省 DEFAULT_THICKNESS_MM（0.0，不计板厚）。
    """
    if thickness_mm is None:
        thickness_mm = roles.get("board_thickness_mm", DEFAULT_THICKNESS_MM)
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

    kind = _detect_kind(roles)
    err = _validate_input(board, roles, kind)
    if err:
        result["error"] = err
        result["note"] = "输入契约不合法" if err == E_INVALID_INPUT else "坐标含非有限值"
        return result

    spec = _build_input_spec(roles) if kind == "input" else _build_output_spec(roles)

    candidates: List[Dict[str, Any]] = []
    for cap_des in spec["caps"]:
        cap = _find_comp(board, cap_des)
        if cap is None:
            result["error"] = E_MISSING_ANCHOR
            result["note"] = f"找不到回路电容：{cap_des}"
            return result
        cand, err = _measure_candidate(board, spec, cap_des, cap, thickness_mm)
        if err == E_MISSING_ANCHOR:
            result["error"] = err
            result["note"] = "回路锚点焊盘缺失"
            return result
        if err == E_DISCONNECTED:
            result["error"] = err
            result["note"] = "回路铜路径不连通"
            return result
        candidates.append(cand)

    # 自交为候选级标记：该候选面积留空，不拖垮其余候选；主回路只在有效候选里取面积最小
    valid = [c for c in candidates if c["loop_area_mm2"] is not None]
    if not valid:
        result["error"] = E_SELF_INTERSECT
        result["note"] = "全部候选锚点多边形自交"
        result["candidates"] = candidates
        return result
    primary = min(valid, key=lambda c: c["loop_area_mm2"])
    result["ok"] = True
    result["loop_path_mm"] = primary["loop_path_mm"]
    result["loop_area_mm2"] = primary["loop_area_mm2"]
    result["loop_via_count"] = primary["loop_via_count"]
    result["via_vdrop_mm"] = primary["via_vdrop_mm"]
    result["loop_anchors"] = primary["anchors"]
    result["kind"] = kind
    result["cap"] = primary["cap"]
    result["cap_value"] = primary["cap_value"]
    result["copper_mm"] = primary["copper_mm"]
    if kind == "input":
        for k in ("vin_mm", "gnd_mm", "ic_bridge_mm", "cap_bridge_mm"):
            result[k] = primary[k]
    else:
        for k in ("vout_mm", "gnd_mm", "ind_bridge_mm", "cap_bridge_mm"):
            result[k] = primary[k]
    result["candidates"] = [
        {"cap": c["cap"], "cap_value": c["cap_value"], "loop_path_mm": c["loop_path_mm"],
         "loop_area_mm2": c["loop_area_mm2"], "loop_via_count": c["loop_via_count"],
         "via_vdrop_mm": c["via_vdrop_mm"], "copper_mm": c["copper_mm"]}
        for c in candidates
        if c["cap"] != primary["cap"]
    ]
    return result
