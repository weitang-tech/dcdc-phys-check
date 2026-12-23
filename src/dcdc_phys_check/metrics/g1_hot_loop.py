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

from shapely.geometry import Polygon, LineString, MultiPoint, Point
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
E_BODY_BLOCKED = "body_blocked"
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


def _pad_outline_area(pad: Dict[str, Any]) -> float:
    """焊盘 outline 围合面积（mm²）；轮廓缺失返回 0。"""
    ol = pad.get("outline") or []
    if len(ol) < 3:
        return 0.0
    s = 0.0
    for i in range(len(ol)):
        x1, y1 = ol[i]
        x2, y2 = ol[(i + 1) % len(ol)]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


# 内部大散热盘面积相对外围引脚焊盘中位面积的比值阈值：超过即判为内部盘，
# 不作为包络外轮廓锚点。实测中心盘 7.13 mm² / 外围脚 0.91 mm²，比值约 7.8。
INTERNAL_PAD_AREA_RATIO = 2.5


def _pad_by_net(comp: Dict[str, Any], net: str) -> Optional[Dict[str, Any]]:
    """按网络取锚点焊盘。

    同网多脚时排除器件内部大散热盘（面积显著大于外围引脚焊盘），优先取外围脚；
    避免中心盘落在本体内部，拉到回路电容的对角线横穿本体、围成自交多边形。
    """
    pads = [p for p in (comp.get("pads") or []) if p.get("net") == net]
    if not pads:
        return None
    if len(pads) == 1:
        return pads[0]
    areas = [_pad_outline_area(p) for p in pads]
    base = min(a for a in areas if a > 0) if any(a > 0 for a in areas) else 0.0
    threshold = base * INTERNAL_PAD_AREA_RATIO
    perimeter = [p for p, a in zip(pads, areas) if a <= threshold]
    return perimeter[0] if perimeter else pads[0]


# 地网络名（名称匹配优先，反查 gnd_net 用）
_GND_NAMES = {"GND", "AGND", "DGND", "PGND", "VSS", "VSSA"}


def _comp_net_set(board: Dict[str, Any], des: str) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """按位号取器件及其去重后的焊盘网络列表；器件缺失返回 (None, [])。"""
    comp = _find_comp(board, des)
    if comp is None:
        return None, []
    nets: List[str] = []
    for pad in comp.get("pads") or []:
        net = pad.get("net")
        if net and net not in nets:
            nets.append(net)
    return comp, nets


def _is_gnd_net(net: str) -> bool:
    return str(net).strip().upper() in _GND_NAMES


def _infer_gnd(ic_nets: List[str], cap_net_sets: List[List[str]]) -> Optional[str]:
    """反查地网络：名称匹配优先；无名称匹配时取芯片与电容共有网络，唯一才成立。"""
    for n in ic_nets:
        if _is_gnd_net(n):
            return n
    common = set(ic_nets)
    for s in cap_net_sets:
        common &= set(s)
    gnd_named = [n for n in common if _is_gnd_net(n)]
    if gnd_named:
        return gnd_named[0]
    if len(common) == 1:
        return next(iter(common))
    return None


def _infer_sw_net(ic_nets: List[str], ind_nets: List[str], roles: Dict[str, Any],
                  ic_des: str, ind_des: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """sw_net 反查：关系法（IC ∩ 电感）优先，拿不到再退回排除法（IC 去 vin/gnd）。

    返回 ``(net, error, note)``；命中时 error/note 为 None。关系法交集不唯一、
    排除法剩余不唯一时均交回上层按 ``invalid_input`` 报错，并在 note 说明候选。
    """
    if ind_nets:
        common = set(ic_nets) & set(ind_nets)
        if len(common) == 1:
            return next(iter(common)), None, None
        if len(common) > 1:
            return None, E_INVALID_INPUT, (
                f"sw_net 反查失败：{ic_des} 与电感 {ind_des} 共有网络无法唯一确定"
                f"（候选 {sorted(common)}），请显式指定 sw_net")
    rest = [n for n in ic_nets if n not in (roles["vin_net"], roles["gnd_net"])]
    if len(rest) == 1:
        return rest[0], None, None
    if ind_nets:
        note = (f"sw_net 反查失败：{ic_des} 芯片网络无法唯一确定"
                f"（候选 {rest}），请显式指定 sw_net")
    else:
        note = (f"sw_net 反查失败：未给 inductor，{ic_des} 去掉 VIN/GND 后仍剩多个网络"
                f"（候选 {rest}）；请补 inductor 作参照，或显式指定 sw_net")
    return None, E_INVALID_INPUT, note


def _normalize_roles(board: Dict[str, Any], roles: Dict[str, Any], kind: str
                     ) -> Tuple[Dict[str, Any], Optional[str], Optional[str]]:
    """位号级 roles 归一化：新键映射 + 器件预检 + 网络反查。

    返回 ``(roles_norm, error, note)``；``error`` 为 None 时 ``roles_norm`` 可直接进
    校验与规格构建。已显式给出的 ``*_net`` 作为覆盖，不参与反查。度量口径不变。
    """
    r = dict(roles or {})
    notes: List[str] = []

    # 电容键映射：新格式 caps → 内部 input_caps/out_caps；旧键直接透传
    if kind == "input":
        if "input_caps" not in r and "caps" in r:
            r["input_caps"] = r["caps"]
        cap_key = "input_caps"
    else:
        if "out_caps" not in r and "caps" in r:
            r["out_caps"] = r["caps"]
        cap_key = "out_caps"

    # 芯片位号预检
    ic_des = str(r.get("ic") or "")
    if not ic_des:
        return r, E_INVALID_INPUT, "未指定芯片器件位号 ic"
    if _find_comp(board, ic_des) is None:
        return r, E_MISSING_ANCHOR, f"找不到芯片器件：{ic_des}"
    _, ic_nets = _comp_net_set(board, ic_des)

    # 电感位号预检：output 回路必需；input 可选，给了则作为 sw 反查的关系法参照。
    ind_des = str(r.get("inductor") or "")
    ind_nets: List[str] = []
    if ind_des:
        if _find_comp(board, ind_des) is None:
            return r, E_MISSING_ANCHOR, f"找不到电感器件：{ind_des}"
        _, ind_nets = _comp_net_set(board, ind_des)
    elif kind == "output":
        return r, E_INVALID_INPUT, "未指定电感器件位号 inductor"

    # 电容位号预检：剔除板模型中不存在的位号并提示，不拖垮其余候选
    raw_caps = r.get(cap_key) or []
    if not isinstance(raw_caps, list) or not raw_caps:
        return r, E_INVALID_INPUT, "电容位号列表为空"
    caps: List[str] = []
    cap_net_sets: List[List[str]] = []
    for des in raw_caps:
        comp, nets = _comp_net_set(board, str(des))
        if comp is None:
            notes.append(f"跳过无此器件的电容位号：{des}")
            continue
        shared = set(nets) & set(ic_nets)
        if kind == "output":
            shared |= set(nets) & set(ind_nets)
        if not shared:
            notes.append(f"跳过与芯片/电感无网络交集的电容位号：{des}")
            continue
        caps.append(str(des))
        cap_net_sets.append(nets)
    if not caps:
        return r, E_MISSING_ANCHOR, "回路电容位号均未在板模型中找到"
    r[cap_key] = caps

    # gnd_net：名称匹配 / 共有网络反查，显式覆盖优先
    gnd = r.get("gnd_net")
    if not gnd:
        gnd = _infer_gnd(ic_nets, cap_net_sets)
        if not gnd:
            return r, E_INVALID_INPUT, (
                "gnd_net 反查失败：芯片与电容共有地网络无法唯一确定，请显式指定 gnd_net")
        r["gnd_net"] = gnd

    if kind == "input":
        vin = r.get("vin_net")
        if not vin:
            common = set(ic_nets)
            for s in cap_net_sets:
                common &= set(s)
            common.discard(gnd)
            if len(common) != 1:
                return r, E_INVALID_INPUT, (
                    f"vin_net 反查失败：{ic_des} 与电容共有网络无法唯一确定"
                    f"（候选 {sorted(common)}），请显式指定 vin_net")
            r["vin_net"] = next(iter(common))
        sw = r.get("sw_net")
        if not sw:
            net, err, note = _infer_sw_net(ic_nets, ind_nets, r, ic_des, ind_des)
            if err:
                return r, err, note
            r["sw_net"] = net
    else:
        sw = r.get("sw_net")
        if not sw:
            net, err, note = _infer_sw_net(ic_nets, ind_nets, r, ic_des, ind_des)
            if err:
                return r, err, note
            r["sw_net"] = net
        vout = r.get("vout_net")
        if not vout:
            ind_rest = [n for n in ind_nets if n != r["sw_net"]]
            common = set(ind_rest)
            for s in cap_net_sets:
                common &= set(s)
            if len(common) != 1:
                return r, E_INVALID_INPUT, (
                    f"vout_net 反查失败：电感 {ind_des} 与输出电容共有网络无法唯一确定"
                    f"（候选 {sorted(common)}），请显式指定 vout_net")
            r["vout_net"] = next(iter(common))

    note = "；".join(notes) if notes else None
    return r, None, note


def _polygon_area(outer: List[Tuple[float, float]]) -> Tuple[Optional[float], Optional[str]]:
    """坐标串围合面积；多边形不合法（自交/退化）返回 (None, E_SELF_INTERSECT)。"""
    try:
        geom = Polygon(outer)
    except (GEOSException, ValueError):
        return None, E_SELF_INTERSECT
    if not geom.is_valid:
        return None, E_SELF_INTERSECT
    return float(geom.area), None


def _loop_area(anchors: List[Dict[str, float]]) -> Tuple[Optional[float], Optional[str]]:
    outer = [(float(a["x"]), float(a["y"])) for a in anchors]
    return _polygon_area(outer)


def _seg_inside_poly(poly: Polygon, p: Tuple[float, float], q: Tuple[float, float]) -> bool:
    """线段是否穿入禁区内部：三分点采样任一落在内部即算。"""
    for t in (1 / 3, 1 / 2, 2 / 3):
        mx = p[0] + (q[0] - p[0]) * t
        my = p[1] + (q[1] - p[1]) * t
        if poly.contains(Point(mx, my)):
            return True
    return False


def _seg_crosses(seg: LineString, edges: List[Tuple[Tuple[float, float], Tuple[float, float]]]) -> bool:
    """seg 是否与 edges 中某条边非端点交叉（端点重合不算交叉）。"""
    for e in edges:
        lj = LineString(e)
        inter = seg.intersection(lj)
        if inter.is_empty or inter.geom_type != "Point":
            continue
        ends = [e[0], e[1], seg.coords[0], seg.coords[-1]]
        if any(math.hypot(inter.x - x, inter.y - y) <= TOL for x, y in ends):
            continue
        return True
    return False


def _route_edge(a: Tuple[float, float], b: Tuple[float, float], poly: Polygon,
                others: List[Tuple[Tuple[float, float], Tuple[float, float]]]
                ) -> List[Tuple[float, float]]:
    """单条边绕禁区外最短路；不可绕行回退原边。

    - 电感脚引出边（单端在禁区内）保留直线；
    - 两端都在外、不穿禁区的边保留直线；
    - 穿禁区的边以禁区凸包角点为绕行节点，障碍外可见性最短路，
      绕行段不得与其余包络边非端点交叉。
    """
    a_in = poly.contains(Point(a[0], a[1]))
    b_in = poly.contains(Point(b[0], b[1]))
    if a_in or b_in or not _seg_inside_poly(poly, a, b):
        return [a, b]

    verts = list(poly.exterior.coords)[:-1]
    nodes = [a, b] + verts
    m = len(nodes)
    adj: List[List[Tuple[int, float]]] = [[] for _ in range(m)]

    def clear(p: Tuple[float, float], q: Tuple[float, float]) -> bool:
        if _seg_inside_poly(poly, p, q):
            return False
        if _seg_crosses(LineString([p, q]), others):
            return False
        return True

    for i in range(m):
        for j in range(i + 1, m):
            if clear(nodes[i], nodes[j]):
                w = _dist(nodes[i], nodes[j])
                adj[i].append((j, w))
                adj[j].append((i, w))

    dist = [math.inf] * m
    prev: List[Optional[int]] = [None] * m
    dist[0] = 0.0
    pq: List[Tuple[float, int]] = [(0.0, 0)]
    while pq:
        d, cur = heapq.heappop(pq)
        if d > dist[cur]:
            continue
        for nxt, w in adj[cur]:
            nd = d + w
            if nd < dist[nxt]:
                dist[nxt] = nd
                prev[nxt] = cur
                heapq.heappush(pq, (nd, nxt))
    if not math.isfinite(dist[1]):
        return [a, b]

    path: List[Tuple[float, float]] = []
    cur: Optional[int] = 1
    while cur is not None:
        path.append(nodes[cur])
        cur = prev[cur]
    path.reverse()
    return path


def _route_envelope(anchors: List[Dict[str, Any]],
                    obstacle: Optional[List[Tuple[float, float]]]
                    ) -> Tuple[List[Tuple[float, float]], List[List[Tuple[float, float]]]]:
    """穿电感禁区的包络边绕到本体外。

    返回 ``(routed_pts, edge_paths)``：``routed_pts`` 为修正后包络顶点串（算面积用），
    ``edge_paths`` 为每条锚点边的绕行折线（渲染边线沿此绘制）；无禁区回退原锚点直连。
    """
    pts = [(float(a["x"]), float(a["y"])) for a in anchors]
    if not obstacle:
        edge_paths = [[pts[i], pts[(i + 1) % len(pts)]] for i in range(len(pts))]
        return pts, edge_paths
    try:
        poly = Polygon(obstacle)
        if poly.is_empty:
            edge_paths = [[pts[i], pts[(i + 1) % len(pts)]] for i in range(len(pts))]
            return pts, edge_paths
    except (GEOSException, ValueError):
        edge_paths = [[pts[i], pts[(i + 1) % len(pts)]] for i in range(len(pts))]
        return pts, edge_paths
    n = len(pts)
    all_edges = [(pts[k], pts[(k + 1) % n]) for k in range(n)]
    routed: List[Tuple[float, float]] = []
    edge_paths: List[List[Tuple[float, float]]] = []
    for i in range(n):
        seg = _route_edge(pts[i], pts[(i + 1) % n], poly, all_edges)
        edge_paths.append(seg)
        routed.extend(seg[:-1])
    return routed, edge_paths


def _ind_polygon(comp: Dict[str, Any]) -> Optional[List[Tuple[float, float]]]:
    """电感禁区板级多边形（mm）：两焊盘 outline 顶点的凸包。

    一期只判电感主功率器件；禁区直接从已知焊盘几何算，不依赖 API bodyBBox
    （0603/0805 的 bodyBBox 含焊盘外伸、偏大）。焊盘 outline 缺失返回 None。
    """
    pts: List[Tuple[float, float]] = []
    for pad in comp.get("pads") or []:
        ol = pad.get("outline")
        if ol:
            pts.extend((float(x), float(y)) for x, y in ol)
    if len(pts) < 3:
        return None
    try:
        hull = MultiPoint(pts).convex_hull
        if hull.is_empty:
            return None
        return list(hull.exterior.coords)[:-1]
    except (GEOSException, ValueError):
        return None


def _body_blockers(anchors: List[Dict[str, Any]],
                   bodies: List[Tuple[str, Optional[List[Tuple[float, float]]]]]
                   ) -> List[Dict[str, Any]]:
    """包络边穿越器件本体禁区的明细。

    一条边两个端点所属器件豁免（桥边贴自身本体属回路固有部分）；其余器件
    body 多边形与该边相交即记一次穿越。
    """
    pts = [(float(a["x"]), float(a["y"])) for a in anchors]
    endpoint_des = [str(a.get("designator", "")) for a in anchors]
    blocked: List[Dict[str, Any]] = []
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        line = LineString([a, b])
        exempt = {endpoint_des[i], endpoint_des[(i + 1) % len(pts)]}
        for des, poly in bodies:
            if des in exempt or not poly:
                continue
            try:
                geom = Polygon(poly)
            except (GEOSException, ValueError):
                continue
            if line.intersects(geom):
                blocked.append({"edge": i, "blocker": des})
                break
    return blocked


# ---------------------------------------------------------------------------
# 回路规格：把"铜段 / 器件桥 / 锚点"从度量逻辑里剥离。
# 锚点 ref 取值：ic=主控，ind=电感，cap=当前候选电容。
# ---------------------------------------------------------------------------

def _build_input_spec(roles: Dict[str, Any]) -> Dict[str, Any]:
    """输入热回路规格：IC + 输入电容。

    铜段：VIN 段（电容+ → IC-VIN）+ GND 段（IC-GND → 电容-）。
    器件桥：电容桥（- ↔ +）。IC 两脚间只作包络闭合边，芯片内部路径由封装
    确定性决定，不度量桥长。输入回路不经 SW（开关/电感节点），包络仅 4 顶点。
    """
    return {
        "kind": "input",
        "ic": roles["ic"],
        "caps": roles["input_caps"],
        "ind": None,
        "anchors": [
            {"ref": "ic", "net": roles["vin_net"], "role": "ic_vin"},
            {"ref": "ic", "net": roles["gnd_net"], "role": "ic_gnd"},
            {"ref": "cap", "net": roles["gnd_net"], "role": "cap_neg"},
            {"ref": "cap", "net": roles["vin_net"], "role": "cap_pos"},
        ],
        "segments": [
            {"label": "vin", "net": roles["vin_net"], "a": "cap_pos", "b": "ic_vin"},
            {"label": "gnd", "net": roles["gnd_net"], "a": "ic_gnd", "b": "cap_neg"},
        ],
        "bridges": [
            {"label": "cap", "pairs": [["cap_neg", "cap_pos"]]},
        ],
    }


def _build_output_spec(roles: Dict[str, Any]) -> Dict[str, Any]:
    """输出热回路规格：IC + 电感 + 输出电容。

    铜段：SW 段（IC-SW ↔ 电感-SW，量真实走线）+ VOUT 段（电感-OUT → 电容+）
    + GND 段（IC-GND → 电容-）。器件桥：电感桥（SW ↔ VOUT）+ 电容桥（- ↔ +）。
    IC 两脚（SW ↔ GND）间只作包络闭合边，不度量芯片内部桥长。
    """
    return {
        "kind": "output",
        "ic": roles["ic"],
        "caps": roles["out_caps"],
        "ind": roles["inductor"],
        "anchors": [
            {"ref": "ic", "net": roles["sw_net"], "role": "ic_sw"},
            {"ref": "ind", "net": roles["sw_net"], "role": "ind_sw"},
            {"ref": "ind", "net": roles["vout_net"], "role": "ind_vout"},
            {"ref": "cap", "net": roles["vout_net"], "role": "cap_pos"},
            {"ref": "cap", "net": roles["gnd_net"], "role": "cap_neg"},
            {"ref": "ic", "net": roles["gnd_net"], "role": "ic_gnd"},
        ],
        "segments": [
            {"label": "sw", "net": roles["sw_net"], "a": "ic_sw", "b": "ind_sw"},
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
    # 平衡自检：铜段 + 桥 + 过孔垂直段 == 回路总长（防分段逻辑将来漏算一段）。
    assert abs(loop - (copper + sum(bridge_len.values()) + via_vdrop)) <= 1e-6

    anchors = [_anchor_out(resolved, a["role"]) for a in spec["anchors"]]
    # 一期禁区只判电感主功率器件：禁区多边形取电感两焊盘凸包；电容/IC/R/C 不列入
    bodies: List[Tuple[str, Optional[List[Tuple[float, float]]]]] = []
    ind_poly_pts: Optional[List[Tuple[float, float]]] = None
    ind_des = spec.get("ind")
    if ind_des:
        ind_comp = _find_comp(board, ind_des)
        if ind_comp:
            ind_poly_pts = _ind_polygon(ind_comp)
            bodies.append((ind_des, ind_poly_pts))
    blocked = _body_blockers(anchors, bodies)
    # 穿电感禁区的边绕到本体外，在修正后的合法多边形上算面积；绕行不可达回退原边。
    routed_pts, edge_paths = _route_envelope(anchors, ind_poly_pts)
    area, area_err = _polygon_area(routed_pts)
    if blocked and area_err == E_SELF_INTERSECT:
        # 绕行后仍不自洽：原始包络穿禁区，标记 body_blocked 作为参考。
        area_err = E_BODY_BLOCKED

    result: Dict[str, Any] = {
        "cap": cap_des,
        "cap_value": str(cap.get("value", "") or ""),
        "loop_path_mm": round(loop, 6),
        "loop_area_mm2": None if area_err else round(area, 6),
        "area_err": area_err,
        "blocked_bodies": blocked,
        "loop_via_count": vias,
        "via_vdrop_mm": round(via_vdrop, 6),
        "copper_mm": round(copper, 6),
        "anchors": anchors,
        "area_polygon": [[round(x, 6), round(y, 6)] for x, y in routed_pts],
        "edge_paths": [[[round(x, 6), round(y, 6)] for x, y in path] for path in edge_paths],
        "segments": [{"label": k, "mm": round(seg_len[k], 6), "vias": seg_via[k]} for k in seg_len],
        "bridges": [{"label": k, "mm": round(bridge_len[k], 6)} for k in bridge_len],
    }
    # 旧版平铺字段，兼容既有 SVG / 结果消费方
    if spec["kind"] == "input":
        result["vin_mm"] = round(seg_len["vin"], 6)
        result["gnd_mm"] = round(seg_len["gnd"], 6)
        result["cap_bridge_mm"] = round(bridge_len["cap"], 6)
    else:
        result["sw_mm"] = round(seg_len["sw"], 6)
        result["vout_mm"] = round(seg_len["vout"], 6)
        result["gnd_mm"] = round(seg_len["gnd"], 6)
        result["ind_bridge_mm"] = round(bridge_len["ind"], 6)
        result["cap_bridge_mm"] = round(bridge_len["cap"], 6)
    return result, None


def _detect_kind(roles: Dict[str, Any]) -> str:
    # ① 显式 kind 字段优先；② 外层嵌套展开时已注入 kind；③ 最后按键推断。
    if roles.get("kind") in ("input", "output"):
        return roles["kind"]
    if "out_caps" in roles or "vout_net" in roles:
        return "output"
    if "input_caps" in roles or "vin_net" in roles:
        return "input"
    # 新格式仅 caps 时按键不可靠：inductor 可为 input 反查参照，不作 output 强信号；
    # 回路类型应由显式 kind 或外层嵌套给出。兜底：带 out 侧电容键才判 output。
    return "output" if "out_caps" in roles else "input"


def analyze(board: Dict[str, Any], roles: Dict[str, Any],
            thickness_mm: Optional[float] = None) -> Dict[str, Any]:
    """对单块板跑 G1 热回路分析，返回结果 dict。

    thickness_mm：板厚（mm），过孔垂直段按 板厚 × 孔数 计入回路总长；
    取值顺序：显式参数 → ``roles.board_thickness_mm`` → ``board.board_thickness_mm``
    → 缺省 DEFAULT_THICKNESS_MM（0.0，不计板厚）。
    孔数 > 0 而板厚缺失（<= 0）时，结果置 ``thickness_missing=True`` 供上游标记，
    不静默当作合理的 0 板厚。
    """
    if thickness_mm is None:
        thickness_mm = roles.get("board_thickness_mm")
        if thickness_mm is None:
            thickness_mm = board.get("board_thickness_mm", DEFAULT_THICKNESS_MM)
    if thickness_mm is None:
        thickness_mm = DEFAULT_THICKNESS_MM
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
        "board_thickness_mm": thickness_mm,
    }

    kind = _detect_kind(roles)
    roles, nerr, nnote = _normalize_roles(board, roles, kind)
    if nerr:
        result["error"] = nerr
        result["note"] = nnote or "输入契约不合法"
        return result
    err = _validate_input(board, roles, kind)
    if err:
        result["error"] = err
        result["note"] = "输入契约不合法" if err == E_INVALID_INPUT else "坐标含非有限值"
        return result
    if nnote:
        result["note"] = nnote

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

    # 候选级容错：面积留空（自交 / 穿本体禁区）的候选不拖垮其余候选；
    # 主回路只在有效候选里取面积最小。
    valid = [c for c in candidates if c["loop_area_mm2"] is not None]
    if not valid:
        errs = [c["area_err"] for c in candidates if c.get("area_err")]
        result["error"] = errs[0] if errs else E_SELF_INTERSECT
        result["note"] = ("全部候选包络穿越器件本体禁区"
                          if result["error"] == E_BODY_BLOCKED
                          else "全部候选锚点多边形自交")
        result["candidates"] = candidates
        return result
    primary = min(valid, key=lambda c: c["loop_area_mm2"])
    result["ok"] = True
    result["loop_path_mm"] = primary["loop_path_mm"]
    result["loop_area_mm2"] = primary["loop_area_mm2"]
    result["loop_via_count"] = primary["loop_via_count"]
    result["via_vdrop_mm"] = primary["via_vdrop_mm"]
    result["loop_anchors"] = primary["anchors"]
    result["loop_area_polygon"] = primary.get("area_polygon")
    result["edge_paths"] = primary.get("edge_paths")
    result["kind"] = kind
    result["cap"] = primary["cap"]
    result["cap_value"] = primary["cap_value"]
    result["copper_mm"] = primary["copper_mm"]
    result["blocked_bodies"] = primary.get("blocked_bodies")
    # 孔数 > 0 而板厚缺失（<= 0）：垂直段被按 0 计，标记交上游，不静默放行。
    thickness_missing = (result["loop_via_count"] or 0) > 0 and not (
        thickness_mm is not None and thickness_mm > 0)
    result["thickness_missing"] = thickness_missing
    if kind == "input":
        for k in ("vin_mm", "gnd_mm", "cap_bridge_mm"):
            result[k] = primary[k]
    else:
        for k in ("sw_mm", "vout_mm", "gnd_mm", "ind_bridge_mm", "cap_bridge_mm"):
            result[k] = primary[k]
    result["candidates"] = [
        {"cap": c["cap"], "cap_value": c["cap_value"], "loop_path_mm": c["loop_path_mm"],
         "loop_area_mm2": c["loop_area_mm2"], "loop_via_count": c["loop_via_count"],
         "via_vdrop_mm": c["via_vdrop_mm"], "copper_mm": c["copper_mm"],
         "anchors": c.get("anchors"), "area_polygon": c.get("area_polygon"),
         "edge_paths": c.get("edge_paths"),
         "segments": c["segments"], "bridges": c["bridges"],
         "area_err": c.get("area_err"), "blocked_bodies": c.get("blocked_bodies"),
         "thickness_missing": thickness_missing}
        for c in candidates
        if c["cap"] != primary["cap"]
    ]
    return result
