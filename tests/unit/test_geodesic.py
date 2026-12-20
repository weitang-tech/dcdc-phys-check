"""geodesic 多边形内可见性最短路单测。"""
import math
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent.parent
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from dcdc_phys_check.geom import geodesic


class TestGeodesic(unittest.TestCase):
    def test_rectangle_direct(self):
        poly = {"outer": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]]}
        length, path = geodesic.shortest_path_in_polygon(poly, (0.0, 0.0), (10.0, 10.0))
        self.assertIsNotNone(length)
        self.assertAlmostEqual(length, math.hypot(10, 10), places=3)
        self.assertEqual(path[0], (0.0, 0.0))
        self.assertEqual(path[-1], (10.0, 10.0))

    def test_same_point(self):
        poly = {"outer": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]]}
        length, path = geodesic.shortest_path_in_polygon(poly, (2.0, 2.0), (2.0, 2.0))
        self.assertEqual(length, 0.0)
        self.assertEqual(len(path), 1)

    def test_outside_unreachable(self):
        poly = {"outer": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]]}
        length, _ = geodesic.shortest_path_in_polygon(poly, (20.0, 20.0), (5.0, 5.0))
        self.assertIsNone(length)

    def test_hole_forces_detour(self):
        poly = {
            "outer": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
            "holes": [[[3.0, 3.0], [7.0, 3.0], [7.0, 7.0], [3.0, 7.0]]],
        }
        length, path = geodesic.shortest_path_in_polygon(poly, (0.0, 0.0), (10.0, 10.0))
        self.assertIsNotNone(length)
        # 直穿孔洞被挡住，绕行必然长于裸对角线
        self.assertGreater(length, math.hypot(10, 10))
        self.assertGreaterEqual(len(path), 3)


if __name__ == "__main__":
    unittest.main()
