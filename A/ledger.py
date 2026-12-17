#!/usr/bin/env python3
"""Deterministic single-SKU inventory reservation ledger.

Reads an initial stock header and command stream, validates all input before
mutating state (two-phase parse-then-execute), enforces per-order reservation
invariants and event-ID idempotency, and emits per-command results plus sorted
open reservations.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import sys
from typing import Dict, List, Optional, Sequence, Set, Tuple


class InputValidationError(ValueError):
    """Raised when input syntax, types, or domain constraints are malformed."""


class CommandType(str, Enum):
    RESERVE = "RESERVE"
    RELEASE = "RELEASE"
    SHIP = "SHIP"
    RESTOCK = "RESTOCK"


class CommandStatus(str, Enum):
    OK = "OK"
    REJECTED = "REJECTED"
    DUPLICATE = "DUPLICATE"


@dataclass(frozen=True)
class Command:
    op: CommandType
    event_id: str
    qty: int
    order_id: Optional[str] = None


@dataclass(frozen=True)
class CommandResult:
    status: CommandStatus
    on_hand: int
    reserved: int

    def format(self) -> str:
        return f"{self.status.value} {self.on_hand} {self.reserved}"


def _is_valid_ascii_token(token: str) -> bool:
    """Return True if token is a non-empty printable non-whitespace ASCII string."""
    # In ASCII, the only printable whitespace character is space (0x20);
    # control characters (\t, \n, \r, \x00, \x7f, etc.) return False for isprintable().
    return bool(token) and token.isascii() and token.isprintable() and " " not in token


def _validate_ascii_line(line: str, line_no: int) -> None:
    if not line.isascii() or not line.replace("\t", " ").isprintable():
        raise InputValidationError(
            f"Line {line_no}: line contains non-ASCII or control characters"
        )


def _parse_non_negative_int(token: str, field_name: str, line_no: int) -> int:
    # Restrict to pure ASCII digits so signs, underscores ("1_000"), and
    # non-ASCII Unicode numerals are rejected as malformed input.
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


def parse_header(line: str) -> Tuple[int, int]:
    """Parse the first line: '<initial_stock S> <command_count N>'."""
    _validate_ascii_line(line, 1)
    tokens = line.split()
    if len(tokens) != 2:
        raise InputValidationError(
            f"Line 1: expected 2 tokens (S N), got {len(tokens)}"
        )
    initial_stock = _parse_non_negative_int(tokens[0], "initial stock S", 1)
    command_count = _parse_non_negative_int(tokens[1], "command count N", 1)
    return initial_stock, command_count


def parse_command(line: str, line_no: int = 1) -> Command:
    """Parse and validate a single command line without mutating any state."""
    _validate_ascii_line(line, line_no)
    tokens = line.split()
    if not tokens:
        raise InputValidationError(f"Line {line_no}: empty command line")

    op_token = tokens[0]
    try:
        op = CommandType(op_token)
    except ValueError as exc:
        raise InputValidationError(
            f"Line {line_no}: unknown command {op_token!r}"
        ) from exc

    if op is CommandType.RESTOCK:
        if len(tokens) != 3:
            raise InputValidationError(
                f"Line {line_no}: RESTOCK expects 3 tokens, got {len(tokens)}"
            )
        event_id, qty_token = tokens[1], tokens[2]
        order_id: Optional[str] = None
    else:
        if len(tokens) != 4:
            raise InputValidationError(
                f"Line {line_no}: {op.value} expects 4 tokens, got {len(tokens)}"
            )
        event_id, order_id, qty_token = tokens[1], tokens[2], tokens[3]

    if not _is_valid_ascii_token(event_id):
        raise InputValidationError(
            f"Line {line_no}: invalid event_id {event_id!r}"
        )
    if order_id is not None and not _is_valid_ascii_token(order_id):
        raise InputValidationError(
            f"Line {line_no}: invalid order_id {order_id!r}"
        )

    qty = _parse_positive_int(qty_token, "qty", line_no)
    return Command(op=op, event_id=event_id, qty=qty, order_id=order_id)


def parse_batch(lines: Sequence[str]) -> Tuple[int, List[Command]]:
    """Parse and validate an entire input batch before any execution begins."""
    if not lines:
        raise InputValidationError("Empty input: missing header line")

    initial_stock, expected_count = parse_header(lines[0])
    command_lines = lines[1:]
    if len(command_lines) != expected_count:
        raise InputValidationError(
            f"Expected {expected_count} command line(s), got {len(command_lines)}"
        )

    commands = [
        parse_command(line, line_no=idx)
        for idx, line in enumerate(command_lines, start=2)
    ]
    return initial_stock, commands


class InventoryLedger:
    """In-memory deterministic reservation ledger for a single SKU."""

    def __init__(self, initial_stock: int) -> None:
        if isinstance(initial_stock, bool) or not isinstance(initial_stock, int) or initial_stock < 0:
            raise InputValidationError(
                f"initial_stock must be a non-negative integer, got {initial_stock!r}"
            )
        self._on_hand: int = initial_stock
        self._reserved: int = 0
        # Only track orders with strictly positive reserved quantity so
        # released/shipped orders do not accumulate in memory or open output.
        self._reservations: Dict[str, int] = {}
        self._processed_events: Set[str] = set()

    @property
    def on_hand(self) -> int:
        return self._on_hand

    @property
    def reserved(self) -> int:
        return self._reserved

    @property
    def available(self) -> int:
        return self._on_hand - self._reserved

    def open_reservations(self) -> List[Tuple[str, int]]:
        """Return active reservations (qty > 0) sorted lexicographically by order_id."""
        return sorted(self._reservations.items(), key=lambda item: item[0])

    def _validate_command(self, cmd: Command) -> None:
        """Defensively validate programmatic Command instances before state mutation."""
        if not isinstance(cmd, Command):
            raise InputValidationError(f"Expected Command instance, got {type(cmd).__name__}")
        if not isinstance(cmd.op, CommandType):
            raise InputValidationError(f"Invalid command operation: {cmd.op!r}")
        if not isinstance(cmd.event_id, str) or not _is_valid_ascii_token(cmd.event_id):
            raise InputValidationError(f"Invalid event_id: {cmd.event_id!r}")
        if isinstance(cmd.qty, bool) or not isinstance(cmd.qty, int) or cmd.qty <= 0:
            raise InputValidationError(f"qty must be a positive integer, got {cmd.qty!r}")
        if cmd.op is CommandType.RESTOCK:
            if cmd.order_id is not None:
                raise InputValidationError("RESTOCK must not specify order_id")
        else:
            if not isinstance(cmd.order_id, str) or not _is_valid_ascii_token(cmd.order_id):
                raise InputValidationError(f"Invalid order_id: {cmd.order_id!r}")

    def apply(self, cmd: Command) -> CommandResult:
        """Execute one command atomically and return its result."""
        # Input validation runs before idempotency checks so malformed input is
        # always rejected explicitly without recording or mutating state.
        self._validate_command(cmd)
        return self._apply_validated(cmd)

    def _apply_validated(self, cmd: Command) -> CommandResult:
        """Apply an already-validated Command."""
        if cmd.event_id in self._processed_events:
            return CommandResult(CommandStatus.DUPLICATE, self._on_hand, self._reserved)

        status: CommandStatus
        if cmd.op is CommandType.RESERVE:
            assert cmd.order_id is not None
            if cmd.qty <= self.available:
                self._reserved += cmd.qty
                self._reservations[cmd.order_id] = (
                    self._reservations.get(cmd.order_id, 0) + cmd.qty
                )
                status = CommandStatus.OK
            else:
                status = CommandStatus.REJECTED

        elif cmd.op is CommandType.RELEASE:
            assert cmd.order_id is not None
            current = self._reservations.get(cmd.order_id, 0)
            if cmd.qty <= current:
                remaining = current - cmd.qty
                if remaining == 0:
                    del self._reservations[cmd.order_id]
                else:
                    self._reservations[cmd.order_id] = remaining
                self._reserved -= cmd.qty
                status = CommandStatus.OK
            else:
                status = CommandStatus.REJECTED

        elif cmd.op is CommandType.SHIP:
            assert cmd.order_id is not None
            current = self._reservations.get(cmd.order_id, 0)
            if cmd.qty <= current:
                remaining = current - cmd.qty
                if remaining == 0:
                    del self._reservations[cmd.order_id]
                else:
                    self._reservations[cmd.order_id] = remaining
                self._reserved -= cmd.qty
                self._on_hand -= cmd.qty
                status = CommandStatus.OK
            else:
                status = CommandStatus.REJECTED

        else:  # CommandType.RESTOCK
            self._on_hand += cmd.qty
            status = CommandStatus.OK

        # Both OK and business-REJECTED operations count as processed for idempotency.
        self._processed_events.add(cmd.event_id)
        return CommandResult(status, self._on_hand, self._reserved)

    def process_line(self, line: str, line_no: int = 1) -> CommandResult:
        """Parse and apply a single command line atomically."""
        cmd = parse_command(line, line_no=line_no)
        return self._apply_validated(cmd)


def format_open_reservations(open_items: Sequence[Tuple[str, int]]) -> List[str]:
    """Format open reservations section: 'OPEN <count>' followed by '<order_id> <qty>' lines."""
    output = [f"OPEN {len(open_items)}"]
    output.extend(f"{order_id} {qty}" for order_id, qty in open_items)
    return output


def _split_input_lines(input_text: str) -> List[str]:
    """Split text on LF/CRLF only, preserving any stray empty lines for validation."""
    if not input_text:
        return []
    normalized = input_text.replace("\r\n", "\n")
    if normalized.endswith("\n"):
        normalized = normalized[:-1]
    return normalized.split("\n")


def run_ledger(input_text: str) -> str:
    """Validate and process a full input payload, returning the formatted output."""
    lines = _split_input_lines(input_text)
    # Validate the entire batch first so malformed input causes zero partial state changes.
    initial_stock, commands = parse_batch(lines)

    ledger = InventoryLedger(initial_stock)
    output_lines = [ledger._apply_validated(cmd).format() for cmd in commands]
    output_lines.extend(format_open_reservations(ledger.open_reservations()))
    return "\n".join(output_lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1:
        sys.stderr.write("Usage: ledger.py [input_file]\n")
        return 2

    try:
        if len(args) == 1:
            with open(args[0], "r", encoding="utf-8") as fh:
                input_text = fh.read()
        else:
            input_text = sys.stdin.read()

        output_text = run_ledger(input_text)
    except (InputValidationError, OSError, UnicodeDecodeError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1

    sys.stdout.write(output_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
