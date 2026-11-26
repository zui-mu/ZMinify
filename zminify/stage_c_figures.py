"""阶段 C 的搜索效率、整椅剪影和同视角扶手线框。"""

from pathlib import Path

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from zminify.combination import merge_meshes
from zminify.scoring import orthographic_rays, silhouette, silhouette_iou


_METHODS = {
    "uniform_qem": "Uniform QEM",
    "ga": "Genetic algorithm",
    "random": "Random search",
    "whole_qem": "Whole-mesh QEM",
}
_FRAME = 0.60


def _search_figure(path, rows, uniform_score):
    figure = Figure(figsize=(9.6, 5.4), layout="constrained")
    FigureCanvasAgg(figure)
    axis = figure.subplots()
    for method, color, line_style in (("ga", "#176a73", "-"), ("random", "#bd593c", "--")):
        data = sorted(
            (row for row in rows if row["method"] == method),
            key=lambda row: row["unique_evaluations"],
        )
        x = np.array([row["unique_evaluations"] for row in data])
        mean = np.array([row["mean_best_fitness"] for row in data])
        sd = np.array([row["sd_best_fitness"] for row in data])
        axis.plot(x, mean, color=color, linestyle=line_style, linewidth=2.1, label=_METHODS[method])
        axis.fill_between(x, mean - sd, mean + sd, color=color, alpha=0.15, linewidth=0)
    axis.axhline(uniform_score, linestyle=":", color="#5c6370", linewidth=1.3, label=_METHODS["uniform_qem"])
    axis.set_title("Stage C | search efficiency", loc="left", fontweight="bold", fontsize=17, pad=13)
    axis.set_xlabel("Different feasible allocations evaluated")
    axis.set_ylabel("Best composite fitness so far")
    axis.ticklabel_format(axis="y", useOffset=False, style="plain")
    axis.grid(axis="y", color="#e0e5e6", linewidth=0.8)
    axis.spines[["top", "right"]].set_visible(False)
    axis.legend(loc="lower right", frameon=False, title="Seed mean ± 1 SD")
    figure.savefig(path, dpi=165)


def _silhouette_figure(path, refs, meshes, views, resolution):
    colors = {
        "background": (244, 246, 247),
        "overlap": (57, 68, 79),
        "missing": (214, 91, 53),
        "added": (31, 137, 169),
    }
    rays = [orthographic_rays(view, resolution, _FRAME) for view in views]
    reference = merge_meshes(refs.values())
    ref_masks = [silhouette(reference, ray) for ray in rays]
    figure = Figure(figsize=(3.8 * len(views), 2.8 * len(meshes) + 0.7), layout="constrained")
    FigureCanvasAgg(figure)
    figure.suptitle("Stage C | whole-chair silhouette differences", fontsize=17, fontweight="bold")
    axes = figure.subplots(len(meshes), len(views), squeeze=False)
    for row, (method, mesh) in enumerate(meshes.items()):
        for col, (view, ray, ref) in enumerate(zip(views, rays, ref_masks)):
            low = silhouette(mesh, ray)
            rgb = np.empty((*ref.shape, 3), dtype=np.uint8)
            rgb[:] = colors["background"]
            rgb[ref & low] = colors["overlap"]
            rgb[ref & ~low] = colors["missing"]
            rgb[low & ~ref] = colors["added"]
            axis = axes[row, col]
            axis.imshow(rgb, interpolation="nearest")
            caption = f"{_METHODS[method]} · {len(mesh.triangles):,} triangles · IoU {silhouette_iou(ref, low):.6f}"
            if row == 0:
                caption = f"{view['id'].replace('_', ' ').title()}\n{caption}"
            axis.set_title(caption, fontsize=10)
            axis.set_axis_off()
    legend = [
        Patch(color=np.array(colors[key]) / 255, label=caption)
        for key, caption in (("overlap", "Overlap"), ("missing", "Missing in low-poly"), ("added", "Added by low-poly"))
    ]
    figure.legend(handles=legend, loc="outside lower center", ncols=3, frameon=False)
    figure.savefig(path, dpi=165)


def _visible_edges(mesh, basis, camera, forward, bottom, top):
    import open3d as o3d

    vertices = np.asarray(mesh.vertices)
    triangles = np.asarray(mesh.triangles)
    edges = np.concatenate((triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]))
    edges = np.unique(np.sort(edges, axis=1), axis=0)
    edges_3d = vertices[edges]
    edges_2d = edges_3d @ basis
    in_crop = ((edges_2d.max(axis=1) >= bottom) & (edges_2d.min(axis=1) <= top)).all(axis=1)
    edges_3d, edges_2d = edges_3d[in_crop], edges_2d[in_crop]
    if not len(edges_3d):
        return edges_2d, edges_2d

    subdivisions = 6
    t = np.linspace(0, 1, subdivisions + 1)
    edge_path = (1 - t[None, :, None]) * edges_3d[:, :1] + t[None, :, None] * edges_3d[:, 1:]
    midpoints = (edge_path[:, 1:] + edge_path[:, :-1]) / 2
    samples = midpoints.reshape(-1, 3)
    origins = camera + (samples @ basis) @ basis.T
    query = np.column_stack((origins, np.broadcast_to(forward, origins.shape))).astype(np.float32)
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(mesh))
    hits = scene.cast_rays(o3d.core.Tensor(query))["t_hit"].numpy()
    depth = (samples - origins) @ forward
    visible = (hits >= depth - 1e-4).reshape(-1, subdivisions)
    projected_path = edge_path @ basis
    segments = np.stack((projected_path[:, :-1], projected_path[:, 1:]), axis=2)
    return edges_2d, segments[visible]


def _arm_figure(path, right_arm, meshes, views, resolution):
    front_oblique = next((view for view in views if view["id"] == "front_oblique"), views[-1])
    view = {**front_oblique, "azimuth_deg": abs(front_oblique["azimuth_deg"])}
    corners = orthographic_rays(view, 2, _FRAME)
    camera = corners[..., :3].mean(axis=(0, 1))
    right = corners[0, 1, :3] - corners[0, 0, :3]
    up = corners[0, 0, :3] - corners[1, 0, :3]
    basis = np.column_stack((right / np.linalg.norm(right), up / np.linalg.norm(up)))
    forward = corners[0, 0, 3:]
    arm_vertices = np.asarray(right_arm.vertices) @ basis
    margin = 0.024
    bottom = arm_vertices.min(axis=0) - margin
    top = arm_vertices.max(axis=0) + margin
    ray_grid = orthographic_rays(view, resolution, _FRAME)
    arm_outline = silhouette(right_arm, ray_grid)
    distance = ((np.arange(resolution) + 0.5) / resolution * 2 - 1) * _FRAME

    figure = Figure(figsize=(11.2, 8.5), layout="constrained")
    FigureCanvasAgg(figure)
    figure.suptitle(
        "Stage C | right-arm wireframe detail\n"
        f"Same crop and camera · azimuth {view['azimuth_deg']:g}° · elevation {view['elevation_deg']:g}°",
        fontsize=15,
    )
    axes = figure.subplots(2, 2, squeeze=False)
    for axis, (method, mesh) in zip(axes.flat, meshes.items()):
        edges, visible_edges = _visible_edges(mesh, basis, camera, forward, bottom, top)
        axis.add_collection(LineCollection(edges, linewidths=0.34, colors="#344955", alpha=0.15))
        axis.add_collection(LineCollection(visible_edges, linewidths=0.55, colors="#273e4d", alpha=0.76))
        axis.contour(distance, distance[::-1], arm_outline, levels=[0.5], colors=["#ca6b33"], linewidths=0.85)
        axis.set(xlim=(bottom[0], top[0]), ylim=(bottom[1], top[1]), aspect="equal")
        axis.set_title(f"{_METHODS[method]} · {len(mesh.triangles):,} triangles", fontsize=11, loc="left")
        axis.set_axis_off()
    figure.legend(
        handles=[
            Line2D([], [], color="#273e4d", label="Visible candidate edges", linewidth=1.6),
            Line2D([], [], color="#344955", alpha=0.23, label="Other edges in crop", linewidth=1.6),
            Line2D([], [], color="#ca6b33", label="Original right-arm outline", linewidth=1.6),
        ],
        loc="outside lower center", ncols=3, frameon=False,
    )
    figure.savefig(path, dpi=170)


def save_stage_c_figures(
    figures_dir: Path, curve_rows: list[dict], uniform_score: float,
    refs: dict, named_meshes: dict, views_config: dict,
) -> None:
    """按固定相机和实际面数生成三份阶段 C 结果图。"""
    views = views_config["search"]
    resolution = views_config["search_resolution"]
    meshes = {method: named_meshes[method] for method in _METHODS}
    figures_dir.mkdir(parents=True, exist_ok=True)
    _search_figure(figures_dir / "search_efficiency.png", curve_rows, uniform_score)
    _silhouette_figure(figures_dir / "chair_silhouette_overlay.png", refs, meshes, views, resolution)
    _arm_figure(figures_dir / "arm_wireframe.png", refs["arm_right"], meshes, views, views_config["review_resolution"])
