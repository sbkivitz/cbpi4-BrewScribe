import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from cbpi4_BrewScribe.bridge import CraftBeerPiBridge
from cbpi4_BrewScribe.service import APIError


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.logs = self.root / "logs"
        self.logs.mkdir()
        (self.root / "brewscribe.json").write_text(json.dumps({
            "sensors": [{"sensor_id": "BK", "label": "Kettle"}],
        }), encoding="utf-8")
        self.pending = [b"2026-10-25 12:00:00.000,140.0\n"]
        self.flushed = []

        async def flush(sensor_id):
            self.flushed.append(sensor_id)
            with (self.logs / f"sensor_{sensor_id}.log").open("ab") as output:
                for row in self.pending:
                    output.write(row)
            self.pending.clear()

        self.cbpi = SimpleNamespace(
            config_folder=SimpleNamespace(configFolderPath=str(self.root)),
            config={"TEMP_UNIT": "F"},
            kettle=SimpleNamespace(data=[SimpleNamespace(id="boil-id", name="Boil Kettle")]),
            log=SimpleNamespace(
                logsFolderPath=str(self.logs), _flush_datalogger=flush,
                add_sensor_data_listener=lambda *args: self.fail("A second temperature logger must never be attached"),
            ),
        )
        self.bridge = CraftBeerPiBridge(self.cbpi)
        self.day_id = str(uuid4())

    async def start(self):
        return await self.bridge.handle("POST", "/api/days", {
            "day_id": self.day_id, "started_at": "2026-10-25T19:00:00Z",
        })

    async def test_real_log_files_are_flushed_before_both_boundaries_and_download_contains_only_batch_points(self):
        await self.start()
        self.assertEqual(self.flushed, ["BK"])
        self.pending.extend([
            b"2026-10-25 13:00:00.000,150.0\n",
            b"1970-01-01 00:01:00.000,151.0\n",
        ])
        path = f"/api/days/{self.day_id}"
        _, response = await self.bridge.handle("POST", path + "/finish", {})
        self.assertEqual(self.flushed, ["BK", "BK"])
        self.assertEqual(response["summary"]["point_count"], 2)
        self.assertEqual(response["summary"]["series"][0]["unit"], "f")
        self.pending.append(b"2026-10-25 14:00:00.000,180.0\n")
        _, download = await self.bridge.handle("GET", path + "/summary/download")
        self.assertEqual(self.flushed, ["BK", "BK"])
        with zipfile.ZipFile(download.path) as bundle:
            rows = list(csv.DictReader(io.StringIO(bundle.read("temperatures.csv").decode())))
        self.assertEqual([float(row["temperature"]) for row in rows], [150, 151])
        self.assertEqual(self.bridge.service.store.path.parent.name, "brewscribe")

    async def test_flush_error_leaves_log_open_and_reports_retryable_failure(self):
        await self.start()
        self.cbpi.log._flush_datalogger = AsyncMock(side_effect=OSError("unavailable"))
        with self.assertLogs("cbpi4_BrewScribe.bridge", level="ERROR"):
            with self.assertRaises(APIError) as caught:
                await self.bridge.handle("POST", f"/api/days/{self.day_id}/finish", {})
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(self.bridge.service.store.get_day(self.day_id).status, "active")
        self.assertIsNone(self.bridge.service.store.temperature_boundaries(self.day_id)["end"])

    async def test_close_uses_original_sensor_selection_not_a_changed_configuration(self):
        await self.start()
        self.bridge.service.summaries.temperatures.sensors.clear()
        self.pending.append(b"2026-10-25 13:00:00.000,150.0\n")
        _, response = await self.bridge.handle("POST", f"/api/days/{self.day_id}/finish", {})
        self.assertEqual(self.flushed, ["BK", "BK"])
        self.assertEqual(response["summary"]["point_count"], 1)

    async def test_invalid_configuration_does_not_silently_drop_sensor_selection(self):
        (self.root / "brewscribe.json").write_text('{"sensor": ["BK"]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "sensors"):
            CraftBeerPiBridge(self.cbpi)

    async def test_default_capture_uses_explicit_kettle_sensor_ids_not_kettle_names(self):
        (self.root / "brewscribe.json").unlink()
        self.cbpi.kettle.data[0].sensor = "BK"
        bridge = CraftBeerPiBridge(self.cbpi)
        _, status = await bridge.handle("GET", "/api/temperature-status")
        self.assertEqual(status["sources"][0]["sensor_id"], "BK")
        self.assertEqual(status["sources"][0]["label"], "Boil Kettle")
        await bridge.handle("POST", "/api/days", {
            "day_id": self.day_id, "started_at": "2026-10-25T19:00:00Z",
        })
        self.assertEqual(self.flushed, ["BK"])
        self.assertEqual(bridge.service.store.temperature_boundaries(self.day_id)["start"]["series"][0]["sensor_id"], "BK")

    async def test_explicit_empty_selection_is_not_overwritten_by_auto_selection(self):
        (self.root / "brewscribe.json").write_text('{"sensors":[]}', encoding="utf-8")
        self.cbpi.kettle.data[0].sensor = "BK"
        bridge = CraftBeerPiBridge(self.cbpi)
        self.assertEqual((await bridge.handle("GET", "/api/temperature-status"))[1]["state"], "not_configured")
        self.assertEqual(self.flushed, [])

    async def test_kettle_sources_are_refreshed_when_controllers_load_later(self):
        (self.root / "brewscribe.json").unlink()
        self.cbpi.kettle.data.clear()
        bridge = CraftBeerPiBridge(self.cbpi)
        self.cbpi.kettle.data.append(SimpleNamespace(id="new", name="HLT", sensor="BK"))
        await bridge.handle("POST", "/api/days", {
            "day_id": self.day_id, "started_at": "2026-10-25T19:00:00Z",
        })
        self.assertEqual(self.flushed, ["BK"])
        self.assertEqual(bridge.service.store.temperature_boundaries(self.day_id)["start"]["series"][0]["label"], "HLT")

    async def test_shared_kettle_sensor_is_selected_once_without_fabricating_two_series(self):
        (self.root / "brewscribe.json").unlink()
        self.cbpi.kettle.data[:] = [
            SimpleNamespace(id="first", name="Mash Tun", sensor="BK"),
            SimpleNamespace(id="second", name="HLT", sensor="BK"),
        ]
        bridge = CraftBeerPiBridge(self.cbpi)
        self.assertEqual(bridge.service.summaries.temperatures.sensors,
                         [{"sensor_id": "BK", "label": "Mash Tun / HLT", "unit": "f"}])

    async def test_host_restart_does_not_finish_the_open_brew_log(self):
        await self.start()
        restarted = CraftBeerPiBridge(self.cbpi)
        self.assertEqual(restarted.service.store.open_day().day_id, self.day_id)
        self.assertEqual(restarted.service.store.open_day().status, "active")

    async def test_vessels_are_read_from_the_current_host_configuration_without_log_flushes(self):
        self.assertEqual(await self.bridge.handle("GET", "/api/vessels"),
                         (200, {"vessels": [{"id": "boil-id", "name": "Boil Kettle"}]}))
        self.cbpi.kettle.data[0].name = "Renamed"
        self.assertEqual((await self.bridge.handle("GET", "/api/vessels"))[1]["vessels"][0]["name"], "Renamed")
        self.cbpi.kettle.data.clear()
        self.assertEqual((await self.bridge.handle("GET", "/api/vessels"))[1]["vessels"], [])
        self.assertEqual(self.flushed, [])

    async def test_recipe_reference_values_are_read_only_and_snapshotted_from_host_metadata(self):
        basic = {
            "name": "Explicit host recipe",
            "brewing_reference": {
                "mash_water": {"value": 30, "unit": "l"},
                "grist": {"value": 8, "unit": "kg"},
                "water_ions_ppm": {"chloride": 150, "sulfate": 75},
            },
        }
        self.cbpi.step = SimpleNamespace(basic_data=basic, profile=[])
        await self.start()
        _, response = await self.bridge.handle("GET", "/api/recipe")
        facts = response["recipe"]["reference_values"]
        self.assertEqual(facts["water_grist_ratio"]["l_per_kg"], 3.75)
        self.assertEqual(facts["chloride_sulfate_ratio"], 2)
        self.assertNotIn("reference_values", basic)
        basic["brewing_reference"]["grist"]["value"] = 10
        await self.bridge.handle("GET", "/api/recipe")
        snapshots = [entry.data["recipe"] for entry in self.bridge.service.store.entries(self.day_id)
                     if entry.kind == "step" and entry.data.get("event") == "recipe_observed"]
        self.assertEqual([recipe["reference_values"]["water_grist_ratio"]["l_per_kg"] for recipe in snapshots],
                         [3.75, 3])
        self.assertEqual(self.flushed, ["BK"])
        self.assertFalse(any(entry.kind in {"volume", "gravity", "ph", "addition"}
                             for entry in self.bridge.service.store.entries(self.day_id)))

    async def test_display_zone_query_reaches_report_without_changing_original_times(self):
        await self.start()
        original_start = self.bridge.service.store.get_day(self.day_id).started_at
        await self.bridge.handle("POST", f"/api/days/{self.day_id}/finish", {})
        pages = {}
        # CraftBeerPi without a clock setting, then with CLOCK_FORMAT set to 12-hour.
        for setting in (None, "12-hour"):
            if setting is not None:
                self.cbpi.config["CLOCK_FORMAT"] = setting
            _, download = await self.bridge.handle(
                "GET", f"/api/days/{self.day_id}/summary/download?time_zone=America%2FLos_Angeles",
            )
            with zipfile.ZipFile(download.path) as bundle:
                summary = json.loads(bundle.read("summary.json"))
                pages[setting] = bundle.read("summary.html").decode()
            self.assertEqual(summary["display_time_zone"], "America/Los_Angeles")
            self.assertEqual(summary["day"]["started_at"], original_start)
        self.assertIn("Sun 25 Oct 2026", pages[None])
        self.assertIn('<span class="val lo"><span class="nw">12:00</span>', pages[None])
        self.assertIn('<span class="val lo"><span class="nw">12:00 PM</span>', pages["12-hour"])

    async def test_settings_give_craftbeerpis_clock_setting_and_24_hour_without_one(self):
        missing = object()
        for setting, expected in (("12-hour", "12-hour"), ("24-hour", "24-hour"), ("12-HOUR", "24-hour"),
                                  (" 12-hour", "24-hour"), (missing, "24-hour"), (None, "24-hour"), ("", "24-hour"),
                                  ("13-hour", "24-hour")):
            with self.subTest(setting=setting):
                self.cbpi.config.pop("CLOCK_FORMAT", None)
                if setting is not missing:
                    self.cbpi.config["CLOCK_FORMAT"] = setting
                self.assertEqual(await self.bridge.handle("GET", "/api/settings"),
                                 (200, {"temperature_unit": "f", "clock_format": expected}))

    async def test_each_brew_keeps_a_copy_of_its_recipe_file_from_its_start(self):
        upload = self.root / "upload" / "beer.xml"
        self.assertEqual((self.bridge.service.summaries.recipe_file, self.bridge.service.summaries.config_folder),
                         (upload, self.root))
        upload.parent.mkdir()
        upload.write_bytes(b"<RECIPES><RECIPE><NAME>Kept</NAME></RECIPE></RECIPES>")
        own = self.root / "recipes" / "kolsch-id.xml"
        own.parent.mkdir()
        own.write_bytes('<?xml version="1.0" encoding="UTF-8"?>\n<RECIPES>\n<RECIPE><NAME>Kölsch</NAME></RECIPE>\n'
                        "</RECIPES>".encode("utf-8"))
        archives = self.bridge.service.store.path.with_suffix(".archives")
        # The brew steps CraftBeerPi has as each log opens: one before 4.7.7.post65, then one loaded from the Recipe
        # Book with the recipe's own BeerXML file
        for basic, kept in (({"name": "Kept"}, upload),
                            ({"name": "Kölsch", "source_xml": "recipes/kolsch-id.xml", "source_xml_recipe": "Kölsch"},
                             own)):
            with self.subTest(recipe=basic["name"]):
                self.cbpi.step = SimpleNamespace(basic_data=basic, profile=[])
                self.day_id = str(uuid4())
                await self.start()
                self.assertEqual((archives / self.day_id / "recipe.xml").read_bytes(), kept.read_bytes())
                await self.bridge.handle("POST", f"/api/days/{self.day_id}/finish", {})


if __name__ == "__main__":
    unittest.main()
