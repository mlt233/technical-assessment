"""Unit, edge-case, differential (brute-force), CLI, and max-scale tests for Task B."""

from __future__ import annotations

import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
from typing import List, Optional, Sequence, Tuple
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from optimiser import (  # noqa: E402
    InputValidationError,
    SplitPlan,
    Warehouse,
    optimise_split,
    run_optimiser,
)

OPTIMISER_SCRIPT = Path(__file__).resolve().parent / "optimiser.py"


def brute_force_solve(
    target_qty: int, warehouses: Sequence[Warehouse]
) -> Optional[SplitPlan]:
    """Independent exhaustive reference oracle for small instances."""
    ordered = sorted(warehouses, key=lambda w: w.warehouse_id)
    best_key: Optional[Tuple[int, int, Tuple[Tuple[str, int], ...]]] = None

    def dfs(
        idx: int,
        remaining: int,
        used: List[Tuple[str, int]],
        cost: int,
    ) -> None:
        nonlocal best_key
        if remaining == 0:
            candidate = (len(used), cost, tuple(used))
            if best_key is None or candidate < best_key:
                best_key = candidate
            return
        if idx == len(ordered):
            return

        wh = ordered[idx]
        # Option 1: skip warehouse
        dfs(idx + 1, remaining, used, cost)
        # Option 2: allocate 1..min(wh.stock, remaining)
        max_take = min(wh.stock, remaining)
        for take in range(1, max_take + 1):
            used.append((wh.warehouse_id, take))
            dfs(
                idx + 1,
                remaining - take,
                used,
                cost + wh.fixed_cost + take * wh.unit_cost,
            )
            used.pop()

    dfs(0, target_qty, [], 0)
    if best_key is None:
        return None
    return SplitPlan(
        warehouse_count=best_key[0],
        total_cost=best_key[1],
        allocations=best_key[2],
    )


class TestPromptExampleAndPriorities(unittest.TestCase):
    def test_prompt_example_exact_output(self) -> None:
        payload = "\n".join(
            [
                "3 7",
                "AU 5 8 2",
                "CN 7 20 1",
                "US 4 3 4",
            ]
        )
        expected = "1 27\nCN 7\n"
        self.assertEqual(run_optimiser(payload), expected)

    def test_fewer_warehouses_beats_much_cheaper_split(self) -> None:
        warehouses = [
            Warehouse("W1", stock=10, fixed_cost=1_000_000, unit_cost=1_000_000),
            Warehouse("W2", stock=5, fixed_cost=0, unit_cost=0),
            Warehouse("W3", stock=5, fixed_cost=0, unit_cost=0),
        ]
        plan = optimise_split(10, warehouses)
        self.assertEqual(
            plan,
            SplitPlan(
                warehouse_count=1,
                total_cost=11_000_000,
                allocations=(("W1", 10),),
            ),
        )

    def test_cost_optimisation_with_same_warehouse_count(self) -> None:
        # Must use 2 warehouses for Q=10; shift as much quantity as possible to lower unit_cost.
        warehouses = [
            Warehouse("US", stock=8, fixed_cost=10, unit_cost=5),
            Warehouse("EU", stock=8, fixed_cost=15, unit_cost=1),
        ]
        plan = optimise_split(10, warehouses)
        # EU takes 8 (15 + 8 = 23), US takes 2 (10 + 10 = 20) -> total 43
        self.assertEqual(
            plan,
            SplitPlan(
                warehouse_count=2,
                total_cost=43,
                allocations=(("EU", 8), ("US", 2)),
            ),
        )


class TestEdgeCasesAndTies(unittest.TestCase):
    def test_impossible_orders(self) -> None:
        self.assertEqual(run_optimiser("2 10\nA 4 1 1\nB 5 1 1\n"), "-1\n")
        self.assertEqual(run_optimiser("3 1\nA 0 0 0\nB 0 0 0\nC 0 0 0\n"), "-1\n")

    def test_zero_stock_warehouses_never_used(self) -> None:
        payload = "\n".join(
            [
                "4 6",
                "A0 0 0 0",
                "Z1 4 5 2",
                "B0 0 0 0",
                "M1 3 1 3",
            ]
        )
        # Active warehouses: M1 (3, f=1, u=3) and Z1 (4, f=5, u=2)
        # Need 2 warehouses: M1=2 (7) + Z1=4 (13) = 20 vs M1=3 (10) + Z1=3 (11) = 21 -> choose M1=2, Z1=4
        expected = "2 20\nM1 2\nZ1 4\n"
        self.assertEqual(run_optimiser(payload), expected)

    def test_equal_cost_tie_breaks_by_warehouse_id_then_smaller_qty(self) -> None:
        # Same warehouse set, equal unit cost -> lexicographically smallest list puts
        # minimum possible quantity on the lexicographically earlier warehouse ("A").
        plan_same_set = optimise_split(
            7,
            [
                Warehouse("B", stock=5, fixed_cost=10, unit_cost=3),
                Warehouse("A", stock=5, fixed_cost=10, unit_cost=3),
            ],
        )
        # Valid splits: (A,2)+(B,5), (A,3)+(B,4), (A,4)+(B,3), (A,5)+(B,2) — all cost 41.
        # Lexicographically smallest is (("A", 2), ("B", 5)).
        self.assertEqual(
            plan_same_set,
            SplitPlan(
                warehouse_count=2,
                total_cost=41,
                allocations=(("A", 2), ("B", 5)),
            ),
        )

        # Different warehouse sets with identical count and cost -> ("A", 2), ("B", 5) < ("A", 2), ("C", 5)
        plan_diff_set = optimise_split(
            7,
            [
                Warehouse("C", stock=5, fixed_cost=0, unit_cost=0),
                Warehouse("A", stock=5, fixed_cost=0, unit_cost=0),
                Warehouse("B", stock=5, fixed_cost=0, unit_cost=0),
            ],
        )
        self.assertEqual(
            plan_diff_set,
            SplitPlan(
                warehouse_count=2,
                total_cost=0,
                allocations=(("A", 2), ("B", 5)),
            ),
        )

        # Single-warehouse tie -> lexicographically smallest warehouse_id wins.
        plan_single = optimise_split(
            5,
            [
                Warehouse("W2", stock=5, fixed_cost=10, unit_cost=2),
                Warehouse("W10", stock=8, fixed_cost=10, unit_cost=2),
                Warehouse("W1", stock=6, fixed_cost=10, unit_cost=2),
            ],
        )
        self.assertEqual(
            plan_single,
            SplitPlan(
                warehouse_count=1,
                total_cost=20,
                allocations=(("W1", 5),),
            ),
        )

    def test_differential_against_brute_force_oracle(self) -> None:
        rng = random.Random(20261217)
        for case_idx in range(80):
            w_count = rng.randint(1, 5)
            target_qty = rng.randint(1, 10)
            # Bias parameters heavily toward 0s and repeated costs to force many ties.
            ids = [f"W{k}" for k in range(w_count)]
            rng.shuffle(ids)
            warehouses = [
                Warehouse(
                    warehouse_id=wid,
                    stock=rng.choice([0, 0, 1, 2, 3, 4, 5]),
                    fixed_cost=rng.choice([0, 0, 1, 2, 5]),
                    unit_cost=rng.choice([0, 0, 1, 1, 2, 3]),
                )
                for wid in ids
            ]
            with self.subTest(case=case_idx, q=target_qty, warehouses=warehouses):
                expected = brute_force_solve(target_qty, warehouses)
                actual = optimise_split(target_qty, warehouses)
                self.assertEqual(actual, expected)


class TestLargeQuantitiesAndScale(unittest.TestCase):
    def test_max_constraints_w30_q2000_performance_and_optimality(self) -> None:
        # 30 warehouses, Q=2000, max costs up to 10^6, forcing multi-warehouse split.
        warehouses = [
            Warehouse(
                warehouse_id=f"WH{i:02d}",
                stock=100 if i % 5 != 0 else 0,  # 24 active warehouses * 100 = 2400 >= 2000
                fixed_cost=1_000_000 - i * 1000,
                unit_cost=1_000_000 - i * 500,
            )
            for i in range(30)
        ]
        start = time.perf_counter()
        plan = optimise_split(2000, warehouses)
        elapsed = time.perf_counter() - start

        self.assertIsNotNone(plan)
        assert plan is not None
        # Each active warehouse has stock 100 -> minimum 20 warehouses required.
        self.assertEqual(plan.warehouse_count, 20)
        self.assertEqual(sum(qty for _, qty in plan.allocations), 2000)
        # Cheapest 20 active warehouses are the highest-indexed 20 active ones (each taking 100).
        active_sorted_by_cost = sorted(
            (w for w in warehouses if w.stock > 0),
            key=lambda w: w.fixed_cost + 100 * w.unit_cost,
        )[:20]
        expected_cost = sum(w.fixed_cost + 100 * w.unit_cost for w in active_sorted_by_cost)
        expected_allocs = tuple(
            sorted((w.warehouse_id, 100) for w in active_sorted_by_cost)
        )
        self.assertEqual(plan.total_cost, expected_cost)
        self.assertEqual(plan.allocations, expected_allocs)
        self.assertLess(elapsed, 2.0, f"W=30, Q=2000 took {elapsed:.2f}s")

    def test_max_constraints_worst_case_all_equal_zero_cost_ties(self) -> None:
        # Every warehouse has identical stock=100, fixed_cost=0, unit_cost=0 -> maximum tie pressure.
        warehouses = [
            Warehouse(warehouse_id=f"W{i:02d}", stock=100, fixed_cost=0, unit_cost=0)
            for i in range(30)
        ]
        start = time.perf_counter()
        plan = optimise_split(2000, warehouses)
        elapsed = time.perf_counter() - start

        self.assertIsNotNone(plan)
        assert plan is not None
        self.assertEqual(plan.warehouse_count, 20)
        self.assertEqual(plan.total_cost, 0)
        self.assertEqual(
            plan.allocations,
            tuple((f"W{i:02d}", 100) for i in range(20)),
        )
        self.assertLess(elapsed, 2.0, f"All-ties W=30, Q=2000 took {elapsed:.2f}s")

    def test_large_single_quantity_q2000_partial_tie(self) -> None:
        # 2 warehouses with stock=1500 each, Q=2000, equal costs -> A gets 500, B gets 1500.
        warehouses = [
            Warehouse("WH_B", stock=1500, fixed_cost=1_000_000, unit_cost=1_000_000),
            Warehouse("WH_A", stock=1500, fixed_cost=1_000_000, unit_cost=1_000_000),
        ]
        plan = optimise_split(2000, warehouses)
        self.assertEqual(
            plan,
            SplitPlan(
                warehouse_count=2,
                total_cost=2_002_000_000,
                allocations=(("WH_A", 500), ("WH_B", 1500)),
            ),
        )


class TestValidationAndCLI(unittest.TestCase):
    def test_malformed_inputs_rejected(self) -> None:
        bad_inputs = [
            "",
            "\n",
            "0 5\n",
            "1 0\nA 5 1 1\n",
            "-1 5\nA 5 1 1\n",
            "2 5\nA 5 1 1\n",                          # fewer lines than W
            "1 5\nA 5 1 1\nB 5 1 1\n",                # more lines than W
            "2 5\nA 5 1 1\nA 3 2 2\n",                # duplicate warehouse_id
            "1 5\nA -1 1 1\n",                        # negative stock
            "1 5\nA 5 -1 1\n",                        # negative fixed_cost
            "1 5\nA 5 1 -1\n",                        # negative unit_cost
            "1 5\nA 5 1\n",                           # missing field
            "1 5\nA 5 1 1 extra\n",                   # extra field
            "1 5\n仓1 5 1 1\n",                       # non-ASCII warehouse_id
            "1 5\nA 5 1_0 1\n",                       # underscored int
            "1 5\nA 5 1 1\n\n",                       # stray blank line
        ]
        for payload in bad_inputs:
            with self.subTest(payload=payload):
                with self.assertRaises(InputValidationError):
                    run_optimiser(payload)

    def test_cli_stdin_file_and_error_handling(self) -> None:
        self.assertTrue(os.access(OPTIMISER_SCRIPT, os.X_OK), "optimiser.py must be executable")
        sample = "3 7\nAU 5 8 2\nCN 7 20 1\nUS 4 3 4\n"
        expected = "1 27\nCN 7\n"

        proc = subprocess.run(
            [str(OPTIMISER_SCRIPT)],
            input=sample,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, expected)
        self.assertEqual(proc.stderr, "")

        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
            tf.write("2 10\nA 3 1 1\nB 4 1 1\n")
            temp_path = tf.name
        try:
            proc_file = subprocess.run(
                [sys.executable, str(OPTIMISER_SCRIPT), temp_path],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc_file.returncode, 0)
            self.assertEqual(proc_file.stdout, "-1\n")
            self.assertEqual(proc_file.stderr, "")
        finally:
            os.unlink(temp_path)

        proc_bad = subprocess.run(
            [sys.executable, str(OPTIMISER_SCRIPT)],
            input="1 5\nA -2 1 1\n",
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc_bad.returncode, 1)
        self.assertEqual(proc_bad.stdout, "")
        self.assertIn("Line 2", proc_bad.stderr)


if __name__ == "__main__":
    unittest.main()
