"""Comprehensive unit, edge-case, replay, CLI, and scale tests for Task A."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

# Allow running via `python3 -m unittest discover -s A` or `python3 A/test_ledger.py`
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ledger import (  # noqa: E402
    Command,
    CommandStatus,
    CommandType,
    InputValidationError,
    InventoryLedger,
    run_ledger,
)

LEDGER_SCRIPT = Path(__file__).resolve().parent / "ledger.py"


class TestPromptExampleAndCoreRules(unittest.TestCase):
    def test_prompt_example_exact_output(self) -> None:
        sample_input = "\n".join(
            [
                "10 6",
                "RESERVE e1 o100 4",
                "RESERVE e2 o200 7",
                "SHIP e3 o100 2",
                "RELEASE e4 o100 2",
                "RESTOCK e5 3",
                "RESERVE e2 o999 1",
            ]
        )
        expected_output = (
            "\n".join(
                [
                    "OK 10 4",
                    "REJECTED 10 4",
                    "OK 8 2",
                    "OK 8 0",
                    "OK 11 0",
                    "DUPLICATE 11 0",
                    "OPEN 0",
                ]
            )
            + "\n"
        )
        self.assertEqual(run_ledger(sample_input), expected_output)

    def test_open_reservations_ordered_lexicographically(self) -> None:
        payload = "\n".join(
            [
                "100 6",
                "RESERVE e1 o2 5",
                "RESERVE e2 o10 7",
                "RESERVE e3 A1 3",
                "RESERVE e4 o2 4",
                "RESERVE e5 a1 2",
                "RELEASE e6 A1 3",
            ]
        )
        expected = (
            "\n".join(
                [
                    "OK 100 5",
                    "OK 100 12",
                    "OK 100 15",
                    "OK 100 19",
                    "OK 100 21",
                    "OK 100 18",
                    "OPEN 3",
                    "a1 2",
                    "o10 7",
                    "o2 9",
                ]
            )
            + "\n"
        )
        self.assertEqual(run_ledger(payload), expected)

    def test_zero_initial_stock_and_exact_boundary_operations(self) -> None:
        payload = "\n".join(
            [
                "0 6",
                "RESERVE e1 o1 1",
                "RESTOCK e2 5",
                "RESERVE e3 o1 5",
                "RESERVE e4 o2 1",
                "SHIP e5 o1 5",
                "RELEASE e6 o1 1",
            ]
        )
        expected = (
            "\n".join(
                [
                    "REJECTED 0 0",
                    "OK 5 0",
                    "OK 5 5",
                    "REJECTED 5 5",
                    "OK 0 0",
                    "REJECTED 0 0",
                    "OPEN 0",
                ]
            )
            + "\n"
        )
        self.assertEqual(run_ledger(payload), expected)

    def test_release_and_ship_enforce_per_order_reservation_limit(self) -> None:
        # Global reserved is 10 (o1=4, o2=6), but o1 cannot ship or release 5.
        payload = "\n".join(
            [
                "10 6",
                "RESERVE e1 o1 4",
                "RESERVE e2 o2 6",
                "RELEASE e3 o1 5",
                "SHIP e4 o1 5",
                "RELEASE e5 unknown_order 1",
                "SHIP e6 unknown_order 1",
            ]
        )
        expected = (
            "\n".join(
                [
                    "OK 10 4",
                    "OK 10 10",
                    "REJECTED 10 10",
                    "REJECTED 10 10",
                    "REJECTED 10 10",
                    "REJECTED 10 10",
                    "OPEN 2",
                    "o1 4",
                    "o2 6",
                ]
            )
            + "\n"
        )
        self.assertEqual(run_ledger(payload), expected)

    def test_large_quantities_up_to_and_beyond_1e12(self) -> None:
        big = 10**12
        payload = "\n".join(
            [
                f"{big} 5",
                f"RESTOCK e1 {big}",
                f"RESERVE e2 o1 {big}",
                f"RESERVE e3 o2 {big}",
                f"SHIP e4 o1 {big}",
                f"RELEASE e5 o2 {big - 1}",
            ]
        )
        expected = (
            "\n".join(
                [
                    f"OK {2 * big} 0",
                    f"OK {2 * big} {big}",
                    f"OK {2 * big} {2 * big}",
                    f"OK {big} {big}",
                    f"OK {big} 1",
                    "OPEN 1",
                    "o2 1",
                ]
            )
            + "\n"
        )
        self.assertEqual(run_ledger(payload), expected)

    def test_zero_commands_and_crlf_line_endings(self) -> None:
        self.assertEqual(run_ledger("42 0\r\n"), "OPEN 0\n")
        payload = "10 2\r\nRESERVE e1 o1 3\r\nSHIP e2 o1 1\r\n"
        self.assertEqual(
            run_ledger(payload),
            "OK 10 3\nOK 9 2\nOPEN 1\no1 2\n",
        )


class TestIdempotencyAndReplay(unittest.TestCase):
    def test_replay_successful_events_across_all_command_types(self) -> None:
        payload = "\n".join(
            [
                "10 8",
                "RESERVE e1 o1 6",
                "RESERVE e1 o1 6",
                "SHIP e2 o1 2",
                "SHIP e2 o1 2",
                "RELEASE e3 o1 1",
                "RELEASE e3 o1 1",
                "RESTOCK e4 5",
                "RESTOCK e4 5",
            ]
        )
        expected = (
            "\n".join(
                [
                    "OK 10 6",
                    "DUPLICATE 10 6",
                    "OK 8 4",
                    "DUPLICATE 8 4",
                    "OK 8 3",
                    "DUPLICATE 8 3",
                    "OK 13 3",
                    "DUPLICATE 13 3",
                    "OPEN 1",
                    "o1 3",
                ]
            )
            + "\n"
        )
        self.assertEqual(run_ledger(payload), expected)

    def test_replay_rejected_events_stays_duplicate_even_when_conditions_change(self) -> None:
        payload = "\n".join(
            [
                "2 9",
                "RESERVE e_res o1 5",     # REJECTED (only 2 available)
                "SHIP e_ship o1 1",       # REJECTED (0 reserved for o1)
                "RELEASE e_rel o1 1",     # REJECTED (0 reserved for o1)
                "RESTOCK e_add 10",       # OK -> on_hand=12
                "RESERVE e_ok o1 4",      # OK -> reserved=4
                "RESERVE e_res o1 5",     # DUPLICATE despite enough stock now
                "SHIP e_ship o1 1",       # DUPLICATE despite o1 having 4 reserved
                "RELEASE e_rel o1 1",     # DUPLICATE despite o1 having 4 reserved
                "RESTOCK e_res 100",      # DUPLICATE even with different op/payload
            ]
        )
        expected = (
            "\n".join(
                [
                    "REJECTED 2 0",
                    "REJECTED 2 0",
                    "REJECTED 2 0",
                    "OK 12 0",
                    "OK 12 4",
                    "DUPLICATE 12 4",
                    "DUPLICATE 12 4",
                    "DUPLICATE 12 4",
                    "DUPLICATE 12 4",
                    "OPEN 1",
                    "o1 4",
                ]
            )
            + "\n"
        )
        self.assertEqual(run_ledger(payload), expected)

    def test_deterministic_full_stream_replay(self) -> None:
        payload = "\n".join(
            [
                "20 7",
                "RESERVE e1 o2 8",
                "RESERVE e2 o1 15",
                "RESTOCK e3 10",
                "RESERVE e4 o1 15",
                "SHIP e5 o2 3",
                "RESERVE e2 o1 1",
                "RELEASE e6 o1 5",
            ]
        )
        first = run_ledger(payload)
        second = run_ledger(payload)
        self.assertEqual(first, second)


class TestMalformedInputAndAtomicity(unittest.TestCase):
    def test_malformed_batch_inputs_rejected(self) -> None:
        bad_inputs = [
            "",
            "\n",
            "10",
            "10 1 2",
            "-1 0",
            "10 -1",
            "+10 0",
            "1_000 0",
            "ten 1\nRESTOCK e1 1",
            "10 2\nRESTOCK e1 1",                         # fewer lines than N
            "10 1\nRESTOCK e1 1\nRESTOCK e2 1",           # more lines than N
            "10 1\nRESTOCK e1 1\n\n",                     # trailing blank line
            "10 1\n",                                     # empty command line
            "10 1\nUNKNOWN e1 o1 1",                      # unknown op
            "10 1\nreserve e1 o1 1",                      # lowercase op
            "10 1\nRESERVE e1 o1 0",                      # zero qty
            "10 1\nRESERVE e1 o1 -5",                     # negative qty
            "10 1\nRESERVE e1 o1 +5",                     # signed qty
            "10 1\nRESERVE e1 o1 1.5",                    # float qty
            "10 1\nRESERVE e1 o1 1_0",                    # underscored qty
            "10 1\nRESERVE e1 o1",                        # missing qty
            "10 1\nRESERVE e1 o1 5 extra",                # extra token
            "10 1\nRESTOCK e1 o1 5",                      # order_id on RESTOCK
            "10 1\nRESTOCK e1",                           # missing qty on RESTOCK
            "10 1\nRESERVE e1 订单 5",                    # non-ASCII order_id
            "10 1\nRESERVE 事件1 o1 5",                   # non-ASCII event_id
            "10 1\nRESERVE e1 o1 ١٢",                     # Unicode digits
            "10 1\nRESERVE e1\x00 o1 5",                  # NUL control char
            "10 1\nRESERVE e1\x0bo1 5",                   # vertical tab control char
        ]
        for payload in bad_inputs:
            with self.subTest(payload=payload):
                with self.assertRaises(InputValidationError):
                    run_ledger(payload)

    def test_single_command_malformed_causes_no_partial_state_change(self) -> None:
        ledger = InventoryLedger(10)
        res = ledger.process_line("RESERVE e1 o1 4", line_no=2)
        self.assertEqual(res.status, CommandStatus.OK)

        # Malformed command with a NEW event_id must not pollute processed_events or state.
        with self.assertRaises(InputValidationError):
            ledger.process_line("RESERVE e_bad o1 0", line_no=3)
        self.assertEqual(ledger.on_hand, 10)
        self.assertEqual(ledger.reserved, 4)
        self.assertEqual(ledger.open_reservations(), [("o1", 4)])

        # Since e_bad failed input validation, using e_bad later with valid input succeeds.
        res_after = ledger.process_line("RESERVE e_bad o2 2", line_no=4)
        self.assertEqual(res_after.status, CommandStatus.OK)
        self.assertEqual(ledger.reserved, 6)

        # Malformed command reusing an ALREADY processed event_id must still raise.
        with self.assertRaises(InputValidationError):
            ledger.process_line("RESERVE e1 o1 -3", line_no=5)
        self.assertEqual(ledger.on_hand, 10)
        self.assertEqual(ledger.reserved, 6)
        self.assertEqual(ledger.open_reservations(), [("o1", 4), ("o2", 2)])

    def test_programmatic_api_validation(self) -> None:
        with self.assertRaises(InputValidationError):
            InventoryLedger(-1)
        with self.assertRaises(InputValidationError):
            InventoryLedger(True)  # type: ignore[arg-type]

        ledger = InventoryLedger(5)
        invalid_cmds = [
            Command(CommandType.RESERVE, "", 1, "o1"),
            Command(CommandType.RESERVE, "e 1", 1, "o1"),
            Command(CommandType.RESERVE, "e1", 0, "o1"),
            Command(CommandType.RESERVE, "e1", True, "o1"),  # type: ignore[arg-type]
            Command(CommandType.RESERVE, "e1", 1, None),
            Command(CommandType.RESTOCK, "e1", 1, "o1"),
        ]
        for cmd in invalid_cmds:
            with self.subTest(cmd=cmd):
                with self.assertRaises(InputValidationError):
                    ledger.apply(cmd)
        self.assertEqual(ledger.on_hand, 5)
        self.assertEqual(ledger.reserved, 0)


class TestCLI(unittest.TestCase):
    def test_cli_stdin_and_file_mode(self) -> None:
        self.assertTrue(os.access(LEDGER_SCRIPT, os.X_OK), "ledger.py must be executable")
        sample = "10 2\nRESERVE e1 o1 4\nSHIP e2 o1 2\n"
        expected = "OK 10 4\nOK 8 2\nOPEN 1\no1 2\n"

        proc_stdin = subprocess.run(
            [str(LEDGER_SCRIPT)],
            input=sample,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc_stdin.returncode, 0)
        self.assertEqual(proc_stdin.stdout, expected)
        self.assertEqual(proc_stdin.stderr, "")

        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
            tf.write(sample)
            temp_path = tf.name
        try:
            proc_file = subprocess.run(
                [sys.executable, str(LEDGER_SCRIPT), temp_path],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc_file.returncode, 0)
            self.assertEqual(proc_file.stdout, expected)
            self.assertEqual(proc_file.stderr, "")
        finally:
            os.unlink(temp_path)

    def test_cli_malformed_last_line_emits_no_partial_stdout(self) -> None:
        bad_payload = "10 3\nRESERVE e1 o1 4\nRESTOCK e2 5\nSHIP e3 o1 0\n"
        proc = subprocess.run(
            [sys.executable, str(LEDGER_SCRIPT)],
            input=bad_payload,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, "")
        self.assertIn("Line 4", proc.stderr)


class TestScalePerformance(unittest.TestCase):
    def test_200k_commands_scale_and_invariants(self) -> None:
        n = 200_000
        lines = [f"1000000 {n}"]
        # Mix of RESERVE, SHIP, RELEASE, RESTOCK, REJECTED, and DUPLICATE events.
        for i in range(n):
            mod = i % 5
            if mod == 0:
                lines.append(f"RESERVE e{i} o{i % 2000} 3")
            elif mod == 1:
                lines.append(f"SHIP e{i} o{(i - 1) % 2000} 1")
            elif mod == 2:
                lines.append(f"RELEASE e{i} o{(i - 2) % 2000} 1")
            elif mod == 3:
                lines.append(f"RESTOCK e{i} 2")
            else:
                # Replay previous RESERVE event_id
                lines.append(f"RESERVE e{i - 4} o{i % 2000} 99")

        payload = "\n".join(lines) + "\n"
        start = time.perf_counter()
        output = run_ledger(payload)
        elapsed = time.perf_counter() - start

        out_lines = output.splitlines()
        self.assertGreater(len(out_lines), n)
        open_header = out_lines[n]
        self.assertTrue(open_header.startswith("OPEN "))
        open_count = int(open_header.split()[1])
        open_entries = out_lines[n + 1 :]
        self.assertEqual(len(open_entries), open_count)

        # Verify final invariant: reserved == sum(open_reservations)
        last_status = out_lines[n - 1].split()
        final_on_hand = int(last_status[1])
        final_reserved = int(last_status[2])
        total_open = sum(int(entry.split()[1]) for entry in open_entries)
        self.assertEqual(total_open, final_reserved)
        self.assertGreaterEqual(final_on_hand, final_reserved)
        # Ensure comfortable headroom under interactive / CI limits.
        self.assertLess(elapsed, 5.0, f"200k commands took {elapsed:.2f}s")


if __name__ == "__main__":
    unittest.main()
