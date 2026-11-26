"""按统一比例校准候选，并记录实际三角面数。"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import isfinite
from typing import TYPE_CHECKING

from zminify.mesh import PART_IDS, decimate

if TYPE_CHECKING:
    from open3d.geometry import TriangleMesh


GROUPS = {
    "back": (PART_IDS[0],),
    "seat": (PART_IDS[1],),
    "arms": PART_IDS[2:4],
    "legs": PART_IDS[4:],
}


@dataclass(frozen=True)
class PartCandidate:
    requested_triangles: int
    mesh: TriangleMesh

    @property
    def actual_triangles(self) -> int:
        return len(self.mesh.triangles)


def prepare_candidates(
    references: dict[str, TriangleMesh],
    budget: int,
    factors: list[float],
    *,
    groups: dict[str, tuple[str, ...]] = GROUPS,
) -> tuple[float, dict[str, tuple[PartCandidate, ...]], tuple[int, ...]]:
    """从已使用整椅尺度归一化的原件生成按倍率排列的档位。"""
    if set(references) != set(PART_IDS):
        raise ValueError("需要配置列出的八个原始实体。")
    grouped_parts = [part for members in groups.values() for part in members]
    if any(not members for members in groups.values()) or sorted(grouped_parts) != sorted(PART_IDS):
        raise ValueError("分组必须恰好覆盖八个实体，且各组非空。")
    if (
        len(factors) != (4 if groups == GROUPS else 6)
        or any(type(factor) not in (float, int) or not isfinite(factor) or factor <= 0 for factor in factors)
        or sorted(set(factors)) != list(factors)
        or 1.0 not in factors
    ):
        raise ValueError("四组使用四档，独立分件使用六档。倍率须严格递增，且包括 1.0。")

    original_counts = {part: len(references[part].triangles) for part in PART_IDS}
    if min(original_counts.values()) < 1:
        raise ValueError("每个原始实体都必须包含三角面。")
    original_total = sum(original_counts.values())
    if type(budget) is not int or not 0 < budget < original_total:
        raise ValueError("面数预算须为小于原椅面数的正整数。")

    cache: dict[tuple[str, int], PartCandidate] = {}

    def at_ratio(part: str, ratio: Fraction) -> PartCandidate:
        original = original_counts[part]
        minimum = min(4, original)
        requested = min(original, max(minimum, int(original * ratio)))
        key = part, requested
        if key not in cache:
            cache[key] = PartCandidate(requested, decimate(references[part], requested))
        return cache[key]

    def actual_at_trial(trial: int) -> int:
        ratio = Fraction(trial, original_total)
        return sum(at_ratio(part, ratio).actual_triangles for part in PART_IDS)

    # Start at B/N and search a common-ratio grid in increments of 1/N.
    trial = budget
    actual = actual_at_trial(trial)
    if actual != budget:
        if actual < budget:
            lower, upper = trial, original_total
        else:
            lower, upper = 0, trial
            if actual_at_trial(lower) > budget:
                raise ValueError("最低请求面数对应的统一比例组合仍超过预算。")

        while upper - lower > 1:
            middle = (lower + upper) // 2
            middle_actual = actual_at_trial(middle)
            if middle_actual <= budget:
                lower = middle
                if middle_actual == budget:
                    break
            else:
                upper = middle
        trial = lower

    ratio = Fraction(trial, original_total)
    if ratio <= 0:
        raise ValueError("面数预算不足以生成正保留比例的候选。")
    multipliers = tuple(Fraction(str(factor)) for factor in factors)
    levels = {
        part: tuple(at_ratio(part, ratio * multiplier) for multiplier in multipliers)
        for part in PART_IDS
    }
    for group, parts in groups.items():
        counts = [sum(levels[part][level].actual_triangles for part in parts) for level in range(len(factors))]
        if counts != sorted(set(counts)):
            raise ValueError(f"{group} 的实际组面数必须严格递增，当前为 {counts}，请调整请求倍率。")

    return float(ratio), levels, (factors.index(1.0),) * len(groups)
