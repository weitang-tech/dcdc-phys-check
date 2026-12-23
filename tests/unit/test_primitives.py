"""几何基元算子单测（stdlib unittest，兼容 pytest）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.geom import primitives  # noqa: E402


def _area(ring):
    s = 0.0
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % len(ring)]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


class TestCleanRing(unittest.TestCase):
    def test_drop_collinear_midpoint_keep_corners(self) -> None:
        # 矩形：底边中间插一个严格共线冗余点；清理后保留四角、去掉冗余点。
        ring = [(0.0, 0.0), (2.0, 0.0), (1.0, 0.0), (2.0, 1.0), (0.0, 1.0)]
        cleaned = primitives.clean_ring(ring, 0.02)
        self.assertEqual(len(cleaned), 4)
        self.assertAlmostEqual(_area(ring), _area(cleaned), places=6)

    def test_drop_duplicate_first_last(self) -> None:
        ring = [(0.0, 0.0), (2.0, 0.0), (2.0, 1.0), (0.0, 1.0), (0.0, 0.0)]
        cleaned = primitives.clean_ring(ring, 0.02)
        self.assertEqual(len(cleaned), 4)
        self.assertNotEqual(cleaned[0], cleaned[-1])

    def test_keep_non_collinear_corner(self) -> None:
        # 斜角凹口点不共线，不得被保守清理抹掉。
        ring = [(0.0, 0.0), (2.0, 0.0), (1.2, 0.5), (2.0, 1.0), (0.0, 1.0)]
        cleaned = primitives.clean_ring(ring, 0.02)
        self.assertEqual(len(cleaned), 5)

    def test_degenerate(self) -> None:
        self.assertEqual(primitives.clean_ring([(0.0, 0.0), (1.0, 1.0)]),
                         [(0.0, 0.0), (1.0, 1.0)])


if __name__ == "__main__":
    unittest.main()
