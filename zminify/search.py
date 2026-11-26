"""固定面数预算下的穷举、随机搜索和遗传算法。"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import product
from math import isfinite
from numbers import Integral
from random import Random


Chromosome = tuple[int, ...]
Score = Callable[[Chromosome], float]


@dataclass(frozen=True)
class SearchResult:
    best_chromosome: Chromosome
    best_fitness: float
    trace: list[dict]
    unique_evaluations: int
    submissions: int
    stop_reason: str


def _integer(value: object) -> bool:
    return isinstance(value, Integral) and not isinstance(value, bool)


def _face_table(face_counts: Sequence[Sequence[int]], budget: int) -> tuple[tuple[int, ...], ...]:
    if not _integer(budget) or budget < 1:
        raise ValueError("三角面预算必须是正整数。")
    rows = tuple(tuple(row) for row in face_counts)
    if not rows or any(not row for row in rows):
        raise ValueError("面数表必须为每组提供至少一个档位。")
    for row in rows:
        if any(not _integer(count) or count < 1 for count in row):
            raise ValueError("档位实际面数必须是正整数。")
        if any(lower >= higher for lower, higher in zip(row, row[1:])):
            raise ValueError("同一组的实际面数必须按档位严格递增。")
    return tuple(tuple(int(count) for count in row) for row in rows)


def _error_table(contributions, face_counts, budget) -> tuple[tuple[float, ...], ...]:
    errors = tuple(tuple(float(value) for value in row) for row in contributions)
    if tuple(map(len, errors)) != tuple(map(len, face_counts)):
        raise ValueError("加权表面误差表的组数及各组档位数必须与面数表一致。")
    if any(not isfinite(value) for row in errors for value in row):
        raise ValueError("加权表面误差必须是有限数值。")
    if sum(row[0] for row in face_counts) > budget:
        raise ValueError("最低档组合超出预算，无法执行预算修复。")
    return errors


def _total_faces(chromosome, face_counts) -> int:
    return sum(row[level] for row, level in zip(face_counts, chromosome))


def _validate_repair_policy(repair_policy: str) -> None:
    if repair_policy not in ("original", "error_per_face"):
        raise ValueError("预算修复策略必须是 original 或 error_per_face。")


def _repair(chromosome, faces, face_counts, contributions, budget, repair_policy) -> Chromosome:
    levels = list(chromosome)
    while faces > budget:
        excess = faces - budget
        downgrades = []
        for index, level in enumerate(levels):
            if level > 0:
                saved = face_counts[index][level] - face_counts[index][level - 1]
                added_error = contributions[index][level - 1] - contributions[index][level]
                downgrades.append((index, saved, added_error))
        covering = [
            option for option in downgrades if option[1] >= excess
        ] if repair_policy == "original" else []
        if covering:
            index, saved, _ = min(
                covering, key=lambda option: (option[1] - excess, option[2], option[0])
            )
        else:
            index, saved, _ = min(
                downgrades, key=lambda option: (option[2] / option[1], option[0])
            )
        levels[index] -= 1
        faces -= saved
    return tuple(levels)


def repair_budget(
    chromosome: Sequence[int],
    face_counts: Sequence[Sequence[int]],
    contributions: Sequence[Sequence[float]],
    budget: int,
    *,
    repair_policy: str = "original",
) -> Chromosome:
    """逐次降档，按指定策略优先填补超额量或优先节省单位误差代价。"""
    _validate_repair_policy(repair_policy)
    counts = _face_table(face_counts, budget)
    errors = _error_table(contributions, counts, budget)
    if len(chromosome) != len(counts) or any(
        not _integer(level) or not 0 <= level < len(row)
        for row, level in zip(counts, chromosome)
    ):
        raise ValueError("染色体的组数或档位超出候选表。")
    levels = tuple(int(level) for level in chromosome)
    return _repair(levels, _total_faces(levels, counts), counts, errors, budget, repair_policy)


def _transfer_budget(levels, face_counts, budget, rng: Random) -> bool:
    current_faces = _total_faces(levels, face_counts)
    upgrades = [
        (index, row[level + 1] - row[level])
        for index, (row, level) in enumerate(zip(face_counts, levels))
        if level + 1 < len(row)
    ]
    downgrades = [
        (index, row[level] - row[level - 1])
        for index, (row, level) in enumerate(zip(face_counts, levels))
        if level > 0
    ]
    transfers = [
        (up, down)
        for up, cost in upgrades
        for down, saving in downgrades
        if up != down and current_faces + cost - saving <= budget
    ]
    if not transfers:
        return False
    up, down = rng.choice(transfers)
    levels[up] += 1
    levels[down] -= 1
    return True


def _mutate_gene(levels, index, levels_per_group, rng: Random) -> None:
    alternatives = list(range(levels_per_group[index]))
    alternatives.remove(levels[index])
    levels[index] = rng.choice(alternatives)


def _finite_fitness(score: Score, chromosome: Chromosome) -> float:
    fitness = float(score(chromosome))
    if not isfinite(fitness):
        raise ValueError(f"组合 {chromosome} 的适应度必须是有限数值。")
    return fitness


def enumerate_combinations(
    face_counts: Sequence[Sequence[int]],
    budget: int,
    score: Score,
) -> list[tuple[Chromosome, int, float | None]]:
    """遍历原始档位组合。只对预算内的组合计算适应度。"""
    counts = _face_table(face_counts, budget)
    rows = []
    for chromosome in product(*(range(len(row)) for row in counts)):
        faces = _total_faces(chromosome, counts)
        fitness = _finite_fitness(score, chromosome) if faces <= budget else None
        rows.append((chromosome, faces, fitness))
    return rows


def run_search(
    method: str,
    face_counts: Sequence[Sequence[int]],
    contributions: Sequence[Sequence[float]],
    budget: int,
    score: Score,
    *,
    seed: int,
    unique_budget: int,
    max_submissions: int,
    population_size: int = 16,
    tournament_size: int = 3,
    crossover_probability: float = 0.8,
    mutation_probability: float = 0.25,
    elite_count: int = 1,
    repair_policy: str = "original",
    mutation_mode: str = "single",
    transfer_probability: float = 0.0,
) -> SearchResult:
    """运行一次独立种子的搜索，用修复后首次实际评分的组合扣减评估预算。"""
    if method not in ("ga", "random"):
        raise ValueError("搜索方法必须是 ga 或 random。")
    _validate_repair_policy(repair_policy)
    if any(not _integer(limit) or limit < 1 for limit in (unique_budget, max_submissions)):
        raise ValueError("唯一评估预算和总提交上限必须是正整数。")
    if not _integer(seed):
        raise ValueError("随机种子必须是整数。")
    if method == "ga":
        if not _integer(population_size) or population_size < 1:
            raise ValueError("种群大小必须是正整数。")
        if not _integer(tournament_size) or tournament_size < 1:
            raise ValueError("锦标赛大小必须是正整数。")
        if not _integer(elite_count) or not 0 <= elite_count < population_size:
            raise ValueError("精英数量必须小于种群大小且非负。")
        if mutation_mode not in ("single", "independent"):
            raise ValueError("变异方式必须是 single 或 independent。")
        probabilities = (crossover_probability, mutation_probability, transfer_probability)
        if not all(0.0 <= value <= 1.0 for value in probabilities):
            raise ValueError("交叉、变异和预算转移概率必须在 0 到 1 之间。")

    counts = _face_table(face_counts, budget)
    errors = _error_table(contributions, counts, budget)
    rng = Random(int(seed))
    levels_per_group = [len(row) for row in counts]
    mutable_genes = [index for index, levels in enumerate(levels_per_group) if levels > 1]
    cache: dict[Chromosome, tuple[int, float]] = {}
    trace: list[dict] = []
    best: Chromosome | None = None

    def done() -> bool:
        return len(cache) >= unique_budget or len(trace) >= max_submissions

    def rank(chromosome: Chromosome) -> tuple[float, int, Chromosome]:
        faces, fitness = cache[chromosome]
        return -fitness, faces, chromosome

    def random_chromosome() -> Chromosome:
        return tuple(rng.randrange(levels) for levels in levels_per_group)

    def submit(proposed: Chromosome, generation: int | None) -> Chromosome:
        nonlocal best
        proposed_faces = _total_faces(proposed, counts)
        repaired = _repair(proposed, proposed_faces, counts, errors, budget, repair_policy)
        cache_hit = repaired in cache
        if not cache_hit:
            cache[repaired] = (_total_faces(repaired, counts), _finite_fitness(score, repaired))
        if best is None or rank(repaired) < rank(best):
            best = repaired
        faces, fitness = cache[repaired]
        trace.append(
            {
                "method": method,
                "seed": seed,
                "generation": generation,
                "submission": len(trace) + 1,
                "proposed_chromosome": proposed,
                "repaired_chromosome": repaired,
                "proposed_faces": proposed_faces,
                "total_faces": faces,
                "repaired": repaired != proposed,
                "cache_hit": cache_hit,
                "unique_evaluations": len(cache),
                "fitness": fitness,
                "best_fitness": cache[best][1],
                "best_chromosome": best,
            }
        )
        return repaired

    if method == "random":
        while not done():
            submit(random_chromosome(), None)
    else:
        generation = 0
        population = []
        while len(population) < population_size and not done():
            population.append(submit(random_chromosome(), generation))
        while not done():
            generation += 1
            parents = population
            population = sorted(parents, key=rank)[:elite_count]
            while len(population) < population_size and not done():
                first = min(rng.choices(parents, k=tournament_size), key=rank)
                child = list(first)
                if rng.random() < crossover_probability:
                    second = min(rng.choices(parents, k=tournament_size), key=rank)
                    child = [rng.choice(pair) for pair in zip(first, second)]
                transferred = (
                    transfer_probability > 0
                    and rng.random() < transfer_probability
                    and _transfer_budget(child, counts, budget, rng)
                )
                if not transferred:
                    if mutation_mode == "independent":
                        for index in mutable_genes:
                            if rng.random() < mutation_probability:
                                _mutate_gene(child, index, levels_per_group, rng)
                    elif mutable_genes and rng.random() < mutation_probability:
                        _mutate_gene(child, rng.choice(mutable_genes), levels_per_group, rng)
                population.append(submit(tuple(child), generation))

    assert best is not None
    return SearchResult(
        best_chromosome=best,
        best_fitness=cache[best][1],
        trace=trace,
        unique_evaluations=len(cache),
        submissions=len(trace),
        stop_reason="unique_budget" if len(cache) >= unique_budget else "max_submissions",
    )
