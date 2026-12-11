"""Run with the host's existing Python environment; no controller is started."""

import io
import asyncio
import http.client
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from cbpi4_BrewScribe.__main__ import DevelopmentServer
from cbpi4_BrewScribe.host import ReadOnlyCraftBeerPi
from cbpi4_BrewScribe.store import BrewDayStore


def craftbeerpi_module(error):
    """Whether an ImportError is about one of CraftBeerPi's own modules, rather than BrewScribe's or anything else."""
    return error.name == "cbpi" or (error.name or "").startswith("cbpi.")


try:
    from aiohttp import web, CookieJar
    from aiohttp.test_utils import TestClient, TestServer
    from aiohttp_auth import auth
    from aiohttp_session import session_middleware
    from aiohttp_session.cookie_storage import EncryptedCookieStorage
    from cbpi4_BrewScribe.cbpi_extension import BrewScribeExtension, brew_day_page
    HOST_AVAILABLE = True
except ImportError as error:
    if error.name not in {"aiohttp", "aiohttp_auth", "aiohttp_session"} and not craftbeerpi_module(error):
        raise
    HOST_AVAILABLE = False

HOST_CLOCK = False
if HOST_AVAILABLE:
    try:
        # BrewScribe's checkpoint reminders wait on this clock, which stock CraftBeerPi 4 doesn't have.
        from cbpi.api import clock  # noqa: F401
        HOST_CLOCK = True
    except ImportError as error:
        if not craftbeerpi_module(error):
            raise


@unittest.skipUnless(HOST_AVAILABLE, "Use the existing CraftBeerPi interpreter for host integration tests")
@unittest.skipUnless(HOST_CLOCK, "Needs a CraftBeerPi with the simulated-time clock (cbpi.api.clock)")
class CraftBeerPiHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.log = root / "sensor_BK.log"
        self.log.write_bytes(b"2026-10-27 12:00:00.000,140.0\n")
        (root / "brewscribe.json").write_text(json.dumps({
            "sensors": [{"sensor_id": "BK", "unit": "f"}],
        }), encoding="utf-8")
        # CraftBeerPi's own login layer stays in place, so these tests prove BrewScribe works without signing in.
        policy = auth.SessionTktAuthentication(os.urandom(32), 60, include_ip=True)
        app = web.Application(middlewares=[
            session_middleware(EncryptedCookieStorage(os.urandom(32))),
            auth.auth_middleware(policy),
        ])

        def register(instance, url_prefix):
            subapp = web.Application()
            for name in dir(instance):
                method = getattr(instance, name)
                if callable(method) and getattr(method, "route", False):
                    subapp.router.add_route(method.method, method.path, method)
            app.add_subapp(url_prefix, subapp)

        async def flush(sensor_id):
            pass

        self.native_reminder = {"enabled": False, "state": "disabled"}
        self.reminder_registrations = 0

        def enable_reminder():
            self.reminder_registrations += 1
            self.native_reminder.update(enabled=True, state="waiting_for_mash_in")
            return dict(self.native_reminder)

        cbpi = SimpleNamespace(
            app=app,
            config_folder=SimpleNamespace(configFolderPath=str(root)),
            config={"TEMP_UNIT": "F"},
            kettle=SimpleNamespace(data=[SimpleNamespace(id="boil-id", name="Boil Kettle")]),
            step=SimpleNamespace(basic_data={"name": "Test recipe"}, profile=[],
                                 enable_mash_ph_reminder=enable_reminder,
                                 mash_ph_reminder_status=lambda: dict(self.native_reminder),
                                 add_listener=lambda listener: None, remove_listener=lambda listener: None,
                                 snapshot=lambda: {"at": 0, "basic": {"name": "Test recipe"}, "steps": [],
                                                   "active_id": None, "held_id": None}),
            notify=lambda *args, **kwargs: str(uuid4()),
            notification=SimpleNamespace(retire=lambda identity: None),
            log=SimpleNamespace(logsFolderPath=str(root), _flush_datalogger=flush),
            register=register,
            static_config={"index_url": "/cbpi_ui/static/index.html"},
        )
        self.extension = BrewScribeExtension(cbpi)
        self.client = TestClient(TestServer(app), cookie_jar=CookieJar(unsafe=True))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_dashboard_and_records_need_no_login_and_other_websites_are_refused(self):
        response = await self.client.get("/brewscribe/")
        self.assertEqual(response.status, 200)
        page = await response.text()
        self.assertIn("Finish brew day", page)
        # CraftBeerPi's /ws is one level up from BrewScribe's page; Brew Day is the page its "/" sends the browser on to.
        self.assertIn('<meta name="brewscribe-craftbeerpi" content="../">', page)
        self.assertIn('<meta name="brewscribe-brew-day" content="../cbpi_ui/static/index.html">', page)
        # Brew Day shows its BREWSCRIBE tab only where this isn't 404.
        self.assertNotEqual((await self.client.head("/brewscribe/")).status, 404)
        self.assertEqual((await self.client.get("/brewscribe/alarms.js")).status, 200)
        # No CraftBeerPi login, as its own pages never sign in; other websites are refused instead.
        for path in ("/brewscribe/api/days", "/brewscribe/api/vessels", "/brewscribe/api/recipe",
                     "/brewscribe/api/settings", "/brewscribe/api/reminder", "/brewscribe/api/history",
                     "/brewscribe/api/brew-day/readings"):
            self.assertEqual((await self.client.get(path)).status, 200, path)
            for site in ("same-origin", "none"):
                self.assertEqual((await self.client.get(path, headers={"Sec-Fetch-Site": site})).status, 200, (path, site))
            for site in ("cross-site", "same-site"):
                response = await self.client.get(path, headers={"Sec-Fetch-Site": site})
                self.assertEqual(response.status, 403, (path, site))
                self.assertIn("own page", (await response.json())["error"])
        for suffix in ("summary/download", "summary/view", "summary/temperatures.csv"):
            response = await self.client.get(f"/brewscribe/api/days/{uuid4()}/{suffix}", headers={"Sec-Fetch-Site": "cross-site"})
            self.assertEqual(response.status, 403, suffix)
        response = await self.client.post("/brewscribe/api/days", json={"day_id": str(uuid4())},
                                          headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status, 403)
        self.assertEqual(self.extension.bridge.service.store.list_days(), [])

    async def test_vessels_use_the_actual_kettle_controller(self):
        response = await self.client.get("/brewscribe/api/vessels")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"vessels": [{"id": "boil-id", "name": "Boil Kettle"}]})
        response = await self.client.get("/brewscribe/api/settings")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"temperature_unit": "f", "clock_format": "24-hour"})
        self.extension.cbpi.config["TEMP_UNIT"] = "C"
        response = await self.client.get("/brewscribe/api/settings")
        self.assertEqual(await response.json(), {"temperature_unit": "c", "clock_format": "24-hour"})
        # CraftBeerPi's clock setting, read as CraftBeerPi reads it: only exactly "12-hour" is 12-hour.
        for setting, expected in (("12-hour", "12-hour"), ("12-HOUR", "24-hour"), ("24-HOUR", "24-hour"),
                                  ("twelve", "24-hour")):
            self.extension.cbpi.config["CLOCK_FORMAT"] = setting
            response = await self.client.get("/brewscribe/api/settings")
            self.assertEqual((await response.json())["clock_format"], expected, setting)

    async def test_bundled_fonts_are_public_on_the_host_without_exposing_other_files(self):
        from cbpi4_BrewScribe.assets import FONT_FILES

        for name in FONT_FILES:
            with self.subTest(font=name):
                response = await self.client.get(f"/brewscribe/fonts/{name}")
                self.assertEqual(response.status, 200)
                content = await response.read()
                if name.endswith(".woff2"):
                    self.assertEqual(response.content_type, "font/woff2")
                    self.assertTrue(content.startswith(b"wOF2"))
                elif name.endswith(".txt"):
                    self.assertIn(b"SIL OPEN FONT LICENSE Version 1.1", content)
        response = await self.client.get("/brewscribe/fonts/not-a-font.woff2")
        self.assertEqual(response.status, 404)

    async def test_startup_enables_native_reminder_once_without_a_brew_log_or_browser_trigger(self):
        self.assertEqual(self.reminder_registrations, 1)
        self.assertEqual(self.extension.bridge.service.store.list_days(), [])
        for state in ("waiting_for_mash_in", "pending", "shown", "acknowledged"):
            self.native_reminder["state"] = state
            response = await self.client.get("/brewscribe/api/reminder")
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.json(), {"enabled": True, "state": state})
        self.assertEqual(self.reminder_registrations, 1)
        response = await self.client.post("/brewscribe/api/reminder", json={"confirmed_at": 123})
        self.assertEqual(response.status, 405)
        self.assertEqual(self.reminder_registrations, 1)

    async def test_public_reminder_state_excludes_private_data_and_has_no_write_surface(self):
        self.native_reminder.update(state="pending", run_id="private-run", step_id="private-step",
                                    confirmed_at=10000, due_at=10900, remaining_seconds=900)
        response = await self.client.get("/brewscribe/status/reminder")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"enabled": True, "state": "pending"})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(self.reminder_registrations, 1)
        self.assertEqual(self.extension.bridge.service.store.list_days(), [])
        for path in ("/brewscribe/api/reminder", "/brewscribe/api/days"):
            self.assertEqual((await self.client.get(path, headers={"Sec-Fetch-Site": "cross-site"})).status, 403)
        self.assertEqual((await self.client.post("/brewscribe/status/reminder", json={})).status, 405)
        self.assertEqual((await self.client.get("/brewscribe/status/reminder?confirmed_at=1000")).status, 400)
        detailed = await self.client.get("/brewscribe/api/reminder")
        self.assertEqual(detailed.status, 200)
        self.assertEqual((await detailed.json())["run_id"], "private-run")

    async def test_standalone_reads_minimal_state_and_details_are_refused_to_other_websites(self):
        root = Path(self.temp.name)
        proxy = DevelopmentServer(
            0, BrewDayStore(root / "independent-proxy.sqlite3"),
            reminder=ReadOnlyCraftBeerPi(str(self.client.make_url("/"))).reminder,
        )
        thread = threading.Thread(target=proxy.serve_forever)
        thread.start()

        async def stop():
            await asyncio.to_thread(proxy.shutdown)
            await asyncio.to_thread(thread.join, 10)
            proxy.server_close()
            self.assertFalse(thread.is_alive())

        self.addAsyncCleanup(stop)

        def request():
            connection = http.client.HTTPConnection("127.0.0.1", proxy.server_port, timeout=5)
            try:
                connection.request("GET", "/api/reminder")
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        status, _ = await asyncio.to_thread(request)
        self.assertEqual(status, 200)
        self.assertEqual((await asyncio.to_thread(request))[1], {"enabled": True, "state": "waiting_for_mash_in"})
        self.assertEqual(self.reminder_registrations, 1)
        self.assertEqual(proxy.service.store.list_days(), [])
        self.assertEqual(self.extension.bridge.service.store.list_days(), [])
        def from_another_website():
            host_url = self.client.make_url("/")
            connection = http.client.HTTPConnection(host_url.host, host_url.port, timeout=5)
            try:
                connection.request("GET", "/brewscribe/api/reminder", headers={"Sec-Fetch-Site": "cross-site"})
                response = connection.getresponse()
                response.read()
                return response.status
            finally:
                connection.close()
        self.assertEqual(await asyncio.to_thread(from_another_website), 403)

    async def test_host_records_recipe_activity_with_no_browser_requests_and_exposes_shared_ph_checkpoints(self):
        from cbpi.api.dataclasses import Step, Props
        from cbpi.api.step import StepState

        day = self.extension.bridge.service.store.start_day()
        step = Step("boil-step", "Boil", type="BoilStep", status=StepState.ACTIVE,
                    props=Props({"Kettle": "boil-id"}))
        self.extension.cbpi.step.profile = [step]
        deadline = asyncio.get_running_loop().time() + 4
        while not self.extension.bridge.service.store.recipe_prompts(day.day_id) and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)
        prompts = self.extension.bridge.service.store.recipe_prompts(day.day_id)
        self.assertEqual(len(prompts), 1)
        self.assertIn("ph", prompts[0]["actions"])
        self.assertEqual(prompts[0]["vessel_id"], "boil-id")
        self.assertEqual(step.status, StepState.ACTIVE)
        path = f"/brewscribe/api/days/{day.day_id}"
        response = await self.client.get(path)
        self.assertEqual((await response.json())["recipe_prompts"], prompts)
        response = await self.client.post(path + "/prompts", json={"prompt_id": prompts[0]["prompt_id"]})
        self.assertEqual(response.status, 200)
        self.assertEqual((await response.json())["prompt"]["status"], "dismissed")

    async def test_start_close_and_real_zip_download_through_subapp(self):
        day_id = str(uuid4())
        response = await self.client.post("/brewscribe/api/days", json={
            "day_id": day_id, "started_at": "2026-10-27T23:00:00Z",
        })
        self.assertEqual(response.status, 200, await response.text())
        with self.log.open("ab") as output:
            output.write(b"1970-01-01 00:01:00.000,150.0\n")
        response = await self.client.post(f"/brewscribe/api/days/{day_id}/finish", json={})
        self.assertEqual(response.status, 200, await response.text())
        value = await response.json()
        response = await self.client.get(value["summary"]["download_url"])
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Content-Type"], "application/zip")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(await response.read())) as bundle:
            self.assertIn(b"150.0", bundle.read("temperatures.csv"))
            self.assertNotIn(b"140.0", bundle.read("temperatures.csv"))
            expected_report = bundle.read("summary.html")
            expected_csv = bundle.read("temperatures.csv")
        self.assertTrue(value["summary"]["view_url"].startswith("/brewscribe/api/"))
        response = await self.client.get(value["summary"]["view_url"])
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.read(), expected_report)
        self.assertEqual(response.headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertNotIn("Content-Disposition", response.headers)
        self.assertIn("frame-ancestors 'self'", response.headers["Content-Security-Policy"])
        response = await self.client.get(f"/brewscribe/api/days/{day_id}/summary/temperatures.csv")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.read(), expected_csv)
        self.assertEqual(response.headers["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment;", response.headers["Content-Disposition"])
        self.assertIn("BrewScribe%20temperatures.csv", response.headers["Content-Disposition"])

    async def test_a_browser_cannot_make_changes_from_another_website(self):
        for headers in ({"Origin": "https://unrelated.invalid"}, {"Sec-Fetch-Site": "cross-site"}):
            response = await self.client.post("/brewscribe/api/days", json={
                "day_id": str(uuid4()), "started_at": "2026-10-27T23:00:00Z",
            }, headers=headers)
            self.assertEqual(response.status, 403, headers)
            response = await self.client.post(f"/brewscribe/api/days/{uuid4()}/history", json={
                "entry_id": str(uuid4()), "action": "leave_out",
            }, headers=headers)
            self.assertEqual(response.status, 403, headers)
        self.assertIsNone(self.extension.bridge.service.store.open_day())

    async def test_brew_day_saves_a_reading_with_craftbeerpis_recipe_and_kettles(self):
        from cbpi.api.dataclasses import Step, Props
        from cbpi.api.step import StepState

        cbpi, store = self.extension.cbpi, self.extension.bridge.service.store
        cbpi.kettle.data.append(SimpleNamespace(id="copper-id", name="Copper"))
        cbpi.kettle.data.append(SimpleNamespace(id="hlt-id", name="HLT"))
        cbpi.step.profile = [Step("rest", "Rest", type="MashStep", status=StepState.ACTIVE,
                                  props=Props({"Kettle": "copper-id"}))]
        day = store.start_day()
        response = await self.client.get("/brewscribe/api/brew-day/readings")
        self.assertEqual(response.status, 200)
        answer = await response.json()
        self.assertEqual((answer["log"]["day_id"], answer["temperature_unit"], answer["volume_unit"]),
                         (day.day_id, "f", "us_gal"))
        # Each reminder's link opens its stage on BrewScribe's page inside CraftBeerPi, at its first reading.
        hlt, boil = "HLT", "Boil Kettle"
        self.assertEqual([(item["vessel"], item["page"]) for item in answer["reminders"]], [
            ("Copper", "/brewscribe/#stage=mash_start&focus=ph"), ("Copper", "/brewscribe/#stage=mash_end&focus=ph"),
            (hlt, "/brewscribe/#stage=strike_water&focus=volume"),
            (hlt, "/brewscribe/#stage=sparge_water&focus=level-before"),
            (boil, "/brewscribe/#stage=first_runnings&focus=gravity"),
            (boil, "/brewscribe/#stage=last_runnings&focus=gravity"),
            (hlt, "/brewscribe/#stage=sparge_water&focus=level-after"),
            (boil, "/brewscribe/#stage=pre_boil&focus=volume"), (boil, "/brewscribe/#stage=post_boil&focus=volume"),
            (boil, "/brewscribe/#stage=transfer&focus=volume"), (boil, "/brewscribe/#stage=transfer&focus=volume")])
        reading = {"entry_id": str(uuid4()), "day_id": day.day_id, "title": "Check mash pH", "kind": "ph", "value": 5.42}
        for headers in ({"Origin": "https://unrelated.invalid"}, {"Sec-Fetch-Site": "cross-site"}):
            response = await self.client.post("/brewscribe/api/brew-day/readings", json=reading, headers=headers)
            self.assertEqual(response.status, 403, headers)
        self.assertIsNone(store.entry(reading["entry_id"]))
        response = await self.client.post("/brewscribe/api/brew-day/readings", json=reading)
        self.assertEqual((response.status, (await response.json())["vessel"]), (201, "Copper"))
        self.assertEqual(store.entry(reading["entry_id"]).data["vessel_id"], "copper-id")
        response = await self.client.post("/brewscribe/api/brew-day/readings", json={**reading, "value": 5.5})
        self.assertEqual((response.status, (await response.json())["reason"]), (409, "entry_id_reused"))
        # Readings from one reminder, sent together: the HLT's level before the sparge is kept, and the level after
        # saves the sparge water from it.
        level = {"day_id": day.day_id, "title": "BrewScribe: HLT level before the sparge",
                 "readings": [{"entry_id": str(uuid4()), "kind": "level", "value": 10.0, "unit": "us_gal"}]}
        response = await self.client.post("/brewscribe/api/brew-day/readings", json=level)
        self.assertEqual((response.status, (await response.json())["text"]), (201, (
            "HLT 10.00 gal before the sparge kept in BrewScribe until the level after (Sparge water, HLT)")))
        water = {"entry_id": str(uuid4()), "kind": "sparge_water", "level_after": 4.6, "unit": "us_gal"}
        response = await self.client.post("/brewscribe/api/brew-day/readings", json={
            "day_id": day.day_id, "title": "BrewScribe: HLT level after the sparge", "readings": [water]})
        self.assertEqual((response.status, (await response.json())["text"]), (201, (
            "Sparge water 5.40 gal (HLT 10.00 → 4.60) saved in BrewScribe (Sparge water, HLT)")))
        data = store.entry(water["entry_id"]).data
        self.assertEqual((data["value"], data["level_before"], data["level_after"], data["vessel_id"]),
                         (5.4, 10.0, 4.6, "hlt-id"))
        self.assertIsNone(store.kept_level(day.day_id))

    async def test_brew_day_can_record_an_addition_but_get_and_other_origins_cannot(self):
        from cbpi.api.dataclasses import Step, Props
        from cbpi.api.step import StepState

        bridge = self.extension.bridge
        cbpi, store = bridge.cbpi, bridge.service.store
        cbpi.kettle.data.append(SimpleNamespace(id="bk", name="Boil Kettle"))
        cbpi.step.profile = [Step("boil", "Boil", type="BoilStep", status=StepState.ACTIVE,
                                  props=Props({"Kettle": "bk", "Hop_1": 15, "Hop_1_text": "1 Whirlfloc Tablet"}))]
        day = store.start_day()
        link = str(uuid4())
        response = await self.client.get("/brewscribe/api/recipe")
        recipe = (await response.json())["recipe"]
        response = await self.client.post(f"/brewscribe/api/days/{day.day_id}/recipe-link",
                                          json={"entry_id": link, "recipe": recipe})
        self.assertEqual(response.status, 200)
        route = "/brewscribe/api/brew-day/additions"
        response = await self.client.get(route)
        self.assertEqual(response.status, 200)
        offer, = (await response.json())["additions"]
        entry_id = str(uuid4())
        body = {"day_id": day.day_id, "recipe_link_id": link, "additions": [{
            "addition_key": offer["addition_key"], "occurrence_id": offer["occurrence_id"], "entry_id": entry_id,
            "actual": {"type": "fining", "name": "Whirlfloc", "amount": .5, "unit": "tablet"},
        }]}
        response = await self.client.post(route, json=body, headers={"Origin": "https://unrelated.invalid"})
        self.assertEqual(response.status, 403)
        self.assertIsNone(store.entry(entry_id))
        response = await self.client.post(route, json=body)
        self.assertEqual(response.status, 201)
        self.assertEqual((await response.json())["saved"][0]["entry_id"], entry_id)
        response = await self.client.post(route, json=body)
        self.assertEqual(response.status, 200)
        self.assertEqual(store.entry(entry_id).data["amount"], .5)

    async def test_duplicate_json_keys_and_oversized_uploads_are_rejected(self):
        response = await self.client.post(
            "/brewscribe/api/days", data='{"day_id":"a","day_id":"b"}',
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status, 400)
        response = await self.client.post(
            "/brewscribe/api/days", data=b"x" * (1024 * 1024 + 1),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status, 413)


@unittest.skipUnless(HOST_AVAILABLE, "Use the existing CraftBeerPi interpreter for host integration tests")
class BrewDayPageTests(unittest.TestCase):
    def test_brew_day_is_the_page_craftbeerpi_sends_its_root_on_to(self):
        def page(**settings):
            return brew_day_page(SimpleNamespace(**settings))

        self.assertEqual(page(static_config={"index_url": "/cbpi_ui/static/index.html"}), "../cbpi_ui/static/index.html")
        self.assertEqual(page(static_config={"index_url": " cbpi_ui/static/index.html "}), "../cbpi_ui/static/index.html")
        self.assertEqual(page(static_config={"index_url": "http://pi.local:8000/ui/"}), "http://pi.local:8000/ui/")
        # The copy CraftBeerPi's own "/" reads wins over the one loaded before start-up.
        self.assertEqual(page(config=SimpleNamespace(static={"index_url": "/a.html"}),
                              static_config={"index_url": "/b.html"}), "../a.html")
        for settings in ({}, {"static_config": {}}, {"static_config": {"index_url": " "}},
                         {"static_config": {"index_url": 3}}, {"config": {"TEMP_UNIT": "F"}}):
            self.assertEqual(page(**settings), "", settings)


if __name__ == "__main__":
    unittest.main()
