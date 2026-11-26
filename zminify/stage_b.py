"""四组四档的真实整椅验收。"""

from __future__ import annotations

import csv
import hashlib
import json
from importlib.metadata import version
from itertools import product
from math import isclose
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from zminify.candidates import GROUPS, prepare_candidates
from zminify.combination import merge_meshes, prepare_scoring, verify_or
from zminify.mesh import bounds_for, normalize_mesh, read_triangle_mesh, restore_mesh, write_triangle_mesh
from zminify.probe import save_overlay
from zminify.search import enumerate_combinations, repair_budget, run_search


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _save_distribution(path: Path, rows: list[dict], uniform: dict, best: dict, budget: int) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import FormatStrFormatter

    feasible = [row for row in rows if row["feasible"]]
    infeasible = [row for row in rows if not row["feasible"]]
    figure = Figure(figsize=(12, 5), layout="constrained", facecolor="white")
    FigureCanvasAgg(figure)
    figure.suptitle("Stage B | all 256 chair allocations", fontsize=16, fontweight="bold")
    counts, scores = figure.subplots(1, 2)
    minimum = min(row["actual_triangles"] for row in rows)
    maximum = max(row["actual_triangles"] for row in rows)
    budget_edge = budget + 0.5
    if minimum < budget_edge < maximum:
        bins = np.concatenate((np.linspace(minimum, budget_edge, 12), np.linspace(budget_edge, maximum, 12)[1:]))
    else:
        bins = np.linspace(minimum, maximum, 23)
    counts.hist(
        [[row["actual_triangles"] for row in batch] for batch in (feasible, infeasible)],
        bins=bins, stacked=True, color=["#307d80", "#cbd2d7"],
        label=[f"Within budget ({len(feasible)})", f"Over budget ({len(infeasible)})"],
    )
    counts.axvline(budget_edge, color="#3f4b58", linestyle="--", linewidth=1.2, label=f"Budget {budget:,}")
    counts.set(xlabel="Actual triangles", ylabel="Combinations", title="Feasibility across the candidate grid")
    counts.legend(loc="upper right", frameon=False)

    points = scores.scatter(
        [row["actual_triangles"] for row in feasible], [row["fitness"] for row in feasible],
        c=[row["mean_iou"] for row in feasible], cmap="viridis", s=19, alpha=0.8,
    )
    for row, color, marker, label in (
        (uniform, "#c65e40", "D", "Uniform QEM"),
        (best, "#1e252d", "*", "Exhaustive best"),
    ):
        scores.scatter(row["actual_triangles"], row["fitness"], s=115, marker=marker,
                       facecolor=color, edgecolors="white", linewidth=0.7, label=label, zorder=4)
    scores.set(xlabel="Actual triangles", ylabel="Composite fitness", title="Feasible solutions")
    scores.yaxis.set_major_formatter(FormatStrFormatter("%.3f"))
    scores.legend(loc="lower right", frameon=False)
    figure.colorbar(points, ax=scores, label="Mean silhouette IoU")
    for axis in (counts, scores):
        axis.spines[["top", "right"]].set_visible(False)
        axis.grid(axis="y", alpha=0.18)
        axis.set_axisbelow(True)
    figure.savefig(path, dpi=160)


def run_stage_b(part_paths: dict[str, Path], config: dict, output_dir: Path) -> None:
    try:
        stage = config["phase_b"]
        search_settings = config["search"]
        factors = stage["candidate_factors"]
        weight = stage["surface_weight"]
        budget = config["triangle_budget"]
        views = config["views"]["search"]
        resolution = config["views"]["search_resolution"]
        surface = config["surface"]
        view_ids = [view["id"] for view in views]
        seeds = search_settings["seeds"]
        unique_budget = stage["unique_evaluation_budget"]
        max_submissions = stage["max_submissions"]
    except (KeyError, TypeError) as error:
        raise ValueError("阶段 B 需要 phase_b、search、views 和 surface 配置。") from error
    if len(view_ids) != 3 or len(set(view_ids)) != 3:
        raise ValueError("阶段 B 需要三个不同 ID 的搜索相机。")
    if not seeds or any(type(seed) is not int or seed < 0 for seed in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("search.seeds 必须包含不同的非负整数。")
    if output_dir.exists():
        raise FileExistsError(f"运行目录已存在 {output_dir}")

    started = perf_counter()
    raw = {part: read_triangle_mesh(path) for part, path in part_paths.items()}
    center, diagonal = bounds_for(raw.values())
    references = {part: normalize_mesh(mesh, center, diagonal) for part, mesh in raw.items()}
    timings = {"read_and_normalize_seconds": perf_counter() - started}
    step = perf_counter()
    ratio, candidates, uniform_genes = prepare_candidates(references, budget, factors)
    timings["candidate_generation_seconds"] = perf_counter() - step
    uniform_level = uniform_genes[0]

    print(f"统一比例 r0 = {ratio:.8f}，以下为各实体的实际三角面数")
    for part, levels in candidates.items():
        print(f"  {part:>15}  原始 {len(raw[part].triangles):5d}  统一 {levels[uniform_level].actual_triangles:3d}"
              f"  最低 {levels[0].actual_triangles:3d}")

    step = perf_counter()
    scorer = prepare_scoring(references, candidates, GROUPS, views, resolution,
                             surface["samples_per_mesh"], surface["seed"], weight)
    timings["score_cache_seconds"] = perf_counter() - step

    def selected(mesh_levels):
        return {
            part: candidates[part][level].mesh
            for members, level in zip(GROUPS.values(), mesh_levels)
            for part in members
        }

    evaluations = {}

    def evaluate_exact(chromosome):
        evaluation = scorer.evaluate(chromosome)
        evaluations[chromosome] = evaluation
        return evaluation.fitness

    step = perf_counter()
    exhaustive = enumerate_combinations(scorer.face_counts, budget, evaluate_exact)
    timings["exhaustive_seconds"] = perf_counter() - step
    feasible = [(genes, faces, fitness) for genes, faces, fitness in exhaustive if fitness is not None]
    if len(exhaustive) != 256 or uniform_genes not in evaluations:
        raise ValueError("阶段 B 应有 256 个原始组合，且统一比例方案须可行。")
    best_genes, _, optimum = min(feasible, key=lambda row: (-row[2], row[1], row[0]))
    exact_rows = []
    for genes, faces, fitness in exhaustive:
        result = evaluations.get(genes)
        repaired = repair_budget(genes, scorer.face_counts, scorer.contributions, budget)
        repaired_faces = sum(counts[level] for counts, level in zip(scorer.face_counts, repaired))
        if repaired_faces > budget or (faces <= budget and repaired != genes):
            raise ValueError(f"预算修复未通过组合 {genes} 的检查。")
        exact_rows.append({
            "chromosome": genes, **dict(zip(GROUPS, genes)), "actual_triangles": faces,
            "feasible": result is not None, "fitness": fitness,
            "mean_iou": result.mean_iou if result else None,
            "part_error_fraction": result.part_error if result else None,
            **{f"iou_{view}": result.view_ious[index] if result else None for index, view in enumerate(view_ids)},
            "repaired_chromosome": repaired, "repaired_actual_triangles": repaired_faces,
        })
    lookup = {row["chromosome"]: row for row in exact_rows}
    uniform, best = lookup[uniform_genes], lookup[best_genes]
    print(f"穷举完成，共 {len(feasible)} 个可行组合，开始核对 256 组剪影")

    step = perf_counter()
    or_rows = []
    for genes, faces, fitness in exhaustive:
        differences = verify_or(scorer, selected(genes).values(), genes)
        or_rows.append({
            "chromosome": genes, "actual_triangles": faces, "feasible": fitness is not None,
            **{f"different_pixels_{view}": value for view, value in zip(view_ids, differences)},
            "total_different_pixels": sum(differences),
        })
    timings["all_or_checks_seconds"] = perf_counter() - step
    or_failed = sum(row["total_different_pixels"] != 0 for row in or_rows)

    step = perf_counter()
    summaries, traces = [], []
    search_runs = {}
    for method in ("ga", "random"):
        for seed in seeds:
            result = run_search(
                method, scorer.face_counts, scorer.contributions, budget, lambda genes: scorer.evaluate(genes).fitness,
                seed=seed, unique_budget=unique_budget, max_submissions=max_submissions,
                **{key: search_settings[key] for key in (
                    "population_size", "tournament_size", "crossover_probability", "mutation_probability", "elite_count"
                )},
            )
            if any(item["total_faces"] > budget for item in result.trace):
                raise ValueError("搜索结果包含未修复的超预算组合。")
            if any(a["best_fitness"] > b["best_fitness"] for a, b in zip(result.trace, result.trace[1:])):
                raise ValueError("历史最优适应度出现下降。")
            if result.best_fitness > optimum + 1e-12:
                raise ValueError("搜索结果超过了穷举上界。")
            summaries.append({
                "method": method, "seed": seed, "submissions": result.submissions,
                "unique_evaluations": result.unique_evaluations, "stop_reason": result.stop_reason,
                "best_chromosome": result.best_chromosome, "best_fitness": result.best_fitness,
                "gap_to_exhaustive": max(0.0, optimum - result.best_fitness),
                "hit_optimum": isclose(result.best_fitness, optimum, rel_tol=0, abs_tol=1e-12),
            })
            traces.extend(result.trace)
            search_runs[method, seed] = result
    timings["all_search_runs_seconds"] = perf_counter() - step
    shared_budget = min(result.unique_evaluations for result in search_runs.values())
    common_rows = []
    for (method, seed), result in search_runs.items():
        point = next(row for row in result.trace if row["unique_evaluations"] == shared_budget)
        common_rows.append({
            "method": method, "seed": seed, "unique_evaluations": shared_budget,
            "submissions_at_shared_budget": point["submission"],
            "best_chromosome": point["best_chromosome"], "best_fitness": point["best_fitness"],
            "gap_to_exhaustive": max(0.0, optimum - point["best_fitness"]),
            "hit_optimum": isclose(point["best_fitness"], optimum, rel_tol=0, abs_tol=1e-12),
        })

    allocations = []
    for group, members, best_level in zip(GROUPS, GROUPS.values(), best_genes):
        for part in members:
            low = candidates[part][0]
            default = candidates[part][uniform_level]
            optimum_part = candidates[part][best_level]
            raw_floor = raw[part].get_min_bound()[2]
            low_floor = low.mesh.get_min_bound()[2] * diagonal + center[2]
            allocations.append({
                "part": part, "group": group, "high_triangles": len(raw[part].triangles),
                "min_requested_triangles": low.requested_triangles, "min_actual_triangles": low.actual_triangles,
                "min_part_error_fraction": scorer.part_errors[part][0],
                "min_part_error_mm": scorer.part_errors[part][0] * diagonal * 1000,
                "min_z_shift_mm": (low_floor - raw_floor) * 1000,
                "min_watertight": low.mesh.is_watertight(), "min_orientable": low.mesh.is_orientable(),
                "uniform_requested_triangles": default.requested_triangles,
                "uniform_actual_triangles": default.actual_triangles, "best_actual_triangles": optimum_part.actual_triangles,
                "best_change_from_uniform": optimum_part.actual_triangles - default.actual_triangles,
            })
    hashes = {part: hashlib.sha256(path.read_bytes()).hexdigest() for part, path in part_paths.items()}
    contacts, level_contacts = [], []
    asset_manifest = next(iter(part_paths.values())).parent / "asset_manifest.json"
    if asset_manifest.is_file():
        declared = json.loads(asset_manifest.read_text(encoding="utf-8"))
        if declared.get("asset_id") == config["asset"]["id"]:
            if any(declared["parts"][part]["sha256"] != digest for part, digest in hashes.items()):
                raise ValueError("阶段 B 输入与资产清单的 SHA-256 不一致。")
            best_levels = {part: level for members, level in zip(GROUPS.values(), best_genes) for part in members}
            for left, right in declared["assembly_contacts"]:
                intersections = {
                    (i, j): candidates[left][i].mesh.is_intersecting(candidates[right][j].mesh)
                    for i, j in product(range(4), repeat=2)
                }
                contacts.append({
                    "first_part": left, "second_part": right,
                    "minimum_intersects": intersections[0, 0],
                    "uniform_intersects": intersections[uniform_level, uniform_level],
                    "best_intersects": intersections[best_levels[left], best_levels[right]],
                })
                level_contacts.extend({
                    "first_part": left, "second_part": right, "first_level": i, "second_level": j, "intersects": hit,
                } for (i, j), hit in intersections.items())

    output_dir.mkdir(parents=True, exist_ok=False)
    meshes, figures = output_dir / "meshes", output_dir / "figures"
    meshes.mkdir()
    figures.mkdir()
    candidate_items = {}
    for part, levels in candidates.items():
        candidate_items[part] = []
        for level, item in enumerate(levels):
            mesh_path = meshes / f"{part}_level{level}.ply"
            write_triangle_mesh(mesh_path, restore_mesh(item.mesh, center, diagonal))
            candidate_items[part].append({
                "level": level, "requested_triangles": item.requested_triangles, "actual_triangles": item.actual_triangles,
                "mesh_path": mesh_path.relative_to(output_dir).as_posix(), "surface_error": scorer.part_errors[part][level],
                "watertight": item.mesh.is_watertight(), "orientable": item.mesh.is_orientable(),
                "is_uniform_baseline_level": level == uniform_level,
            })
    for name, row in (("uniform", uniform), ("exhaustive_best", best)):
        path = meshes / f"{name}.ply"
        write_triangle_mesh(path, restore_mesh(merge_meshes(selected(row["chromosome"]).values()), center, diagonal))
        if len(read_triangle_mesh(path).triangles) != row["actual_triangles"]:
            raise ValueError(f"{name} 的回读面数与候选表不一致。")

    _write_csv(output_dir / "exhaustive.csv", exact_rows)
    _write_csv(output_dir / "or_consistency.csv", or_rows)
    _write_csv(output_dir / "allocations.csv", allocations)
    _write_csv(output_dir / "search_trace.csv", traces)
    _write_csv(output_dir / "search_summary.csv", summaries)
    _write_csv(output_dir / "search_common_prefix.csv", common_rows)
    if contacts:
        _write_csv(output_dir / "assembly_contacts.csv", contacts)
        _write_csv(output_dir / "assembly_level_pairs.csv", level_contacts)
    _write_json(output_dir / "candidates.json", {
        "groups": GROUPS, "multipliers": factors, "calibrated_uniform_ratio": ratio,
        "group_actual_faces": dict(zip(GROUPS, scorer.face_counts)), "part_area_weights": scorer.area_weights,
        "parts": candidate_items, "input_sha256": hashes,
    })
    np.savez_compressed(output_dir / "silhouettes.npz",
                        reference_masks=scorer.reference_masks, candidate_masks=scorer.candidate_masks)
    _save_distribution(figures / "exhaustive_distribution.png", exact_rows, uniform, best, budget)

    reference_masks = dict(zip(view_ids, scorer.reference_masks))
    overlays = []
    for row in (lookup[(0,) * len(GROUPS)], uniform, best):
        masks = dict(zip(view_ids, scorer.merged_mask(row["chromosome"])))
        measurement = dict(row)
        for view, mask in masks.items():
            reference = reference_masks[view]
            measurement[f"missing_px_{view}"] = int(np.count_nonzero(reference & ~mask))
            measurement[f"added_px_{view}"] = int(np.count_nonzero(mask & ~reference))
        overlays.append((measurement, masks))
    save_overlay(figures / "chair_silhouette_overlay.png", "chair", reference_masks, overlays)
    _write_json(output_dir / "run_config.json", config)
    _write_json(output_dir / "run_manifest.json", {
        "stage": "B", "asset_id": config["asset"]["id"], "software": {name: version(name) for name in ("open3d", "numpy", "matplotlib")},
        "normalization": {"reference": "whole_chair", "center": center.tolist(), "diagonal_world": diagonal},
        "surface_error_unit": "fraction_of_original_whole_chair_bounding_box_diagonal",
        "count": {"raw": len(exhaustive), "feasible": len(feasible), "over_budget": len(exhaustive) - len(feasible)},
        "budget_repair_checked_combinations": len(exhaustive),
        "uniform": uniform, "exhaustive_best": best,
        "or_verification": {"combinations": len(or_rows), "views_per_combination": len(view_ids),
                            "mismatched_combinations": or_failed,
                            "total_different_pixels": sum(row["total_different_pixels"] for row in or_rows)},
        "search_common_prefix": {
            "unique_evaluations": shared_budget,
            "mean_best_fitness": {
                method: mean(row["best_fitness"] for row in common_rows if row["method"] == method)
                for method in ("ga", "random")
            },
        },
        "assembly": {"declared_contacts": len(contacts), "level_pairs": len(level_contacts),
                     "intersecting_level_pairs": sum(row["intersects"] for row in level_contacts)},
        "timings": dict(timings, total_seconds=perf_counter() - started),
    })
    if or_failed:
        raise ValueError(f"{or_failed} 组缓存剪影与直接投影不一致，详见 or_consistency.csv。")
