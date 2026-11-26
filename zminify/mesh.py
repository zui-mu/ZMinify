"""分件读取、坐标变换、QEM 降面和网格导出。"""

from __future__ import annotations

from collections.abc import Iterable
from math import hypot, isfinite
from numbers import Integral
from pathlib import Path
from typing import TYPE_CHECKING


if TYPE_CHECKING:
    import numpy as np
    from open3d.geometry import TriangleMesh

PART_IDS = (
    "back",
    "seat",
    "arm_left",
    "arm_right",
    "leg_front_left",
    "leg_front_right",
    "leg_rear_left",
    "leg_rear_right",
)


def _vertex_positions(mesh: TriangleMesh) -> np.ndarray:
    import numpy as np

    vertices = np.asarray(mesh.vertices)
    if len(vertices) == 0 or not np.isfinite(vertices).all():
        raise ValueError("网格必须包含有限坐标的顶点。")
    return vertices


def _validate_mesh(mesh: TriangleMesh) -> None:
    import numpy as np

    vertices = _vertex_positions(mesh)
    faces = np.asarray(mesh.triangles)
    if len(faces) == 0:
        raise ValueError("网格必须包含三角面。")
    if (faces < 0).any() or (faces >= len(vertices)).any():
        raise ValueError("网格包含无效的三角面索引。")

    origins = vertices[faces[:, 0]]
    area_vectors = np.cross(vertices[faces[:, 1]] - origins, vertices[faces[:, 2]] - origins)
    if not np.isfinite(area_vectors).all() or not np.any(area_vectors, axis=1).all():
        raise ValueError("网格包含退化或面积不可计算的三角面。")


def read_triangle_mesh(path: Path) -> TriangleMesh:
    """读取并验证网格，保留顶点和三角面。"""
    import open3d as o3d

    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    mesh = o3d.io.read_triangle_mesh(str(path))
    try:
        _validate_mesh(mesh)
    except ValueError as error:
        raise ValueError(f"{path.name}：{error}") from error
    return mesh


def bounds_for(meshes: Iterable[TriangleMesh]) -> tuple[np.ndarray, float]:
    """计算一个或多个网格共用的包围盒中心和对角线长度。"""
    import numpy as np

    lower = np.full(3, np.inf)
    upper = np.full(3, -np.inf)
    for mesh in meshes:
        vertices = _vertex_positions(mesh)
        lower = np.minimum(lower, vertices.min(axis=0))
        upper = np.maximum(upper, vertices.max(axis=0))

    extent = upper - lower
    diag = hypot(*extent)
    if not isfinite(diag) or diag <= 0:
        raise ValueError("网格集合的包围盒对角线必须是有限正数。")
    return lower + 0.5 * extent, diag


def _transform_parameters(center, diag: float) -> tuple[np.ndarray, float]:
    import numpy as np

    center = np.asarray(center, dtype=np.float64)
    if center.shape != (3,) or not np.isfinite(center).all():
        raise ValueError("归一化中心必须包含三个有限坐标。")
    diag = float(diag)
    if not isfinite(diag) or diag <= 0:
        raise ValueError("归一化对角线长度必须是有限正数。")
    return center, diag


def _copy_with_positions(mesh: TriangleMesh, vertices: np.ndarray) -> TriangleMesh:
    import numpy as np
    import open3d as o3d

    if not np.isfinite(vertices).all():
        raise ValueError("坐标变换产生了非有限顶点坐标。")
    result = o3d.geometry.TriangleMesh(mesh)
    result.vertices = o3d.utility.Vector3dVector(vertices)
    return result


def normalize_mesh(mesh: TriangleMesh, center, diag: float) -> TriangleMesh:
    """按调用方提供的中心和对角线归一化，返回独立网格。"""
    center, diag = _transform_parameters(center, diag)
    vertices = (_vertex_positions(mesh) - center) / diag
    return _copy_with_positions(mesh, vertices)


def restore_mesh(mesh: TriangleMesh, center, diag: float) -> TriangleMesh:
    """用相同的中心和对角线还原世界坐标，返回独立网格。"""
    center, diag = _transform_parameters(center, diag)
    vertices = _vertex_positions(mesh) * diag + center
    return _copy_with_positions(mesh, vertices)


def decimate(mesh: TriangleMesh, target_triangles: int) -> TriangleMesh:
    """从输入网格生成 QEM 低模，返回网格用于读取实际面数。"""
    if isinstance(target_triangles, bool) or not isinstance(target_triangles, Integral):
        raise ValueError("目标三角面数必须是正整数。")
    if target_triangles <= 0:
        raise ValueError("目标三角面数必须是正整数。")

    _validate_mesh(mesh)
    result = mesh.simplify_quadric_decimation(int(target_triangles))
    _validate_mesh(result)
    return result


def write_triangle_mesh(path: Path, mesh: TriangleMesh) -> None:
    """将有效三角网格写入 PLY，写入失败时抛出异常。"""
    import open3d as o3d

    path = Path(path)
    if path.suffix.lower() != ".ply":
        raise ValueError("网格输出路径必须使用 .ply 扩展名。")
    _validate_mesh(mesh)
    if not o3d.io.write_triangle_mesh(str(path), mesh):
        raise OSError(f"无法写入网格 {path}")
