import copy
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cbpi4_BrewScribe.bridge import CraftBeerPiBridge
from cbpi4_BrewScribe.host import ReadOnlyCraftBeerPi, reminder_status
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.status = {"enabled": False, "state": "disabled"}

        def enable():
            self.status.update(enabled=True, state="waiting_for_mash_in")
            return copy.deepcopy(self.status)

        self.controller = SimpleNamespace(
            enable_mash_ph_reminder=Mock(side_effect=enable),
            mash_ph_reminder_status=Mock(side_effect=lambda: copy.deepcopy(self.status)),
        )
        self.cbpi = SimpleNamespace(
            config_folder=SimpleNamespace(configFolderPath=str(root)),
            config={"TEMP_UNIT": "F"}, log=SimpleNamespace(logsFolderPath=str(root)),
            step=self.controller,
        )
        self.bridge = CraftBeerPiBridge(self.cbpi)

    def test_registration_is_once_per_plugin_process_and_supplies_no_browser_timestamp(self):
        self.bridge.enable_native_reminder()
        self.bridge.enable_native_reminder()
        self.controller.enable_mash_ph_reminder.assert_called_once_with()
        self.assertTrue(self.bridge.reminder_registered)
        self.assertEqual(self.bridge.service.store.list_days(), [])
        for state in ("waiting_for_mash_in", "pending", "shown", "acknowledged"):
            self.status["state"] = state
            self.assertEqual(self.bridge.service.handle("GET", "/api/reminder"),
                             (200, {"enabled": True, "state": state}))
        self.controller.enable_mash_ph_reminder.assert_called_once_with()

    def test_status_is_detached_and_get_does_not_arm_or_acknowledge(self):
        self.status.update(enabled=True, state="pending", run_id="run-one",
                           step_id="mash-in", confirmed_at=1000, due_at=1900,
                           remaining_seconds=900, unrelated="not exposed")
        before = copy.deepcopy(self.status)
        response = self.bridge.service.handle("GET", "/api/reminder")[1]
        self.assertNotIn("unrelated", response)
        response["state"] = "acknowledged"
        self.assertEqual(self.status, before)
        self.controller.enable_mash_ph_reminder.assert_not_called()

    def test_old_core_is_explicitly_unsupported_without_blocking_manual_recording(self):
        self.cbpi.step = SimpleNamespace()
        with self.assertLogs("cbpi4_BrewScribe.bridge", level="WARNING"):
            self.bridge.enable_native_reminder()
        self.assertFalse(self.bridge.reminder_registered)
        with self.assertRaises(APIError) as caught:
            self.bridge.service.handle("GET", "/api/reminder")
        self.assertEqual(caught.exception.status, 503)
        self.assertIn("Check pH manually", str(caught.exception))
        day = self.bridge.service.store.start_day()
        self.assertEqual(self.bridge.service.store.get_day(day.day_id), day)

    def test_native_registration_failure_is_logged_and_never_looks_scheduled(self):
        for failure in (OSError("test I/O failure"), ValueError("invalid native state"), TypeError("incompatible API")):
            with self.subTest(failure=failure):
                self.controller.enable_mash_ph_reminder.side_effect = failure
                with self.assertLogs("cbpi4_BrewScribe.bridge", level="ERROR"):
                    self.bridge.enable_native_reminder()
                with self.assertRaises(APIError) as caught:
                    self.bridge.service.handle("GET", "/api/reminder")
                self.assertEqual(caught.exception.status, 503)
                self.assertIn("do not assume an alarm", str(caught.exception))
                self.assertFalse(self.bridge.reminder_registered)

    def test_disabled_or_malformed_native_enable_response_is_not_success(self):
        self.controller.enable_mash_ph_reminder.side_effect = None
        for status in ({"enabled": False, "state": "disabled"}, {"enabled": True, "state": "invented"}):
            self.status = status
            with self.assertLogs("cbpi4_BrewScribe.bridge", level="ERROR"):
                self.bridge.enable_native_reminder()
            self.assertFalse(self.bridge.reminder_registered)

    def test_transport_status_is_read_only_and_missing_or_bad_data_is_explicit(self):
        for method, route, expected in (
            ("POST", "/api/reminder", 405), ("GET", "/api/reminder?confirmed_at=1000", 400),
        ):
            with self.assertRaises(APIError) as caught:
                self.bridge.service.handle(method, route)
            self.assertEqual(caught.exception.status, expected)
        service = BrewDayService(BrewDayStore(Path(self.directory.name) / "standalone.sqlite3"))
        with self.assertRaises(APIError) as caught:
            service.handle("GET", "/api/reminder")
        self.assertEqual(caught.exception.status, 503)
        service.reminder = lambda: {"enabled": "yes", "state": "pending"}
        with self.assertLogs("cbpi4_BrewScribe.service", level="ERROR"):
            with self.assertRaises(APIError) as caught:
                service.handle("GET", "/api/reminder")
        self.assertEqual(caught.exception.status, 503)

    def test_status_validation_preserves_clock_values_and_rejects_malformed_data(self):
        for state in ("disabled", "waiting_for_mash_in", "pending", "shown", "acknowledged"):
            supplied = {"enabled": state != "disabled", "state": state, "confirmed_at": -1000,
                        "due_at": 0.125, "remaining_seconds": 0}
            self.assertEqual(reminder_status(supplied), supplied)
        for invalid in (
            None, [], {}, {"enabled": 1, "state": "pending"}, {"enabled": True, "state": []},
            {"enabled": True, "state": "pending", "run_id": ""},
            *({"enabled": True, "state": "pending", "due_at": value}
              for value in (True, "1000", math.inf, math.nan, 10 ** 400)),
            {"enabled": True, "state": "pending", "remaining_seconds": -1},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                reminder_status(invalid)

    def test_standalone_status_proxy_is_only_get_and_never_registers_or_starts_a_timer(self):
        host = ReadOnlyCraftBeerPi("http://127.0.0.1:8000")
        value = {"enabled": True, "state": "pending", "remaining_seconds": 899}
        with patch.object(host, "get", return_value=value) as get:
            self.assertEqual(host.reminder("AIOHTTP_SESSION=fake-session; unrelated=not-forwarded"), value)
        get.assert_called_once_with("/brewscribe/api/reminder",
                                   cookie="AIOHTTP_SESSION=fake-session", on_session_cookie=None)


if __name__ == "__main__":
    unittest.main()
