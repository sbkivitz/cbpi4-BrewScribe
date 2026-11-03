"""Clock provenance without changing the host's time or requiring a network."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)
SYNC_STATES = frozenset({"unknown", "unsynchronized", "synchronized"})
_PROCESS_CLOCK_ID = str(uuid4())


def normalize_instant(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("A timestamp must be an ISO 8601 string with a time zone")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("A timestamp must include its time zone")
    try:
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace(
            "+00:00", "Z"
        )
    except OverflowError as error:
        raise ValueError("The timestamp is outside the supported UTC date range") from error


def validate_clock_context(value: dict) -> dict:
    if not isinstance(value, dict) or set(value) != {"clock_id", "monotonic_ms"}:
        raise ValueError("Clock context requires only clock_id and monotonic_ms")
    clock_id = value["clock_id"]
    if not isinstance(clock_id, str):
        raise ValueError("Clock ID must be a UUID string")
    clock_id = str(UUID(clock_id))
    monotonic_ms = value["monotonic_ms"]
    if (
        isinstance(monotonic_ms, bool)
        or not isinstance(monotonic_ms, int)
        or not 0 <= monotonic_ms <= 9007199254740991
    ):
        raise ValueError("Monotonic milliseconds must be a nonnegative JSON-safe integer")
    return {"clock_id": clock_id, "monotonic_ms": monotonic_ms}


@lru_cache(maxsize=1)
def host_clock_id() -> str:
    if sys.platform.startswith("linux"):
        try:
            return str(UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip()))
        except (OSError, ValueError):
            logger.warning("Cannot read the OS boot ID; elapsed time will be scoped to this process")
    # Do not infer a boot identity from a possibly incorrect wall clock.
    return _PROCESS_CLOCK_ID


class UnknownSyncProbe:
    def status(self) -> str:
        return "unknown"

    def invalidate(self):
        pass


class SystemSyncProbe:
    """Observe systemd's NTP status locally; never initiate synchronization."""

    def __init__(self):
        self.command = shutil.which("timedatectl") if sys.platform.startswith("linux") else None
        self._next_check = 0.0
        self._state = "unknown"
        self._lock = threading.Lock()

    def status(self) -> str:
        if self.command is None:
            return "unknown"
        with self._lock:
            now = time.monotonic()
            if now < self._next_check:
                return self._state
            self._next_check = now + 10
            try:
                result = subprocess.run(
                    [self.command, "show", "--property=NTPSynchronized", "--value"],
                    capture_output=True, text=True, timeout=0.5, check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                logger.warning("Cannot determine host NTP status; recording time as unknown")
                self._state = "unknown"
                return self._state
            value = result.stdout.strip().lower()
            if result.returncode == 0 and value in {"yes", "no"}:
                self._state = "synchronized" if value == "yes" else "unsynchronized"
            else:
                logger.warning("Host NTP status was unavailable; recording time as unknown")
                self._state = "unknown"
            return self._state

    def invalidate(self):
        with self._lock:
            self._next_check = 0.0
            self._state = "unknown"


@dataclass(frozen=True)
class ClockReading:
    clock_id: str
    monotonic_ms: int
    wall_time: str
    sync_state: str

    def __post_init__(self):
        context = validate_clock_context(self.context())
        object.__setattr__(self, "clock_id", context["clock_id"])
        object.__setattr__(self, "wall_time", normalize_instant(self.wall_time))
        if self.sync_state not in SYNC_STATES:
            raise ValueError("Unknown clock synchronization state")

    def context(self) -> dict:
        return {"clock_id": self.clock_id, "monotonic_ms": self.monotonic_ms}


class ClockSource:
    def __init__(
        self,
        wall_clock: Optional[Callable[[], datetime]] = None,
        monotonic_ms: Optional[Callable[[], int]] = None,
        clock_id: Optional[str] = None,
        sync_probe=None,
    ):
        self.wall_clock = wall_clock or (lambda: datetime.now(timezone.utc))
        self.monotonic_ms = monotonic_ms or (lambda: time.monotonic_ns() // 1_000_000)
        self.clock_id = host_clock_id() if clock_id is None else str(UUID(clock_id))
        # A supplied wall clock may be a simulation, not the host's real clock.
        self.sync_probe = sync_probe if sync_probe is not None else (
            UnknownSyncProbe() if wall_clock is not None else SystemSyncProbe()
        )

    def capture(self) -> ClockReading:
        state = self.sync_probe.status()
        before = self.monotonic_ms()
        wall_time = self.wall_clock().isoformat()
        after = self.monotonic_ms()
        if after < before:
            raise ValueError("The monotonic clock moved backward while capturing time")
        return ClockReading(self.clock_id, (before + after) // 2, wall_time, state)

    def invalidate_synchronization(self):
        self.sync_probe.invalidate()


class ClockIntervalUnavailable(ValueError):
    """Elapsed time crosses a boot/runtime boundary and cannot be measured."""


def elapsed_seconds(previous_clock: dict, current_clock: dict) -> float:
    previous = validate_clock_context(previous_clock)
    current = validate_clock_context(current_clock)
    if previous["clock_id"] != current["clock_id"]:
        raise ClockIntervalUnavailable(
            "Readings cross different boots or client runtimes; elapsed outage time is unknown"
        )
    difference = current["monotonic_ms"] - previous["monotonic_ms"]
    if difference < 0:
        raise ValueError("The monotonic reading moved backward within the same clock")
    return difference / 1000
