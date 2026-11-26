import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

from zminify.mesh import (
    bounds_for,
    decimate,
    normalize_mesh,
    read_triangle_mesh,
    restore_mesh,
    write_triangle_mesh,
)


HAS_GEOMETRY = all(importlib.util.find_spec(package) for package in ("numpy", "open3d"))


@unittest.skipUnless(HAS_GEOMETRY, "requires Open3D and NumPy")
class MeshTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        import open3d as o3d

        self.np = np
        self.o3d = o3d

    def test_shared_transform_preserves_assembly_and_round_trips(self):
        np = self.np
        left = self.o3d.geometry.TriangleMesh.create_box().translate((-2, 0, 0))
        right = self.o3d.geometry.TriangleMesh.create_box().translate((2, 0, 0))
        left_vertices = np.asarray(left.vertices).copy()
        right_vertices = np.asarray(right.vertices).copy()

        center, diag = bounds_for((left, right))
        np.testing.assert_allclose(center, (0.5, 0.5, 0.5))
        self.assertAlmostEqual(diag, np.sqrt(27))

        left_normalized = normalize_mesh(left, center, diag)
        right_normalized = normalize_mesh(right, center, diag)
        separation = np.asarray(right_normalized.vertices) - np.asarray(left_normalized.vertices)
        np.testing.assert_allclose(separation, (right_vertices - left_vertices) / diag)
        restored = restore_mesh(left_normalized, center, diag)
        np.testing.assert_allclose(np.asarray(restored.vertices), left_vertices, atol=1e-12)
        np.testing.assert_array_equal(np.asarray(restored.triangles), np.asarray(left.triangles))
        np.testing.assert_array_equal(np.asarray(left.vertices), left_vertices)
        np.testing.assert_array_equal(np.asarray(right.vertices), right_vertices)

    def test_invalid_bounds_and_external_transform_are_rejected(self):
        box = self.o3d.geometry.TriangleMesh.create_box()

        with self.assertRaises(ValueError):
            bounds_for([])
        for center, diag in [((0, 0), 1), ((0, 0, 0), 0), ((0, 0, 0), float("nan"))]:
            with self.subTest(center=center, diag=diag), self.assertRaises(ValueError):
                normalize_mesh(box, center, diag)

    def test_degenerate_triangles_are_rejected_before_qem(self):
        geometry = self.o3d.geometry
        utility = self.o3d.utility
        mesh = geometry.TriangleMesh(
            utility.Vector3dVector([(0, 0, 0), (1, 0, 0), (2, 0, 0)]),
            utility.Vector3iVector([(0, 1, 2)]),
        )

        with self.assertRaises(ValueError):
            decimate(mesh, 1)

    def test_qem_output_round_trips_through_ply_with_actual_face_count(self):
        np = self.np
        sphere = self.o3d.geometry.TriangleMesh.create_sphere(resolution=12)
        original_count = len(sphere.triangles)
        low = decimate(sphere, 80)

        self.assertLess(len(low.triangles), original_count)
        self.assertEqual(len(sphere.triangles), original_count)

        descriptor, filename = tempfile.mkstemp(suffix=".ply")
        os.close(descriptor)
        path = Path(filename)
        try:
            write_triangle_mesh(path, low)
            loaded = read_triangle_mesh(path)
        finally:
            path.unlink()

        self.assertEqual(len(loaded.triangles), len(low.triangles))
        np.testing.assert_allclose(np.asarray(loaded.vertices), np.asarray(low.vertices))
