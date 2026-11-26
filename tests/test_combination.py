import unittest
from types import SimpleNamespace

import numpy as np
import open3d as o3d

from zminify.combination import prepare_scoring, verify_or


def box(x, width=0.15):
    return o3d.geometry.TriangleMesh.create_box(width, 0.12, 0.13).translate((x, -0.06, -0.065))


def variant(mesh):
    return SimpleNamespace(mesh=mesh, actual_triangles=len(mesh.triangles))


class CombinationTests(unittest.TestCase):
    def setUp(self):
        self.references = {"left": box(-0.16), "right": box(0.0)}
        self.candidates = {
            "left": (variant(box(-0.16)), variant(box(0.0))),
            "right": (variant(box(0.0)), variant(box(-0.16))),
        }
        self.views = [{"id": "front", "azimuth_deg": 0, "elevation_deg": 0}]

    def make_scorer(self, groups):
        return prepare_scoring(
            self.references, self.candidates, groups, self.views, 64, 128, 2026, 10.0
        )

    def test_whole_chair_overlap_depends_on_combination(self):
        scorer = self.make_scorer({"left": ("left",), "right": ("right",)})
        self.assertEqual(scorer.evaluate((0, 0)).mean_iou, 1.0)
        self.assertLess(scorer.evaluate((0, 1)).mean_iou, 1.0)
        self.assertLess(scorer.evaluate((1, 0)).mean_iou, 1.0)
        self.assertEqual(scorer.evaluate((1, 1)).mean_iou, 1.0)

    def test_group_uses_area_weighted_errors_and_direct_projection_matches_or(self):
        scorer = self.make_scorer({"pair": ("left", "right")})
        self.assertEqual(scorer.face_counts, ((24, 24),))
        error = sum(scorer.area_weights[part] * scorer.part_errors[part][1] for part in self.references)
        score = scorer.evaluate((1,))
        self.assertAlmostEqual(score.part_error, error)
        self.assertAlmostEqual(score.fitness, score.mean_iou - 10.0 * error)
        self.assertGreater(error, 0.0)
        selected = [variants[1].mesh for variants in self.candidates.values()]
        self.assertEqual(verify_or(scorer, selected, (1,)), (0,))
