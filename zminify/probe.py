"""运行阶段 A 并保存单件降面的可复核结果。"""

import csv
import hashlib
import json
from importlib.metadata import version
from math import isfinite
from pathlib import Path
from platform import python_version
from time import perf_counter

import numpy as np

from zminify.mesh import bounds_for, decimate, normalize_mesh, read_triangle_mesh, restore_mesh, write_triangle_mesh
from zminify.scoring import orthographic_rays, sample_surface, silhouette, silhouette_iou, surface_distances


def projection(mesh, rays):
    mask = silhouette(mesh, rays)
    if not mask.any():
        raise ValueError("剪影没有前景像素。")
    if mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any():
        raise ValueError("剪影触及画幅边缘，请在共同相机画幅下重新验证。")
    return mask


def save_overlay(path: Path, part: str, reference_masks: dict, results: list) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import Patch

    colors = {
        "background": (244, 246, 247),
        "overlap": (57, 68, 79),
        "missing": (214, 91, 53),
        "added": (31, 137, 169),
    }
    views = list(reference_masks)
    figure = Figure(figsize=(3.9 * len(views), 3.6 * len(results) + 0.8), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots(len(results), len(views), squeeze=False)
    figure.suptitle(f"{part} | high-poly vs. QEM silhouette", fontsize=17)
    for row, (measurement, masks) in enumerate(results):
        for col, view in enumerate(views):
            reference = reference_masks[view]
            candidate = masks[view]
            rgb = np.empty((*reference.shape, 3), dtype=np.uint8)
            rgb[:] = colors["background"]
            rgb[reference & candidate] = colors["overlap"]
            rgb[reference & ~candidate] = colors["missing"]
            rgb[candidate & ~reference] = colors["added"]
            ax = axes[row, col]
            ax.imshow(rgb, interpolation="nearest")
            ax.set_title(
                f"{measurement['actual_triangles']} triangles · {view.replace('_', ' ')}\n"
                f"IoU {measurement[f'iou_{view}']:.5f} · "
                f"{measurement[f'missing_px_{view}']} missing / {measurement[f'added_px_{view}']} added",
                fontsize=10,
            )
            ax.set_axis_off()
    legend = [
        Patch(color=np.array(colors["overlap"]) / 255, label="Overlap"),
        Patch(color=np.array(colors["missing"]) / 255, label="Missing in low-poly"),
        Patch(color=np.array(colors["added"]) / 255, label="Added by low-poly"),
    ]
    figure.legend(handles=legend, loc="outside lower center", ncols=3, frameon=False)
    figure.savefig(path, dpi=170)


def run_probe(input_path: Path, config: dict, output_dir: Path) -> None:
    settings = config["phase_a"]
    targets = settings.get("target_triangles")
    if (
        not isinstance(targets, list)
        or len(targets) != 2
        or any(type(target) is not int or target <= 0 for target in targets)
        or len(set(targets)) != 2
    ):
        raise ValueError("phase_a.target_triangles 必须是两个不同的正整数。")

    try:
        views = config["views"]["search"]
        resolution = config["views"]["search_resolution"]
        sample_count = config["surface"]["samples_per_mesh"]
        sample_seed = config["surface"]["seed"]
        view_ids = [view["id"] for view in views]
    except (KeyError, TypeError) as error:
        raise ValueError("阶段 A 需要 views.search、views.search_resolution 和 surface 采样设置。") from error
    if len(view_ids) != 3 or any(not isinstance(view_id, str) or not view_id for view_id in view_ids):
        raise ValueError("阶段 A 需要三个带 ID 的固定相机。")
    if len(set(view_ids)) != 3:
        raise ValueError("阶段 A 的相机 ID 必须各不相同。")
    for view in views:
        for angle in ("azimuth_deg", "elevation_deg"):
            value = view.get(angle)
            if type(value) not in (int, float) or not isfinite(value):
                raise ValueError(f"{view['id']} 的相机角度 {angle} 必须是有限数值。")
    if type(sample_seed) is not int or sample_seed < 0:
        raise ValueError("surface.seed 必须是非负整数。")

    started = perf_counter()
    import open3d as o3d

    reference_timings = {"open3d_import_seconds": perf_counter() - started}

    started = perf_counter()
    original = read_triangle_mesh(input_path)
    if max(targets) >= len(original.triangles):
        raise ValueError("两档阶段 A 目标面数必须低于原始网格面数。")
    center, diag = bounds_for([original])
    reference = normalize_mesh(original, center, diag)
    reference_timings["read_and_normalize_seconds"] = perf_counter() - started

    started = perf_counter()
    half_extent = 0.60
    rays = {view["id"]: orthographic_rays(view, resolution, half_extent) for view in views}
    reference_masks = {view: projection(reference, view_rays) for view, view_rays in rays.items()}
    reference_timings["projection_seconds"] = perf_counter() - started

    started = perf_counter()
    reference_samples = sample_surface(reference, sample_count, sample_seed)
    reference_timings["surface_sampling_seconds"] = perf_counter() - started

    output_dir.mkdir(parents=True, exist_ok=False)
    meshes = output_dir / "meshes"
    figures = output_dir / "figures"
    meshes.mkdir()
    figures.mkdir()
    results = []
    for target in targets:
        started = perf_counter()
        low = decimate(reference, target)
        decimation_seconds = perf_counter() - started

        started = perf_counter()
        mesh_path = meshes / f"{settings['part']}_{target}.ply"
        write_triangle_mesh(mesh_path, restore_mesh(low, center, diag))
        exported = read_triangle_mesh(mesh_path)
        actual = len(exported.triangles)
        if actual != len(low.triangles):
            raise ValueError(f"重新读取 {mesh_path.name} 后实际面数发生了变化。")
        candidate = normalize_mesh(exported, center, diag)
        roundtrip_seconds = perf_counter() - started

        started = perf_counter()
        masks = {view: projection(candidate, view_rays) for view, view_rays in rays.items()}
        per_view_iou = {view: silhouette_iou(reference_masks[view], mask) for view, mask in masks.items()}
        projection_seconds = perf_counter() - started

        started = perf_counter()
        candidate_samples = sample_surface(candidate, sample_count, sample_seed)
        forward, reverse = surface_distances(reference, candidate, reference_samples, candidate_samples)
        distance_seconds = perf_counter() - started
        mean_distance = (forward + reverse) / 2
        row = {
            "requested_triangles": target,
            "actual_triangles": actual,
            "mean_iou": sum(per_view_iou.values()) / len(per_view_iou),
            "mean_surface_distance_fraction": mean_distance,
            "mean_surface_distance_world": mean_distance * diag,
            "reference_to_low_fraction": forward,
            "low_to_reference_fraction": reverse,
            "decimation_seconds": decimation_seconds,
            "export_and_readback_seconds": roundtrip_seconds,
            "projection_seconds": projection_seconds,
            "sampling_and_distance_seconds": distance_seconds,
            "mesh_path": mesh_path.relative_to(output_dir).as_posix(),
        }
        for view, mask in masks.items():
            row[f"iou_{view}"] = per_view_iou[view]
            row[f"missing_px_{view}"] = int(np.count_nonzero(reference_masks[view] & ~mask))
            row[f"added_px_{view}"] = int(np.count_nonzero(mask & ~reference_masks[view]))
        results.append((row, masks))

    rows = [row for row, _ in results]
    actual_counts = [row["actual_triangles"] for row in rows]
    if len(set(actual_counts)) != 2 or max(actual_counts) >= len(original.triangles):
        raise ValueError("阶段 A 需要两份实际面数不同且均比原网格更少的结果。")
    with (output_dir / "metrics.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    save_overlay(figures / "silhouette_overlay.png", settings["part"], reference_masks, results)
    manifest = {
        "stage": "A",
        "asset_id": config["asset"].get("id"),
        "part": settings["part"],
        "input_path": config["asset"]["parts"][settings["part"]],
        "input_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
        "input_triangles": len(original.triangles),
        "normalization": {"reference": settings["part"], "center": center.tolist(), "diagonal": diag},
        "camera": {"projection": "orthographic", "resolution": resolution, "half_extent": half_extent, "views": views},
        "surface": {"samples_per_mesh": sample_count, "seed": sample_seed},
        "software": {
            "python": python_version(),
            "open3d": o3d.__version__,
            "numpy": np.__version__,
            "matplotlib": version("matplotlib"),
        },
        "reference_timings": reference_timings,
        "actual_triangles": actual_counts,
        "roundtrip_checked": True,
        "silhouettes_nonempty_and_away_from_border": True,
    }
    for name, payload in (("run_config.json", config), ("run_manifest.json", manifest)):
        (output_dir / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
