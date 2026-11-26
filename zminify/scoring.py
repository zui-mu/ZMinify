"""固定正交相机、剪影 IoU 和无符号表面距离。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import ArrayLike, NDArray

if TYPE_CHECKING:
    from open3d.geometry import TriangleMesh


def orthographic_rays(
    view: dict,
    resolution: int,
    half_extent: float,
    center: ArrayLike = (0.0, 0.0, 0.0),
) -> NDArray[np.float32]:
    """生成从 +Y 朝 +X 定义方位角的正交像素中心光线。"""
    if isinstance(resolution, bool) or not isinstance(resolution, (int, np.integer)) or resolution < 1:
        raise ValueError("投影分辨率必须为正整数。")
    if not np.isfinite(half_extent) or half_extent <= 0:
        raise ValueError("正交画幅的半宽必须为有限正数。")
    center = np.asarray(center, dtype=np.float64)
    if center.shape != (3,) or not np.isfinite(center).all():
        raise ValueError("画幅中心必须含三个有限坐标。")

    azimuth, elevation = np.deg2rad([view["azimuth_deg"], view["elevation_deg"]])
    if not np.isfinite([azimuth, elevation]).all() or abs(elevation) > np.pi / 2:
        raise ValueError("相机角度必须有限且仰角须位于 -90° 至 90°。")

    sin_azimuth, cos_azimuth = np.sin(azimuth), np.cos(azimuth)
    cos_elevation = np.cos(elevation)
    toward_camera = np.array(
        [sin_azimuth * cos_elevation, cos_azimuth * cos_elevation, np.sin(elevation)]
    )
    forward = -toward_camera
    right = np.array([-cos_azimuth, sin_azimuth, 0.0])
    up = np.cross(right, forward)
    origin = center + 2 * max(1.0, half_extent) * toward_camera

    offsets = ((np.arange(resolution) + 0.5) / resolution * 2 - 1) * half_extent
    rays = np.empty((resolution, resolution, 6), dtype=np.float32)
    rays[..., :3] = origin + offsets[None, :, None] * right - offsets[:, None, None] * up
    rays[..., 3:] = forward
    return rays


def _raycasting_scene(mesh: TriangleMesh):
    import open3d as o3d

    if len(mesh.triangles) == 0:
        raise ValueError("光线投射和测距要求网格含有三角面。")
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(mesh))
    return scene


def silhouette(mesh: TriangleMesh, rays: NDArray[np.float32]) -> NDArray[np.bool_]:
    """返回每条光线在网格表面至少命中一次的像素掩码。"""
    import open3d as o3d

    rays = np.asarray(rays, dtype=np.float32)
    if rays.ndim != 3 or rays.shape[-1] != 6 or rays.size == 0:
        raise ValueError("正交光线数组须为非空的 H×W×6。")
    hits = _raycasting_scene(mesh).cast_rays(o3d.core.Tensor(rays))["t_hit"]
    return np.isfinite(hits.numpy())


def silhouette_iou(reference: ArrayLike, candidate: ArrayLike) -> float:
    """按前景像素计算交并比。全空并集没有可用的评分。"""
    reference = np.asarray(reference, dtype=bool)
    candidate = np.asarray(candidate, dtype=bool)
    if reference.shape != candidate.shape:
        raise ValueError("参考剪影和候选剪影的像素网格必须相同。")
    union = np.count_nonzero(reference | candidate)
    if union == 0:
        raise ValueError("两张剪影都没有前景像素。")
    return np.count_nonzero(reference & candidate) / union


def sample_surface(mesh: TriangleMesh, sample_count: int, seed: int) -> NDArray[np.float64]:
    """按三角形面积和固定局部随机种子均匀采样网格表面。"""
    if isinstance(sample_count, bool) or not isinstance(sample_count, (int, np.integer)) or sample_count < 1:
        raise ValueError("表面采样点数必须为正整数。")
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    triangles = np.asarray(mesh.triangles, dtype=np.int64)
    if triangles.ndim != 2 or triangles.shape[1] != 3 or len(triangles) == 0:
        raise ValueError("表面采样要求网格含有三角面。")
    corners = vertices[triangles]
    first_edges = corners[:, 1] - corners[:, 0]
    second_edges = corners[:, 2] - corners[:, 0]
    double_area = np.linalg.norm(np.cross(first_edges, second_edges), axis=1)
    total_area = double_area.sum()
    if not np.isfinite(total_area) or total_area <= 0:
        raise ValueError("网格表面积必须为有限正数。")

    rng = np.random.default_rng(seed)
    chosen = rng.choice(len(triangles), size=sample_count, p=double_area / total_area)
    u, v = rng.random((2, sample_count))
    root_u = np.sqrt(u)[:, None]
    mix = v[:, None]
    return corners[chosen, 0] + root_u * (
        (1 - mix) * first_edges[chosen] + mix * second_edges[chosen]
    )


def _mean_distance(mesh: TriangleMesh, points: ArrayLike) -> float:
    import open3d as o3d

    points = np.asarray(points, dtype=np.float32)
    if points.ndim != 2 or points.shape[1] != 3 or len(points) == 0 or not np.isfinite(points).all():
        raise ValueError("测距采样点必须组成非空且有限的 N×3 数组。")
    distances = _raycasting_scene(mesh).compute_distance(o3d.core.Tensor(points)).numpy()
    if not np.isfinite(distances).all():
        raise ValueError("网格表面距离含非有限数值。")
    return float(distances.mean(dtype=np.float64))


def surface_distances(
    reference_mesh: TriangleMesh,
    candidate_mesh: TriangleMesh,
    reference_points: ArrayLike,
    candidate_points: ArrayLike,
) -> tuple[float, float]:
    """返回原网格到候选、候选到原网格的无符号平均表面距离。"""
    return _mean_distance(candidate_mesh, reference_points), _mean_distance(
        reference_mesh, candidate_points
    )
