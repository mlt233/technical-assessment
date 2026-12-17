#!/usr/bin/env python3
"""Fulfilment split optimiser using DP with monotonic-queue sliding window.

Given W warehouses and target quantity Q, finds an exact allocation of Q units
minimising, in lexicographical priority order:
  1. Number of warehouses used
  2. Total shipping cost: sum(fixed_cost + allocated_qty * unit_cost)
  3. Lexicographically smallest sorted allocation list [(warehouse_id, qty), ...]

Time complexity:  O(W * Q) for DP transitions (up to O(W^2 * Q) worst-case when
                  breaking exact (count, adjusted_cost) ties across allocations)
Space complexity: O(Q * W)
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import sys
from typing import Deque, List, Optional, Sequence, Set, Tuple


class InputValidationError(ValueError):
    """Raised when input syntax, types, or domain constraints are malformed."""


@dataclass(frozen=True)
class Warehouse:
    warehouse_id: str
    stock: int
    fixed_cost: int
    unit_cost: int


@dataclass(frozen=True)
class SplitPlan:
    warehouse_count: int
    total_cost: int
    allocations: Tuple[Tuple[str, int], ...]

    def format(self) -> str:
        lines = [f"{self.warehouse_count} {self.total_cost}"]
        lines.extend(f"{wid} {qty}" for wid, qty in self.allocations)
        return "\n".join(lines)


# Internal DP state: (warehouses_used, total_cost, ((sorted_wh_idx, qty), ...))
_AllocTuple = Tuple[Tuple[int, int], ...]
_DPState = Tuple[int, int, _AllocTuple]
# Monotonic-queue comparison key: (prev_count, prev_cost - p * unit_cost, prev_alloc)
_QueueKey = Tuple[int, int, _AllocTuple]


def _is_valid_ascii_token(token: str) -> bool:
    return bool(token) and token.isascii() and token.isprintable() and " " not in token


def _validate_ascii_line(line: str, line_no: int) -> None:
    if not line.isascii() or not line.replace("\t", " ").isprintable():
        raise InputValidationError(
            f"Line {line_no}: line contains non-ASCII or control characters"
        )


def _parse_non_negative_int(token: str, field_name: str, line_no: int) -> int:
    if not token or not token.isascii() or not token.isdigit():
        raise InputValidationError(
            f"Line {line_no}: {field_name} must be a non-negative integer, got {token!r}"
        )
    return int(token)


def _parse_positive_int(token: str, field_name: str, line_no: int) -> int:
    value = _parse_non_negative_int(token, field_name, line_no)
    if value <= 0:
        raise InputValidationError(
            f"Line {line_no}: {field_name} must be a positive integer, got {token!r}"
        )
    return value


def _split_input_lines(input_text: str) -> List[str]:
    if not input_text:
        return []
    normalized = input_text.replace("\r\n", "\n")
    if normalized.endswith("\n"):
        normalized = normalized[:-1]
    return normalized.split("\n")


def parse_input(input_text: str) -> Tuple[int, List[Warehouse]]:
    """Parse and validate header and all W warehouse lines."""
    lines = _split_input_lines(input_text)
    if not lines:
        raise InputValidationError("Empty input: missing header line")

    _validate_ascii_line(lines[0], 1)
    header_tokens = lines[0].split()
    if len(header_tokens) != 2:
        raise InputValidationError(
            f"Line 1: expected 2 tokens (W Q), got {len(header_tokens)}"
        )

    warehouse_count = _parse_positive_int(header_tokens[0], "warehouse count W", 1)
    target_qty = _parse_positive_int(header_tokens[1], "target quantity Q", 1)

    warehouse_lines = lines[1:]
    if len(warehouse_lines) != warehouse_count:
        raise InputValidationError(
            f"Expected {warehouse_count} warehouse line(s), got {len(warehouse_lines)}"
        )

    warehouses: List[Warehouse] = []
    seen_ids: Set[str] = set()
    for line_no, line in enumerate(warehouse_lines, start=2):
        _validate_ascii_line(line, line_no)
        tokens = line.split()
        if len(tokens) != 4:
            raise InputValidationError(
                f"Line {line_no}: expected 4 tokens "
                f"(warehouse_id stock fixed_cost unit_cost), got {len(tokens)}"
            )
        wid, stock_tok, fixed_tok, unit_tok = tokens
        if not _is_valid_ascii_token(wid):
            raise InputValidationError(
                f"Line {line_no}: invalid warehouse_id {wid!r}"
            )
        if wid in seen_ids:
            raise InputValidationError(
                f"Line {line_no}: duplicate warehouse_id {wid!r}"
            )
        seen_ids.add(wid)

        warehouses.append(
            Warehouse(
                warehouse_id=wid,
                stock=_parse_non_negative_int(stock_tok, "stock", line_no),
                fixed_cost=_parse_non_negative_int(fixed_tok, "fixed_cost", line_no),
                unit_cost=_parse_non_negative_int(unit_tok, "unit_cost", line_no),
            )
        )

    return target_qty, warehouses


def _validate_inputs(target_qty: int, warehouses: Sequence[Warehouse]) -> None:
    if isinstance(target_qty, bool) or not isinstance(target_qty, int) or target_qty <= 0:
        raise InputValidationError(
            f"target_qty Q must be a positive integer, got {target_qty!r}"
        )
    if not warehouses:
        raise InputValidationError("warehouses must be non-empty")

    seen_ids: Set[str] = set()
    for wh in warehouses:
        if not isinstance(wh, Warehouse):
            raise InputValidationError(f"Expected Warehouse, got {type(wh).__name__}")
        if not isinstance(wh.warehouse_id, str) or not _is_valid_ascii_token(wh.warehouse_id):
            raise InputValidationError(f"Invalid warehouse_id: {wh.warehouse_id!r}")
        if wh.warehouse_id in seen_ids:
            raise InputValidationError(f"Duplicate warehouse_id: {wh.warehouse_id!r}")
        seen_ids.add(wh.warehouse_id)

        for name, val in (
            ("stock", wh.stock),
            ("fixed_cost", wh.fixed_cost),
            ("unit_cost", wh.unit_cost),
        ):
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                raise InputValidationError(
                    f"Warehouse {wh.warehouse_id!r}: {name} must be a non-negative integer, got {val!r}"
                )


def optimise_split(target_qty: int, warehouses: Sequence[Warehouse]) -> Optional[SplitPlan]:
    """Compute the optimal fulfilment split or return None if impossible."""
    _validate_inputs(target_qty, warehouses)

    # Filter out zero-stock warehouses (cannot receive qty >= 1) and sort by
    # warehouse_id so integer indices preserve exact lexicographical order.
    active = sorted(
        (w for w in warehouses if w.stock > 0),
        key=lambda w: w.warehouse_id,
    )

    if sum(w.stock for w in active) < target_qty:
        return None

    # dp[q] stores the optimal (count, cost, alloc_tuple) using a prefix of active
    # warehouses to fulfil exactly q units, or None if unreachable.
    dp: List[Optional[_DPState]] = [None] * (target_qty + 1)
    dp[0] = (0, 0, ())
    reachable_max = 0

    for idx, wh in enumerate(active):
        stock = wh.stock
        fixed_cost = wh.fixed_cost
        unit_cost = wh.unit_cost

        next_max = min(target_qty, reachable_max + stock)
        next_dp: List[Optional[_DPState]] = list(dp)

        # Sliding-window minimum over predecessors p in [q - stock, q - 1].
        #
        # For a fixed warehouse i and target q, transitioning from p gives:
        #   count = prev_count[p] + 1
        #   cost  = (prev_cost[p] - p * unit_cost) + (fixed_cost + q * unit_cost)
        #   alloc = prev_alloc[p] + ((idx, q - p),)
        #
        # Because (fixed_cost + q * unit_cost) is constant across all p for a given q,
        # and any two distinct predecessors p1 != p2 with equal prev_count have
        # equal-length but distinct prev_alloc tuples (their sums differ), the full
        # 3-level comparison order depends only on p and is independent of q.
        window: Deque[Tuple[int, _QueueKey]] = deque()

        for q in range(1, next_max + 1):
            p = q - 1
            if p <= reachable_max:
                prev_state = dp[p]
                if prev_state is not None:
                    p_count, p_cost, p_alloc = prev_state
                    p_key: _QueueKey = (p_count, p_cost - p * unit_cost, p_alloc)
                    while window and window[-1][1] >= p_key:
                        window.pop()
                    window.append((p, p_key))

            min_p = q - stock
            while window and window[0][0] < min_p:
                window.popleft()

            if not window:
                continue

            best_p, (best_p_count, best_p_adj_cost, best_p_alloc) = window[0]
            cand_count = best_p_count + 1
            cand_cost = best_p_adj_cost + fixed_cost + q * unit_cost

            existing = next_dp[q]
            if existing is None:
                next_dp[q] = (cand_count, cand_cost, best_p_alloc + ((idx, q - best_p),))
            else:
                ex_count, ex_cost, ex_alloc = existing
                if (cand_count, cand_cost) < (ex_count, ex_cost):
                    next_dp[q] = (
                        cand_count,
                        cand_cost,
                        best_p_alloc + ((idx, q - best_p),),
                    )
                elif (cand_count, cand_cost) == (ex_count, ex_cost):
                    cand_alloc = best_p_alloc + ((idx, q - best_p),)
                    if cand_alloc < ex_alloc:
                        next_dp[q] = (cand_count, cand_cost, cand_alloc)

        dp = next_dp
        reachable_max = next_max

    final_state = dp[target_qty]
    if final_state is None:
        return None

    count, total_cost, alloc_indices = final_state
    allocations = tuple(
        (active[wh_idx].warehouse_id, qty) for wh_idx, qty in alloc_indices
    )
    return SplitPlan(
        warehouse_count=count,
        total_cost=total_cost,
        allocations=allocations,
    )


def run_optimiser(input_text: str) -> str:
    """Parse input, solve optimisation problem, and format output."""
    target_qty, warehouses = parse_input(input_text)
    plan = optimise_split(target_qty, warehouses)
    if plan is None:
        return "-1\n"
    return plan.format() + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1:
        sys.stderr.write("Usage: optimiser.py [input_file]\n")
        return 2

    try:
        if len(args) == 1:
            with open(args[0], "r", encoding="utf-8") as fh:
                input_text = fh.read()
        else:
            input_text = sys.stdin.read()

        output_text = run_optimiser(input_text)
    except (InputValidationError, OSError, UnicodeDecodeError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1

    sys.stdout.write(output_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
