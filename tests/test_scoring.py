import importlib.util
import unittest
from types import SimpleNamespace

try:
    import numpy as np
except ModuleNotFoundError as error:
    if error.name != "numpy":
        raise
    raise unittest.SkipTest("安装 NumPy 后运行评分测试") from error

from zminify import scoring


FRONT = {"id": "front", "azimuth_deg": 0, "elevation_deg": 0}
RIGHT = {"id": "side", "azimuth_deg": 90, "elevation_deg": 0}


class ArrayScoringTests(unittest.TestCase):
    def test_silhouette_iou_known_pixel_counts(self):
        reference = [True, True, False, False]
        self.assertEqual(scoring.silhouette_iou(reference, reference), 1.0)
        self.assertEqual(scoring.silhouette_iou(reference, [False, False, True, True]), 0.0)
        self.assertEqual(scoring.silhouette_iou(reference, [False, True, True, False]), 1 / 3)

    def test_silhouette_iou_rejects_empty_union_and_mismatched_shapes(self):
        with self.assertRaises(ValueError):
            scoring.silhouette_iou([False], [False])
        with self.assertRaises(ValueError):
            scoring.silhouette_iou([True], [[True]])

    def test_orthographic_rays_have_fixed_direction_and_centered_pixel_grid(self):
        center = np.array([2.0, 3.0, 4.0])
        rays = scoring.orthographic_rays(FRONT, 2, 1.0, center)
        self.assertEqual(rays.shape, (2, 2, 6))
        self.assertEqual(rays.dtype, np.float32)
        np.testing.assert_allclose(rays[..., 3:], np.broadcast_to([0, -1, 0], (2, 2, 3)))
        np.testing.assert_allclose(rays[0, 0, [0, 2]], [2.5, 4.5])
        np.testing.assert_allclose(rays[-1, -1, [0, 2]], [1.5, 3.5])
        self.assertGreater(rays[0, 0, 1], center[1])

        side = scoring.orthographic_rays(RIGHT, 2, 1.0, center)
        np.testing.assert_allclose(
            side[..., 3:], np.broadcast_to([-1, 0, 0], (2, 2, 3)), atol=1e-7
        )
        self.assertGreater(side[0, 0, 0], center[0])

    def test_surface_sampling_is_repeatable_and_weighted_by_triangle_area(self):
        mesh = SimpleNamespace(
            vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0], [3, 0, 0], [5, 0, 0], [3, 2, 0]],
            triangles=[[0, 1, 2], [3, 4, 5]],
        )
        samples = scoring.sample_surface(mesh, 4000, seed=2026)
        np.testing.assert_array_equal(samples, scoring.sample_surface(mesh, 4000, seed=2026))
        np.testing.assert_array_equal(samples[:, 2], np.zeros(4000))
        self.assertAlmostEqual(np.mean(samples[:, 0] >= 3.0), 0.8, delta=0.03)


@unittest.skipIf(importlib.util.find_spec("open3d") is None, "安装 Open3D 后运行几何评分测试")
class GeometryScoringTests(unittest.TestCase):
    @staticmethod
    def square(y):
        import open3d as o3d

        return o3d.geometry.TriangleMesh(
            o3d.utility.Vector3dVector(
                [[-0.5, y, -0.5], [0.5, y, -0.5], [0.5, y, 0.5], [-0.5, y, 0.5]]
            ),
            o3d.utility.Vector3iVector([[0, 1, 2], [0, 2, 3]]),
        )

    def test_silhouette_returns_only_hit_pixels(self):
        rays = scoring.orthographic_rays(FRONT, 8, 1.0)
        mask = scoring.silhouette(self.square(0.0), rays)
        expected = np.zeros((8, 8), dtype=bool)
        expected[2:6, 2:6] = True
        np.testing.assert_array_equal(mask, expected)

    def test_unsigned_surface_distance_is_symmetric_for_parallel_shift(self):
        reference, shifted = self.square(0.0), self.square(0.125)
        reference_points = scoring.sample_surface(reference, 300, seed=8)
        shifted_points = scoring.sample_surface(shifted, 300, seed=9)
        distances = scoring.surface_distances(reference, shifted, reference_points, shifted_points)
        np.testing.assert_allclose(distances, [0.125, 0.125], atol=1e-6)
        identity = scoring.surface_distances(reference, reference, reference_points, reference_points)
        np.testing.assert_allclose(identity, [0.0, 0.0], atol=1e-6)
