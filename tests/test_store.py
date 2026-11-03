import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from cbpi4_BrewScribe.store import (
    BrewDayStore,
    ConflictError,
    Entry,
    NotFoundError,
)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "brewday.sqlite3"
        self.now = datetime(2026, 10, 25, 20, 0, tzinfo=timezone.utc)
        self.store = BrewDayStore(self.path, clock=lambda: self.now)

    def measurement(self, **changes):
        entry = Entry(
            str(uuid4()),
            "volume",
            "2026-10-25T13:00:00-07:00",
            "browser-one",
            {"vessel": "BK", "value": 5.0, "unit": "us_gal"},
        )
        return replace(entry, **changes)

    def test_collection_requires_no_recipe_or_targets(self):
        day = self.store.start_day()
        self.assertEqual(day.status, "active")
        self.assertEqual((day.recipe, day.targets, day.equipment), ({}, {}, {}))
        self.assertEqual(self.store.open_day(), day)

    def test_only_one_open_day_even_from_separate_clients(self):
        def start(_):
            try:
                return BrewDayStore(self.path).start_day().day_id
            except ConflictError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(start, range(4)))
        self.assertEqual(sum(value is not None for value in results), 1)

    def test_reopening_the_store_is_not_itself_a_shutdown_detector(self):
        day = self.store.start_day()
        reopened = BrewDayStore(self.path)
        self.assertEqual(reopened.get_day(day.day_id).status, "active")

    def test_recipe_and_equipment_are_snapshots(self):
        recipe = {"name": "Test", "grain_lb": 18}
        equipment = {"boil_off_us_gal_per_hour": 1.2}
        day = self.store.start_day(origin="recipe", recipe=recipe, equipment=equipment)
        recipe["grain_lb"] = 20
        equipment["boil_off_us_gal_per_hour"] = 2
        saved = self.store.get_day(day.day_id)
        self.assertEqual(saved.recipe["grain_lb"], 18)
        self.assertEqual(saved.equipment["boil_off_us_gal_per_hour"], 1.2)

    def test_sync_retry_preserves_id_sequence_and_receipt_time(self):
        day = self.store.start_day()
        entry = self.measurement()
        first = self.store.append(day.day_id, [entry])[0]
        self.now = datetime(2026, 10, 26, 1, 0, tzinfo=timezone.utc)
        replay = BrewDayStore(self.path).append(day.day_id, [entry])[0]
        self.assertEqual(replay, first)
        self.assertEqual(first.occurred_at, "2026-10-25T20:00:00.000000Z")
        self.assertEqual(len(self.store.entries(day.day_id)), 2)

    def test_same_id_with_different_content_is_a_conflict(self):
        day = self.store.start_day()
        entry = self.measurement()
        self.store.append(day.day_id, [entry])
        with self.assertRaises(ConflictError):
            self.store.append(day.day_id, [replace(entry, data={"value": 6})])
        self.assertEqual(self.store.entries(day.day_id)[-1].data["value"], 5.0)

    def test_conflicting_sync_batch_rolls_back_every_new_entry(self):
        day = self.store.start_day()
        original = self.measurement()
        self.store.append(day.day_id, [original])
        with self.assertRaises(ConflictError):
            self.store.append(
                day.day_id,
                [self.measurement(), replace(original, data={"value": 99})],
            )
        self.assertEqual(len(self.store.entries(day.day_id)), 2)

    def test_invalid_sync_batch_rolls_back_every_new_entry(self):
        day = self.store.start_day()
        with self.assertRaises(ValueError):
            self.store.append(
                day.day_id, [self.measurement(), self.measurement(data={"value": float("nan")})]
            )
        self.assertEqual(len(self.store.entries(day.day_id)), 1)

    def test_late_offline_entry_stays_with_finished_day(self):
        day = self.store.start_day()
        self.store.finish_day(day.day_id, reason="clean_shutdown")
        next_day = self.store.start_day()
        late = self.store.append(day.day_id, [self.measurement()])[0]
        self.assertEqual(late.day_id, day.day_id)
        self.assertEqual(self.store.get_day(day.day_id).status, "finished")
        self.assertEqual(self.store.open_day().day_id, next_day.day_id)
        self.assertEqual(len(self.store.entries(next_day.day_id)), 1)

    def test_entry_id_cannot_be_reassigned_to_a_different_day(self):
        day = self.store.start_day()
        entry = self.measurement()
        self.store.append(day.day_id, [entry])
        self.store.finish_day(day.day_id)
        other = self.store.start_day()
        with self.assertRaises(ConflictError):
            self.store.append(other.day_id, [entry])

    def test_unclean_interruption_preserves_open_record_and_readings(self):
        day = self.store.start_day()
        self.store.append(day.day_id, [self.measurement()])
        reopened = BrewDayStore(self.path)
        interrupted = reopened.mark_interrupted(day.day_id)
        self.assertEqual(interrupted.status, "interrupted")
        self.assertIsNone(interrupted.finished_at)
        self.assertEqual(interrupted.interruption_count, 1)
        self.assertEqual(reopened.mark_interrupted(day.day_id), interrupted)
        resumed = reopened.resume_day(day.day_id)
        self.assertEqual(resumed.status, "active")
        self.assertEqual(len(reopened.entries(day.day_id)), 4)
        self.assertEqual(reopened.resume_day(day.day_id), resumed)

    def test_clean_shutdown_finishes_without_deleting_data(self):
        day = self.store.start_day()
        self.store.append(day.day_id, [self.measurement()])
        finished = self.store.finish_day(day.day_id, reason="clean_shutdown")
        self.assertEqual(finished.status, "finished")
        self.assertEqual(finished.finish_reason, "clean_shutdown")
        self.assertIsNone(self.store.open_day())
        self.assertEqual(len(self.store.entries(day.day_id)), 3)
        self.assertEqual(self.store.finish_day(day.day_id), finished)
        with self.assertRaises(ConflictError):
            self.store.resume_day(day.day_id)
        with self.assertRaises(ConflictError):
            self.store.mark_interrupted(day.day_id)

    def test_clock_regression_does_not_break_sync_cursor(self):
        day = self.store.start_day()
        first = self.store.append(day.day_id, [self.measurement()])[0]
        self.now = datetime(2026, 10, 24, 1, 0, tzinfo=timezone.utc)
        second = self.store.append(
            day.day_id, [self.measurement(occurred_at="2026-10-24T01:00:00Z")]
        )[0]
        self.assertLess(second.received_at, first.received_at)
        self.assertGreater(second.sequence, first.sequence)
        self.assertEqual(
            self.store.entries(day.day_id, after_sequence=first.sequence), [second]
        )

    def test_source_timezone_differences_do_not_create_false_conflicts(self):
        day = self.store.start_day()
        entry = self.measurement()
        first = self.store.append(day.day_id, [entry])[0]
        same_instant = replace(entry, occurred_at="2026-10-25T20:00:00Z")
        self.assertEqual(self.store.append(day.day_id, [same_instant]), [first])

    def test_missing_timezones_are_rejected(self):
        day = self.store.start_day()
        with self.assertRaises(ValueError):
            self.store.append(day.day_id, [self.measurement(occurred_at="2026-10-25T13:00:00")])

    def test_clients_cannot_write_lifecycle_entries(self):
        day = self.store.start_day()
        with self.assertRaises(ValueError):
            self.store.append(day.day_id, [self.measurement(kind="lifecycle")])

    def test_different_clients_can_record_simultaneously(self):
        day = self.store.start_day()
        entries = [self.measurement(source_id=f"browser-{n}") for n in range(8)]

        def append(entry):
            return BrewDayStore(self.path).append(day.day_id, [entry])[0]

        with ThreadPoolExecutor(max_workers=4) as pool:
            stored = list(pool.map(append, entries))
        self.assertEqual(len({entry.sequence for entry in stored}), 8)
        self.assertEqual(len(self.store.entries(day.day_id)), 9)

    def test_unknown_database_version_is_rejected(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            BrewDayStore(self.path)

    def test_unknown_day_is_reported(self):
        with self.assertRaises(NotFoundError):
            self.store.get_day(str(uuid4()))

    def test_invalid_snapshot_is_rejected_before_start(self):
        with self.assertRaises(ValueError):
            self.store.start_day(recipe=[])
        with self.assertRaises(ValueError):
            self.store.start_day(targets={"volume": float("inf")})
        with self.assertRaises(ValueError):
            self.store.start_day(equipment={1: "not a JSON key"})
        self.assertIsNone(self.store.open_day())

    def test_invalid_cursors_are_rejected(self):
        day = self.store.start_day()
        for cursor in (-1, 0.5, True, 9223372036854775808):
            with self.subTest(cursor=cursor), self.assertRaises(ValueError):
                self.store.entries(day.day_id, cursor)

    def test_sync_data_is_json_serializable_without_nonstandard_nan(self):
        day = self.store.start_day()
        self.store.append(day.day_id, [self.measurement()])
        data = self.store.entries(day.day_id)[-1].data
        self.assertEqual(json.loads(json.dumps(data, allow_nan=False)), data)


if __name__ == "__main__":
    unittest.main()
