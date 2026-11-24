import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from cbpi4_BrewScribe.calculations import flow_from_timed_readings
from cbpi4_BrewScribe.clocks import (
    ClockIntervalUnavailable,
    ClockSource,
    SystemSyncProbe,
    elapsed_seconds,
    validate_clock_context,
)
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore, ConflictError, Entry


class FakeProbe:
    def __init__(self, state="unsynchronized"):
        self.state = state
        self.invalidations = 0

    def status(self):
        return self.state

    def invalidate(self):
        self.invalidations += 1


class FakeClock:
    def __init__(self, wall=None, clock_id=None, state="unsynchronized", ms=60_000):
        self.wall = wall or datetime(1970, 1, 1, 0, 1, tzinfo=timezone.utc)
        self.ms = ms
        self.clock_id = clock_id or str(uuid4())
        self.probe = FakeProbe(state)
        self.source = ClockSource(
            wall_clock=lambda: self.wall, monotonic_ms=lambda: self.ms,
            clock_id=self.clock_id, sync_probe=self.probe,
        )

    def advance(self, milliseconds):
        self.ms += milliseconds
        self.wall += timedelta(milliseconds=milliseconds)


class PowerLossClockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "brewday.sqlite3"
        self.clock = FakeClock()
        self.store = BrewDayStore(self.path, time_source=self.clock.source)
        self.day = self.store.start_day()

    def synchronize(self, clock=None, store=None):
        clock = clock or self.clock
        store = store or self.store
        clock.wall = datetime(2026, 10, 25, 18, 2, tzinfo=timezone.utc)
        clock.probe.state = "synchronized"
        stepped = store.observe_clock()
        self.assertEqual(stepped["clock"]["sync_state"], "unknown")
        clock.advance(1000)
        synchronized = store.observe_clock()
        self.assertEqual(synchronized["clock"]["sync_state"], "synchronized")
        return synchronized

    def test_bad_boot_clock_can_be_reconstructed_without_rewriting_originals(self):
        first = self.store.append_server(self.day.day_id, "equipment", {"state": "on"})
        self.assertEqual(first.occurred_at, "1970-01-01T00:01:00.000000Z")
        self.assertEqual(first.timing["received_time_quality"], "uncertain")
        self.assertIsNone(first.timing["estimated_received_at"])
        self.clock.advance(60_000)
        second = self.store.append_server(self.day.day_id, "step", {"name": "Sparge"})
        self.clock.advance(60_000)
        self.synchronize()
        entries = self.store.entries(self.day.day_id)
        revised = next(entry for entry in entries if entry.entry_id == first.entry_id)
        self.assertEqual(revised.occurred_at, first.occurred_at)
        self.assertEqual(revised.received_at, first.received_at)
        self.assertEqual(revised.sequence, first.sequence)
        self.assertEqual(revised.data, first.data)
        self.assertEqual(revised.timing["estimated_received_at"], "2026-10-25T18:00:00.000000Z")
        self.assertEqual(revised.timing["estimated_occurred_at"], "2026-10-25T18:00:00.000000Z")
        self.assertEqual(revised.timing["received_time_quality"], "estimated")
        self.assertEqual(revised.timing["occurred_time_quality"], "estimated")
        self.assertEqual(self.clock.probe.invalidations, 1)
        result = flow_from_timed_readings(
            5, 6.5, first.timing["source_clock"], second.timing["source_clock"],
            "us_gal", 12.5,
        )
        self.assertAlmostEqual(result.rate_per_minute, 1.5)
        self.assertAlmostEqual(result.minutes_to_target, 4)

    def test_power_loss_starts_a_new_time_domain_and_keeps_the_day_resumable(self):
        first = self.store.append_server(self.day.day_id, "equipment", {"state": "on"})
        restarted_clock = FakeClock(ms=20_000)
        restarted = BrewDayStore(self.path, time_source=restarted_clock.source)
        self.assertEqual(restarted.mark_interrupted(self.day.day_id).status, "interrupted")
        self.assertEqual(restarted.resume_day(self.day.day_id).status, "active")
        after = restarted.append_server(self.day.day_id, "equipment", {"state": "off"})
        self.assertGreater(after.sequence, first.sequence)
        with self.assertRaises(ClockIntervalUnavailable):
            elapsed_seconds(first.timing["source_clock"], after.timing["source_clock"])
        self.synchronize(restarted_clock, restarted)
        old = next(e for e in restarted.entries(self.day.day_id) if e.entry_id == first.entry_id)
        self.assertIsNone(old.timing["estimated_received_at"])
        self.assertEqual(old.timing["received_time_quality"], "uncertain")
        self.assertEqual(restarted.open_day().day_id, self.day.day_id)
        self.assertEqual(restarted.get_day(self.day.day_id).interruption_count, 1)

    def test_phone_capture_time_is_not_replaced_with_the_wrong_pi_clock(self):
        phone_clock = {"clock_id": str(uuid4()), "monotonic_ms": 10_000}
        entry = Entry(
            str(uuid4()), "volume", "2026-10-25T18:00:00Z", "phone",
            {"vessel": "BK", "value": 5.0, "unit": "us_gal"}, phone_clock,
        )
        saved = self.store.append(self.day.day_id, [entry])[0]
        self.assertEqual(saved.occurred_at, "2026-10-25T18:00:00.000000Z")
        self.assertTrue(saved.received_at.startswith("1970-"))
        self.clock.advance(120_000)
        self.synchronize()
        replay = self.store.append(self.day.day_id, [entry])[0]
        self.assertEqual(replay.entry_id, saved.entry_id)
        self.assertEqual(replay.received_at, saved.received_at)
        self.assertEqual(replay.occurred_at, saved.occurred_at)
        self.assertEqual(replay.timing["source_clock"], phone_clock)
        self.assertFalse(replay.timing["source_clock_trusted"])
        self.assertEqual(replay.timing["occurred_time_quality"], "client_reported")
        self.assertIsNone(replay.timing["estimated_occurred_at"])

    def test_a_client_cannot_gain_trust_by_copying_the_server_clock_id(self):
        entry = Entry(
            str(uuid4()), "note", "2026-10-25T18:00:00Z", "server",
            {"text": "Still a client entry"},
            {"clock_id": self.clock.clock_id, "monotonic_ms": 60_000},
        )
        self.store.append(self.day.day_id, [entry])
        self.clock.advance(120_000)
        self.synchronize()
        saved = next(e for e in self.store.entries(self.day.day_id) if e.entry_id == entry.entry_id)
        self.assertFalse(saved.timing["source_clock_trusted"])
        self.assertIsNone(saved.timing["estimated_occurred_at"])

    def test_browser_monotonic_time_survives_the_pi_reboot(self):
        phone_id = str(uuid4())
        before = {"clock_id": phone_id, "monotonic_ms": 10_000}
        after = {"clock_id": phone_id, "monotonic_ms": 610_000}
        estimate = flow_from_timed_readings(5, 6.5, before, after, "us_gal", 12.5)
        self.assertAlmostEqual(estimate.rate_per_minute, 0.15)
        self.assertAlmostEqual(estimate.minutes_to_target, 40)
        with self.assertRaises(ClockIntervalUnavailable):
            flow_from_timed_readings(
                5, 6.5, before, {**after, "clock_id": str(uuid4())}, "us_gal"
            )

    def test_clock_revision_changes_even_without_new_brew_day_entries(self):
        service = BrewDayService(self.store)
        path = f"/api/days/{self.day.day_id}"
        _, before = service.handle("GET", path)
        self.clock.advance(120_000)
        self.synchronize()
        _, after = service.handle("GET", path + f"?after_sequence={before['last_sequence']}")
        self.assertEqual(after["entries"], [])
        self.assertEqual(after["last_sequence"], before["last_sequence"])
        self.assertGreater(after["clock_revision"], before["clock_revision"])
        _, clock = service.handle("GET", "/api/clock")
        self.assertEqual(clock["clock"]["sync_state"], "synchronized")
        self.assertTrue(any(event["reason"] == "wall_clock_step" for event in clock["observations"]))

    def test_out_of_order_receipt_threads_do_not_look_like_a_monotonic_clock_reset(self):
        self.clock.probe.state = "synchronized"
        self.clock.advance(120_000)
        self.store.observe_clock()
        earlier_clock = FakeClock(
            wall=datetime(1970, 1, 1, 0, 2, tzinfo=timezone.utc),
            clock_id=self.clock.clock_id, state="synchronized", ms=120_000,
        )
        other = BrewDayStore(self.path, time_source=earlier_clock.source)
        entry = other.append_server(self.day.day_id, "equipment", {"state": "on"})
        self.assertEqual(entry.timing["received_clock"]["monotonic_ms"], 120_000)

    def test_new_calibration_of_time_does_not_change_raw_database_values(self):
        first = self.store.append_server(self.day.day_id, "equipment", {"state": "on"})
        with closing(sqlite3.connect(self.path)) as db:
            before = db.execute("SELECT * FROM entries ORDER BY sequence").fetchall()
        self.clock.advance(120_000)
        self.synchronize()
        self.store.entries(self.day.day_id)
        with closing(sqlite3.connect(self.path)) as db:
            after = db.execute("SELECT * FROM entries ORDER BY sequence").fetchall()
        self.assertEqual(before, after)
        self.assertEqual(self.store.entries(self.day.day_id)[-1].entry_id, first.entry_id)

    def test_repeated_id_cannot_change_its_source_clock(self):
        source = {"clock_id": str(uuid4()), "monotonic_ms": 10_000}
        entry = Entry(str(uuid4()), "note", "2026-10-25T18:00:00Z", "phone", {"text": "A"}, source)
        self.store.append(self.day.day_id, [entry])
        altered = Entry(
            entry.entry_id, entry.kind, entry.occurred_at, entry.source_id, entry.data,
            {**source, "monotonic_ms": 20_000},
        )
        with self.assertRaises(ConflictError):
            self.store.append(self.day.day_id, [altered])

    def test_no_second_live_sensor_log_is_exposed(self):
        with self.assertRaisesRegex(ValueError, "second sensor log"):
            self.store.append_server(self.day.day_id, "sensor", {"value": 150})

    def test_client_clock_metadata_cannot_claim_ntp_synchronization(self):
        service = BrewDayService(self.store)
        entry = {
            "entry_id": str(uuid4()), "kind": "note", "occurred_at": "2026-10-25T18:00:00Z",
            "source_id": "phone", "data": {"text": "A"},
            "source_clock": {
                "clock_id": str(uuid4()), "monotonic_ms": 10,
                "sync_state": "synchronized",
            },
        }
        with self.assertRaises(APIError) as caught:
            service.handle("POST", f"/api/days/{self.day.day_id}/entries", {"entries": [entry]})
        self.assertEqual(caught.exception.status, 400)

    def test_v1_database_upgrade_keeps_legacy_data_without_inventing_clock_metadata(self):
        self.store.append(self.day.day_id, [
            Entry(str(uuid4()), "note", "2026-10-25T18:00:00Z", "phone", {"text": "Legacy"})
        ])
        with closing(sqlite3.connect(self.path)) as db:
            before = db.execute("SELECT * FROM entries ORDER BY sequence").fetchall()
            with db:
                db.execute("DROP TABLE entry_timing")
                db.execute("DROP TABLE clock_observations")
                db.execute("DROP TABLE temperature_boundaries")
                db.execute("DROP TABLE recipe_prompts")
                db.execute("DROP TABLE recipe_tracking")
                db.execute("DROP TABLE kept_levels")
                db.execute("PRAGMA user_version=1")
        upgraded = BrewDayStore(self.path, time_source=self.clock.source)
        self.assertTrue(all(entry.timing is None for entry in upgraded.entries(self.day.day_id)))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(before, db.execute("SELECT * FROM entries ORDER BY sequence").fetchall())
        upgraded.append_server(self.day.day_id, "equipment", {"state": "on"})
        self.assertIsNotNone(upgraded.entries(self.day.day_id)[-1].timing)

    def test_already_synchronized_entries_are_not_rewritten_as_estimates(self):
        self.clock.probe.state = "synchronized"
        saved = self.store.append_server(self.day.day_id, "step", {"name": "Mash"})
        self.assertEqual(saved.timing["received_time_quality"], "synchronized")
        self.assertEqual(saved.timing["occurred_time_quality"], "synchronized")
        self.assertIsNone(saved.timing["estimated_received_at"])
        self.assertIsNone(saved.timing["estimated_occurred_at"])


class ClockSourceTests(unittest.TestCase):
    def test_a_supplied_simulation_clock_is_not_declared_host_ntp_synchronized(self):
        source = ClockSource(wall_clock=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(source.capture().sync_state, "unknown")

    def test_context_requires_safe_integer_milliseconds_and_a_uuid(self):
        for milliseconds in (True, -1, 0.5, float("nan"), 9007199254740992):
            with self.subTest(milliseconds=milliseconds), self.assertRaises(ValueError):
                validate_clock_context({"clock_id": str(uuid4()), "monotonic_ms": milliseconds})
        with self.assertRaises(ValueError):
            validate_clock_context({"clock_id": "not-a-uuid", "monotonic_ms": 0})

    def test_monotonic_reversal_is_not_silently_used_in_a_calculation(self):
        clock_id = str(uuid4())
        with self.assertRaises(ValueError):
            elapsed_seconds(
                {"clock_id": clock_id, "monotonic_ms": 1000},
                {"clock_id": clock_id, "monotonic_ms": 500},
            )

    def test_ntp_probe_is_bounded_local_read_only_and_invalidatable(self):
        with patch("cbpi4_BrewScribe.clocks.sys.platform", "linux"), \
             patch("cbpi4_BrewScribe.clocks.shutil.which", return_value="/local/timedatectl"), \
             patch("cbpi4_BrewScribe.clocks.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=0, stdout="yes\n")
            probe = SystemSyncProbe()
            self.assertEqual(probe.status(), "synchronized")
            self.assertEqual(probe.status(), "synchronized")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0], [
                "/local/timedatectl", "show", "--property=NTPSynchronized", "--value",
            ])
            self.assertEqual(run.call_args.kwargs["timeout"], 0.5)
            probe.invalidate()
            run.return_value = SimpleNamespace(returncode=0, stdout="no\n")
            self.assertEqual(probe.status(), "unsynchronized")
            self.assertEqual(run.call_count, 2)
            probe.invalidate()
            run.side_effect = subprocess.TimeoutExpired("timedatectl", 0.5)
            with self.assertLogs("cbpi4_BrewScribe.clocks", level="WARNING"):
                self.assertEqual(probe.status(), "unknown")


if __name__ == "__main__":
    unittest.main()
