# Task A — Complexity Analysis

Let:
- `N` = number of commands (`N <= 200,000`)
- `U` = number of distinct valid `event_id`s (`U <= N`)
- `M` = number of orders with open reservations (`qty > 0`) at the end (`M <= N`)

## Time Complexity

| Phase | Complexity | Notes |
| --- | --- | --- |
| Input parsing & validation | `O(N)` | Single pass over all lines and tokens (linear in input size). |
| Command execution (`N` commands) | `O(N)` average | Each command performs `O(1)` average hash lookups/updates on `_processed_events` (`set`) and `_reservations` (`dict`), plus `O(1)` integer arithmetic. |
| Sorting open reservations | `O(M log M)` | Only active orders (`qty > 0`) are retained and sorted lexicographically by `order_id` once at the end. |
| **Total** | **`O(N + M log M)`** | Worst case **`O(N log N)`** when `M = O(N)`. |

## Space Complexity

| Structure | Complexity | Notes |
| --- | --- | --- |
| `_processed_events` | `O(U)` | Stores every processed `event_id` (both `OK` and business-`REJECTED`). |
| `_reservations` | `O(M)` | Stores only orders with strictly positive reserved quantity; zeroed entries are deleted immediately. |
| Two-phase batch command list & output buffer | `O(N)` | Required to validate the full input before mutating state or emitting output. |
| **Total** | **`O(N)`** | Linear in the number of commands. |

## Practical Performance Note

- Quantities up to `10^12` (and cumulative totals beyond `10^17`) are handled natively by Python arbitrary-precision integers without overflow.
- Verified with a 200,000-command mixed workload in `A/test_ledger.py`, completing end-to-end in `< 1s`.
