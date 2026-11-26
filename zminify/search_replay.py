"""用阶段 B 保存的评分比较原始和增强搜索算子。"""

from __future__ import annotations

import csv
import json
from ast import literal_eval
from hashlib import sha256
from math import isclose
from pathlib import Path
from statistics import mean

from zminify.search import SearchResult, repair_budget, run_search


SEARCH_KNOBS = (
    "population_size", "tournament_size", "crossover_probability", "mutation_probability", "elite_count",
)
ENHANCED_DEFAULTS = {
    "population_size": 24,
    "tournament_size": 2,
    "crossover_probability": 0.8,
    "mutation_probability": 0.15,
    "elite_count": 1,
    "repair_policy": "error_per_face",
    "mutation_mode": "independent",
    "transfer_probability": 0.5,
}


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _audit_original(saved: list[dict], replayed: list[dict], filename: str) -> None:
    for index, (expected, actual) in enumerate(zip(saved, replayed, strict=True), start=2):
        compared = {
            field: "" if actual[field] is None else str(actual[field])
            for field in expected
        }
        if expected != compared:
            raise ValueError(f"原始搜索与回放在 {filename} 的第 {index} 行不一致。")


def _optimum_reached(fitness: float, optimum: float) -> bool:
    return isclose(fitness, optimum, rel_tol=0, abs_tol=1e-12)


def _compare_prefixes(runs: dict, optimum: float) -> tuple[list[dict], dict]:
    comparisons = {
        "original_methods": [key for key in runs if key[0] == "original"],
        "enhanced_methods": [key for key in runs if key[0] == "enhanced"],
        "all_profiles": list(runs),
    }
    rows = []
    statistics = {}
    for comparison, keys in comparisons.items():
        budget = min(runs[key].unique_evaluations for key in keys)
        scores = {}
        for profile, method, seed in keys:
            run = runs[profile, method, seed]
            point = next(row for row in run.trace if row["unique_evaluations"] == budget)
            fitness = point["best_fitness"]
            scores.setdefault(f"{profile}_{method}", []).append(fitness)
            rows.append({
                "comparison": comparison, "profile": profile, "method": method, "seed": seed,
                "unique_evaluations": budget, "submissions_at_prefix": point["submission"],
                "best_chromosome": point["best_chromosome"], "best_fitness": fitness,
                "gap_to_exhaustive": max(0.0, optimum - fitness),
                "hit_optimum": _optimum_reached(fitness, optimum),
            })
        statistics[comparison] = {
            "unique_evaluations": budget,
            "methods": {
                profile_method: {
                    "mean_best_fitness": mean(values),
                    "optimum_hits": sum(_optimum_reached(value, optimum) for value in values),
                    "runs": len(values),
                }
                for profile_method, values in scores.items()
            },
        }
    return rows, statistics


def _transition_diagnostics(
    groups: dict, counts: tuple, contributions: tuple, budget: int, new_policy: str,
    by_genes: dict, uniform: tuple, optimum: tuple,
) -> tuple[list[dict], dict]:
    # Reproduce the observed two-locus move using the original Stage-B grid.
    back_index, arms_index = (list(groups).index(name) for name in ("back", "arms"))
    upgrade = list(uniform)
    upgrade[back_index] += 1
    downgrade = list(uniform)
    downgrade[arms_index] -= 1
    proposed = tuple(upgrade)
    proposed_faces = int(by_genes[proposed]["actual_triangles"])
    excess = proposed_faces - budget
    old_result = repair_budget(proposed, counts, contributions, budget)
    new_result = repair_budget(proposed, counts, contributions, budget, repair_policy=new_policy)
    steps = []
    for index, (group, level) in enumerate(zip(groups, proposed)):
        if level == 0:
            continue
        saved = counts[index][level] - counts[index][level - 1]
        increase = contributions[index][level - 1] - contributions[index][level]
        steps.append({
            "group": group, "from_level": level, "to_level": level - 1,
            "faces_saved": saved, "weighted_error_increase": increase,
            "weighted_error_added_per_face": increase / saved,
            "covers_overage": saved >= excess,
        })

    def observed(genes: tuple) -> dict:
        row = by_genes[genes]
        return {"chromosome": genes, "actual_triangles": int(row["actual_triangles"]),
                "fitness": float(row["fitness"]) if row["fitness"] else None}

    return steps, {
        "uniform": observed(uniform), "back_upgrade_proposal": observed(proposed), "overage": excess,
        "arms_first_intermediate": observed(tuple(downgrade)), "original_repair": observed(old_result),
        "enhanced_repair": observed(new_result), "exhaustive_best": observed(optimum),
    }


def run_search_replay(baseline_dir: Path, config: dict, output_dir: Path) -> None:
    """从保留的穷举查表回放四种搜索，隔离算子行为与几何评分耗时。"""
    if output_dir.resolve().is_relative_to(baseline_dir.resolve()):
        raise ValueError("搜索回放的输出目录必须与原始阶段 B 分开。")
    if output_dir.exists():
        raise FileExistsError(f"运行目录已存在 {output_dir}")

    def read_json(filename: str) -> dict:
        return json.loads((baseline_dir / filename).read_text(encoding="utf-8"))

    baseline_config = read_json("run_config.json")
    baseline = read_json("run_manifest.json")
    candidates = read_json("candidates.json")
    original_settings = baseline_config["search"]
    phase_b = baseline_config["phase_b"]
    budget = baseline_config["triangle_budget"]
    seeds = original_settings["seeds"]
    original = {name: original_settings[name] for name in SEARCH_KNOBS}
    settings = config.get("phase_c", {}).get("search", {})
    enhanced = {name: settings.get(name, default) for name, default in ENHANCED_DEFAULTS.items()}

    groups = candidates["groups"]
    counts = tuple(tuple(candidates["group_actual_faces"][group]) for group in groups)
    weights = candidates["part_area_weights"]
    parts = candidates["parts"]
    contributions = tuple(
        tuple(sum(weights[part] * parts[part][level]["surface_error"] for part in members)
              for level in range(len(counts[index])))
        for index, members in enumerate(groups.values())
    )
    by_genes = {
        literal_eval(row["chromosome"]): row
        for row in _read_csv(baseline_dir / "exhaustive.csv")
    }
    fitness = {genes: float(row["fitness"]) for genes, row in by_genes.items() if row["fitness"]}
    optimum = baseline["exhaustive_best"]["fitness"]
    if len(by_genes) != 256 or len(fitness) != baseline["count"]["feasible"] or max(fitness.values()) != optimum:
        raise ValueError("阶段 B 穷举表与原始清单不一致。")

    def replay(method: str, seed: int, parameters: dict) -> SearchResult:
        return run_search(
            method, counts, contributions, budget, fitness.__getitem__,
            seed=seed, unique_budget=phase_b["unique_evaluation_budget"],
            max_submissions=phase_b["max_submissions"], **parameters,
        )

    summaries, trace = [], []
    runs: dict[tuple[str, str, int], SearchResult] = {}
    for profile, parameters in (("original", original), ("enhanced", enhanced)):
        for method in ("ga", "random"):
            for seed in seeds:
                run = replay(method, seed, parameters)
                runs[profile, method, seed] = run
                trace.extend({"profile": profile, **row} for row in run.trace)
                summaries.append({
                    "profile": profile, "method": method, "seed": seed,
                    "submissions": run.submissions, "unique_evaluations": run.unique_evaluations,
                    "stop_reason": run.stop_reason, "best_chromosome": run.best_chromosome,
                    "best_fitness": run.best_fitness,
                    "gap_to_exhaustive": max(0.0, optimum - run.best_fitness),
                    "hit_optimum": _optimum_reached(run.best_fitness, optimum),
                    "duplicate_submissions": run.submissions - run.unique_evaluations,
                    "duplicate_rate": (run.submissions - run.unique_evaluations) / run.submissions,
                    "repaired_submissions": sum(row["repaired"] for row in run.trace),
                    "repaired_cache_hits": sum(row["repaired"] and row["cache_hit"] for row in run.trace),
                    "last_new_generation": max(row["generation"] for row in run.trace if not row["cache_hit"])
                    if method == "ga" else None,
                    "final_generation": run.trace[-1]["generation"],
                })

    for filename, rows in (("search_summary.csv", summaries), ("search_trace.csv", trace)):
        originals = [row for row in rows if row["profile"] == "original"]
        _audit_original(_read_csv(baseline_dir / filename), originals, filename)
    prefixes, comparisons = _compare_prefixes(runs, optimum)
    steps, diagnosis = _transition_diagnostics(
        groups, counts, contributions, budget, enhanced["repair_policy"], by_genes,
        tuple(baseline["uniform"]["chromosome"]), tuple(baseline["exhaustive_best"]["chromosome"]),
    )
    ablation, preimages = [], []
    for policy in ("original", "error_per_face"):
        for profile, parameters in (("original", original), ("enhanced", enhanced)):
            for seed in seeds:
                if policy == parameters.get("repair_policy", "original"):
                    run = runs[profile, "ga", seed]
                else:
                    run = replay("ga", seed, {**parameters, "repair_policy": policy})
                ablation.append({
                    "operator_profile": profile, "repair_policy": policy, "seed": seed,
                    "submissions": run.submissions, "unique_evaluations": run.unique_evaluations,
                    "stop_reason": run.stop_reason, "best_chromosome": run.best_chromosome,
                    "best_fitness": run.best_fitness, "hit_optimum": _optimum_reached(run.best_fitness, optimum),
                    "duplicate_rate": (run.submissions - run.unique_evaluations) / run.submissions,
                })
        target = tuple(baseline["exhaustive_best"]["chromosome"])
        sources = [genes for genes in by_genes
                   if repair_budget(genes, counts, contributions, budget, repair_policy=policy) == target]
        preimages.append({
            "repair_policy": policy, "target_chromosome": target,
            "preimage_count": len(sources), "preimage_chromosomes": json.dumps(sources),
        })

    files = (
        "candidates.json", "exhaustive.csv", "run_config.json", "run_manifest.json",
        "search_summary.csv", "search_trace.csv",
    )
    provenance = {name: sha256((baseline_dir / name).read_bytes()).hexdigest() for name in files}
    output_dir.mkdir(parents=True, exist_ok=False)
    for filename, rows in (
        ("search_summary.csv", summaries), ("search_trace.csv", trace),
        ("common_prefix.csv", prefixes), ("repair_steps.csv", steps),
        ("ga_ablation.csv", ablation), ("repair_optimum_preimages.csv", preimages),
    ):
        _write_csv(output_dir / filename, rows)
    manifest = {
        "source_run": baseline_dir.name, "source_sha256": provenance, "original_replay_exact": True,
        "score_source": "saved Stage-B exhaustive fitness table (search timing excludes geometry scoring)",
        "triangle_budget": budget, "planned_unique_evaluations": phase_b["unique_evaluation_budget"],
        "max_submissions": phase_b["max_submissions"], "seeds": seeds,
        "original_parameters": {**original, "repair_policy": "original", "mutation_mode": "single",
                                "transfer_probability": 0.0},
        "enhanced_parameters": enhanced, "coupled_transition": diagnosis,
        "comparisons": comparisons,
    }
    (output_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
