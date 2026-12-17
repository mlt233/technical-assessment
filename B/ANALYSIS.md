# Task B — State Representation, Tie-Breaking, and Complexity Analysis

## 1. State Representation

After discarding zero-stock warehouses (which cannot receive `allocated_qty >= 1`) and sorting the remaining `W_active <= W` warehouses lexicographically by `warehouse_id`:

- Each active warehouse `i` (`0 <= i < W_active`) has `(stock_i, fixed_i, unit_i)`.
- `dp[q]` (for `0 <= q <= Q`) stores the optimal allocation using a prefix of the first `i` warehouses to fulfil **exact** quantity `q`, represented as:
  ```text
  dp[q] = (warehouses_used, total_cost, alloc_tuple) | None
  ```
  where `alloc_tuple = ((wh_idx_1, qty_1), ..., (wh_idx_k, qty_k))` with `wh_idx_1 < ... < wh_idx_k` and `qty_j >= 1`.
- Base case: `dp[0] = (0, 0, ())`, `dp[1..Q] = None`.

### Transition via Sliding-Window Minimum (Monotonic Deque)

When processing warehouse `i`, allocating `x in [1, min(stock_i, q)]` units transitions from predecessor `p = q - x` (`q - stock_i <= p <= q - 1`):

```text
count(q <- p) = prev_count[p] + 1
cost(q <- p)  = prev_cost[p] + fixed_i + (q - p) * unit_i
              = (prev_cost[p] - p * unit_i) + (fixed_i + q * unit_i)
alloc(q <- p) = prev_alloc[p] + ((i, q - p),)
```

Because `fixed_i + q * unit_i` is constant across all `p` for a fixed `(i, q)`, comparing two predecessors `p1 != p2` depends **only on `p`**, allowing a monotonic deque to maintain the optimal predecessor over the sliding window `[q - stock_i, q - 1]` in `O(1)` amortised deque operations per `q`.

## 2. Tie-Breaking Strategy

Comparing valid solutions requires exact 3-level lexicographical minimisation:
1. Fewer `warehouses_used`
2. Lower `total_cost`
3. Lexicographically smallest sorted allocation list `[(warehouse_id, qty), ...]`

This preserves optimal substructure inside the monotonic deque because:
- Sorting active warehouses by `warehouse_id` makes integer index order `0 < 1 < ... < W_active - 1` strictly isomorphic to `warehouse_id` order.
- When two distinct predecessors `p1 != p2` tie on `(prev_count, prev_cost - p * unit_i)`:
  - Their prefix tuples `prev_alloc[p1]` and `prev_alloc[p2]` have **equal length** (`prev_count`) and **unequal sums** (`p1 != p2`), so they **must already differ** within their first `prev_count` entries.
  - Therefore `prev_alloc[p1] < prev_alloc[p2]` if and only if `prev_alloc[p1] + ((i, q - p1),) < prev_alloc[p2] + ((i, q - p2),)` for **every** `q`.
- Consequently, using the deque key `(prev_count[p], prev_cost[p] - p * unit_i, prev_alloc[p])` is exact for all three priority levels.
- When comparing "use warehouse `i`" against "skip warehouse `i`" at state `q`, full tuple comparison `(count, cost, alloc)` is applied (constructing the new allocation tuple lazily only when strictly better or tied on `(count, cost)`).

## 3. Complexity Analysis

Let `W <= 30` be the number of warehouses and `Q <= 2,000` be the target quantity.

- **Time Complexity**:
  - Sorting warehouses: `O(W log W)`.
  - DP transitions: `W` layers × `Q` states, each predecessor pushed/popped from the monotonic deque at most once (`O(W * Q)` deque operations).
  - Exact tie-breaking and tuple construction can take up to `O(W)` per state update/tie, giving worst-case `O(W^2 * Q)` (`<= 1.8 * 10^6` trivial integer operations) and typical `O(W * Q)` when ties are sparse.
  - Compared to naive `O(W * Q^2)` DP (`~1.2 * 10^8`) or `O(2^W)` subset search (`~10^9`), `W = 30, Q = 2,000` completes in `< 0.1s` in pure Python.
- **Space Complexity**:
  - Two rolling DP arrays of size `Q + 1` plus the monotonic deque (at most `Q` entries), each referencing an allocation tuple of length `<= W`: **`O(W * Q)`** worst-case.
