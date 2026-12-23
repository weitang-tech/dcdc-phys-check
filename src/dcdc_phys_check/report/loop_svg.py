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
    "ic_gnd": "#1a73e8",
    "ic_sw": "#3c4043",
    "ind_sw": "#3c4043",
    "ind_vout": "#d93025",
    "cap_neg": "#1a73e8",
    "cap_pos": "#d93025",
}

# 回路类型 → 图内标签
KIND_LABEL = {"input": "输入回路", "output": "输出回路"}

# 输入闭合边（锚点顺序：ic_vin → ic_gnd → cap_neg → cap_pos → ic_vin）
# 末位 dash=True 为 IC 两脚间闭合几何边：虚线、不标长度、不量桥长。
EDGE_STYLE = [
    ("closure", "#9aa0a6", "IC 闭合边", True),
    ("copper_gnd", "#1a73e8", "GND 铜段", False),
    ("cap_bridge", "#188038", "电容桥", False),
    ("copper_vin", "#d93025", "VIN 铜段", False),
]

# 输出闭合边（ic_sw → ind_sw → ind_vout → cap_pos → cap_neg → ic_gnd → ic_sw）
OUTPUT_EDGE_STYLE = [
    ("copper_sw", "#3c4043", "SW 铜段", False),
    ("ind_bridge", "#3c4043", "电感桥", False),
    ("copper_vout", "#d93025", "VOUT 铜段", False),
    ("cap_bridge", "#188038", "电容桥", False),
    ("copper_gnd", "#1a73e8", "GND 铜段", False),
    ("closure", "#9aa0a6", "IC 闭合边", True),
]

PANEL_W = 360
PANEL_H = 330
MARGIN = 36
TITLE_H = 28
# 底部信息区（loop/copper/area/vias + 候选行）上沿，锚点标签不得进入该区
INFO_TOP = PANEL_H - 34
# 网络名标签截断长度（超出加省略号）
NET_LIMIT = 10
# 标签避让：左右安全边距、碰撞下推步长、比例尺标签余量
LABEL_SAFE = 4
COLLIDE_PUSH = 12
SCALE_PAD = 0.92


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


def _is_auto_net(net: Any) -> bool:
    """EDA 自动生成网名（$1N14 这类 $ 开头），对外图不显示内部自动名。"""
    return str(net or "").strip().startswith("$")


def _text_w(text: Any, size: float) -> float:
    """粗略文字宽度：ASCII 约 0.5em，中文/全角约 0.95em。"""
    w = 0.0
    for ch in str(text):
        w += size * (0.95 if ord(ch) > 0x2E7F else 0.5)
    return w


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


def _xy(anchors: List[Dict[str, Any]]) -> List[Tuple[float, float]]:
    return [(float(a["x"]), float(a["y"])) for a in anchors]


def _split_envelope(anchors: List[Tuple[float, float]],
                    env: List[Tuple[float, float]]) -> Optional[List[List[Tuple[float, float]]]]:
    """把绕行包络多边形按原始锚点切分成逐边折线。

    绕行串按锚点顺序拼接（穿禁区的边在两端锚点之间插入绕行顶点）。这里把每个
    锚点匹配回绕行串中的位置，相邻锚点之间的子串即为该边折线；匹配失败返回
    None，调用方回退锚点直连。
    """
    n = len(anchors)
    if not env or n < 3:
        return None
    tol = 1e-2
    pos: List[int] = []
    used = set()
    for p in anchors:
        best_j, best_d = None, tol
        for j, q in enumerate(env):
            if j in used:
                continue
            d = abs(q[0] - p[0]) + abs(q[1] - p[1])
            if d < best_d:
                best_j, best_d = j, d
        if best_j is None:
            return None
        used.add(best_j)
        pos.append(best_j)
    paths: List[List[Tuple[float, float]]] = []
    for i in range(n):
        a, b = pos[i], pos[(i + 1) % n]
        seg = env[a:b + 1] if b >= a else env[a:] + env[:b + 1]
        if len(seg) < 2:
            return None
        paths.append(seg)
    return paths


def _bbox(xy: List[Tuple[float, float]]) -> Tuple[float, float, float, float]:
    xs = [p[0] for p in xy]
    ys = [p[1] for p in xy]
    return min(xs), min(ys), max(xs), max(ys)


def _make_transform(xy: List[Tuple[float, float]], scale: float):
    minx, miny, maxx, maxy = _bbox(xy)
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


def _fit_scale(xy: List[Tuple[float, float]]) -> float:
    """单组锚点自适应填满面板的比例尺（单板示意用），预留标签余量不让顶点贴边。"""
    avail_w = PANEL_W - 2 * MARGIN
    avail_h = INFO_TOP - TITLE_H
    if not xy:
        return 1.0
    minx, miny, maxx, maxy = _bbox(xy)
    bw = max(maxx - minx, 1e-6)
    bh = max(maxy - miny, 1e-6)
    return SCALE_PAD * min(avail_w / bw, avail_h / bh)


def _common_scale(results: List[Dict[str, Any]]) -> float:
    """多板对照：取全局包络顶点包围盒算统一比例尺，保证视觉大小跟随真实几何跨度，
    不再把包围盒最小的板单独放大撑满面板。绕行顶点(area_polygon)一并纳入。"""
    xy: List[Tuple[float, float]] = []
    for r in results:
        poly = r.get("loop_area_polygon") or []
        if poly:
            xy += [(float(x), float(y)) for x, y in poly]
        else:
            xy += _xy(r.get("loop_anchors") or [])
    return _fit_scale(xy)


def _anchor_label(a: Dict[str, Any]) -> str:
    head = f"{a.get('designator', '')}.{a.get('pin', '')}".strip(".")
    net = a.get("net", "")
    if _is_auto_net(net):
        return head
    return f"{head} {_short_net(net)}".strip()


def _clip_line(text: str, size: float, avail_w: float) -> str:
    """单行超宽时按字符截断加省略号。"""
    if _text_w(text, size) <= avail_w:
        return text
    out = ""
    for ch in str(text):
        if _text_w(out + ch + "…", size) > avail_w:
            return out + "…"
        out += ch
    return out


def _fit_label_box(lb: Dict[str, Any]) -> None:
    """边界回视：估算标签宽度，落点越右界翻到左侧、越左界翻到右侧；
    middle 锚点则把中心夹紧在可用区内。"""
    w = _text_w(lb["text"], lb["size"])
    lb["w"] = w
    x = lb["x"]
    anchor = lb["anchor"]
    if anchor == "start":
        if x + w > PANEL_W - LABEL_SAFE:
            lb["anchor"] = "end"
            lb["x"] = x - 20
        elif x < LABEL_SAFE:
            lb["x"] = float(LABEL_SAFE)
    elif anchor == "end":
        if x - w < LABEL_SAFE:
            lb["anchor"] = "start"
            lb["x"] = x + 20
        elif x > PANEL_W - LABEL_SAFE:
            lb["x"] = float(PANEL_W - LABEL_SAFE)
    else:
        if x - w / 2 < LABEL_SAFE:
            lb["x"] = LABEL_SAFE + w / 2
        elif x + w / 2 > PANEL_W - LABEL_SAFE:
            lb["x"] = PANEL_W - LABEL_SAFE - w / 2


def _box_lr(lb: Dict[str, Any]) -> Tuple[float, float]:
    """按锚点类型返回标签矩形左右界。"""
    if lb["anchor"] == "start":
        return lb["x"], lb["x"] + lb["w"]
    if lb["anchor"] == "end":
        return lb["x"] - lb["w"], lb["x"]
    return lb["x"] - lb["w"] / 2, lb["x"] + lb["w"] / 2


def _box_overlap(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    ah = a["size"] * 1.15
    bh = b["size"] * 1.15
    a_top, b_top = a["y"] - ah * 0.8, b["y"] - bh * 0.8
    a_bot, b_bot = a["y"] + ah * 0.3, b["y"] + bh * 0.3
    a_l, a_r = _box_lr(a)
    b_l, b_r = _box_lr(b)
    return not (
        a_r < b_l
        or b_r < a_l
        or a_bot < b_top
        or b_bot < a_top
    )


def _resolve_collisions(boxes: List[Dict[str, Any]]) -> None:
    """轻量避让：标签矩形收集后按 y 排序，相交时低优先级标签（priority 大者）
    下推 COLLIDE_PUSH px，最多两轮；y 限制在标题/信息区之间。"""
    for lb in boxes:
        lb["h"] = lb["size"] * 1.15
    for _ in range(2):
        for i, b in enumerate(boxes):
            for a in boxes:
                if a is b:
                    continue
                if _box_overlap(a, b):
                    mover = b if b["priority"] >= a["priority"] else a
                    mover["y"] += COLLIDE_PUSH
                    mover["y"] = min(mover["y"], INFO_TOP - mover["size"] * 0.3)
                    mover["y"] = max(mover["y"], TITLE_H + mover["size"])


def _render_panel(result: Dict[str, Any], x_offset: int, y_offset: int, scale: float) -> str:
    rid = _esc(result.get("id", ""))
    kind_label = KIND_LABEL.get(result.get("kind") or "input", "回路")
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
    parts.append(
        f'<text x="{PANEL_W-MARGIN}" y="20" text-anchor="end" font-size="11" fill="#5f6368">{kind_label}</text>'
    )

    if not ok or not anchors:
        note = _esc(result.get("note") or result.get("error") or "无锚点")
        parts.append(
            f'<text x="{PANEL_W/2}" y="{PANEL_H/2}" text-anchor="middle" '
            f'font-size="12" fill="#b3261e">{note}</text>'
        )
        parts.append("</g>")
        return "".join(parts)

    area_poly = result.get("loop_area_polygon") or []
    area_xy = [(float(x), float(y)) for x, y in area_poly] if area_poly else _xy(anchors)
    tx = _make_transform(area_xy, scale)
    area_pts = [tx(x, y) for x, y in area_xy]
    pts = [tx(float(a["x"]), float(a["y"])) for a in anchors]
    # 绕行包络按锚点切分成逐边折线；切分失败回退锚点直连。
    anchor_xy = _xy(anchors)
    edge_paths = _split_envelope(anchor_xy, area_xy)
    if edge_paths is None:
        ring = anchor_xy + anchor_xy[:1]
        edge_paths = [[ring[i], ring[i + 1]] for i in range(len(anchor_xy))]
    poly = " ".join(f"{x},{y}" for x, y in area_pts)
    # 可用区中心，供标签方位自适应
    cx = PANEL_W / 2
    cy = TITLE_H + (INFO_TOP - TITLE_H) / 2

    parts.append(
        f'<polygon points="{poly}" fill="#fef7e0" fill-opacity="0.7" '
        f'stroke="#f9ab00" stroke-width="1.2"/>'
    )

    # 分段距离标注：边号 → 结果字段；输入/输出锚点顺序不同，分别映射
    kind = result.get("kind") or "input"
    if kind == "output":
        edge_style = OUTPUT_EDGE_STYLE
        seg_field = {0: "sw_mm", 2: "vout_mm", 3: "cap_bridge_mm", 4: "gnd_mm"}
        bridge_role, bridge_field = "ind_sw", "ind_bridge_mm"
    else:
        edge_style = EDGE_STYLE
        seg_field = {1: "gnd_mm", 2: "cap_bridge_mm", 3: "vin_mm"}
        bridge_role, bridge_field = None, None

    # 待放置标签：收集几何 → 边界回视 → 碰撞避让 → 统一渲染
    boxes: List[Dict[str, Any]] = []

    for i, (_, color, _, dash) in enumerate(edge_style):
        path = edge_paths[i]
        dash_attr = ' stroke-dasharray="5,4"' if dash else ""
        width = "2.0" if dash else "2.4"
        for (x1, y1), (x2, y2) in zip(path, path[1:]):
            p1 = tx(x1, y1)
            p2 = tx(x2, y2)
            parts.append(
                f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" '
                f'stroke="{color}" stroke-width="{width}"{dash_attr}/>'
            )
        if i in seg_field:
            pa = tx(path[0][0], path[0][1])
            pb = tx(path[-1][0], path[-1][1])
            mx, my = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
            val = _mm(result.get(seg_field[i]))
            boxes.append({
                "text": val, "x": mx, "y": my - 6, "anchor": "middle",
                "size": 11, "color": color, "weight": None, "priority": 1,
            })

    # 桥总值标在桥首锚点上方（输出电感-SW；输入无 IC/电感桥，不标）
    sw = next((a for a in anchors if bridge_role and a.get("role") == bridge_role), None)
    if sw:
        sx, sy = tx(float(sw["x"]), float(sw["y"]))
        boxes.append({
            "text": f"桥 {_mm(result.get(bridge_field))}", "x": sx, "y": sy - 10,
            "anchor": "middle", "size": 10, "color": "#3c4043", "weight": None, "priority": 2,
        })

    cap_value = _short_value(result.get("cap_value"))
    for a, (x, y) in zip(anchors, pts):
        role = a.get("role", "")
        color = ROLE_COLOR.get(role, "#202124")
        parts.append(
            f'<circle cx="{x}" cy="{y}" r="4.5" fill="{color}" stroke="#ffffff" stroke-width="1.2"/>'
        )
        dx, dy, anchor = _label_pos((x, y), cx, cy)
        lx, ly = x + dx, y + dy
        boxes.append({
            "text": _anchor_label(a), "x": lx, "y": ly, "anchor": anchor,
            "size": 10, "color": "#202124", "weight": None, "priority": 0,
        })
        # 容值小字第二行，只在电容正脚标一次
        if role == "cap_pos" and cap_value:
            boxes.append({
                "text": _esc(cap_value), "x": lx, "y": ly + 12, "anchor": anchor,
                "size": 9, "color": "#5f6368", "weight": None, "priority": 3,
            })

    for lb in boxes:
        _fit_label_box(lb)
    _resolve_collisions(boxes)

    for lb in boxes:
        weight = f' font-weight="{lb["weight"]}"' if lb["weight"] else ""
        parts.append(
            f'<text x="{round(lb["x"], 2)}" y="{round(lb["y"], 2)}" '
            f'text-anchor="{lb["anchor"]}" font-size="{lb["size"]}" fill="{lb["color"]}"'
            f'{weight} stroke="#ffffff" stroke-width="3" paint-order="stroke">{lb["text"]}</text>'
        )

    # 底部度量数值
    blocked = result.get("blocked_bodies") or []
    blocked_tag = ""
    if blocked:
        blocker = blocked[0].get("blocker") or blocked[0].get("body") or "L1"
        blocked_tag = f"绕{blocker}"
    info = (
        f"loop {_mm(result.get('loop_path_mm'))} mm · "
        f"copper {_mm(result.get('copper_mm'))} · "
        f"area {_mm(result.get('loop_area_mm2'))}"
    )
    avail_w = PANEL_W - 2 * MARGIN
    # 右侧给 vias / blocked 预留位；超宽只砍 info 中段，不动 area/vias
    right_reserve = 72 if blocked_tag else 38
    parts.append(
        f'<text x="{MARGIN}" y="{PANEL_H-24}" font-size="10" fill="#3c4043">'
        f'{_esc(_clip_line(info, 10, avail_w - right_reserve))}</text>'
    )
    vias_txt = f"vias {result.get('loop_via_count') if result.get('loop_via_count') is not None else '—'}"
    vias_x = PANEL_W - MARGIN - (36 if blocked_tag else 0)
    parts.append(
        f'<text x="{vias_x}" y="{PANEL_H-24}" text-anchor="end" font-size="10" fill="#3c4043">{_esc(vias_txt)}</text>'
    )
    # 含绕本体短标单独靠右渲染，语义信息不被数值行截断带走
    if blocked_tag:
        parts.append(
            f'<text x="{PANEL_W-MARGIN}" y="{PANEL_H-24}" text-anchor="end" '
            f'font-size="10" fill="#b3261e">{_esc(blocked_tag)}</text>'
        )

    # 主电容位号 + 容值；候选回路数值同行列出
    cap_tag = ""
    if result.get("cap"):
        cap_tag = f"{result['cap']} {_short_value(result.get('cap_value'))}".strip()
    cands = result.get("candidates") or []
    if cands:
        ctxt = " / ".join(
            f"{c['cap']} {_mm(c.get('loop_path_mm'))}mm"
            + (f" ({_esc(_short_value(c.get('cap_value')))})" if c.get("cap_value") else "")
            for c in cands
        )
        line = (f"{cap_tag} ｜ 候选: {ctxt}" if cap_tag else f"候选: {ctxt}")
        parts.append(
            f'<text x="{MARGIN}" y="{PANEL_H-10}" font-size="10" fill="#5f6368">'
            f'{_esc(_clip_line(line, 10, avail_w))}</text>'
        )
    elif cap_tag:
        parts.append(
            f'<text x="{MARGIN}" y="{PANEL_H-10}" font-size="10" fill="#5f6368">{_esc(cap_tag)}</text>'
        )
    parts.append("</g>")
    return "".join(parts)


def render_loop(result: Dict[str, Any]) -> str:
    """单条结果 → 一个 SVG 文档字符串（单板自适应填满面板）。"""
    anchors = result.get("loop_anchors") or []
    area_poly = result.get("loop_area_polygon") or []
    xy = [(float(x), float(y)) for x, y in area_poly] if area_poly else _xy(anchors)
    scale = _fit_scale(xy)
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
