"""Persistent batch records with retry-safe ingestion of disconnected entries."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional
from uuid import UUID, uuid4

from .clocks import ClockReading, ClockSource, normalize_instant, validate_clock_context
from .recipes import checkpoint, recipe_definition, recipe_identity


class ConflictError(ValueError):
    """The operation would overwrite another entry or open a second brew day."""


class NotFoundError(LookupError):
    """The requested brew day does not exist."""


class NotOpenError(ConflictError):
    """The brew log named isn't the open one. open_day_id is the open log's ID, or None when no log is open."""

    def __init__(self, open_day_id: Optional[str]):
        super().__init__("Only the open brew log takes this entry")
        self.open_day_id = open_day_id


ENTRY_KINDS = frozenset(
    {"volume", "gravity", "ph", "addition", "note", "withdrawal", "sensor", "step", "equipment", "calibration"}
)
# What the brewer records by hand, and so what a correction or a withdrawal may refer to.
MANUAL_KINDS = frozenset({"volume", "gravity", "ph", "addition", "note"})
# Leaving a finished brew out of Past brews' BeerSmith figures, or counting it again: a new entry each time, never an
# edit. The latest one says which way the brew stands. Only a finished brew takes them, and only through
# append_history, so a brew-day sync can't add one.
HISTORY_KIND = "history"
HISTORY_ACTIONS = ("leave_out", "count_again")
HISTORY_REASON_LIMIT = 200
# The stage whose volume is the sparge water: saving one ends the wait of the HLT's level kept before the sparge.
SPARGE_WATER = "sparge_water"


def superseded_entries(entries) -> dict:
    """Entries taken back by a later entry: {entry_id: ("replaced" or "withdrawn", the later entry's ID)}.

    The log is never edited. A correction is a new entry naming the one it replaces; Undo and
    Withdraw add a "withdrawal" entry naming what they take back. All of them stay in the log and the report, but
    readings, calculations and recipe checkpoints use neither a replaced nor a withdrawn entry. Takes stored entries
    or their dictionaries.
    """
    gone = {}
    for entry in entries:
        kind, data, entry_id = (
            (entry.get("kind"), entry.get("data"), entry.get("entry_id")) if isinstance(entry, dict)
            else (getattr(entry, "kind", None), getattr(entry, "data", None), getattr(entry, "entry_id", None))
        )
        data = data or {}
        if kind == "withdrawal":
            for target in data.get("withdraws") or ():
                gone.setdefault(target, ("withdrawn", entry_id))
        elif kind in MANUAL_KINDS and data.get("replaces"):
            gone.setdefault(data["replaces"], ("replaced", entry_id))
    return gone


def _text(value: str, label: str, limit: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} must be nonempty text of at most {limit} characters")
    return value


def _identifier(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("An entry or brew-day ID must be a UUID string")
    return str(UUID(value))


def _instant(value: str) -> str:
    return normalize_instant(value)


def _json_object(value: dict) -> str:
    if not isinstance(value, dict):
        raise ValueError("Entry data and recipe, target, and equipment snapshots must be objects")
    _check_json_keys(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _check_json_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object keys must be strings")
            _check_json_keys(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _check_json_keys(child)


def _same_json(left, right):
    """Browser JSON round trips merge integral floats with integers, not booleans."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, dict):
        return (
            isinstance(right, dict) and left.keys() == right.keys()
            and all(_same_json(value, right[key]) for key, value in left.items())
        )
    if isinstance(left, list):
        return (
            isinstance(right, list) and len(left) == len(right)
            and all(_same_json(first, second) for first, second in zip(left, right))
        )
    return left == right


def _another_recipe(data):
    """Whether a step entry's data marks where another recipe began in a log: a recipe observed, other than the same
    recipe seen again with changed settings."""
    return data.get("event") == "recipe_observed" and not data.get("settings_changed")


def _same_identifier(value, identifier: str) -> bool:
    """Whether value, as an entry may hold it (any case, braces), is the UUID identifier."""
    try:
        return _identifier(value) == identifier
    except ValueError:
        return False


@dataclass(frozen=True)
class Entry:
    entry_id: str
    kind: str
    occurred_at: str
    source_id: str
    data: dict
    source_clock: Optional[dict] = None


@dataclass(frozen=True)
class StoredEntry:
    sequence: int
    entry_id: str
    day_id: str
    kind: str
    occurred_at: str
    received_at: str
    source_id: str
    data: dict
    timing: Optional[dict] = None


@dataclass(frozen=True)
class BrewDay:
    day_id: str
    name: str
    origin: str
    status: str
    started_at: str
    finished_at: Optional[str]
    finish_reason: Optional[str]
    interruption_count: int
    recipe: dict
    targets: dict
    equipment: dict


class BrewDayStore:
    """One file per installation, shared by every browser client.

    Received order is independent of the clocks used to timestamp measurements.
    A client must retain its entry IDs and timestamps when retrying an upload.
    """

    def __init__(
        self, path: Path, clock: Optional[Callable[[], datetime]] = None,
        time_source: Optional[ClockSource] = None,
    ):
        self.path = Path(path)
        if str(self.path) == ":memory:":
            raise ValueError("Brew-day collection requires a persistent database file")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if clock is not None and time_source is not None:
            raise ValueError("Supply clock or time_source, not both")
        self.time_source = time_source if time_source is not None else ClockSource(wall_clock=clock)
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4, 5):
                raise ValueError(f"Unsupported BrewScribe database version: {version}")
            if version == 0:
                db.execute(
                    """CREATE TABLE brew_days (
                        day_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        origin TEXT NOT NULL,
                        status TEXT NOT NULL
                            CHECK(status IN ('active', 'interrupted', 'finished')),
                        started_at TEXT NOT NULL,
                        finished_at TEXT,
                        finish_reason TEXT,
                        interruption_count INTEGER NOT NULL DEFAULT 0,
                        recipe TEXT NOT NULL,
                        targets TEXT NOT NULL,
                        equipment TEXT NOT NULL
                    )"""
                )
                db.execute(
                    """CREATE UNIQUE INDEX one_open_brew_day
                       ON brew_days((1)) WHERE status != 'finished'"""
                )
                db.execute(
                    """CREATE TABLE entries (
                        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                        entry_id TEXT NOT NULL UNIQUE,
                        day_id TEXT NOT NULL REFERENCES brew_days(day_id),
                        kind TEXT NOT NULL,
                        occurred_at TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        source_id TEXT NOT NULL,
                        data TEXT NOT NULL
                    )"""
                )
                db.execute("CREATE INDEX entries_by_day ON entries(day_id, sequence)")
            if version < 2:
                db.execute(
                    """CREATE TABLE entry_timing (
                        entry_id TEXT PRIMARY KEY REFERENCES entries(entry_id),
                        received_clock TEXT NOT NULL,
                        source_clock TEXT,
                        source_clock_trusted INTEGER NOT NULL
                            CHECK(source_clock_trusted IN (0, 1))
                    )"""
                )
                db.execute(
                    """CREATE TABLE clock_observations (
                        revision INTEGER PRIMARY KEY AUTOINCREMENT,
                        clock_id TEXT NOT NULL,
                        monotonic_ms INTEGER NOT NULL,
                        wall_time TEXT NOT NULL,
                        sync_state TEXT NOT NULL,
                        reason TEXT NOT NULL
                    )"""
                )
                db.execute(
                    "CREATE INDEX clock_anchors ON clock_observations(clock_id, sync_state, monotonic_ms)"
                )
                db.execute("PRAGMA user_version=2")
            if version < 3:
                db.execute(
                    """CREATE TABLE temperature_boundaries (
                        day_id TEXT PRIMARY KEY REFERENCES brew_days(day_id),
                        start_boundary TEXT NOT NULL,
                        end_boundary TEXT
                    )"""
                )
                db.execute("PRAGMA user_version=3")
            if version < 4:
                db.execute(
                    """CREATE TABLE recipe_tracking (
                        day_id TEXT PRIMARY KEY REFERENCES brew_days(day_id),
                        snapshot TEXT NOT NULL
                    )"""
                )
                db.execute(
                    """CREATE TABLE recipe_prompts (
                        prompt_id TEXT PRIMARY KEY REFERENCES entries(entry_id),
                        day_id TEXT NOT NULL REFERENCES brew_days(day_id),
                        data TEXT NOT NULL,
                        status TEXT NOT NULL CHECK(status IN ('pending', 'dismissed'))
                    )"""
                )
                db.execute("CREATE INDEX recipe_prompts_by_day ON recipe_prompts(day_id)")
                db.execute("PRAGMA user_version=4")
            if version < 5:
                # The HLT's level before the sparge, kept for a brew log until the level after: never an entry. kept is
                # 1 until a Sparge water volume is saved in that log or the log closes. The row stays after that, so the
                # same level sent again is still known.
                db.execute(
                    """CREATE TABLE kept_levels (
                        day_id TEXT PRIMARY KEY REFERENCES brew_days(day_id),
                        data TEXT NOT NULL,
                        kept INTEGER NOT NULL CHECK(kept IN (0, 1))
                    )"""
                )
                db.execute("PRAGMA user_version=5")

    @contextmanager
    def _connection(self, write: bool = False):
        db = sqlite3.connect(str(self.path), timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def _day(row) -> BrewDay:
        return BrewDay(
            **{
                key: json.loads(row[key]) if key in {"recipe", "targets", "equipment"} else row[key]
                for key in row.keys()
            }
        )

    def _entry(self, db, row) -> StoredEntry:
        saved = db.execute(
            "SELECT * FROM entry_timing WHERE entry_id=?", (row["entry_id"],)
        ).fetchone()
        timing = None
        if saved is not None:
            received_clock = json.loads(saved["received_clock"])
            source_clock = (
                None if saved["source_clock"] is None else json.loads(saved["source_clock"])
            )
            timing = {
                "received_clock": received_clock,
                "source_clock": source_clock,
                "source_clock_trusted": bool(saved["source_clock_trusted"]),
                "estimated_received_at": self._estimate(db, received_clock),
                "estimated_occurred_at": None,
                "received_time_quality": (
                    "synchronized" if received_clock["sync_state"] == "synchronized" else "uncertain"
                ),
                "occurred_time_quality": "client_reported",
            }
            if timing["estimated_received_at"] is not None:
                timing["received_time_quality"] = "estimated"
            if source_clock is not None and saved["source_clock_trusted"]:
                source_state = (
                    received_clock["sync_state"] if source_clock == {
                        "clock_id": received_clock["clock_id"],
                        "monotonic_ms": received_clock["monotonic_ms"],
                    } else "unknown"
                )
                timing["estimated_occurred_at"] = self._estimate(
                    db, {**source_clock, "wall_time": row["occurred_at"], "sync_state": source_state}
                )
                timing["occurred_time_quality"] = (
                    "synchronized" if source_state == "synchronized" else "uncertain"
                )
                if timing["estimated_occurred_at"] is not None:
                    timing["occurred_time_quality"] = "estimated"
        return StoredEntry(
            **{key: json.loads(row[key]) if key == "data" else row[key] for key in row.keys()},
            timing=timing,
        )

    @staticmethod
    def _estimate(db, reading: dict) -> Optional[str]:
        if reading["sync_state"] == "synchronized":
            return None
        anchor = db.execute(
            """SELECT * FROM clock_observations
               WHERE clock_id=? AND sync_state='synchronized'
               ORDER BY ABS(monotonic_ms - ?), revision DESC LIMIT 1""",
            (reading["clock_id"], reading["monotonic_ms"]),
        ).fetchone()
        if anchor is None:
            return None
        anchor_time = datetime.fromisoformat(anchor["wall_time"].replace("Z", "+00:00"))
        try:
            estimated = anchor_time + timedelta(
                milliseconds=reading["monotonic_ms"] - anchor["monotonic_ms"]
            )
        except OverflowError as error:
            raise ValueError("The estimated timestamp is outside the supported date range") from error
        return _instant(estimated.isoformat())

    def _record_clock(self, db, reading: ClockReading) -> ClockReading:
        previous = db.execute(
            """SELECT * FROM clock_observations WHERE clock_id=? AND monotonic_ms<=?
               ORDER BY monotonic_ms DESC, revision DESC LIMIT 1""",
            (reading.clock_id, reading.monotonic_ms),
        ).fetchone()
        reason = "first_observation"
        if previous is not None:
            difference = reading.monotonic_ms - previous["monotonic_ms"]
            previous_wall = datetime.fromisoformat(previous["wall_time"].replace("Z", "+00:00"))
            current_wall = datetime.fromisoformat(reading.wall_time.replace("Z", "+00:00"))
            wall_elapsed_ms = (current_wall - previous_wall).total_seconds() * 1000
            if abs(wall_elapsed_ms - difference) > 2000:
                reason = "wall_clock_step"
                if reading.sync_state == "synchronized":
                    reading = replace(reading, sync_state="unknown")
                    self.time_source.invalidate_synchronization()
            elif previous["sync_state"] != reading.sync_state:
                reason = "synchronization_changed"
            elif difference >= 60_000 and reading.sync_state == "synchronized":
                reason = "synchronized_anchor"
            else:
                return reading
        db.execute(
            """INSERT INTO clock_observations
               (clock_id, monotonic_ms, wall_time, sync_state, reason)
               VALUES (?, ?, ?, ?, ?)""",
            (
                reading.clock_id, reading.monotonic_ms, reading.wall_time,
                reading.sync_state, reason,
            ),
        )
        return reading

    def observe_clock(self) -> dict:
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            reading = self._record_clock(db, reading)
            return {"clock": asdict(reading), "clock_revision": self._clock_revision(db)}

    @staticmethod
    def _clock_revision(db) -> int:
        return db.execute(
            "SELECT COALESCE(MAX(revision), 0) FROM clock_observations"
        ).fetchone()[0]

    def clock_observations(self) -> list[dict]:
        with self._connection() as db:
            return [
                dict(row) for row in db.execute(
                    "SELECT * FROM clock_observations ORDER BY revision DESC LIMIT 200"
                )
            ]

    def temperature_boundaries(self, day_id: str) -> Optional[dict]:
        day_id = _identifier(day_id)
        with self._connection() as db:
            row = db.execute(
                "SELECT * FROM temperature_boundaries WHERE day_id=?", (day_id,)
            ).fetchone()
            return None if row is None else {
                "start": json.loads(row["start_boundary"]),
                "end": None if row["end_boundary"] is None else json.loads(row["end_boundary"]),
            }

    @staticmethod
    def _require_day(db, day_id: str):
        row = db.execute("SELECT * FROM brew_days WHERE day_id=?", (day_id,)).fetchone()
        if row is None:
            raise NotFoundError("The brew-day record does not exist")
        return row

    def _insert_entry(
        self, db, day_id: str, entry: Entry, received_clock: ClockReading,
        source_clock_trusted: bool = False,
    ) -> StoredEntry:
        entry_id = _identifier(entry.entry_id)
        if entry.kind not in ENTRY_KINDS | {"lifecycle", HISTORY_KIND}:
            raise ValueError("Unknown brew-day entry kind")
        values = (
            day_id,
            entry.kind,
            _instant(entry.occurred_at),
            _text(entry.source_id, "Source ID"),
            _json_object(entry.data),
        )
        source_clock = (
            None if entry.source_clock is None
            else _json_object(validate_clock_context(entry.source_clock))
        )
        previous = db.execute(
            "SELECT * FROM entries WHERE entry_id=?", (entry_id,)
        ).fetchone()
        if previous is not None:
            previous_values = tuple(
                previous[key] for key in ("day_id", "kind", "occurred_at", "source_id", "data")
            )
            previous_timing = db.execute(
                "SELECT source_clock, source_clock_trusted FROM entry_timing WHERE entry_id=?",
                (entry_id,),
            ).fetchone()
            previous_context = None if previous_timing is None else previous_timing["source_clock"]
            previous_trust = False if previous_timing is None else bool(previous_timing["source_clock_trusted"])
            if (
                previous_values != values or previous_context != source_clock
                or previous_trust != source_clock_trusted
            ):
                raise ConflictError("An entry ID was reused with different content")
            return self._entry(db, previous)
        self._check_references(db, day_id, entry_id, entry)
        self._check_addition_slot(db, day_id, entry)
        name = entry.data.get("name")
        if entry.kind == "addition" and isinstance(name, str) and re.search(r"\bwhir(?:l)?floc\b", name, re.IGNORECASE):
            if entry.data.get("addition_type") not in (None, "fining"):
                raise ValueError("Whirlfloc is a fining, not hops or water. Record its tablet count.")
            unit = entry.data.get("unit")
            if not isinstance(unit, str) or unit.casefold() not in ("tablet", "tablets"):
                raise ValueError("Whirlfloc is recorded in tablets; no weight-to-tablet conversion is available.")
        db.execute(
            """INSERT INTO entries
               (entry_id, day_id, kind, occurred_at, received_at, source_id, data)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                entry_id, values[0], values[1], values[2], received_clock.wall_time,
                values[3], values[4],
            ),
        )
        db.execute(
            """INSERT INTO entry_timing
               (entry_id, received_clock, source_clock, source_clock_trusted)
               VALUES (?, ?, ?, ?)""",
            (
                entry_id, _json_object(asdict(received_clock)), source_clock,
                int(source_clock_trusted),
            ),
        )
        if entry.kind == "volume" and entry.data.get("measurement_stage") == SPARGE_WATER:
            # The sparge water is saved, from whichever screen, so the level kept for it is no longer waiting.
            db.execute("UPDATE kept_levels SET kept=0 WHERE day_id=?", (day_id,))
        return self._entry(
            db, db.execute("SELECT * FROM entries WHERE entry_id=?", (entry_id,)).fetchone()
        )

    @staticmethod
    def _check_addition_slot(db, day_id, entry):
        """A worksheet save must not race a Brew Day confirmation of the same recipe slot."""
        data = entry.data
        key = data.get("recipe_hop_key") or data.get("recipe_addition_key")
        if entry.kind != "addition" or not key or "replaces" in data or "recipe_addition_occurrence" in data:
            return
        step = key.rsplit(":", 1)[0]
        link = data.get("recipe_link_id")
        row = db.execute("SELECT sequence, data FROM entries WHERE entry_id=?", (link,)).fetchone()
        start = row["sequence"]
        steps = json.loads(row["data"])["recipe"]["steps"]
        reset_steps = {step, steps[0]["id"]} if steps else {step}
        rows = db.execute(
            "SELECT sequence, entry_id, kind, data FROM entries WHERE day_id=? AND sequence>? AND "
            "kind IN ('addition', 'withdrawal', 'step') ORDER BY sequence", (day_id, start),
        )
        entries = []
        for row in rows:
            entry_data = json.loads(row["data"])
            if row["kind"] == "step":
                observed = entry_data.get("step", {})
                if (entry_data.get("event") == "step_state_observed" and observed.get("status") == "I"
                        and observed.get("id") in reset_steps):
                    entries.clear()
                continue
            entries.append({**dict(row), "data": entry_data})
        gone = superseded_entries(entries)
        for previous in entries:
            saved = previous["data"]
            saved_key = saved.get("recipe_hop_key") or saved.get("recipe_addition_key")
            if (previous["kind"] == "addition" and previous["entry_id"] not in gone
                    and saved.get("recipe_link_id") == link and saved.get("recipe_addition_occurrence")
                    and saved_key in (key, key + "#1")
                    and saved.get("recipe_addition_name", saved.get("name", "")).casefold() == data["name"].casefold()):
                raise ConflictError("This recipe addition was already recorded in Brew Day.")

    @staticmethod
    def _check_references(db, day_id: str, entry_id: str, entry: Entry):
        """A correction or a withdrawal must name readings, additions or notes already in the same brew log; a
        correction, one of its own kind. Entries arrive in the order they were saved, so they always do."""
        if entry.kind == "withdrawal":
            targets, what = list(entry.data.get("withdraws") or ()), "Undo or Withdraw"
        elif entry.kind in MANUAL_KINDS and "replaces" in entry.data:
            targets, what = [entry.data["replaces"]], "A correction"
        else:
            return
        for target in targets:
            row = db.execute(
                "SELECT kind FROM entries WHERE entry_id=? AND day_id=?", (target, day_id)
            ).fetchone()
            if row is None or row["kind"] not in MANUAL_KINDS or target == entry_id:
                raise ValueError(f"{what} must refer to a reading, addition or note already in this brew log")
            if entry.kind != "withdrawal" and row["kind"] != entry.kind:
                raise ValueError("A correction must be the same kind of entry as the one it replaces")

    def _lifecycle(
        self, db, day_id: str, action: str, when: str,
        received_clock: ClockReading, server_timed: bool = True, **details
    ):
        self._insert_entry(
            db,
            day_id,
            Entry(
                str(uuid4()), "lifecycle", when, "server", {"action": action, **details},
                received_clock.context() if server_timed else None,
            ),
            received_clock,
            source_clock_trusted=server_timed,
        )

    def start_day(
        self,
        name: str = "Brew day",
        origin: str = "manual",
        recipe: Optional[dict] = None,
        targets: Optional[dict] = None,
        equipment: Optional[dict] = None,
        day_id: Optional[str] = None,
        started_at: Optional[str] = None,
        temperature_boundary: Optional[dict] = None,
    ) -> BrewDay:
        name = _text(name, "Brew-day name", 256)
        if origin not in {"manual", "recipe", "hlt"}:
            raise ValueError("Origin must be manual, recipe, or hlt")
        snapshots = tuple(
            _json_object({} if value is None else value)
            for value in (recipe, targets, equipment)
        )
        day_id = str(uuid4()) if day_id is None else _identifier(day_id)
        encoded_boundary = (
            None if temperature_boundary is None else _json_object(temperature_boundary)
        )
        reading = self.time_source.capture()
        now = reading.wall_time
        started = now if started_at is None else _instant(started_at)
        with self._connection(write=True) as db:
            reading = self._record_clock(db, reading)
            previous = db.execute(
                "SELECT * FROM brew_days WHERE day_id=?", (day_id,)
            ).fetchone()
            if previous is not None:
                previous_values = tuple(
                    previous[key] for key in ("name", "origin", "recipe", "targets", "equipment")
                )
                if previous_values != (name, origin, *snapshots) or (
                    started_at is not None and previous["started_at"] != started
                ):
                    raise ConflictError("A brew-day ID was reused with different starting details")
                return self._day(previous)
            if db.execute(
                "SELECT 1 FROM brew_days WHERE status != 'finished'"
            ).fetchone():
                raise ConflictError("A brew day is already open; use its existing record")
            db.execute(
                """INSERT INTO brew_days
                   (day_id, name, origin, status, started_at, recipe, targets, equipment)
                   VALUES (?, ?, ?, 'active', ?, ?, ?, ?)""",
                (day_id, name, origin, started, *snapshots),
            )
            self._lifecycle(
                db, day_id, "started", started, received_clock=reading,
                server_timed=started_at is None, origin=origin,
            )
            if encoded_boundary is not None:
                db.execute(
                    "INSERT INTO temperature_boundaries(day_id, start_boundary) VALUES (?, ?)",
                    (day_id, encoded_boundary),
                )
            return self._day(self._require_day(db, day_id))

    def get_day(self, day_id: str) -> BrewDay:
        with self._connection() as db:
            return self._day(self._require_day(db, _identifier(day_id)))

    def open_day(self) -> Optional[BrewDay]:
        with self._connection() as db:
            row = db.execute(
                "SELECT * FROM brew_days WHERE status != 'finished'"
            ).fetchone()
            return None if row is None else self._day(row)

    def list_days(self, limit: int = 100) -> list[BrewDay]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("The history limit must be an integer from 1 to 1000")
        with self._connection() as db:
            return [
                self._day(row)
                for row in db.execute(
                    "SELECT * FROM brew_days ORDER BY rowid DESC LIMIT ?", (limit,)
                )
            ]

    def snapshot(
        self, day_id: str, after_sequence: int = 0, *,
        include_clock_observations: bool = False,
    ) -> dict:
        """Return metadata and incremental entries from one consistent read."""
        self._cursor(after_sequence)
        day_id = _identifier(day_id)
        with self._connection() as db:
            db.execute("BEGIN")
            day = self._day(self._require_day(db, day_id))
            entries = [
                self._entry(db, row)
                for row in db.execute(
                    "SELECT * FROM entries WHERE day_id=? AND sequence>? ORDER BY sequence",
                    (day_id, after_sequence),
                )
            ]
            last_sequence = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM entries WHERE day_id=?", (day_id,)
            ).fetchone()[0]
            result = {
                "day": day, "entries": entries, "last_sequence": last_sequence,
                "clock_revision": self._clock_revision(db),
                "recipe_prompts": self._recipe_prompts(db, day_id),
                "recipe_link": self._latest_recipe_link(db, day_id),
            }
            if include_clock_observations:
                clock_ids = {
                    entry.timing["received_clock"]["clock_id"]
                    for entry in entries if entry.timing is not None
                }
                placeholders = ",".join("?" for _ in clock_ids)
                result["clock_observations"] = [] if not clock_ids else [
                    dict(row) for row in db.execute(
                        f"""SELECT * FROM clock_observations
                            WHERE clock_id IN ({placeholders}) ORDER BY revision""",
                        tuple(clock_ids),
                    )
                ]
            return result

    def append(self, day_id: str, entries: Iterable[Entry]) -> list[StoredEntry]:
        """Commit a complete sync batch, or none of it.

        Finished days still accept delayed entries. Syncing those entries must
        not reopen the day or attribute them to the next brew day.
        """
        day_id = _identifier(day_id)
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            self._require_day(db, day_id)
            reading = self._record_clock(db, reading)
            return self._append(db, day_id, entries, reading)

    def _append(self, db, day_id: str, entries: Iterable[Entry], reading: ClockReading,
                source_clock_trusted: bool = False) -> list[StoredEntry]:
        result = []
        for entry in entries:
            if entry.kind == "lifecycle":
                raise ValueError("Lifecycle entries are owned by the server")
            if entry.kind == HISTORY_KIND:
                raise ValueError("Leave a brew out of the BeerSmith figures, or count it again, from Past brews")
            if isinstance(entry.data, dict) and "recipe_link_id" in entry.data:
                link_id = _identifier(_text(entry.data["recipe_link_id"], "Recipe link ID"))
                linked = db.execute("SELECT * FROM entries WHERE entry_id=?", (link_id,)).fetchone()
                if (
                    linked is None or linked["day_id"] != day_id
                    or not self._is_recipe_link(db, linked)
                    or json.loads(linked["data"])["event"] != "recipe_link_confirmed"
                ):
                    raise ValueError("The recipe link must be a confirmed recipe in this brew log")
            result.append(self._insert_entry(db, day_id, entry, reading, source_clock_trusted))
        return result

    def entry(self, entry_id: str) -> Optional[StoredEntry]:
        """One entry by its ID, in whichever brew log it was saved, or None."""
        entry_id = _identifier(entry_id)
        with self._connection() as db:
            row = db.execute("SELECT * FROM entries WHERE entry_id=?", (entry_id,)).fetchone()
            return None if row is None else self._entry(db, row)

    def append_on_receipt(
        self, day_id: str, entry_id: str, kind: str, source_id: str, data: dict,
    ) -> tuple[StoredEntry, bool]:
        """Save an entry into the open brew log, timed when the server receives it, as the server's own entries are,
        and checked by the same rules as append. Returns the entry and whether it is new: an entry ID already saved
        returns that entry unchanged, for the caller to compare. Raises NotOpenError when day_id isn't the open log."""
        day_id, entry_id = _identifier(day_id), _identifier(entry_id)
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            previous = db.execute("SELECT * FROM entries WHERE entry_id=?", (entry_id,)).fetchone()
            if previous is not None:
                return self._entry(db, previous), False
            open_day = db.execute("SELECT day_id FROM brew_days WHERE status != 'finished'").fetchone()
            if open_day is None or open_day["day_id"] != day_id:
                raise NotOpenError(None if open_day is None else open_day["day_id"])
            reading = self._record_clock(db, reading)
            entry = Entry(entry_id, kind, reading.wall_time, source_id, data, reading.context())
            return self._append(db, day_id, [entry], reading, source_clock_trusted=True)[0], True

    def append_readings_on_receipt(
        self, day_id: str, source_id: str, readings: list, same: Callable, *, expected_sequence=None,
    ) -> tuple[list[StoredEntry], bool]:
        """Save several readings into the open brew log together, all or none, timed when the server receives them, by
        the same rules as append. readings is a list of (entry_id, kind, data). An entry ID already saved is kept as it
        is when same(entry, index) says it's that reading, and otherwise nothing is saved (ConflictError). Returns the
        entries in the order given and whether any is new. Raises NotOpenError when a reading is new and day_id isn't
        the open log."""
        day_id = _identifier(day_id)
        items = [(_identifier(entry_id), kind, data) for entry_id, kind, data in readings]
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            saved = {}
            for index, (entry_id, _, _) in enumerate(items):
                row = db.execute("SELECT * FROM entries WHERE entry_id=?", (entry_id,)).fetchone()
                if row is not None:
                    entry = self._entry(db, row)
                    if not same(entry, index):
                        raise ConflictError("An entry ID was reused with different content")
                    saved[entry_id] = entry
            fresh = [item for item in items if item[0] not in saved]
            if fresh:
                open_day = db.execute("SELECT day_id FROM brew_days WHERE status != 'finished'").fetchone()
                if open_day is None or open_day["day_id"] != day_id:
                    raise NotOpenError(None if open_day is None else open_day["day_id"])
                if expected_sequence is not None:
                    sequence = db.execute(
                        "SELECT COALESCE(MAX(sequence), 0) FROM entries WHERE day_id=?", (day_id,),
                    ).fetchone()[0]
                    if saved or expected_sequence != sequence:
                        raise ConflictError("The brew log changed while saving these additions")
                reading = self._record_clock(db, reading)
                entries = [Entry(entry_id, kind, reading.wall_time, source_id, data, reading.context())
                           for entry_id, kind, data in fresh]
                for entry in self._append(db, day_id, entries, reading, source_clock_trusted=True):
                    saved[entry.entry_id] = entry
            return [saved[entry_id] for entry_id, _, _ in items], bool(fresh)

    def keep_level(self, day_id: str, level: dict) -> tuple[dict, bool]:
        """Keep the HLT's level before the sparge for the open brew log, in place of any kept before, until a Sparge
        water volume is saved in that log or the log closes. It's never an entry. level has entry_id, value, unit,
        vessel, vessel_id and source_id, and gets given_at, when BrewScribe received it. Returns the level and whether
        it's new: one with the same entry ID, already kept for this log, is returned as it was given, for the caller to
        compare. Raises NotOpenError when day_id isn't the open log, and ConflictError when an entry has the ID."""
        day_id, entry_id = _identifier(day_id), _identifier(level["entry_id"])
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            previous = db.execute("SELECT data FROM kept_levels WHERE day_id=?", (day_id,)).fetchone()
            if previous is not None and json.loads(previous["data"])["entry_id"] == entry_id:
                return json.loads(previous["data"]), False
            if db.execute("SELECT 1 FROM entries WHERE entry_id=?", (entry_id,)).fetchone() is not None:
                raise ConflictError("An entry ID was reused with different content")
            open_day = db.execute("SELECT day_id FROM brew_days WHERE status != 'finished'").fetchone()
            if open_day is None or open_day["day_id"] != day_id:
                raise NotOpenError(None if open_day is None else open_day["day_id"])
            reading = self._record_clock(db, reading)
            kept = {**level, "entry_id": entry_id, "given_at": reading.wall_time}
            db.execute("INSERT OR REPLACE INTO kept_levels(day_id, data, kept) VALUES (?, ?, 1)",
                       (day_id, _json_object(kept)))
            return kept, True

    def kept_level(self, day_id: str, *, ended: bool = False) -> Optional[dict]:
        """The HLT's level before the sparge that BrewScribe is keeping for a brew log, or None. With ended, also the
        last one given once it's no longer kept, so the same level sent again is still known."""
        day_id = _identifier(day_id)
        with self._connection() as db:
            row = db.execute(f"SELECT data FROM kept_levels WHERE day_id=?{'' if ended else ' AND kept=1'}",
                             (day_id,)).fetchone()
            return None if row is None else json.loads(row["data"])

    def newest_refractometer_reading(self) -> Optional[StoredEntry]:
        """The newest °Bx reading saved with a wort correction factor that still stands, from any brew: the newest
        refractometer setup the server has, as BrewScribe's page saves its setup with each °Bx reading. By the reading's
        time, then by receipt. A reading later corrected or withdrawn is passed over, so a factor the brewer took back is
        never used again; a correction is a reading of its own."""
        with self._connection() as db:
            rows = db.execute(
                """SELECT * FROM entries WHERE kind='gravity' AND data LIKE '%"wort_correction_factor"%'
                   ORDER BY sequence"""
            ).fetchall()
            readings = [self._entry(db, row) for row in rows]
            readings = [entry for entry in readings if entry.data.get("scale") == "brix"
                        and "wort_correction_factor" in entry.data]
            for entry in sorted(readings, key=lambda entry: (normalize_instant(entry.occurred_at), entry.sequence),
                                reverse=True):
                # A correction names the entry it replaces and a withdrawal the entries it withdraws, by entry ID.
                taken_back = db.execute(
                    """SELECT 1 FROM entries WHERE entry_id != ? AND kind IN ('gravity', 'withdrawal')
                       AND data LIKE ?""",
                    (entry.entry_id, f'%"{entry.entry_id}"%'),
                ).fetchone()
                if taken_back is None:
                    return entry
        return None

    @staticmethod
    def _is_recipe_link(db, row):
        if row["kind"] != "step" or row["source_id"] != "server":
            return False
        timing = db.execute(
            "SELECT source_clock_trusted FROM entry_timing WHERE entry_id=?", (row["entry_id"],)
        ).fetchone()
        return (
            timing is not None and bool(timing["source_clock_trusted"])
            and json.loads(row["data"]).get("event") in {"recipe_link_confirmed", "recipe_link_removed"}
        )

    @staticmethod
    def _recipe_link_receipt(row):
        return {
            "entry_id": row["entry_id"], "recipe": json.loads(row["data"])["recipe"],
            "confirmed_at": row["occurred_at"], "sequence": row["sequence"],
        }

    def _latest_recipe_link(self, db, day_id):
        for row in db.execute(
            "SELECT * FROM entries WHERE day_id=? AND kind='step' AND source_id='server' ORDER BY sequence DESC",
            (day_id,),
        ):
            if self._is_recipe_link(db, row):
                return self._recipe_link_receipt(row)
        return None

    def _recipe_link_retry(self, db, day_id, entry_id, recipe):
        previous = db.execute("SELECT * FROM entries WHERE entry_id=?", (entry_id,)).fetchone()
        if previous is not None:
            if previous["day_id"] != day_id or not self._is_recipe_link(db, previous):
                raise ConflictError("A recipe link entry ID was reused for another day or entry kind")
            saved = json.loads(previous["data"])["recipe"]
            if (saved is None) != (recipe is None) or (
                saved is not None and recipe_identity(saved) != recipe_identity(recipe)
            ):
                raise ConflictError("A recipe link entry ID was reused with different intent or another recipe")
            return {"day": self._day(self._require_day(db, day_id)), "recipe_link": self._recipe_link_receipt(previous)}
        if self._require_day(db, day_id)["status"] == "finished":
            raise ConflictError("A finished brew log cannot confirm or remove a new recipe link")
        return None

    def recipe_link_retry(self, day_id: str, entry_id: str, recipe: Optional[dict]):
        day_id, entry_id = _identifier(day_id), _identifier(entry_id)
        with self._connection() as db:
            db.execute("BEGIN")
            return self._recipe_link_retry(db, day_id, entry_id, recipe)

    def confirm_recipe_link(self, day_id: str, entry_id: str, recipe: Optional[dict]) -> dict:
        """Append only association intent, using the caller's stable retry ID."""
        day_id, entry_id = _identifier(day_id), _identifier(entry_id)
        if recipe is not None:
            recipe = json.loads(_json_object(recipe))
        with self._connection(write=True) as db:
            previous = self._recipe_link_retry(db, day_id, entry_id, recipe)
            if previous is not None:
                return previous
            data = {
                "event": "recipe_link_removed" if recipe is None else "recipe_link_confirmed",
                "recipe": recipe,
            }
            if recipe is None:
                latest = self._latest_recipe_link(db, day_id)
                if latest is not None and latest["recipe"] is not None:
                    data["recipe_name"] = latest["recipe"]["name"]
            reading = self._record_clock(db, self.time_source.capture())
            entry = self._insert_entry(
                db, day_id, Entry(
                    entry_id, "step", reading.wall_time, "server", data, reading.context(),
                ), reading, source_clock_trusted=True,
            )
            return {
                "day": self._day(self._require_day(db, day_id)),
                "recipe_link": {
                    "entry_id": entry.entry_id, "recipe": entry.data["recipe"],
                    "confirmed_at": entry.occurred_at, "sequence": entry.sequence,
                },
            }

    def append_server(self, day_id: str, kind: str, data: dict) -> StoredEntry:
        """Stamp activity at capture; temperature history stays in CraftBeerPi."""
        if kind not in {"step", "equipment"}:
            raise ValueError("Server activity must be step or equipment, not a second sensor log")
        day_id = _identifier(day_id)
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            self._require_day(db, day_id)
            reading = self._record_clock(db, reading)
            return self._insert_entry(
                db, day_id,
                Entry(
                    str(uuid4()), kind, reading.wall_time, "server", data, reading.context()
                ),
                reading, source_clock_trusted=True,
            )

    def append_history(self, day_id: str, entry_id: str, action: str, reason: Optional[str] = None) -> StoredEntry:
        """Leave a finished brew out of the BeerSmith figures, with an optional reason, or count it again: a new entry
        on the brew, stamped by the server. Sending the same entry ID again returns the entry already saved."""
        day_id, entry_id = _identifier(day_id), _identifier(entry_id)
        if action not in HISTORY_ACTIONS:
            raise ValueError("The action must be leave_out or count_again")
        data = {"action": action}
        if reason is not None:
            if action != "leave_out":
                raise ValueError("Only leaving a brew out takes a reason")
            if not isinstance(reason, str) or len(reason) > HISTORY_REASON_LIMIT:
                raise ValueError(f"The reason must be text of at most {HISTORY_REASON_LIMIT} characters")
            if reason.strip():
                data["reason"] = reason.strip()
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            day = self._require_day(db, day_id)
            previous = db.execute("SELECT * FROM entries WHERE entry_id=?", (entry_id,)).fetchone()
            if previous is not None:
                if previous["day_id"] != day_id or previous["kind"] != HISTORY_KIND \
                        or not _same_json(json.loads(previous["data"]), data):
                    raise ConflictError("An entry ID was reused with different content")
                return self._entry(db, previous)
            if day["status"] != "finished":
                raise ConflictError("Only a finished brew can be left out of the BeerSmith figures or counted again")
            if self._left_out(db, day_id) == (action == "leave_out"):
                raise ConflictError("This brew is already left out of the BeerSmith figures" if action == "leave_out"
                                    else "This brew is already in the BeerSmith figures")
            reading = self._record_clock(db, reading)
            return self._insert_entry(
                db, day_id, Entry(entry_id, HISTORY_KIND, reading.wall_time, "server", data, reading.context()),
                reading, source_clock_trusted=True,
            )

    @staticmethod
    def _left_out(db, day_id: str) -> bool:
        latest = db.execute(
            "SELECT data FROM entries WHERE day_id=? AND kind=? ORDER BY sequence DESC LIMIT 1", (day_id, HISTORY_KIND),
        ).fetchone()
        return latest is not None and json.loads(latest["data"]).get("action") == "leave_out"

    def left_out(self) -> dict:
        """The brews left out of the BeerSmith figures: {day_id: {"reason": text or "", "entry_id", "occurred_at"}},
        from each brew's latest leave-out or count-again entry."""
        latest = {}
        with self._connection() as db:
            for row in db.execute(
                "SELECT day_id, entry_id, occurred_at, data FROM entries WHERE kind=? ORDER BY sequence", (HISTORY_KIND,),
            ):
                latest[row["day_id"]] = (json.loads(row["data"]), row["entry_id"], row["occurred_at"])
        return {
            day_id: {"reason": data.get("reason", ""), "entry_id": entry_id, "occurred_at": occurred_at}
            for day_id, (data, entry_id, occurred_at) in latest.items() if data.get("action") == "leave_out"
        }

    def figure_sequences(self) -> dict:
        """Each brew's latest entry, leaving out leave-outs and count-agains: {day_id: sequence}. Past brews works a
        brew's figures out again when it changes."""
        with self._connection() as db:
            return {
                row[0]: row[1] for row in db.execute(
                    "SELECT day_id, MAX(sequence) FROM entries WHERE kind != ? GROUP BY day_id", (HISTORY_KIND,),
                )
            }

    def observe_recipe(self, recipe: dict, *, native_observation=None):
        """Atomically save observed states, activity, and shared checkpoints. A recipe whose settings changed but not
        its steps (recipe_identity) is the same recipe: the change is recorded, marked settings_changed, and its steps'
        states carry on. Another recipe seen while nothing has happened with the one the log follows is followed in
        its place (_follow_unstarted)."""
        encoded = _json_object(recipe)
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            day = db.execute("SELECT * FROM brew_days WHERE status != 'finished'").fetchone()
            if day is None:
                return None
            day_id = day["day_id"]
            saved = db.execute("SELECT snapshot FROM recipe_tracking WHERE day_id=?", (day_id,)).fetchone()
            if saved is not None and saved["snapshot"] == encoded:
                return day_id
            previous = json.loads(saved["snapshot"]) if saved is not None else None
            same_recipe = previous is not None and recipe_identity(previous) == recipe_identity(recipe)
            same_plan = same_recipe and recipe_definition(previous) == recipe_definition(recipe)
            old_steps = {step["id"]: step for step in previous["steps"]} if same_recipe else {}
            reading = self._record_clock(db, reading)

            def record(data, prompt_step=False):
                if native_observation is not None:
                    data = {**data, "native_observation": json.loads(_json_object(native_observation)),
                            "timing_note": (
                                "Native state snapshot; earlier transitions are not reconstructed."
                                if native_observation["event"] == "snapshot"
                                else "Native lifecycle event; brewing-clock time is kept separately from server receipt time."
                            )}
                entry = self._insert_entry(
                    db, day_id, Entry(
                        str(uuid4()), "step", reading.wall_time, "server",
                        data, reading.context(),
                    ), reading, source_clock_trusted=True,
                )
                if prompt_step is not False:
                    prompt = checkpoint(
                        entry.entry_id, recipe["name"], prompt_step,
                        recipe_steps=recipe["steps"], previous_status=data.get("previous_status"),
                    )
                    if prompt.get("measurement_stage") == "strike_water" and prompt.get("phase") == "D":
                        baseline = 0
                        for row in db.execute(
                            "SELECT sequence, data FROM entries WHERE day_id=? AND kind='step' ORDER BY sequence DESC",
                            (day_id,),
                        ):
                            observed = json.loads(row["data"])
                            reset = observed.get("event") == "step_state_observed" and (
                                observed.get("step", {}).get("id") == prompt["step_id"]
                                and observed["step"].get("status") == "I"
                            )
                            if _another_recipe(observed) or reset:
                                baseline = row["sequence"]
                                break
                        earlier = [
                            json.loads(row["data"]) for row in db.execute(
                                "SELECT p.data FROM recipe_prompts p JOIN entries e ON e.entry_id=p.prompt_id "
                                "WHERE p.day_id=? AND e.sequence>?", (day_id, baseline),
                            )
                        ]
                        active_prompt = any(
                            item.get("step_id") == prompt["step_id"] and item.get("phase") == "A"
                            and item.get("measurement_stage") == "strike_water" for item in earlier
                        )
                        if active_prompt:
                            return
                    db.execute(
                        "INSERT INTO recipe_prompts(prompt_id, day_id, data, status) VALUES (?, ?, ?, 'pending')",
                        (entry.entry_id, day_id, _json_object(prompt)),
                    )

            if not same_plan and (recipe["steps"] or recipe["name"] or previous is not None):
                record({
                    "event": "recipe_observed", "recipe": recipe, **({"settings_changed": True} if same_recipe else {}),
                    "timing_note": "State observed by BrewScribe, not a reconstruction of earlier transitions.",
                })
                if not same_recipe:
                    self._follow_unstarted(db, day_id, recipe, reading)
            for step in recipe["steps"]:
                old = old_steps.get(step["id"])
                if old is not None and old["status"] == step["status"]:
                    continue
                if old is None and step["status"] != "A":
                    continue
                record({
                    "event": "step_state_observed", "recipe_name": recipe["name"],
                    "step": step, "previous_status": old["status"] if old else None,
                    "timing_note": "Time observed by BrewScribe; intermediate states between observations may be unavailable.",
                }, step if step["status"] in {"A", "S", "D", "E"} else False)
            complete = bool(recipe["steps"]) and all(step["status"] == "D" for step in recipe["steps"])
            was_complete = same_recipe and bool(previous["steps"]) and all(
                step["status"] == "D" for step in previous["steps"]
            )
            if same_recipe and complete and not was_complete:
                record({"event": "recipe_complete_observed", "recipe_name": recipe["name"]}, None)
            db.execute(
                "INSERT INTO recipe_tracking(day_id, snapshot) VALUES (?, ?) "
                "ON CONFLICT(day_id) DO UPDATE SET snapshot=excluded.snapshot",
                (day_id, encoded),
            )
            return day_id

    def _follow_unstarted(self, db, day_id, recipe, reading):
        """Link the log to `recipe`, newly seen, when the recipe the log follows is another one and nothing has
        happened with it in this log: none of its steps was under way when it was linked (all waiting, or all done
        before the log), none has moved on since, and no entry names the link. That's a recipe loaded after the log
        started, as when the brewer starts the log first. The link is marked automatic. A log with no link, or one the
        brewer unlinked, is left as it is, as is a recipe with no steps."""
        link = self._latest_recipe_link(db, day_id)
        if link is None or link["recipe"] is None or not recipe["steps"]:
            return
        linked = link["recipe"]
        if recipe_identity(linked) == recipe_identity(recipe):
            return
        statuses = {step["status"] for step in linked["steps"]}
        if statuses - {"I"} and statuses != {"D"}:
            return
        ids = {step["id"] for step in linked["steps"]}
        for row in db.execute("SELECT kind, data FROM entries WHERE day_id=? AND sequence>?",
                              (day_id, link["sequence"])):
            data = json.loads(row["data"])
            if _same_identifier(data.get("recipe_link_id"), link["entry_id"]):
                return
            step = data.get("step") if data.get("event") == "step_state_observed" else None
            if row["kind"] == "step" and isinstance(step, dict) and step.get("id") in ids and step.get("status") != "I":
                return
        self._insert_entry(
            db, day_id, Entry(
                str(uuid4()), "step", reading.wall_time, "server",
                {"event": "recipe_link_confirmed", "recipe": recipe, "automatic": True}, reading.context(),
            ), reading, source_clock_trusted=True,
        )

    @staticmethod
    def _recipe_prompts(db, day_id):
        manual = [
            {"entry_id": row["entry_id"], "kind": row["kind"], "data": json.loads(row["data"])}
            for row in db.execute(
                "SELECT entry_id, kind, data FROM entries WHERE day_id=? AND kind IN "
                "('volume', 'gravity', 'ph', 'addition', 'note', 'withdrawal') ORDER BY sequence",
                (day_id,),
            )
        ]
        # A withdrawn reading no longer answers its checkpoint; a correction answers it in its place.
        gone = superseded_entries(manual)
        recorded = {}
        for entry in manual:
            prompt_id = entry["data"].get("recipe_prompt_id")
            if prompt_id and entry["kind"] in MANUAL_KINDS and entry["entry_id"] not in gone:
                recorded.setdefault(prompt_id, []).append(entry["entry_id"])
        boundaries = [
            row["sequence"] for row in db.execute(
                "SELECT sequence, data FROM entries WHERE day_id=? AND kind='step' ORDER BY sequence", (day_id,),
            ) if _another_recipe(json.loads(row["data"]))
        ]
        prompts, latest = [], {}
        boundary = 0
        for row in db.execute(
            "SELECT p.data, p.status, e.sequence FROM recipe_prompts p "
            "JOIN entries e ON e.entry_id=p.prompt_id WHERE p.day_id=? ORDER BY e.sequence", (day_id,),
        ):
            while boundary < len(boundaries) and boundaries[boundary] <= row["sequence"]:
                latest.clear()
                boundary += 1
            prompt = {**json.loads(row["data"]), "status": row["status"]}
            prompt["recorded_entries"] = recorded.get(prompt["prompt_id"], [])
            if prompt["kind"] == "step":
                key = (prompt.get("step_id"), prompt.get("measurement_stage"), prompt.get("phase"))
                earlier = latest.get(key)
                if earlier and earlier["status"] == "pending" and not earlier["recorded_entries"]:
                    # This is presentation metadata, not a dismissal or a fabricated response.
                    earlier["superseded_by"] = prompt["prompt_id"]
                latest[key] = prompt
            prompts.append(prompt)
        return prompts

    def recipe_prompts(self, day_id):
        with self._connection() as db:
            self._require_day(db, _identifier(day_id))
            return self._recipe_prompts(db, day_id)

    def dismiss_recipe_prompt(self, day_id, prompt_id):
        day_id, prompt_id = _identifier(day_id), _identifier(prompt_id)
        reading = self.time_source.capture()
        with self._connection(write=True) as db:
            self._require_day(db, day_id)
            prompt = db.execute(
                "SELECT * FROM recipe_prompts WHERE day_id=? AND prompt_id=?", (day_id, prompt_id)
            ).fetchone()
            if prompt is None:
                raise NotFoundError("Recipe checkpoint not found in this brew log")
            if prompt["status"] == "pending":
                reading = self._record_clock(db, reading)
                self._insert_entry(
                    db, day_id, Entry(
                        str(uuid4()), "step", reading.wall_time, "server",
                        {"event": "checkpoint_dismissal_received", "prompt_id": prompt_id},
                        reading.context(),
                    ), reading, source_clock_trusted=True,
                )
                db.execute("UPDATE recipe_prompts SET status='dismissed' WHERE prompt_id=?", (prompt_id,))
            return {**json.loads(prompt["data"]), "status": "dismissed"}

    def entries(self, day_id: str, after_sequence: int = 0) -> list[StoredEntry]:
        self._cursor(after_sequence)
        day_id = _identifier(day_id)
        with self._connection() as db:
            db.execute("BEGIN")
            self._require_day(db, day_id)
            return [
                self._entry(db, row)
                for row in db.execute(
                    "SELECT * FROM entries WHERE day_id=? AND sequence>? ORDER BY sequence",
                    (day_id, after_sequence),
                )
            ]

    @staticmethod
    def _cursor(after_sequence: int):
        if (
            isinstance(after_sequence, bool)
            or not isinstance(after_sequence, int)
            or not 0 <= after_sequence <= 9223372036854775807
        ):
            raise ValueError("The synchronization cursor must be a nonnegative 64-bit integer")

    def mark_interrupted(self, day_id: str) -> BrewDay:
        """Record detection of an unclean stop, not its unknown exact time."""
        day_id = _identifier(day_id)
        reading = self.time_source.capture()
        now = reading.wall_time
        with self._connection(write=True) as db:
            row = self._require_day(db, day_id)
            if row["status"] == "finished":
                raise ConflictError("A finished brew day cannot be marked interrupted")
            if row["status"] == "active":
                reading = self._record_clock(db, reading)
                db.execute(
                    """UPDATE brew_days SET status='interrupted',
                       interruption_count=interruption_count+1 WHERE day_id=?""",
                    (day_id,),
                )
                self._lifecycle(db, day_id, "interruption_detected", now, received_clock=reading)
            return self._day(self._require_day(db, day_id))

    def resume_day(self, day_id: str) -> BrewDay:
        day_id = _identifier(day_id)
        reading = self.time_source.capture()
        now = reading.wall_time
        with self._connection(write=True) as db:
            row = self._require_day(db, day_id)
            if row["status"] == "finished":
                raise ConflictError("A finished brew day cannot be resumed")
            if row["status"] == "interrupted":
                reading = self._record_clock(db, reading)
                db.execute("UPDATE brew_days SET status='active' WHERE day_id=?", (day_id,))
                self._lifecycle(db, day_id, "resumed", now, received_clock=reading)
            return self._day(self._require_day(db, day_id))

    def finish_day(
        self, day_id: str, reason: str = "manual",
        temperature_boundary: Optional[dict] = None,
    ) -> BrewDay:
        if reason not in {"manual", "recipe_complete", "inactivity_confirmed", "clean_shutdown"}:
            raise ValueError("Unknown finish reason")
        day_id = _identifier(day_id)
        encoded_boundary = (
            None if temperature_boundary is None else _json_object(temperature_boundary)
        )
        reading = self.time_source.capture()
        now = reading.wall_time
        with self._connection(write=True) as db:
            row = self._require_day(db, day_id)
            if row["status"] != "finished":
                reading = self._record_clock(db, reading)
                db.execute(
                    """UPDATE brew_days SET status='finished', finished_at=?, finish_reason=?
                       WHERE day_id=?""",
                    (now, reason, day_id),
                )
                self._lifecycle(db, day_id, "finished", now, received_clock=reading, reason=reason)
                # A level kept for the sparge water goes with the log: nothing is saved from it.
                db.execute("UPDATE kept_levels SET kept=0 WHERE day_id=?", (day_id,))
                if encoded_boundary is not None:
                    db.execute(
                        """UPDATE temperature_boundaries SET end_boundary=?
                           WHERE day_id=? AND end_boundary IS NULL""",
                        (encoded_boundary, day_id),
                    )
            return self._day(self._require_day(db, day_id))
