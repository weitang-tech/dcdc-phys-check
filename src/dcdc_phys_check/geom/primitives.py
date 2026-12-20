"""几何基元算子（T-001 子集，G1 用到的部分）。

坐标单位 mm，float；依赖标准库 + shapely。
"""
from __future__ import annotations

import math
from typing import List, Sequence, Tuple

from shapely.geometry import Polygon, Point, LineString
from shapely.errors import GEOSException

Point2 = Tuple[float, float]


def polyline_length(polyline: Sequence[Point2]) -> float:
    """折线总长（mm）。顶点数 < 2 抛 ValueError。"""
    if len(polyline) < 2:
        raise ValueError("degenerate_polyline")
    total = 0.0
    for a, b in zip(polyline, polyline[1:]):
        total += math.hypot(b[0] - a[0], b[1] - a[1])
    return total


def _polygon_geometry(polygon: dict) -> Polygon:
    outer = [(float(x), float(y)) for x, y in polygon["outer"]]
    holes = []
    for hole in polygon.get("holes") or []:
        holes.append([(float(x), float(y)) for x, y in hole])
    return Polygon(outer, holes)


def polygon_area(polygon: dict) -> float:
    """多边形面积（mm²），支持带洞。自交返回 NaN 由调用方判定。"""
    geom = _polygon_geometry(polygon)
    return float(geom.area)


def polygon_is_self_intersecting(polygon: dict) -> bool:
    """多边形是否自交（shapely 判定 invalid）。"""
    try:
        geom = _polygon_geometry(polygon)
        return not geom.is_valid
    except (GEOSException, ValueError, KeyError):
        return True


def point_in_polygon(point: Point2, polygon: dict) -> bool:
    """点是否在多边形内（边界视为内）。"""
    pt = Point(float(point[0]), float(point[1]))
    return pt.within(_polygon_geometry(polygon)) or pt.touches(_polygon_geometry(polygon))


def all_finite(points: Sequence[Point2]) -> bool:
    return all(math.isfinite(x) and math.isfinite(y) for x, y in points)


def rect_outline(cx: float, cy: float, w_mm: float, h_mm: float,
                 deg: float = 0.0) -> List[Point2]:
    """按中心 + 旋转角展开矩形四角（mm）。w/h 为未旋转的宽高。"""
    hw, hh = w_mm / 2.0, h_mm / 2.0
    rad = math.radians(deg or 0.0)
    c, s = math.cos(rad), math.sin(rad)
    corners = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    return [(round(cx + lx * c - ly * s, 6), round(cy + lx * s + ly * c, 6))
            for lx, ly in corners]


def ellipse_outline(cx: float, cy: float, w_mm: float, h_mm: float,
                    deg: float = 0.0, n: int = 24) -> List[Point2]:
    """按中心 + 旋转角采样椭圆多边形（mm）。w/h 为未旋转的长短轴。"""
    rx, ry = w_mm / 2.0, h_mm / 2.0
    rad = math.radians(deg or 0.0)
    c, s = math.cos(rad), math.sin(rad)
    pts: List[Point2] = []
    for i in range(n):
        t = 2.0 * math.pi * i / n
        lx, ly = rx * math.cos(t), ry * math.sin(t)
        pts.append((round(cx + lx * c - ly * s, 6),
                    round(cy + lx * s + ly * c, 6)))
    return pts


def ray_polygon_intersect(center: Point2, direction: Point2,
                          outline: Sequence[Point2]) -> Optional[Point2]:
    """从 center 沿 direction 射线，与多边形求第一个交点（边沿端点）。

    direction 为单位化前的方向向量即可；center 应在多边形内。
    无交点返回 None（调用方回退中心口径）。
    """
    dx, dy = direction[0] - center[0], direction[1] - center[1]
    if dx == 0.0 and dy == 0.0:
        return None
    poly = Polygon([(float(x), float(y)) for x, y in outline])
    if not poly.is_valid:
        return None
    far = 1000.0  # mm，远大于板级尺度，射线拉到板外
    end = (center[0] + dx * far, center[1] + dy * far)
    line = LineString([(float(center[0]), float(center[1])), end])
    inter = line.intersection(poly.boundary)
    if inter.is_empty:
        return None
    pts = []
    if inter.geom_type == "Point":
        pts = [(inter.x, inter.y)]
    elif inter.geom_type in ("MultiPoint", "GeometryCollection"):
        pts = [(g.x, g.y) for g in inter.geoms if g.geom_type == "Point"]
    if not pts:
        return None
    # 取距中心最近的边界交点
    def _dist(p: Point2) -> float:
        return math.hypot(p[0] - center[0], p[1] - center[1])
    px, py = min(pts, key=_dist)
    return (round(px, 6), round(py, 6))
