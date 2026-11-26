import unittest
from dataclasses import dataclass
from unittest.mock import patch

from zminify.candidates import GROUPS, prepare_candidates
from zminify.mesh import PART_IDS


@dataclass
class MeshStub:
    triangles: range


def even_face_decimation(mesh, target):
    if target > len(mesh.triangles):
        raise AssertionError("request exceeded the source mesh")
    return MeshStub(range(target - target % 2))


class CandidateTests(unittest.TestCase):
    def test_uniform_ratio_is_calibrated_with_actual_face_counts(self):
        references = {part: MeshStub(range(100)) for part in reversed(PART_IDS)}

        with patch("zminify.candidates.decimate", side_effect=even_face_decimation) as qem:
            ratio, levels, uniform = prepare_candidates(references, 411, [0.6, 0.8, 1.0, 1.4])

        self.assertEqual(tuple(levels), PART_IDS)
        self.assertEqual(uniform, (2, 2, 2, 2))
        self.assertGreaterEqual(ratio, 0.5)
        self.assertEqual(sum(levels[part][2].actual_triangles for part in PART_IDS), 400)
        self.assertTrue(all(levels[part][2].requested_triangles == 51 for part in PART_IDS))
        calls = [(id(mesh), target) for (mesh, target), _ in qem.call_args_list]
        self.assertEqual(len(calls), len(set(calls)))
        for parts in GROUPS.values():
            counts = [sum(levels[part][level].actual_triangles for part in parts) for level in range(4)]
            self.assertEqual(counts, sorted(set(counts)))

    def test_equal_group_costs_are_rejected_instead_of_creating_four_duplicate_options(self):
        references = {part: MeshStub(range(100)) for part in PART_IDS}

        with patch("zminify.candidates.decimate", side_effect=even_face_decimation):
            with self.assertRaisesRegex(ValueError, "严格递增"):
                prepare_candidates(references, 400, [0.98, 0.99, 1.0, 1.01])

    def test_six_levels_for_independent_parts_keep_uniform_calibration(self):
        references = {part: MeshStub(range(100)) for part in PART_IDS}
        groups = {part: (part,) for part in PART_IDS}

        with patch("zminify.candidates.decimate", side_effect=even_face_decimation):
            stage_b = prepare_candidates(references, 411, [0.6, 0.8, 1.0, 1.4])
            ratio, levels, uniform = prepare_candidates(
                references, 411, [0.45, 0.65, 0.85, 1, 1.25, 1.5], groups=groups
            )

        self.assertEqual(ratio, stage_b[0])
        self.assertEqual(uniform, (3,) * len(PART_IDS))
        for part in PART_IDS:
            counts = [candidate.actual_triangles for candidate in levels[part]]
            self.assertEqual(len(counts), 6)
            self.assertEqual(counts, sorted(set(counts)))
            self.assertEqual(counts[3], stage_b[1][part][2].actual_triangles)

    def test_whole_qem_never_exceeds_an_odd_budget(self):
        from zminify.stage_c_geometry import make_whole_qem

        with patch("zminify.stage_c_geometry.decimate", side_effect=even_face_decimation):
            result = make_whole_qem(MeshStub(range(100)), 51)

        self.assertEqual(len(result.triangles), 50)
