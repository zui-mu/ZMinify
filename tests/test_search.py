import unittest

from zminify.search import enumerate_combinations, repair_budget, run_search


class BudgetRepairTests(unittest.TestCase):
    def test_error_per_face_repair_preserves_the_upgrade_from_stage_b(self):
        counts = [(272, 382), (732, 916)]
        errors = [(2.77e-5, 0.0), (1.63e-5, 0.0)]
        self.assertEqual(repair_budget((1, 1), counts, errors, 1188), (0, 1))
        self.assertEqual(
            repair_budget((1, 1), counts, errors, 1188, repair_policy="error_per_face"),
            (1, 0),
        )

    def test_one_step_prefers_closest_savings_then_lowest_error(self):
        counts = [(10, 18), (10, 16), (10, 16)]
        errors = [(0.0, 0.0), (0.3, 0.0), (0.1, 0.0)]

        self.assertEqual(repair_budget((1, 1, 1), counts, errors, 44), (1, 1, 0))

    def test_multi_step_uses_error_per_face_then_rechecks_excess(self):
        counts = [(10, 15), (10, 14), (10, 13)]
        errors = [(0.05, 0.0), (0.12, 0.0), (0.15, 0.0)]

        self.assertEqual(repair_budget((1, 1, 1), counts, errors, 34), (0, 1, 0))

    def test_repair_preserves_legal_chromosomes_and_rejects_impossible_budget(self):
        counts = [(10, 15), (10, 14)]
        errors = [(0.1, 0.0), (0.1, 0.0)]

        self.assertEqual(repair_budget((1, 0), counts, errors, 25), (1, 0))
        with self.assertRaises(ValueError):
            repair_budget((1, 0), counts, errors, 19)


class SearchTests(unittest.TestCase):
    def test_random_search_applies_the_selected_repair(self):
        result = run_search(
            "random", [(272, 382), (732, 916)], [(2.77e-5, 0.0), (1.63e-5, 0.0)],
            1188, sum, seed=0, unique_budget=1, max_submissions=1,
            repair_policy="error_per_face",
        )

        self.assertEqual(result.trace[0]["proposed_chromosome"], (1, 1))
        self.assertEqual(result.trace[0]["repaired_chromosome"], (1, 0))

    def test_independent_mutation_can_change_every_mutable_locus(self):
        result = run_search(
            "ga", [(1, 2)] * 4, [(0.1, 0.0)] * 4, 8, sum,
            seed=2, unique_budget=2, max_submissions=2, population_size=1,
            elite_count=0, crossover_probability=0.0, mutation_probability=1.0,
            mutation_mode="independent",
        )

        self.assertEqual(result.trace[0]["proposed_chromosome"], (0, 0, 0, 1))
        self.assertEqual(result.trace[1]["proposed_chromosome"], (1, 1, 1, 0))

    def test_transfer_excludes_an_unaffordable_pair(self):
        result = run_search(
            "ga", [(2, 3), (2, 5), (2, 6)], [(0.1, 0.0)] * 3, 11, sum,
            seed=7, unique_budget=2, max_submissions=2, population_size=1,
            elite_count=0, crossover_probability=0.0, mutation_probability=0.0,
            mutation_mode="independent", transfer_probability=1.0,
        )

        self.assertEqual(result.trace[0]["proposed_chromosome"], (1, 0, 1))
        self.assertEqual(result.trace[1]["proposed_chromosome"], (1, 1, 0))
        self.assertFalse(result.trace[1]["repaired"])

    def test_transfer_falls_back_to_independent_mutation_when_no_pair_exists(self):
        result = run_search(
            "ga", [(1, 2)] * 3, [(0.1, 0.0)] * 3, 6, sum,
            seed=2, unique_budget=2, max_submissions=2, population_size=1,
            elite_count=0, crossover_probability=0.0, mutation_probability=1.0,
            mutation_mode="independent", transfer_probability=1.0,
        )

        self.assertEqual(result.trace[0]["proposed_chromosome"], (0, 0, 0))
        self.assertEqual(result.trace[1]["proposed_chromosome"], (1, 1, 1))

    def test_original_profile_replays_legacy_proposals_and_repairs(self):
        counts = [(162, 218, 272, 382), (174, 234, 292, 408), (548, 732, 916, 1284), (312, 416, 520, 728)]
        errors = [
            (0.00015, 0.00011, 0.00008, 0.00005), (0.00017, 0.00012, 0.00009, 0.00005),
            (0.00017, 0.00013, 0.00011, 0.00009), (0.00010, 0.00008, 0.00006, 0.00004),
        ]
        result = run_search(
            "ga", counts, errors, 2000, sum,
            seed=4, unique_budget=64, max_submissions=10, population_size=4,
        )
        pairs = [(row["proposed_chromosome"], row["repaired_chromosome"]) for row in result.trace]
        self.assertEqual(pairs, [
            ((1, 2, 0, 3), (1, 2, 0, 3)),
            ((3, 1, 0, 0), (3, 1, 0, 0)),
            ((0, 3, 2, 0), (0, 3, 2, 0)),
            ((1, 2, 2, 1), (1, 2, 2, 1)),
            ((1, 3, 3, 0), (1, 3, 2, 0)),
            ((1, 2, 2, 1), (1, 2, 2, 1)),
            ((0, 3, 2, 3), (0, 3, 2, 1)),
            ((1, 2, 0, 1), (1, 2, 0, 1)),
            ((3, 2, 2, 1), (3, 1, 2, 1)),
            ((1, 2, 0, 3), (1, 2, 0, 3)),
        ])

    def test_enumerates_all_raw_combinations_and_scores_only_feasible_ones(self):
        scored = []

        def score(chromosome):
            scored.append(chromosome)
            return sum(chromosome)

        rows = enumerate_combinations([(4, 7), (3, 5)], 10, score)

        self.assertEqual(
            rows,
            [((0, 0), 7, 0.0), ((0, 1), 9, 1.0), ((1, 0), 10, 1.0), ((1, 1), 12, None)],
        )
        self.assertEqual(scored, [(0, 0), (0, 1), (1, 0)])

    def test_duplicate_repairs_spend_submissions_but_do_not_charge_scoring(self):
        for method in ("ga", "random"):
            with self.subTest(method=method):
                scored = []

                def score(chromosome):
                    scored.append(chromosome)
                    return 1.0

                result = run_search(
                    method,
                    [(4, 7), (3, 5)],
                    [(0.1, 0.0), (0.1, 0.0)],
                    7,
                    score,
                    seed=3,
                    unique_budget=2,
                    max_submissions=20,
                    population_size=4,
                )

                self.assertEqual(scored, [(0, 0)])
                self.assertEqual(result.unique_evaluations, 1)
                self.assertEqual(result.submissions, 20)
                self.assertEqual(result.stop_reason, "max_submissions")
                self.assertEqual(sum(row["cache_hit"] for row in result.trace), 19)
                self.assertTrue(any(row["repaired"] for row in result.trace))
                self.assertTrue(all(row["total_faces"] == 7 for row in result.trace))

    def test_equal_evaluation_budget_and_exact_upper_bound(self):
        counts = [(1, 4, 7), (2, 4, 6), (1, 3, 5)]
        errors = [(0.2, 0.1, 0.0)] * 3

        def score(chromosome):
            first, second, third = chromosome
            return (first + 2 * second) * (1 + third)

        optimum = max(row[2] for row in enumerate_combinations(counts, 10, score) if row[2] is not None)
        for method in ("ga", "random"):
            with self.subTest(method=method):
                result = run_search(
                    method, counts, errors, 10, score, seed=2, unique_budget=5, max_submissions=300
                )
                self.assertEqual(result.unique_evaluations, 5)
                self.assertEqual(result.stop_reason, "unique_budget")
                self.assertLessEqual(result.best_fitness, optimum)
                self.assertEqual(result.best_fitness, score(result.best_chromosome))
                history = [row["best_fitness"] for row in result.trace]
                self.assertEqual(history, sorted(history))

    def test_fitness_ties_prefer_fewer_triangles(self):
        result = run_search(
            "random",
            [(2, 4)],
            [(0.1, 0.0)],
            4,
            lambda _: 1.0,
            seed=0,
            unique_budget=2,
            max_submissions=20,
        )

        self.assertEqual(result.best_chromosome, (0,))
