"""整板真实版图底图 + 回路叠加纯图 SVG（口径对齐 diag_compare 面板）。

与示意版 :mod:`loop_svg` 不同：本模块先按真实坐标画整板版图（铺铜轮廓、走线、
过孔、焊盘轮廓），整板包围盒按比例适配、不特写裁切；再叠加本 DCDC 主回路与候选
回路的包络、分色边线（沿绕行折线）与锚点位号标签。纯图口径：不含标题与数值
信息行，数值/状态由行表提供；一个 DCDC 出输入 / 输出两张。

依赖标准库 + shapely（与度量内核一致，禁止其他第三方几何库）。
"""
from __future__ import annotations

import html
from typing import Any, Dict, List, Optional, Tuple

from dcdc_phys_check.geom import primitives

from shapely.geometry import MultiPoint
from shapely.errors import GEOSException

NET_COLOR = {"GND": "#1a73e8", "VOUT": "#d93025", "VIN": "#d93025", "$1N14": "#5f6368"}
DEFAULT_NET = "#9aa0a6"

# 铺铜轮廓展示层共线点清理容差（mm）：只合并压在邻边上的冗余点，不拉直凹口 / 斜角。
POUR_CLEAN_TOL_MM = 0.02

# 锚点闭合边顺序 → 边线颜色（与度量锚点顺序一致）
EDGE_COLORS = {
    "input": ["#3c4043", "#3c4043", "#1a73e8", "#188038", "#d93025"],
    "output": ["#3c4043", "#d93025", "#188038", "#1a73e8", "#9aa0a6"],
}

CANVAS_W, CANVAS_H = 800, 620
MARGIN = 24


def _esc(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _net_color(net: Any) -> str:
    return NET_COLOR.get(str(net or ""), DEFAULT_NET)


def _collect_bounds(board: Dict[str, Any], anchor_sets: List[List[Dict[str, Any]]]
                    ) -> Tuple[float, float, float, float]:
    xs: List[float] = []
    ys: List[float] = []
    for p in board.get("pours", []):
        poly = p.get("polygon") or {}
        for ring in [poly.get("outer")] + list(poly.get("holes", [])):
            for x, y in (ring or []):
                xs.append(float(x)); ys.append(float(y))
    for ln in board.get("lines", []):
        xs += [float(ln["x1"]), float(ln["x2"])]
        ys += [float(ln["y1"]), float(ln["y2"])]
    for v in board.get("vias", []):
        xs.append(float(v["x"])); ys.append(float(v["y"]))
    for comp in board.get("components", []):
        for pad in comp.get("pads", []):
            xs.append(float(pad["x"])); ys.append(float(pad["y"]))
    for anchors in anchor_sets:
        for a in anchors or []:
            xs.append(float(a["x"])); ys.append(float(a["y"]))
    if not xs:
        xs, ys = [0.0, 10.0], [0.0, 10.0]
    return min(xs) - 0.5, max(xs) + 0.5, min(ys) - 0.5, max(ys) + 0.5


def _ind_polygon(board: Dict[str, Any], des: Optional[str]) -> List[Tuple[float, float]]:
    """电感禁区凸包（两焊盘 outline 顶点凸包），与度量内核同口径。"""
    if not des:
        return []
    comp = next((c for c in board.get("components", [])
                 if c.get("designator") == des), None)
    if comp is None:
        return []
    pts: List[Tuple[float, float]] = []
    for pad in comp.get("pads", []):
        ol = pad.get("outline")
        if ol:
            pts.extend((float(x), float(y)) for x, y in ol)
    if len(pts) < 3:
        return []
    try:
        hull = MultiPoint(pts).convex_hull
        if hull.is_empty:
            return []
        return list(hull.exterior.coords)[:-1]
    except (GEOSException, ValueError):
        return []


def _anchor_xy(anchors: List[Dict[str, Any]]) -> List[Tuple[float, float]]:
    return [(float(a["x"]), float(a["y"])) for a in anchors or []]


def _draw_loop(parts: List[str], tx, anchors: List[Dict[str, Any]],
               env: List[List[float]], colors: List[str], primary: bool,
               edge_paths: Optional[List[List[List[float]]]] = None,
               seen: Optional[set] = None) -> None:
    if not anchors:
        return
    seen = seen if seen is not None else set()
    ring = _anchor_xy(anchors)
    env_xy = [(float(x), float(y)) for x, y in (env or [])] or ring
    env_pts = [tx(x, y) for x, y in env_xy]
    poly = " ".join(f"{x},{y}" for x, y in env_pts)
    fill = "#fef7e0" if primary else "#f1f3f4"
    op = 0.40 if primary else 0.22
    parts.append(f'<polygon points="{poly}" fill="{fill}" fill-opacity="{op}" stroke="none"/>')

    # 边线沿绕行折线 edge_paths 逐段画（穿禁区的边沿本体外围绕）；缺省回退锚点直连。
    paths = edge_paths or [
        [list(ring[i]), list(ring[(i + 1) % len(ring)])] for i in range(len(ring))
    ]
    width = "2.6" if primary else "1.6"
    for i, path in enumerate(paths):
        col = colors[i] if i < len(colors) else DEFAULT_NET
        dash = ' stroke-dasharray="5,3"' if col == "#9aa0a6" else ""
        pts = [(float(x), float(y)) for x, y in path]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            p1, p2 = tx(x1, y1), tx(x2, y2)
            parts.append(
                f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" '
                f'stroke="{col}" stroke-width="{width}"{dash} stroke-opacity="0.9"/>'
            )

    for a, (x, y) in zip(anchors, [tx(*p) for p in ring]):
        col = _net_color(a.get("net", ""))
        r = 5 if primary else 3.5
        parts.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{col}" stroke="#fff" stroke-width="1.4"/>')
        des = a.get("designator", "")
        if des and des not in seen:
            seen.add(des)
            parts.append(
                f'<text x="{x+8}" y="{y-6}" font-size="12" fill="#202124" '
                f'stroke="#fff" stroke-width="3" paint-order="stroke">{_esc(des)}</text>'
            )


def render_board_loop(board: Dict[str, Any], result: Dict[str, Any],
                      inductor: Optional[str] = None) -> str:
    """整板版图底图 + 主回路/候选叠加，返回纯图 SVG（不含标题与数值信息行）。"""
    kind = result.get("kind") or "input"
    colors = EDGE_COLORS.get(kind, EDGE_COLORS["input"])

    primary_anchors = result.get("loop_anchors") or []
    candidates = result.get("candidates") or []
    anchor_sets = [primary_anchors] + [c.get("anchors") or [] for c in candidates]

    minx, maxx, miny, maxy = _collect_bounds(board, anchor_sets)
    bw, bh = maxx - minx, maxy - miny
    avail_w = CANVAS_W - 2 * MARGIN
    avail_h = CANVAS_H - 2 * MARGIN
    scale = min(avail_w / bw, avail_h / bh) if bw > 0 and bh > 0 else 1.0
    offx = MARGIN + (avail_w - bw * scale) / 2
    offy = MARGIN + (avail_h - bh * scale) / 2

    def tx(x: float, y: float) -> Tuple[float, float]:
        return round(offx + (x - minx) * scale, 2), round(offy + (maxy - y) * scale, 2)

    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{CANVAS_W}" height="{CANVAS_H}" '
        f'viewBox="0 0 {CANVAS_W} {CANVAS_H}">',
        f'<rect x="0" y="0" width="100%" height="100%" fill="#ffffff"/>',
    ]

    # 真实铜皮底图
    for p in board.get("pours", []):
        col = _net_color(p.get("net"))
        poly = p.get("polygon") or {}
        holes = "".join(
            f'<polygon points="{" ".join(f"{px},{py}" for px, py in (tx(x, y) for x, y in primitives.clean_ring(ring, POUR_CLEAN_TOL_MM)))}" '
            f'fill="#fff" stroke="none"/>'
            for ring in poly.get("holes", []))
        outer = primitives.clean_ring(poly.get("outer") or [], POUR_CLEAN_TOL_MM)
        if outer:
            pts = " ".join(f"{px},{py}" for px, py in (tx(x, y) for x, y in outer))
            parts.append(f'<polygon points="{pts}" fill="{col}" fill-opacity="0.10" '
                         f'stroke="{col}" stroke-opacity="0.35" stroke-width="0.8">{holes}</polygon>')
    for ln in board.get("lines", []):
        x1, y1 = tx(float(ln["x1"]), float(ln["y1"]))
        x2, y2 = tx(float(ln["x2"]), float(ln["y2"]))
        parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
                     f'stroke="{_net_color(ln.get("net"))}" '
                     f'stroke-width="{max(float(ln.get("width", 1)) * scale, 0.6)}" stroke-opacity="0.75"/>')
    for v in board.get("vias", []):
        vx, vy = tx(float(v["x"]), float(v["y"]))
        parts.append(f'<circle cx="{vx}" cy="{vy}" r="4" fill="{_net_color(v.get("net"))}" '
                     f'stroke="#fff" stroke-width="1"/>')
    for comp in board.get("components", []):
        for pad in comp.get("pads", []):
            if not pad.get("outline"):
                continue
            pts = " ".join(f"{px},{py}" for px, py in (tx(x, y) for x, y in pad["outline"]))
            parts.append(f'<polygon points="{pts}" fill="{_net_color(pad.get("net"))}" '
                         f'fill-opacity="0.22" stroke="{_net_color(pad.get("net"))}" stroke-width="0.9"/>')

    # 电感禁区凸包仅属于输出回路（ind 参与包络）；输入回路 ind=None，不绘制。
    obstacle = _ind_polygon(board, inductor) if kind == "output" else []
    if obstacle:
        opt = " ".join(f"{px},{py}" for px, py in (tx(x, y) for x, y in obstacle))
        parts.append(f'<polygon points="{opt}" fill="#f1f3f4" fill-opacity="0.7" '
                     f'stroke="#9aa0a6" stroke-opacity="0.9" stroke-width="1.4" stroke-dasharray="6,4"/>')

    # 叠加：候选先淡显，主回路压在最上；位号标签全局去重
    seen: set = set()
    for c in candidates:
        _draw_loop(parts, tx, c.get("anchors") or [], c.get("area_polygon") or [],
                   colors, primary=False, edge_paths=c.get("edge_paths"), seen=seen)
    _draw_loop(parts, tx, primary_anchors, result.get("loop_area_polygon") or [],
               colors, primary=True, edge_paths=result.get("edge_paths"), seen=seen)

    parts.append("</svg>")
    return "".join(parts)
