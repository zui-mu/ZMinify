"""整椅候选组合的缓存评分和直接投影核对。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import isfinite
from numbers import Integral
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import NDArray

from zminify.scoring import orthographic_rays, sample_surface, silhouette, silhouette_iou, surface_distances

if TYPE_CHECKING:
    from open3d.geometry import TriangleMesh

    from zminify.candidates import PartCandidate


@dataclass(frozen=True)
class CombinationScore:
    fitness: float
    mean_iou: float
    part_error: float
    view_ious: tuple[float, ...]


@dataclass(frozen=True)
class CombinationScorer:
    face_counts: tuple[tuple[int, ...], ...]
    contributions: tuple[tuple[float, ...], ...]
    part_errors: dict[str, tuple[float, ...]]
    area_weights: dict[str, float]
    reference_masks: NDArray[np.bool_]
    candidate_masks: NDArray[np.bool_]
    rays: list[NDArray[np.float32]]
    surface_weight: float

    def merged_mask(self, chromosome: Sequence[int]) -> NDArray[np.bool_]:
        """按组选择档位，合并各视角的前景。"""
        if len(chromosome) != len(self.face_counts) or any(
            isinstance(level, bool) or not isinstance(level, Integral) or not 0 <= level < len(counts)
            for level, counts in zip(chromosome, self.face_counts)
        ):
            raise ValueError("染色体必须按组给出有效档位。")
        by_group = self.candidate_masks[np.arange(len(chromosome)), tuple(chromosome)]
        return np.logical_or.reduce(by_group, axis=0)

    def evaluate(self, chromosome: Sequence[int]) -> CombinationScore:
        """用整椅剪影 IoU 和无量纲的分件误差计算组合适应度。"""
        selected = self.merged_mask(chromosome)
        ious = tuple(
            float(silhouette_iou(reference, candidate))
            for reference, candidate in zip(self.reference_masks, selected)
        )
        mean_iou = sum(ious) / len(ious)
        part_error = sum(self.contributions[group][level] for group, level in enumerate(chromosome))
        return CombinationScore(mean_iou - self.surface_weight * part_error, mean_iou, part_error, ious)


def merge_meshes(meshes: Iterable[TriangleMesh]) -> TriangleMesh:
    """拼接部件并保留部件各自的顶点和三角面。"""
    import open3d as o3d

    merged = o3d.geometry.TriangleMesh()
    for mesh in meshes:
        merged += mesh
    if not len(merged.triangles):
        raise ValueError("整椅投影至少需要一个非空三角网格。")
    return merged


def _project(mesh: TriangleMesh, rays: list[NDArray[np.float32]], label: str) -> NDArray[np.bool_]:
    masks = np.stack([silhouette(mesh, view_rays) for view_rays in rays])
    if not masks.any(axis=(1, 2)).all():
        raise ValueError(f"{label} 某个视角的剪影为空。")
    if masks[:, (0, -1), :].any() or masks[:, :, (0, -1)].any():
        raise ValueError(f"{label} 剪影触及固定画幅边缘。")
    return masks


def prepare_scoring(
    references: dict[str, TriangleMesh],
    candidates: dict[str, tuple[PartCandidate, ...]],
    groups: dict[str, tuple[str, ...]],
    views: list[dict],
    resolution: int,
    sample_count: int,
    seed: int,
    surface_weight: float,
) -> CombinationScorer:
    """构建同一整椅归一化坐标和相机下的评分缓存。"""
    parts = [part for members in groups.values() for part in members]
    if not parts or len(set(parts)) != len(parts) or set(parts) != set(references) or set(parts) != set(candidates):
        raise ValueError("分组必须恰好覆盖参考网格和候选网格。")
    if any(not members for members in groups.values()):
        raise ValueError("部件组不能为空。")
    counts_per_part = {len(candidates[part]) for part in parts}
    if len(counts_per_part) != 1 or 0 in counts_per_part:
        raise ValueError("固定形状的候选数组要求各部件具有相同的非空档位数。")
    if not views:
        raise ValueError("至少需要一个固定视角。")
    if isinstance(surface_weight, bool) or not isfinite(surface_weight) or surface_weight < 0:
        raise ValueError("表面误差权重必须是有限非负数。")

    areas = {part: references[part].get_surface_area() for part in parts}
    if any(not isfinite(area) or area <= 0 for area in areas.values()):
        raise ValueError("每个原始部件的表面积必须是有限正数。")
    total_area = sum(areas.values())
    weights = {part: area / total_area for part, area in areas.items()}
    rays = [orthographic_rays(view, resolution, 0.60) for view in views]
    reference_masks = _project(merge_meshes(references.values()), rays, "整椅高模")

    errors = {}
    part_masks = {}
    for part in parts:
        ref = references[part]
        ref_samples = sample_surface(ref, sample_count, seed)
        distances = []
        masks = []
        for level, candidate in enumerate(candidates[part]):
            points = sample_surface(candidate.mesh, sample_count, seed)
            forward, reverse = surface_distances(ref, candidate.mesh, ref_samples, points)
            distances.append((forward + reverse) / 2)
            masks.append(_project(candidate.mesh, rays, f"{part} 第 {level} 档"))
        errors[part] = tuple(distances)
        part_masks[part] = np.stack(masks)

    num_levels = next(iter(counts_per_part))
    face_counts = tuple(
        tuple(sum(candidates[part][level].actual_triangles for part in members) for level in range(num_levels))
        for members in groups.values()
    )
    contributions = tuple(
        tuple(sum(weights[part] * errors[part][level] for part in members) for level in range(num_levels))
        for members in groups.values()
    )
    candidate_masks = np.stack(
        [np.logical_or.reduce([part_masks[part] for part in members], axis=0) for members in groups.values()]
    )
    return CombinationScorer(face_counts, contributions, errors, weights, reference_masks, candidate_masks, rays, surface_weight)


def verify_or(
    scorer: CombinationScorer, meshes: Iterable[TriangleMesh], chromosome: Sequence[int]
) -> tuple[int, ...]:
    """返回直接投影与缓存并集在每个视角的异或像素数。"""
    direct = _project(merge_meshes(meshes), scorer.rays, "整椅低模")
    cached = scorer.merged_mask(chromosome)
    return tuple(int(count) for count in np.count_nonzero(direct ^ cached, axis=(1, 2)))
