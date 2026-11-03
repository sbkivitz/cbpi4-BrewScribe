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
        _, download = await self.bridge.handle(
            "GET", f"/api/days/{self.day_id}/summary/download?time_zone=America%2FLos_Angeles",
        )
        with zipfile.ZipFile(download.path) as bundle:
            summary = json.loads(bundle.read("summary.json"))
            page = bundle.read("summary.html").decode()
        self.assertEqual(summary["display_time_zone"], "America/Los_Angeles")
        self.assertEqual(summary["day"]["started_at"], original_start)
        self.assertIn("America/Los_Angeles", page)
        self.assertIn("UTC-07:00", page)


if __name__ == "__main__":
    unittest.main()
