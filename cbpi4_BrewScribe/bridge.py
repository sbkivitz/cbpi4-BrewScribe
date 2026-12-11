"""Use the host's log handlers; never subscribe another temperature logger."""

import asyncio
import copy
import json
import logging
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

from .service import APIError, BrewDayService, _finite
from .store import BrewDayStore
from .summary import SummaryManager
from .temperature_logs import TemperatureLogs
from .host import reminder_status
from .native_reminders import NativeReminders
from .recipes import recipe_state
from .time_of_day import read_clock_format

logger = logging.getLogger(__name__)


class CraftBeerPiBridge:
    def __init__(self, cbpi):
        self.cbpi = cbpi
        root = Path(cbpi.config_folder.configFolderPath)
        config_path = root / "brewscribe.json"
        configuration = (
            json.loads(config_path.read_text(encoding="utf-8"))
            if config_path.exists() else {}
        )
        if (
            not isinstance(configuration, dict)
            or set(configuration) - {"sensors"}
            or not isinstance(configuration.get("sensors", []), list)
        ):
            raise ValueError("brewscribe.json must contain only a sensors array")
        unit = str(cbpi.config.get("TEMP_UNIT", "unknown")).lower()
        if unit not in {"c", "f"}:
            unit = "unknown"
        sensors = []
        for selected in configuration.get("sensors", []):
            if not isinstance(selected, dict) or set(selected) - {"sensor_id", "label", "unit"}:
                raise ValueError("Each selected temperature sensor needs sensor_id, optional label, and optional unit")
            sensors.append({"unit": unit, **selected})
        self.auto_temperature_sources = "sensors" not in configuration
        if self.auto_temperature_sources:
            sensors = self._kettle_temperature_sources(unit)
        temperatures = TemperatureLogs(Path(cbpi.log.logsFolderPath), sensors)
        store = BrewDayStore(root / "brewscribe" / "brewday.sqlite3")
        self.reminder_error = None
        self.reminder_registered = False
        self.service = BrewDayService(
            store, SummaryManager(
                store, store.path.with_suffix(".archives"), temperatures, recipe_file=root / "upload" / "beer.xml",
                config_folder=root,
            ),
            vessels=self._vessels,
            recipe=self._recipe,
            settings=self._settings,
            reminder=self._reminder,
        )
        self.lock = asyncio.Lock()
        self.checkpoints = NativeReminders(cbpi, store.path.parent / "native-checkpoints.json", plan=self._open_plan)
        self._recipe_events = deque()
        self._event_writer = None
        self._last_native_recipe = None
        self._lifecycle_registered = False

    def _open_plan(self):
        """The open brew's recipe plan, for the last reminder: its planned OG and whether top-up water is added. None
        with no open log."""
        day = self.service.store.open_day()
        return None if day is None else self.service.summaries.recipe_plan(day.day_id)

    def _kettle_temperature_sources(self, unit):
        items = getattr(getattr(self.cbpi, "kettle", None), "data", None)
        if not isinstance(items, list):
            logger.warning("Kettle temperature sources are unavailable; no sources were selected")
            return []
        labels = {}
        for kettle in items:
            sensor_id = getattr(kettle, "sensor", None)
            if sensor_id in (None, ""):
                logger.warning("Kettle %s has no temperature sensor selected", getattr(kettle, "name", "?"))
                continue
            if not isinstance(sensor_id, str):
                raise ValueError("A kettle temperature sensor must be a configured sensor ID")
            name = str(getattr(kettle, "name", None) or sensor_id)
            names = labels.setdefault(sensor_id, [])
            if name not in names:
                names.append(name)
        return [{"sensor_id": sensor_id, "label": " / ".join(names), "unit": unit}
                for sensor_id, names in labels.items()]

    def _refresh_temperature_sources(self):
        if self.auto_temperature_sources:
            unit = str(self.cbpi.config.get("TEMP_UNIT", "unknown")).lower()
            unit = unit if unit in {"c", "f"} else "unknown"
            reader = self.service.summaries.temperatures
            reader.sensors = TemperatureLogs(reader.directory, self._kettle_temperature_sources(unit)).sensors

    async def start_native_checkpoints(self):
        await self.checkpoints.start()
        if self.checkpoints.started and not self._lifecycle_registered:
            self.cbpi.step.add_listener(self._record_lifecycle)
            self._lifecycle_registered = True
            self._record_lifecycle(None, self.cbpi.step.snapshot())

    def _record_lifecycle(self, event, snapshot):
        try:
            raw = {"basic": snapshot["basic"], "steps": snapshot["steps"]}
            normalized = recipe_state(raw)
            observation = {"event": event or "snapshot", "brewing_at": snapshot["at"]}
            if not isinstance(observation["event"], str) or len(observation["event"]) > 64:
                raise ValueError("Invalid native lifecycle event name")
            _finite(observation["brewing_at"], "Native brewing time")
        except (ValueError, TypeError, KeyError):
            logger.exception("Could not capture a native brewing lifecycle observation")
            return
        if normalized == self._last_native_recipe:
            return
        self._last_native_recipe = normalized
        self._recipe_events.append((raw, observation))
        if self._event_writer is None or self._event_writer.done():
            self._event_writer = asyncio.create_task(self._consume_recipe_events())

    async def _drain_recipe_events(self):
        while self._recipe_events:
            raw, observation = self._recipe_events[0]
            await asyncio.to_thread(self.service.observe_recipe, raw, native_observation=observation)
            self._recipe_events.popleft()

    async def _consume_recipe_events(self):
        try:
            async with self.lock:
                await self._drain_recipe_events()
        except APIError:
            logger.exception("Native recipe observations remain queued; recording will retry")

    async def stop_native_checkpoints(self):
        if self._lifecycle_registered:
            self.cbpi.step.remove_listener(self._record_lifecycle)
            self._lifecycle_registered = False
        if self._event_writer is not None:
            await self._event_writer
        await self.checkpoints.stop()

    def enable_native_reminder(self):
        if self.reminder_registered:
            return
        controller = getattr(self.cbpi, "step", None)
        enable = getattr(controller, "enable_mash_ph_reminder", None)
        status = getattr(controller, "mash_ph_reminder_status", None)
        if not callable(enable) or not callable(status):
            self.reminder_error = "This CraftBeerPi host does not support automatic mash pH reminders. Check pH manually about 15 minutes after mixing."
            logger.warning(self.reminder_error)
            return
        try:
            enable()
            if not reminder_status(status())["enabled"]:
                raise ValueError("CraftBeerPi did not enable the mash pH reminder")
        except (OSError, ValueError, TypeError):
            self.reminder_error = "The native mash pH reminder could not start. Check CraftBeerPi and check pH manually; do not assume an alarm is set."
            logger.exception(self.reminder_error)
            return
        self.reminder_registered = True
        self.reminder_error = None
        logger.info("Native mash pH reminder enabled: 15 brewing minutes after confirmed mash-in")

    def _reminder(self):
        if self.checkpoints.error:
            raise APIError(503, self.checkpoints.error)
        if self.reminder_error:
            raise APIError(503, self.reminder_error)
        status = getattr(getattr(self.cbpi, "step", None), "mash_ph_reminder_status", None)
        if not callable(status):
            raise APIError(503, "This CraftBeerPi host does not provide native mash pH reminder status.")
        return reminder_status(status())

    def _settings(self):
        return {"temperature_unit": str(self.cbpi.config.get("TEMP_UNIT", "")).lower(),
                "clock_format": read_clock_format(self.cbpi.config.get("CLOCK_FORMAT"))}

    def _vessels(self):
        controller = getattr(self.cbpi, "kettle", None)
        items = getattr(controller, "data", None)
        if not isinstance(items, list):
            raise ValueError("CraftBeerPi's kettle controller is unavailable")
        return [
            {"id": getattr(item, "id", None), "name": getattr(item, "name", None)}
            for item in items
        ]

    def _recipe(self):
        controller = getattr(self.cbpi, "step", None)
        if controller is None or not isinstance(getattr(controller, "profile", None), list):
            raise ValueError("CraftBeerPi's brewing step controller is unavailable")
        return copy.deepcopy({
            "basic": dict(controller.basic_data),
            "steps": [
                {
                    "id": step.id, "name": step.name, "type": step.type,
                    "status": step.status.value, "props": step.props.to_dict(),
                }
                for step in controller.profile
            ],
        })

    async def observe_recipe(self):
        async with self.lock:
            await self._drain_recipe_events()
            # Copy host-owned objects on its event loop, not in a worker thread.
            try:
                snapshot = self._recipe()
            except ValueError as error:
                logger.exception("Could not read CraftBeerPi's brewing step controller")
                raise APIError(503, "CraftBeerPi recipe activity is unavailable; manual recording remains available.") from error
            return await asyncio.to_thread(self.service.observe_recipe, snapshot)

    async def _flush(self, sensor_ids):
        for sensor_id in sensor_ids:
            flush = getattr(self.cbpi.log, "_flush_datalogger", None)
            if flush is not None:
                await flush(sensor_id)
            else:
                # Older hosts expose the same loggers but not the chart-flush helper.
                data_logger = self.cbpi.log.datalogger.get(sensor_id)
                if data_logger is not None:
                    for handler in list(data_logger.handlers):
                        await asyncio.to_thread(handler.flush)

    async def handle(self, method, target, body=None):
        async with self.lock:
            await self._drain_recipe_events()
            path = urlsplit(target).path
            if path == "/api/temperature-status" or method == "POST" and path == "/api/days":
                self._refresh_temperature_sources()
            if method == "GET" and path == "/api/recipe":
                try:
                    snapshot = self._recipe()
                except ValueError as error:
                    logger.exception("Could not read CraftBeerPi's brewing step controller")
                    raise APIError(503, "CraftBeerPi recipe activity is unavailable; manual recording remains available.") from error
                return 200, await asyncio.to_thread(self.service.observe_recipe, snapshot)
            sensor_ids = []
            if method == "POST" and path == "/api/days":
                sensor_ids = [
                    selected["sensor_id"]
                    for selected in self.service.summaries.temperatures.sensors
                ]
            parts = path.strip("/").split("/")
            if path in ("/api/brew-day/readings", "/api/brew-day/additions"):
                # As for a recipe link, CraftBeerPi's recipe is copied here, on its event loop. A recipe that can't be
                # read leaves BrewScribe unable to tell a reading's vessel, which the answer then says.
                try:
                    snapshot = self._recipe()
                except (OSError, ValueError, TypeError, AttributeError):
                    logger.exception("Could not copy CraftBeerPi's current recipe for a reading from Brew Day")
                    snapshot = None
                return await asyncio.to_thread(self.service.handle, method, target, body, recipe_snapshot=snapshot)
            if method == "POST" and len(parts) == 4 and parts[:2] == ["api", "days"] and parts[-1] == "recipe-link":
                try:
                    previous = await asyncio.to_thread(self.service.recipe_link_retry, parts[2], body)
                except (ValueError, LookupError):
                    # Preserve the service's normal validation/status mapping.
                    return await asyncio.to_thread(self.service.handle, method, target, body, recipe_snapshot=None)
                if previous is not None:
                    return 200, previous
                snapshot = None
                if body["recipe"] is not None:
                    try:
                        snapshot = self._recipe()
                    except (OSError, ValueError, TypeError, AttributeError):
                        logger.exception("Could not copy CraftBeerPi's current recipe for confirmation")
                return await asyncio.to_thread(
                    self.service.handle, method, target, body, recipe_snapshot=snapshot,
                )
            if method == "POST" and len(parts) == 4 and parts[:2] == ["api", "days"] and parts[-1] == "finish":
                boundaries = self.service.store.temperature_boundaries(parts[2])
                if boundaries is not None and boundaries["end"] is None:
                    sensor_ids = [series["sensor_id"] for series in boundaries["start"]["series"]]
            try:
                await self._flush(sensor_ids)
            except OSError as error:
                logger.exception("Could not flush CraftBeerPi's existing temperature log")
                raise APIError(503, "Could not flush existing temperature logs; retry Start or Close") from error
            if method == "POST" and path == "/api/days":
                return await asyncio.to_thread(self.service.handle, method, target, body,
                                               recipe_snapshot=self._starting_recipe())
            return await asyncio.to_thread(self.service.handle, method, target, body)

    def _starting_recipe(self):
        """CraftBeerPi's brew steps as a brew starts, copied here, on its event loop, for the recipe file the brew
        keeps; None when they can't be read, and the brew then keeps its recipe file once its log sees them."""
        try:
            return self._recipe()
        except (OSError, ValueError, TypeError, AttributeError):
            logger.debug("CraftBeerPi's brew steps couldn't be copied as a brew started", exc_info=True)
            return None
