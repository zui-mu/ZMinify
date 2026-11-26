"""先导校准与八实体六档正式实验。"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from importlib.metadata import version
from math import isclose
from pathlib import Path
from platform import python_version
from random import Random
from statistics import mean, stdev
from time import perf_counter

import numpy as np

from zminify.candidates import PartCandidate, prepare_candidates
from zminify.combination import CombinationScorer, merge_meshes, prepare_scoring, verify_or
from zminify.mesh import PART_IDS, bounds_for, normalize_mesh, read_triangle_mesh, restore_mesh, write_triangle_mesh
from zminify.search import run_search


INDIVIDUAL_GROUPS = {part: (part,) for part in PART_IDS}


@dataclass(frozen=True)
class PreparedChair:
    references: dict
    candidates: dict[str, tuple[PartCandidate, ...]]
    uniform: tuple[int, ...]
    uniform_ratio: float
    center: np.ndarray
    diagonal: float
    hashes: dict[str, str]
    scorer: CombinationScorer

    def selected(self, genes: tuple[int, ...]) -> dict:
        return {part: self.candidates[part][level].mesh for part, level in zip(PART_IDS, genes)}


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _locked_protocol_digest(config: dict) -> str:
    stage = config["phase_c"]
    locked = {key: value for key, value in stage["frozen"].items() if key != "protocol_sha256"}
    payload = {
        **{key: config[key] for key in ("asset", "triangle_budget", "candidate_factors", "surface", "views")},
        "search": stage["search"],
        "pilot_seeds": stage["pilot_search_seeds"],
        "formal_seeds": config["search"]["seeds"],
        "frozen": locked,
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _prepare(part_paths: dict[str, Path], config: dict, weight: float) -> PreparedChair:
    factors = config["candidate_factors"]
    if len(factors) != 6:
        raise ValueError("阶段 C 需要每件六个候选档位。")
    raw = {part: read_triangle_mesh(part_paths[part]) for part in PART_IDS}
    center, diagonal = bounds_for(raw.values())
    references = {part: normalize_mesh(mesh, center, diagonal) for part, mesh in raw.items()}
    ratio, candidates, uniform = prepare_candidates(
        references, config["triangle_budget"], factors, groups=INDIVIDUAL_GROUPS,
    )
    views, surface = config["views"], config["surface"]
    scorer = prepare_scoring(references, candidates, INDIVIDUAL_GROUPS, views["search"], views["search_resolution"],
                             surface["samples_per_mesh"], surface["seed"], weight)
    hashes = {part: hashlib.sha256(part_paths[part].read_bytes()).hexdigest() for part in PART_IDS}
    return PreparedChair(references, candidates, uniform, ratio, center, diagonal, hashes, scorer)


def _face_distribution(counts: tuple[tuple[int, ...], ...]) -> Counter:
    """按组卷积面数频次，不渲染也不逐一评分所有染色体。"""
    distribution = Counter({0: 1})
    for levels in counts:
        next_distribution = Counter()
        for subtotal, occurrences in distribution.items():
            for faces in levels:
                next_distribution[subtotal + faces] += occurrences
        distribution = next_distribution
    return distribution


def _random_feasible(counts, budget: int, size: int, seed: int) -> list[tuple[int, ...]]:
    rng = Random(seed)
    seen = set()
    samples = []
    for _ in range(size * 100):
        genes = tuple(rng.randrange(len(levels)) for levels in counts)
        if genes not in seen and sum(levels[level] for levels, level in zip(counts, genes)) <= budget:
            seen.add(genes)
            samples.append(genes)
            if len(samples) == size:
                return samples
    raise ValueError("先导抽样未能收集足够的不同可行组合。")


def _runs(scorer, budget, score, seeds, settings, unique_budget, max_submissions):
    options = {name: settings[name] for name in (
        "population_size", "tournament_size", "crossover_probability", "mutation_probability", "elite_count",
        "repair_policy", "mutation_mode", "transfer_probability",
    )}
    return {
        (method, seed): run_search(
            method, scorer.face_counts, scorer.contributions, budget, score, seed=seed,
            unique_budget=unique_budget, max_submissions=max_submissions, **options,
        )
        for method in ("ga", "random")
        for seed in seeds
    }


def _search_summaries(results) -> list[dict]:
    return [{
        "method": method, "seed": seed, "submissions": result.submissions,
        "unique_evaluations": result.unique_evaluations, "stop_reason": result.stop_reason,
        "best_chromosome": result.best_chromosome, "best_fitness": result.best_fitness,
    } for (method, seed), result in results.items()]


def run_stage_c_pilot(part_paths: dict[str, Path], config: dict, output_dir: Path) -> None:
    stage = config["phase_c"]
    proposed = stage["proposed_surface_weight"]
    chair = _prepare(part_paths, config, proposed)
    scorer, budget = chair.scorer, config["triangle_budget"]
    distribution = _face_distribution(scorer.face_counts)
    feasible_count = sum(count for faces, count in distribution.items() if faces <= budget)
    size = stage["pilot_sample_size"]
    if type(size) is not int or not 2 <= size <= feasible_count:
        raise ValueError("先导抽样数必须在 2 和可行解总数之间。")
    genes_list = _random_feasible(scorer.face_counts, budget, size, stage["pilot_seed"])
    scores = [scorer.evaluate(genes) for genes in genes_list]
    iou_low, iou_high = np.quantile([score.mean_iou for score in scores], (0.1, 0.9))
    error_low, error_high = np.quantile([score.part_error for score in scores], (0.1, 0.9))
    iou_range = float(iou_high - iou_low)
    error_range = float(error_high - error_low)
    if iou_range <= 0 or error_range <= 0:
        raise ValueError("先导样本的 IoU 或表面误差没有可测变化，无法校准权重。")
    spread_ratio = proposed * error_range / iou_range
    weight = proposed if 0.5 <= spread_ratio <= 2 else float(f"{iou_range / error_range:.2g}")

    def calibrated_score(genes):
        entry = scorer.evaluate(genes)
        return entry.mean_iou - weight * entry.part_error

    settings = stage["search"]
    planned = settings["unique_evaluation_budget"]
    cap = settings["max_submissions"]
    pilot_seeds = stage["pilot_search_seeds"]
    if not pilot_seeds or set(pilot_seeds) & set(config["search"]["seeds"]):
        raise ValueError("阶段 C 先导搜索与正式搜索应使用不同的种子。")
    results = _runs(scorer, budget, calibrated_score, pilot_seeds, settings, planned, cap)
    attained = min(result.unique_evaluations for result in results.values())
    frozen = deepcopy(config)
    frozen["phase_c"]["frozen"] = {
        "surface_weight": weight, "unique_evaluation_budget": attained, "max_submissions": cap,
        "input_sha256": chair.hashes, "face_counts": scorer.face_counts,
    }
    frozen["phase_c"]["frozen"]["protocol_sha256"] = _locked_protocol_digest(frozen)
    output_dir.mkdir(parents=True, exist_ok=False)
    _write_json(output_dir / "formal_config.json", frozen)
    _write_json(output_dir / "pilot_manifest.json", {
        "asset_id": config["asset"]["id"], "normalization_diagonal_m": chair.diagonal,
        "uniform_ratio": chair.uniform_ratio, "counts": scorer.face_counts,
        "total_combinations": sum(distribution.values()), "feasible_combinations": feasible_count,
        "feasible_within_20_faces": sum(count for faces, count in distribution.items() if budget - 20 <= faces <= budget),
        "weight_sample_size": size, "weight_sample_seed": stage["pilot_seed"],
        "iou_10th_90th": [float(iou_low), float(iou_high)], "error_10th_90th": [float(error_low), float(error_high)],
        "proposed_weight": proposed, "proposed_penalty_to_iou_spread_ratio": spread_ratio,
        "weight_rule": "Keep proposed lambda for a penalty-to-IoU 10th–90th percentile spread ratio in [0.5, 2]; otherwise match spreads.",
        "surface_weight": weight, "planned_unique_evaluations": planned, "frozen_unique_evaluations": attained,
        "search_seeds": pilot_seeds, "formal_search_seeds": config["search"]["seeds"], "submissions_cap": cap,
        "protocol_sha256": frozen["phase_c"]["frozen"]["protocol_sha256"],
    })
    _write_csv(output_dir / "pilot_samples.csv", [{
        "chromosome": genes, "mean_iou": score.mean_iou, "part_error_fraction": score.part_error,
        "fitness": score.mean_iou - weight * score.part_error,
    } for genes, score in zip(genes_list, scores)])
    _write_csv(output_dir / "pilot_search_summary.csv", _search_summaries(results))
    _write_csv(output_dir / "face_distribution.csv", [
        {"actual_triangles": faces, "combinations": distribution[faces], "within_budget": faces <= budget}
        for faces in sorted(distribution)
    ])
    print(f"阶段 C 先导，冻结 λ={weight:g}，每种子评估预算 {attained}，可行组合 {feasible_count:,}")


def _common_results(results):
    common = min(result.unique_evaluations for result in results.values())
    reached = {
        key: [row for row in result.trace if not row["cache_hit"]][:common]
        for key, result in results.items()
    }
    curves, terminals = [], {}
    for method in ("ga", "random"):
        per_seed = [rows for (name, _), rows in reached.items() if name == method]
        for index, point in enumerate(zip(*per_seed), start=1):
            values = [entry["best_fitness"] for entry in point]
            curves.append({
                "method": method, "unique_evaluations": index, "mean_best_fitness": mean(values),
                "sd_best_fitness": stdev(values) if len(values) > 1 else 0.0,
            })
        terminals[method] = [(seed, rows[-1]) for (name, seed), rows in reached.items() if name == method]
    return common, curves, terminals


def run_stage_c(part_paths: dict[str, Path], config: dict, output_dir: Path) -> None:
    stage = config["phase_c"]
    locked = stage["frozen"]
    if locked.get("protocol_sha256") != _locked_protocol_digest(config):
        raise ValueError("阶段 C 正式配置与先导冻结协议不一致。")
    seeds = config["search"]["seeds"]
    if not seeds or any(type(seed) is not int or seed < 0 for seed in seeds) or len(set(seeds)) != len(seeds):
        raise ValueError("search.seeds 必须包含不同的非负整数。")
    if set(seeds) & set(stage["pilot_search_seeds"]):
        raise ValueError("阶段 C 先导搜索与正式搜索应使用不同的种子。")

    from zminify.stage_c_figures import save_stage_c_figures
    from zminify.stage_c_geometry import evaluate_meshes, make_whole_qem

    start = perf_counter()
    chair = _prepare(part_paths, config, locked["surface_weight"])
    scorer, budget = chair.scorer, config["triangle_budget"]
    if chair.hashes != locked["input_sha256"] or scorer.face_counts != tuple(map(tuple, locked["face_counts"])):
        raise ValueError("正式候选或输入文件与先导冻结配置不一致。")
    prepare_seconds = perf_counter() - start
    start_search = perf_counter()
    results = _runs(scorer, budget, lambda genes: scorer.evaluate(genes).fitness, seeds,
                    stage["search"], locked["unique_evaluation_budget"], locked["max_submissions"])
    search_seconds = perf_counter() - start_search
    for result in results.values():
        if any(row["total_faces"] > budget for row in result.trace):
            raise ValueError("正式搜索记录包含超预算的有效候选。")
        if any(a["best_fitness"] > b["best_fitness"] for a, b in zip(result.trace, result.trace[1:])):
            raise ValueError("正式搜索的历史最优值不得下降。")
    common, curves, terminals = _common_results(results)
    genes_by_method = {"uniform_qem": chair.uniform}
    representative_seeds = {"uniform_qem": None, "whole_qem": None}
    for method, endings in terminals.items():
        seed, picked = min(endings, key=lambda pair: (-pair[1]["best_fitness"], pair[0]))
        genes_by_method[method] = picked["best_chromosome"]
        representative_seeds[method] = seed
    named_meshes = {method: merge_meshes(chair.selected(genes).values()) for method, genes in genes_by_method.items()}
    named_meshes["whole_qem"] = make_whole_qem(merge_meshes(chair.references.values()), budget)
    contacts = []
    asset_manifest = next(iter(part_paths.values())).parent / "asset_manifest.json"
    if asset_manifest.is_file():
        asset = json.loads(asset_manifest.read_text(encoding="utf-8"))
        if asset.get("asset_id") == config["asset"]["id"]:
            for method, genes in genes_by_method.items():
                parts = chair.selected(genes)
                contacts.extend({"method": method, "first_part": left, "second_part": right,
                                 "intersects": parts[left].is_intersecting(parts[right])}
                                for left, right in asset["assembly_contacts"])

    output_dir.mkdir(parents=True, exist_ok=False)
    meshes_dir, figures_dir = output_dir / "meshes", output_dir / "figures"
    meshes_dir.mkdir()
    figures_dir.mkdir()
    for method, mesh in named_meshes.items():
        path = meshes_dir / f"{method}.ply"
        write_triangle_mesh(path, restore_mesh(mesh, chair.center, chair.diagonal))
        exported = read_triangle_mesh(path)
        if len(exported.triangles) != len(mesh.triangles) or len(exported.triangles) > budget:
            raise ValueError(f"{method} 的回读面数与预算记录不符。")
        named_meshes[method] = normalize_mesh(exported, chair.center, chair.diagonal)

    checks = list(genes_by_method.values())
    for genes in _random_feasible(scorer.face_counts, budget, 5, 2029):
        if genes not in checks:
            checks.append(genes)
    or_rows = []
    for genes in dict.fromkeys(checks):
        differences = verify_or(scorer, chair.selected(genes).values(), genes)
        or_rows.append({
            "chromosome": genes,
            **{f"different_pixels_{view['id']}": count for view, count in zip(config["views"]["search"], differences)},
            "total_different_pixels": sum(differences),
        })
    _write_csv(output_dir / "or_consistency.csv", or_rows)
    if any(row["total_different_pixels"] for row in or_rows):
        raise ValueError("阶段 C 部件组合投影与缓存不一致。")

    metrics = evaluate_meshes(chair.references, named_meshes, config["views"], config["surface"])
    for row in metrics:
        method = row["method"]
        genes = genes_by_method.get(method)
        score = scorer.evaluate(genes) if genes is not None else None
        if score is not None:
            resolution = config["views"]["search_resolution"]
            for view, iou in zip(config["views"]["search"], score.view_ious):
                if not isclose(row[f"iou_{view['id']}_{resolution}"], iou, abs_tol=1e-15, rel_tol=0):
                    raise ValueError(f"{method} 导出后在 {view['id']} 的 IoU 与缓存评分不一致。")
        row["representative_seed"] = representative_seeds[method]
        row["search_fitness"] = score.fitness if score is not None else None
        row["surface_error_mm"] = row["surface_error_fraction"] * chair.diagonal * 1000
        row["surface_error_arms_to_mesh_mm"] = row["surface_error_arms_to_mesh_fraction"] * chair.diagonal * 1000
    _write_csv(output_dir / "metrics.csv", metrics)
    _write_csv(output_dir / "search_trace.csv", [row for result in results.values() for row in result.trace])
    _write_csv(output_dir / "search_summary.csv", _search_summaries(results))
    _write_csv(output_dir / "search_efficiency.csv", curves)
    _write_csv(output_dir / "search_common_prefix.csv", [{
        "method": method, "seed": seed, "unique_evaluations": common,
        "submissions": row["submission"], "chromosome": row["best_chromosome"],
        "best_fitness": row["best_fitness"],
    } for method, endings in terminals.items() for seed, row in endings])
    _write_csv(output_dir / "allocations.csv", [{
        "part": part, "high_triangles": len(chair.references[part].triangles),
        **{f"{method}_triangles": chair.candidates[part][genes[index]].actual_triangles
           for method, genes in genes_by_method.items()},
    } for index, part in enumerate(PART_IDS)])
    if contacts:
        _write_csv(output_dir / "assembly_contacts.csv", contacts)
    candidate_dir = meshes_dir / "candidates"
    candidate_dir.mkdir()
    candidate_entries = {}
    for index, part in enumerate(PART_IDS):
        candidate_entries[part] = []
        for level, item in enumerate(chair.candidates[part]):
            path = candidate_dir / f"{part}_level{level}.ply"
            write_triangle_mesh(path, restore_mesh(item.mesh, chair.center, chair.diagonal))
            candidate_entries[part].append({
                "level": level, "requested_triangles": item.requested_triangles,
                "actual_triangles": item.actual_triangles, "mesh_path": path.relative_to(output_dir).as_posix(),
                "surface_error_fraction": scorer.part_errors[part][level],
                "is_uniform_baseline_level": level == chair.uniform[index],
            })
    _write_json(output_dir / "candidates.json", {
        "groups": INDIVIDUAL_GROUPS, "uniform_ratio": chair.uniform_ratio, "input_sha256": chair.hashes,
        "part_area_weights": scorer.area_weights, "parts": candidate_entries,
    })
    np.savez_compressed(output_dir / "silhouettes.npz",
                        reference_masks=scorer.reference_masks, candidate_masks=scorer.candidate_masks)
    save_stage_c_figures(figures_dir, curves, scorer.evaluate(chair.uniform).fitness,
                         chair.references, named_meshes, config["views"])
    _write_json(output_dir / "run_config.json", config)
    _write_json(output_dir / "run_manifest.json", {
        "stage": "C", "asset_id": config["asset"]["id"], "input_sha256": chair.hashes,
        "normalization": {"reference": "whole_chair", "center": chair.center.tolist(), "diagonal_m": chair.diagonal},
        "uniform_ratio": chair.uniform_ratio, "shared_unique_evaluation_budget": common,
        "representative_seeds": representative_seeds, "chromosomes": genes_by_method,
        "holdout_used_for_search": False, "or_checks": len(or_rows),
        "protocol_sha256": locked["protocol_sha256"],
        "prepare_seconds": prepare_seconds, "search_seconds": search_seconds,
        "software": {"python": python_version(), **{name: version(name) for name in ("open3d", "numpy", "matplotlib")}},
    })
    print(f"阶段 C 正式实验完成，各种子共同评估窗口 {common}，复核了 {len(or_rows)} 个组合")
