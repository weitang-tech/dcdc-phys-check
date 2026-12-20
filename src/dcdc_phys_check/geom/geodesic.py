"""实心多边形内的可见性最短路（测地线）。

背景：铺铜域内没有现成中心线可量，在已有铜域内取最短可行路径。
节点 = 终端 / 多边形外环与孔洞顶点；两节点间只有当整条线段落在铜域内
（shapely covers）才连边，边长取欧氏距离，Dijkstra 求最短路。

性能：同一铺铜域内的可见性图只构建一次（O(n²) 覆盖判定摊到该域所有终端对），
之后多次 Dijkstra 查询复用。

边界（第一版，方案 A）：
- 只在实心铜域内可见性穿行；焊盘开孔/孤岛/禁布区作为孔洞几何补齐后自动参与绕障。
- 这是铜域内最短可行路径，不等于电流实际回流中心线。
坐标单位 mm；依赖标准库 + shapely。
"""
from __future__ import annotations

import heapq
import math
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import LineString, Point, Polygon
from shapely.errors import GEOSException

Point2 = Tuple[float, float]
TOL = 1e-3


def _build_polygon(polygon: Dict[str, Any]) -> Optional[Polygon]:
    try:
        outer = [(float(x), float(y)) for x, y in polygon["outer"]]
        holes = [[(float(x), float(y)) for x, y in hole] for hole in polygon.get("holes") or []]
        geom = Polygon(outer, holes)
        if not geom.is_valid:
            geom = geom.buffer(0)
        return geom if geom and not geom.is_empty else None
    except (GEOSException, ValueError, KeyError, TypeError):
        return None


def _covers_point(poly: Polygon, p: Point2) -> bool:
    return poly.covers(Point(p[0], p[1]))


def _segment_inside(poly: Polygon, a: Point2, b: Point2) -> bool:
    line = LineString([(a[0], a[1]), (b[0], b[1])])
    return poly.covers(line)


def _node_key(p: Point2) -> str:
    return f"{round(p[0], 6)}:{round(p[1], 6)}"


class VisibilitySolver:
    """单个铜域的可见性最短路求解器，可见性图只构建一次。"""

    def __init__(self, polygon: Dict[str, Any], terminals: List[Point2]):
        self.geom = _build_polygon(polygon)
        self.nodes: List[Point2] = []
        self.index: Dict[str, int] = {}
        self.adj: List[List[Tuple[int, float]]] = []
        if self.geom is None:
            return

        vertices: List[Point2] = [(float(x), float(y)) for x, y in polygon["outer"]]
        for hole in polygon.get("holes") or []:
            vertices.extend((float(x), float(y)) for x, y in hole)

        for pt in list(terminals) + vertices:
            k = _node_key(pt)
            if k not in self.index:
                self.index[k] = len(self.nodes)
                self.nodes.append(pt)

        n = len(self.nodes)
        self.adj = [[] for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                if _segment_inside(self.geom, self.nodes[i], self.nodes[j]):
                    w = math.hypot(
                        self.nodes[j][0] - self.nodes[i][0],
                        self.nodes[j][1] - self.nodes[i][1],
                    )
                    self.adj[i].append((j, w))
                    self.adj[j].append((i, w))

    def query(self, src: Point2, dst: Point2) -> Tuple[Optional[float], Optional[List[Point2]]]:
        if self.geom is None:
            return None, None
        ki, kj = self.index.get(_node_key(src)), self.index.get(_node_key(dst))
        if ki is None or kj is None:
            return None, None
        if not (_covers_point(self.geom, src) and _covers_point(self.geom, dst)):
            return None, None
        if math.hypot(src[0] - dst[0], src[1] - dst[1]) <= TOL:
            return 0.0, [src]

        n = len(self.nodes)
        dist: List[float] = [math.inf] * n
        prev: List[Optional[int]] = [None] * n
        dist[ki] = 0.0
        pq: List[Tuple[float, int]] = [(0.0, ki)]
        while pq:
            d, cur = heapq.heappop(pq)
            if d > dist[cur]:
                continue
            if cur == kj:
                break
            for nxt, w in self.adj[cur]:
                nd = d + w
                if nd < dist[nxt]:
                    dist[nxt] = nd
                    prev[nxt] = cur
                    heapq.heappush(pq, (nd, nxt))

        if not math.isfinite(dist[kj]):
            return None, None

        path: List[Point2] = []
        cur: Optional[int] = kj
        while cur is not None:
            path.append(self.nodes[cur])
            cur = prev[cur]
        path.reverse()
        return dist[kj], path


def shortest_path_in_polygon(
    polygon: Dict[str, Any],
    src: Point2,
    dst: Point2,
) -> Tuple[Optional[float], Optional[List[Point2]]]:
    """返回 (路径长度 mm, 路径点串)；不可达或端点不在铜域内返回 (None, None)。"""
    solver = VisibilitySolver(polygon, [src, dst])
    return solver.query(src, dst)
