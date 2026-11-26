"""阶段 C 的整椅 QEM 基线与独立于搜索的共同几何指标。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from zminify.combination import _project, merge_meshes
from zminify.mesh import decimate
from zminify.scoring import _mean_distance, orthographic_rays, sample_surface, silhouette_iou, surface_distances

if TYPE_CHECKING:
    from open3d.geometry import TriangleMesh


def make_whole_qem(reference_mesh: TriangleMesh, budget: int) -> TriangleMesh:
    """对已拼装整椅执行 QEM，选取预算内最接近预算的结果。"""
    source_faces = len(reference_mesh.triangles)
    minimum_request = min(4, source_faces)
    if source_faces == 0 or type(budget) is not int or budget < minimum_request:
        raise ValueError("整椅网格和面数预算必须足以执行 QEM。")
    if source_faces <= budget:
        return reference_mesh

    first = decimate(reference_mesh, budget)
    actual_faces = len(first.triangles)
    if actual_faces == budget:
        return first

    # 同一 QEM 流程随请求面数增加会提前停止。用实际面数保持可行区间。
    if actual_faces < budget:
        best, lower, upper = first, budget + 1, source_faces - 1
    else:
        best, lower, upper = None, minimum_request, budget - 1

    while lower <= upper:
        request = (lower + upper) // 2
        candidate = decimate(reference_mesh, request)
        actual = len(candidate.triangles)
        if actual <= budget:
            if best is None or actual > len(best.triangles):
                best = candidate
            if actual == budget:
                return candidate
            lower = request + 1
        else:
            upper = request - 1
    if best is None:
        raise ValueError("整椅 QEM 未能生成满足实际面数预算的网格。")
    return best


def evaluate_meshes(
    references: dict[str, TriangleMesh],
    named_meshes: dict[str, TriangleMesh],
    views_config: dict,
    surface_config: dict,
) -> list[dict]:
    """用共同相机和参考点集测量已经按整椅对角线归一化的网格。"""
    ref = merge_meshes(references.values())
    arms = merge_meshes(references[part] for part in ("arm_left", "arm_right"))
    samples = surface_config["samples_per_mesh"]
    seed = surface_config["seed"]
    ref_samples = sample_surface(ref, samples, seed)
    arm_samples = sample_surface(arms, samples, seed)
    search_views = views_config["search"]
    holdout_view = views_config["holdout"]
    search_resolution = views_config["search_resolution"]
    review_resolution = views_config["review_resolution"]
    low_rays = [orthographic_rays(view, search_resolution, 0.60) for view in search_views]
    high_rays = [orthographic_rays(view, review_resolution, 0.60) for view in [*search_views, holdout_view]]
    reference_low = _project(ref, low_rays, "整椅高模搜索视角")
    reference_high = _project(ref, high_rays, "整椅高模复核视角")

    rows = []
    for method, mesh in named_meshes.items():
        candidate_low = _project(mesh, low_rays, method)
        candidate_high = _project(mesh, high_rays, method)
        low_ious = [float(silhouette_iou(a, b)) for a, b in zip(reference_low, candidate_low)]
        high_ious = [float(silhouette_iou(a, b)) for a, b in zip(reference_high, candidate_high)]
        reference_to_mesh, mesh_to_reference = surface_distances(
            ref, mesh, ref_samples, sample_surface(mesh, samples, seed)
        )
        arm_error = _mean_distance(mesh, arm_samples)
        rows.append({
            "method": method,
            "actual_triangles": len(mesh.triangles),
            f"mean_iou_{search_resolution}": sum(low_ious) / len(low_ious),
            f"mean_iou_{review_resolution}": sum(high_ious[:-1]) / len(low_ious),
            f"holdout_iou_{review_resolution}": high_ious[-1],
            "surface_error_fraction": (reference_to_mesh + mesh_to_reference) / 2,
            "surface_error_reference_to_mesh_fraction": reference_to_mesh,
            "surface_error_mesh_to_reference_fraction": mesh_to_reference,
            "surface_error_arms_to_mesh_fraction": arm_error,
            **{f"iou_{view['id']}_{search_resolution}": iou for view, iou in zip(search_views, low_ious)},
            **{f"iou_{view['id']}_{review_resolution}": iou for view, iou in zip(search_views, high_ious[:-1])},
        })
    return rows
