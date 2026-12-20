"""G1 回路结果 → 示意性 SVG。

输入：`g1_hot_loop.analyze` 的结果 dict（或 results JSON 内的单条）。
输出：单文件 SVG 字符串。只做示意表达——锚点闭合多边形、分色边线、分段距离
标注、锚点标签与度量数值；不按 PCB 1:1 复刻，不含铺铜外形、走线宽度与过孔位置。

纯标准库，可进公开仓。
"""
from __future__ import annotations

import html
from typing import Any, Dict, List, Tuple

# 锚点角色 → 颜色
ROLE_COLOR = {
    "ic_vin": "#d93025",
    "ic_sw": "#5f6368",
    "ic_gnd": "#1a73e8",
    "cap_neg": "#1a73e8",
    "cap_pos": "#d93025",
}

# 闭合边（锚点顺序：ic_vin → ic_sw → ic_gnd → cap_neg → cap_pos → ic_vin）
EDGE_STYLE = [
    ("ic_bridge", "#3c4043", "IC 桥"),
    ("ic_bridge", "#3c4043", "IC 桥"),
    ("copper_gnd", "#1a73e8", "GND 铜段"),
    ("cap_bridge", "#188038", "电容桥"),
    ("copper_vin", "#d93025", "VIN 铜段"),
]

PANEL_W = 360
PANEL_H = 330
MARGIN = 36
TITLE_H = 28
# 底部信息区（loop/copper/area/vias + 候选行）上沿，锚点标签不得进入该区
INFO_TOP = PANEL_H - 34
# 网络名标签截断长度（超出加省略号）
NET_LIMIT = 10


def _esc(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _mm(v: Any) -> str:
    if v is None:
        return "—"
    return f"{round(float(v), 2)}"


def _short_value(v: Any) -> str:
    """容值只取前缀（如 10uF ±10% 25V → 10uF），避免标签过长。"""
    if not v:
        return ""
    return str(v).split()[0]


def _short_net(net: Any) -> str:
    """网络名超长截断，避免标签溢出面板右/左边界。"""
    n = str(net or "")
    return n if len(n) <= NET_LIMIT else n[:NET_LIMIT - 1] + "…"


def _label_pos(pt: Tuple[float, float], cx: float, cy: float) -> Tuple[float, float, str]:
    """按锚点在可用区内的归一化方位自适应标签位置。

    - 贴上沿（标题区边界）：只水平朝外，标签微向下进内侧，不撞标题；
    - 贴下沿（数值区边界）：只水平朝外，标签微向上，不压底部信息行；
    - 中部：水平占优朝左右，垂直占优朝上下。
    返回 (dx, dy, text-anchor)。
    """
    sx, sy = pt
    dx, dy = sx - cx, sy - cy
    ny = (sy - TITLE_H) / (INFO_TOP - TITLE_H)
    mid = abs(dx) < (PANEL_W - 2 * MARGIN) * 0.18
    if ny < 0.18:
        if mid:
            return 0, -10, "middle"
        return (-10, 12, "end") if dx < 0 else (10, 12, "start")
    if ny > 0.82:
        if mid:
            return 0, -6, "middle"
        return (-10, -6, "end") if dx < 0 else (10, -6, "start")
    if abs(dx) >= abs(dy):
        return (-10, 4, "end") if dx < 0 else (10, 4, "start")
    return (0, -10, "middle") if dy < 0 else (0, 16, "middle")


def _bbox(anchors: List[Dict[str, Any]]) -> Tuple[float, float, float, float]:
    xs = [float(a["x"]) for a in anchors]
    ys = [float(a["y"]) for a in anchors]
    return min(xs), min(ys), max(xs), max(ys)


def _make_transform(anchors: List[Dict[str, Any]], scale: float):
    minx, miny, maxx, maxy = _bbox(anchors)
    avail_w = PANEL_W - 2 * MARGIN
    avail_h = INFO_TOP - TITLE_H
    # 板包围盒中心对齐面板中心；scale 由调用方给定（对照时三块共用同一比例尺）
    bcx = (minx + maxx) / 2
    bcy = (miny + maxy) / 2
    ox = MARGIN + avail_w / 2 - bcx * scale
    oy = TITLE_H + avail_h / 2 - bcy * scale

    def tx(x: float, y: float) -> Tuple[float, float]:
        sx = ox + float(x) * scale
        sy = PANEL_H - (oy + float(y) * scale)
        return round(sx, 2), round(sy, 2)

    return tx


def _fit_scale(anchors: List[Dict[str, Any]]) -> float:
    """单组锚点自适应填满面板的比例尺（单板示意用）。"""
    avail_w = PANEL_W - 2 * MARGIN
    avail_h = INFO_TOP - TITLE_H
    if not anchors:
        return 1.0
    minx, miny, maxx, maxy = _bbox(anchors)
    bw = max(maxx - minx, 1e-6)
    bh = max(maxy - miny, 1e-6)
    return min(avail_w / bw, avail_h / bh)


def _common_scale(results: List[Dict[str, Any]]) -> float:
    """多板对照：取全局锚点包围盒算统一比例尺，保证视觉大小跟随真实几何跨度，
    不再把包围盒最小的板单独放大撑满面板。"""
    anchors = [a for r in results for a in (r.get("loop_anchors") or [])]
    return _fit_scale(anchors)


def _anchor_label(a: Dict[str, Any]) -> str:
    return f"{a.get('designator', '')}.{a.get('pin', '')} {_short_net(a.get('net', ''))}"


def _render_panel(result: Dict[str, Any], x_offset: int, y_offset: int, scale: float) -> str:
    rid = _esc(result.get("id", ""))
    ok = bool(result.get("ok"))
    anchors = result.get("loop_anchors") or []
    parts: List[str] = [f'<g transform="translate({x_offset},{y_offset})">']

    parts.append(
        f'<rect x="1" y="1" width="{PANEL_W-2}" height="{PANEL_H-2}" '
        f'fill="#ffffff" stroke="#dadce0" stroke-width="1"/>'
    )
    parts.append(
        f'<text x="{MARGIN}" y="20" font-size="13" font-weight="600" fill="#202124">{rid}</text>'
    )

    if not ok or not anchors:
        note = _esc(result.get("note") or result.get("error") or "无锚点")
        parts.append(
            f'<text x="{PANEL_W/2}" y="{PANEL_H/2}" text-anchor="middle" '
            f'font-size="12" fill="#b3261e">{note}</text>'
        )
        parts.append("</g>")
        return "".join(parts)

    tx = _make_transform(anchors, scale)
    pts = [tx(float(a["x"]), float(a["y"])) for a in anchors]
    poly = " ".join(f"{x},{y}" for x, y in pts)
    # 可用区中心，供标签方位自适应
    cx = PANEL_W / 2
    cy = TITLE_H + (INFO_TOP - TITLE_H) / 2

    parts.append(
        f'<polygon points="{poly}" fill="#fef7e0" fill-opacity="0.7" '
        f'stroke="#f9ab00" stroke-width="1.2"/>'
    )

    # 分段距离标注：边号 → 结果字段
    seg_field = {2: "gnd_mm", 3: "cap_bridge_mm", 4: "vin_mm"}
    for i, (_, color, _) in enumerate(EDGE_STYLE):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        parts.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="2.4"/>'
        )
        if i in seg_field:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            val = _mm(result.get(seg_field[i]))
            parts.append(
                f'<text x="{mx}" y="{my-6}" text-anchor="middle" font-size="11" '
                f'fill="{color}" stroke="#ffffff" stroke-width="3" paint-order="stroke">{val}</text>'
            )

    # IC 桥总值标在 SW 锚点上方
    sw = next((a for a in anchors if a.get("role") == "ic_sw"), None)
    if sw:
        sx, sy = tx(float(sw["x"]), float(sw["y"]))
        parts.append(
            f'<text x="{sx}" y="{sy-10}" text-anchor="middle" font-size="10" '
            f'fill="#3c4043" stroke="#ffffff" stroke-width="3" paint-order="stroke">'
            f'桥 {_mm(result.get("ic_bridge_mm"))}</text>'
        )

    cap_value = _short_value(result.get("cap_value"))
    for a, (x, y) in zip(anchors, pts):
        role = a.get("role", "")
        color = ROLE_COLOR.get(role, "#202124")
        parts.append(
            f'<circle cx="{x}" cy="{y}" r="4.5" fill="{color}" stroke="#ffffff" stroke-width="1.2"/>'
        )
        dx, dy, anchor = _label_pos((x, y), cx, cy)
        lx, ly = x + dx, y + dy
        parts.append(
            f'<text x="{lx}" y="{ly}" text-anchor="{anchor}" font-size="10" fill="#202124" '
            f'stroke="#ffffff" stroke-width="3" paint-order="stroke">{_anchor_label(a)}</text>'
        )
        # 容值小字第二行，只在电容正脚标一次
        if role == "cap_pos" and cap_value:
            parts.append(
                f'<text x="{lx}" y="{ly+12}" text-anchor="{anchor}" font-size="9" '
                f'fill="#5f6368">{_esc(cap_value)}</text>'
            )

    # 底部度量数值
    info = (
        f"loop {_mm(result.get('loop_path_mm'))} mm · "
        f"copper {_mm(result.get('copper_mm'))} · "
        f"area {_mm(result.get('loop_area_mm2'))} mm² · "
        f"vias {result.get('loop_via_count') if result.get('loop_via_count') is not None else '—'}"
    )
    parts.append(
        f'<text x="{MARGIN}" y="{PANEL_H-24}" font-size="11" fill="#3c4043">{_esc(info)}</text>'
    )

    # 候选回路数值
    cands = result.get("candidates") or []
    if cands:
        ctxt = " / ".join(
            f"{c['cap']} {_mm(c.get('loop_path_mm'))}mm"
            + (f" ({_esc(_short_value(c.get('cap_value')))})" if c.get("cap_value") else "")
            for c in cands
        )
        parts.append(
            f'<text x="{MARGIN}" y="{PANEL_H-10}" font-size="10" fill="#5f6368">候选: {_esc(ctxt)}</text>'
        )
    parts.append("</g>")
    return "".join(parts)


def render_loop(result: Dict[str, Any]) -> str:
    """单条结果 → 一个 SVG 文档字符串（单板自适应填满面板）。"""
    anchors = result.get("loop_anchors") or []
    scale = _fit_scale(anchors)
    body = _render_panel(result, 0, 0, scale)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{PANEL_W}" height="{PANEL_H}" '
        f'viewBox="0 0 {PANEL_W} {PANEL_H}">\n{body}\n</svg>'
    )


def render_results(results: List[Dict[str, Any]], layout: str = "vertical") -> str:
    """多条结果 → SVG。layout=vertical 纵向堆叠，horizontal 横向并排。
    多板对照共用同一比例尺，面板内各自居中，视觉大小跟随真实几何跨度。"""
    n = max(len(results), 1)
    scale = _common_scale(results)
    if layout == "horizontal":
        total_w = n * PANEL_W
        total_h = PANEL_H
        panels = [_render_panel(r, i * PANEL_W, 0, scale) for i, r in enumerate(results)]
    else:
        total_w = PANEL_W
        total_h = n * PANEL_H
        panels = [_render_panel(r, 0, i * PANEL_H, scale) for i, r in enumerate(results)]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="{total_h}" '
        f'viewBox="0 0 {total_w} {total_h}">\n{"".join(panels)}\n</svg>'
    )
