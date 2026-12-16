"""Freeze temperature history at close and build downloadable batch summaries."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import math
import os
import tempfile
import threading
import time
import re
import unicodedata
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import UUID
from urllib.parse import quote

from . import __version__
from .assets import Asset
from .beerxml import MAX_BYTES as MAX_RECIPE_BYTES, find_recipe, read_recipe
from .calculations import refractometer_from_entry
from .calculations import flow_from_timed_readings
from .history import history as past_brews, record as history_record
from .recipes import SOURCE_XML, source_fields
from .report import display_zone, render_plain_report, render_report, water_treatment, yeast_text
from .report_data import (
    SPARGE_WATER, build, logs_temperature_unit, observed_recipe_names, observed_recipe_sources,
    recipe_file_temperature_unit,
)
from .store import BrewDayStore, ConflictError, NotFoundError, superseded_entries
from .temperature_logs import TEMPERATURE_COLUMNS, TemperatureLogs, csv_text
from .time_of_day import DEFAULT_CLOCK_FORMAT, read_clock_format

logger = logging.getLogger(__name__)
REPORT_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'self'"
)
# A finished brew's figures for Past brews are kept in its archive folder, so its temperatures aren't read again.
FIGURES_FILE = "figures.json"
# Which file a brew's recipe.xml is a copy of, beside it: {"from": "source_xml", "source_xml", "source_xml_recipe"} for
# the recipe's own BeerXML file from CraftBeerPi's Recipe Book, {"from": "beer.xml"} for beer.xml. A copy without one
# is beer.xml's.
KEPT_SOURCE_FILE = "recipe.json"
# Past brews works out brews it hasn't yet for about this long per request, newest first, so no request waits on every
# brew's temperatures; the page asks again until they're all done.
HISTORY_WORK_SECONDS = 2.0
# The fields an open brew's plan gives for each yeast in its recipe file (recipe_plan), beside the words the page shows.
PLAN_YEAST_FIELDS = ("name", "laboratory", "product_id", "form", "amount_text", "min_c", "max_c", "add_to_secondary")
# Tells SummaryManager._recipe that beer.xml hasn't been read yet.
_UNREAD = object()


class SummaryError(RuntimeError):
    pass


@dataclass(frozen=True)
class Download:
    path: Path
    content_type: str
    filename: str


def download_disposition(filename: str) -> str:
    if not filename or any(ord(char) < 32 or ord(char) == 127 or char in '"\\/' for char in filename):
        raise ValueError("Invalid summary download filename")
    fallback = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(filename, safe="")}'


def _download_filename(day, zone) -> str:
    name = "".join(
        " " if unicodedata.category(char).startswith("C") or char in '<>:"/\\|?*' else char
        for char in unicodedata.normalize("NFC", day.name)
    )
    name = " ".join(name.split()).strip(" .")[:100].rstrip(" .") or "Brew day"
    recorded_start = datetime.fromisoformat(day.started_at.replace("Z", "+00:00"))
    try:
        started = recorded_start.astimezone(zone)
    except OverflowError:
        started = recorded_start.astimezone(timezone.utc)
    stamp = f"{started.year:04d}-{started.month:02d}-{started.day:02d} {started:%H-%M-%S}"
    zone_name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "-", started.tzname() or "UTC")
    return f"{name} - {stamp} {zone_name} - BrewScribe.zip"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sync_directory(path):
    if os.name == "posix":
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _atomic_json(path: Path, value: dict):
    name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as output:
            name = Path(output.name)
            json.dump(value, output, allow_nan=False, sort_keys=True, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
        _sync_directory(path.parent)
    finally:
        if name is not None:
            name.unlink(missing_ok=True)


def _read_recipe(path) -> Optional[bytes]:
    """A recipe file's bytes, or None when it's missing, unreadable or bigger than any recipe file needs to be."""
    if path is None:
        return None
    try:
        with Path(path).open("rb") as source:
            data = source.read(MAX_RECIPE_BYTES + 1)
    except OSError:
        return None
    return data if len(data) <= MAX_RECIPE_BYTES else None


class SummaryManager:
    def __init__(
        self, store: BrewDayStore, directory: Path,
        temperatures: Optional[TemperatureLogs] = None,
        recipe_file: Optional[Path] = None,
        config_folder: Optional[Path] = None,
    ):
        self.store = store
        self.directory = Path(directory)
        self.temperatures = temperatures
        # CraftBeerPi keeps only the last recipe file uploaded, so each brew keeps its own copy from its start.
        self.recipe_file = None if recipe_file is None else Path(recipe_file)
        # CraftBeerPi's config folder, whose recipes folder holds each Recipe Book recipe's own BeerXML file.
        self.config_folder = None if config_folder is None else Path(config_folder)
        self._lock = threading.RLock()
        # The open brew and the recipe its log last tried to keep a copy for: the log sees the brew steps every second.
        self._observed = None
        # {day_id: (latest entry, the recipe's own BeerXML files its entries name)}, for Past brews.
        self._sources = {}

    def temperature_status(self, day_id=None):
        start = None
        reader = self.temperatures
        if day_id is not None:
            if self.store.get_day(day_id).status == "finished":
                raise ConflictError("Temperature-source status is for open brew logs; the saved archive is unchanged.")
            boundaries = self.store.temperature_boundaries(day_id)
            if boundaries is None:
                return {"configured": False, "state": "unavailable", "sources": [],
                        "warnings": ["This brew has no saved temperature-log selection."]}
            start = boundaries["start"]
            reader = None if not start["configured"] else TemperatureLogs(
                Path(start["source_directory"]),
                [{key: item[key] for key in ("sensor_id", "label", "unit")}
                 for item in start["series"]],
            )
        if reader is None or not reader.sensors:
            return {"configured": False, "state": "not_configured", "sources": [],
                    "warnings": ["No temperature logs are selected. Manual readings can still be recorded."]}
        current = reader.capture_boundary()
        warnings = list(current["warnings"])
        original = {item["sensor_id"]: item for item in start["series"]} if start else {}
        sources = []
        for item in current["series"]:
            previous = original.get(item["sensor_id"])
            files = item["files"]
            old_files = {file["file_id"]: file for file in previous["files"]} if previous else {}
            active = next((file for file in old_files.values()
                           if file["name"] == f"sensor_{item['sensor_id']}.log"), None)
            retained = not previous or bool(previous["files"]) and (
                active is None or any(file["file_id"] == active["file_id"] for file in files)
            )
            grew = previous is not None and any(
                file["size"] > old_files.get(file["file_id"], {}).get("size", 0) for file in files
            )
            available = bool(files)
            if not available:
                warnings.append(f"{item['label']}: CraftBeerPi has no log file for this probe, so its temperatures can't be saved.")
            if not retained:
                warnings.append(f"{item['label']}: readings from the start of this brew are already deleted.")
            if item["unit"] == "unknown":
                warnings.append(f"{item['label']}: BrewScribe doesn't know whether this probe logs °F or °C.")
            sources.append({
                "sensor_id": item["sensor_id"], "label": item["label"], "unit": item["unit"],
                "available": available, "has_new_bytes": grew, "starting_interval_retained": retained,
            })
        state = "unavailable" if any(not item["available"] for item in sources) else (
            "warning" if warnings else
            "waiting" if start and not any(item["has_new_bytes"] for item in sources) else "available"
        )
        return {"configured": True, "state": state, "sources": sources,
                "warnings": list(dict.fromkeys(warnings))}

    def start_day(self, *, current_recipe: Optional[dict] = None, **parameters):
        """Open a brew's log, keeping a copy of its recipe file from CraftBeerPi's brew steps as they are now
        (current_recipe, as recipe_state gives them; None when they couldn't be read)."""
        boundary = (
            {"configured": False, "series": [], "warnings": []}
            if self.temperatures is None else self.temperatures.capture_boundary()
        )
        day = self.store.start_day(**parameters, temperature_boundary=boundary)
        self._keep_recipe(day.day_id, current_recipe)
        return day

    def observe_recipe(self, day_id: str, recipe: dict):
        """The open brew's log saw CraftBeerPi's brew steps (recipe, as recipe_state gives them): keep a copy of the
        brew's recipe file if it has none yet, or the recipe's own file in place of a copy of beer.xml. Tried once for
        each recipe the log sees, as it sees the steps every second."""
        seen = (day_id, recipe.get("name"), recipe.get("source_xml"), recipe.get("source_xml_recipe"))
        if seen != self._observed:
            self._observed = seen
            self._keep_recipe(day_id, recipe)

    def _keep_recipe(self, day_id: str, recipe: Optional[dict]):
        """Copy the brew's recipe file into its folder as recipe.xml, with which file it is in recipe.json, from
        CraftBeerPi's brew steps (recipe). Starting a brew never fails over it.

        The recipe's own BeerXML file, when the steps name one (source_xml) that's still there and holds their recipe
        (source_xml_recipe): CraftBeerPi deletes it with its Recipe Book recipe, which the brewer can do mid-brew. Else
        beer.xml, only when it holds a recipe of the steps' name (source_xml_recipe when they have it, else their name):
        otherwise beer.xml holds another recipe. A copy of the recipe's own file is never replaced, and a copy of
        beer.xml only by the recipe's own file."""
        if not isinstance(recipe, dict):
            return
        try:
            with self._lock:
                if self.store.get_day(day_id).status == "finished":
                    return
                folder = self._folder(day_id)
                kept = (folder / "recipe.xml").exists()
                source = source_fields(recipe)
                if kept and (self._kept_source(folder) is not None or not source):
                    return
                data, origin = self._own_file(source), {"from": "source_xml", **source}
                if data is None and not kept:
                    wanted = source.get("source_xml_recipe", recipe.get("name"))
                    data, origin = self._upload_with(wanted), {"from": "beer.xml"}
                if data is None:
                    return
                folder.mkdir(parents=True, exist_ok=True)
                descriptor, name = tempfile.mkstemp(dir=folder, suffix=".xml")
                try:
                    with os.fdopen(descriptor, "wb") as output:
                        output.write(data)
                        output.flush()
                        os.fsync(output.fileno())
                    os.replace(name, folder / "recipe.xml")
                    _sync_directory(folder)
                finally:
                    Path(name).unlink(missing_ok=True)
                # Written after the copy: a copy whose record is missing counts as beer.xml's, which the recipe's own
                # file replaces when the log next sees the steps.
                _atomic_json(folder / KEPT_SOURCE_FILE, origin)
        except Exception:  # Any failure only costs the report its recipe targets.
            logger.exception("Could not keep a copy of the recipe file with the brew")

    @staticmethod
    def _kept_source(folder: Path) -> Optional[dict]:
        """{source_xml, source_xml_recipe} of the recipe's own BeerXML file a brew's recipe.xml is a copy of, from
        recipe.json; None for a copy of beer.xml."""
        try:
            record = json.loads((folder / KEPT_SOURCE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return None
        if not isinstance(record, dict) or record.get("from") != "source_xml":
            return None
        return source_fields(record) or None

    def _source_path(self, source_xml) -> Optional[Path]:
        """Where a recipe's own BeerXML file is, from its source_xml ("recipes/<id>.xml" in CraftBeerPi's config
        folder); None without a config folder, for a path CraftBeerPi doesn't write, or for one that leaves the config
        folder's recipes folder once links are followed."""
        if self.config_folder is None or not isinstance(source_xml, str) or not SOURCE_XML.fullmatch(source_xml):
            return None
        try:
            recipes = (self.config_folder / "recipes").resolve()
            path = (self.config_folder / source_xml).resolve()
        except (OSError, RuntimeError):  # A link that loops, or a folder that can't be read
            return None
        return path if path.parent == recipes else None

    def _own_file(self, source: dict) -> Optional[bytes]:
        """The bytes of the recipe's own BeerXML file, {source_xml, source_xml_recipe}, when it's still there, isn't
        bigger than any recipe file needs to be and holds the recipe named source_xml_recipe; else None."""
        path = self._source_path(source.get("source_xml"))
        try:
            data = _read_recipe(path) if path is not None and path.is_file() else None
        except OSError:
            return None
        return data if data is not None and find_recipe(data, [source["source_xml_recipe"]]) is not None else None

    def _upload_with(self, name) -> Optional[bytes]:
        """beer.xml's bytes when it holds a recipe called name; else None. A beer.xml too big to keep is logged."""
        if self.recipe_file is None or not isinstance(name, str) or not name.strip():
            return None
        try:
            if not self.recipe_file.is_file():
                return None
            if self.recipe_file.stat().st_size > MAX_RECIPE_BYTES:
                logger.warning("The recipe file is too big to keep with the brew; its report won't have targets")
                return None
        except OSError:
            return None
        data = _read_recipe(self.recipe_file)
        return data if data is not None and find_recipe(data, [name]) is not None else None

    def finish_day(self, day_id: str, reason: str):
        boundaries = self.store.temperature_boundaries(day_id)
        boundary = None
        if boundaries is not None and boundaries["end"] is None:
            start = boundaries["start"]
            if start["configured"]:
                selections = [
                    {key: series[key] for key in ("sensor_id", "label", "unit")}
                    for series in start["series"]
                ]
                boundary = TemperatureLogs(
                    Path(start["source_directory"]), selections
                ).capture_boundary()
            else:
                boundary = {"configured": False, "series": [], "warnings": []}
        return self.store.finish_day(day_id, reason, temperature_boundary=boundary)

    def _folder(self, day_id: str) -> Path:
        return self.directory / str(UUID(day_id))

    def prepare(self, day_id: str) -> dict:
        with self._lock:
            if self.store.get_day(day_id).status != "finished":
                raise ConflictError("Close the brew log before preparing its final summary")
            folder = self._folder(day_id)
            folder.mkdir(parents=True, exist_ok=True)
            _sync_directory(folder.parent)
            csv_path, manifest_path = folder / "temperatures.csv", folder / "temperatures.json"
            if manifest_path.exists():
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (ValueError, UnicodeDecodeError) as error:
                    raise SummaryError("The archived temperature manifest is unreadable") from error
                if (
                    not isinstance(manifest, dict)
                    or not {"warnings", "temperature_status", "row_count", "point_count", "series", "sha256"}.issubset(manifest)
                    or not isinstance(manifest["warnings"], list)
                    or not all(isinstance(item, str) for item in manifest["warnings"])
                    or not isinstance(manifest["temperature_status"], str)
                    or manifest["temperature_status"] not in {
                        "complete", "partial", "unavailable", "not_configured", "recovered_unverified",
                    }
                    or any(
                        type(manifest[key]) is not int or manifest[key] < 0
                        for key in ("row_count", "point_count")
                    )
                    or manifest["point_count"] > manifest["row_count"]
                    or not isinstance(manifest["series"], list)
                    or not isinstance(manifest["sha256"], str)
                ):
                    raise SummaryError("The archived temperature manifest is invalid")
                if not csv_path.is_file() or _sha256(csv_path) != manifest.get("sha256"):
                    raise SummaryError("The archived temperature snapshot failed its integrity check")
                return self._status(day_id, manifest)
            boundaries = self.store.temperature_boundaries(day_id)
            if csv_path.exists():
                rows = points = 0
                try:
                    with csv_path.open(encoding="utf-8", newline="") as source:
                        reader = csv.DictReader(source)
                        if reader.fieldnames != list(TEMPERATURE_COLUMNS):
                            raise SummaryError("The recovered temperature snapshot has an invalid header")
                        for row in reader:
                            if None in row or any(value is None for value in row.values()):
                                raise SummaryError("The recovered temperature snapshot has an incomplete row")
                            rows += 1
                            if row["temperature"]:
                                if not math.isfinite(float(row["temperature"])):
                                    raise SummaryError("The recovered temperature snapshot has an invalid value")
                                points += 1
                except (csv.Error, UnicodeDecodeError, ValueError) as error:
                    raise SummaryError("The recovered temperature snapshot could not be decoded") from error
                manifest = {
                    "temperature_status": "recovered_unverified",
                    "row_count": rows,
                    "point_count": points,
                    "series": [],
                    "warnings": [
                        "A completed temperature snapshot was recovered after an interrupted close. Its original completeness warnings are unavailable."
                    ],
                    "sha256": _sha256(csv_path),
                }
                _atomic_json(manifest_path, manifest)
                return self._status(day_id, manifest)
            descriptor, temporary_name = tempfile.mkstemp(dir=folder, suffix=".csv")
            os.close(descriptor)
            temporary = Path(temporary_name)
            try:
                if (
                    boundaries is None or boundaries["end"] is None
                    or not boundaries["start"]["configured"]
                ):
                    with temporary.open("w", newline="", encoding="utf-8") as output:
                        csv.writer(output).writerow(TEMPERATURE_COLUMNS)
                    manifest = {
                        "temperature_status": (
                            "not_configured" if boundaries is not None
                            and not boundaries["start"]["configured"] else "unavailable"
                        ),
                        "row_count": 0, "point_count": 0, "series": [],
                        "warnings": [
                            "No start boundaries exist; a batch interval cannot safely be inferred from timestamps."
                            if boundaries is None else (
                                "No CraftBeerPi temperature logs were configured for this brew day."
                                if not boundaries["start"]["configured"] else
                                "No durable closing boundary exists; later temperature points will not be guessed into this batch."
                            )
                        ],
                    }
                else:
                    start = boundaries["start"]
                    selections = [
                        {key: series[key] for key in ("sensor_id", "label", "unit")}
                        for series in start["series"]
                    ]
                    reader = TemperatureLogs(Path(start["source_directory"]), selections)
                    manifest = reader.copy_interval(start, boundaries["end"], temporary)
                manifest["sha256"] = _sha256(temporary)
                with temporary.open("r+b") as output:
                    os.fsync(output.fileno())
                os.replace(temporary, csv_path)
                _sync_directory(folder)
                _atomic_json(manifest_path, manifest)
                return self._status(day_id, manifest)
            finally:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _status(day_id: str, manifest: dict) -> dict:
        return {
            "status": "ready_with_warnings" if manifest["warnings"] else "ready",
            **manifest,
            "download_url": f"/api/days/{day_id}/summary/download",
            "view_url": f"/api/days/{day_id}/summary/view",
        }

    @staticmethod
    def _calculations(entries) -> tuple[list[dict], list[str]]:
        groups = defaultdict(list)
        warnings = []
        calculations = []
        # A replaced or withdrawn reading stays in the log but is left out of every calculation.
        gone = superseded_entries(entries)
        entries = [
            entry for entry in entries
            if getattr(entry, "entry_id", None) not in gone and entry.kind != "withdrawal"
        ]
        for entry in entries:
            if entry.kind in {"ph", "gravity"} and isinstance(entry.data.get("temperature"), (int, float)):
                temperature = entry.data["temperature"]
                unit = entry.data.get("temperature_unit")
                celsius = temperature if unit == "c" else (temperature - 32) * 5 / 9 if unit == "f" else None
                if celsius is not None and not 10 <= celsius <= 35:
                    warnings.append(
                        f"Sample temperature {temperature} {unit.upper()} in receipt #{entry.sequence} is outside "
                        "the usual cooled-sample range (50-95 F / 10-35 C). The actual entry is retained; "
                        "no temperature or pH correction is inferred."
                    )
            if entry.kind == "gravity" and entry.data.get("instrument") == "refractometer" and entry.data.get("scale") == "brix":
                try:
                    estimate = refractometer_from_entry(entry.data)
                except ValueError as error:
                    warnings.append(f"SG estimate unavailable for Brix reading received as #{entry.sequence}: {error}")
                else:
                    calculations.append({"kind": "refractometer_sg_estimate", "entry_ids": [entry.entry_id], **estimate})
                    warnings.extend(estimate["warnings"])
            if entry.kind != "volume":
                continue
            data = entry.data
            # A Sparge water volume is what went from the HLT into the mash tun, not what the HLT held, so it's never
            # compared with the HLT's other volumes.
            if data.get("measurement_stage") == SPARGE_WATER:
                continue
            source_clock = None if entry.timing is None else entry.timing["source_clock"]
            if source_clock is None:
                warnings.append("Some volume readings lack elapsed-time provenance; no rate is inferred from their wall timestamps.")
            if not {"vessel", "unit", "value"}.issubset(data):
                warnings.append("An incomplete volume entry was retained but not used in calculations.")
                continue
            identity = ("id", data["vessel_id"]) if data.get("vessel_id") else ("name", data["vessel"])
            key = (identity, data["unit"], data.get("basis", "observed"))
            groups[key].append((source_clock, entry))
        for (_, unit, basis), readings in groups.items():
            blocks = []
            for pair in readings:
                clock = pair[0]
                if not blocks or not clock or not blocks[-1][-1][0] or clock["clock_id"] != blocks[-1][-1][0]["clock_id"]:
                    blocks.append([])
                blocks[-1].append(pair)
            readings = [
                pair for block in blocks
                for pair in (sorted(block, key=lambda pair: pair[0]["monotonic_ms"]) if block[0][0] else block)
            ]
            if len(readings) < 2:
                continue
            for previous, current in zip(readings, readings[1:]):
                vessel = current[1].data["vessel"]
                if unit not in {"l", "us_gal"} or any(
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0
                    for value in (previous[1].data["value"], current[1].data["value"])
                ):
                    warnings.append(f"A volume comparison for {vessel} has unsupported values or units.")
                    continue
                elapsed_minutes, timing_limit = None, ""
                try:
                    if previous[0] is None or current[0] is None:
                        raise ValueError("Capture times are unavailable.")
                    result = flow_from_timed_readings(
                        previous[1].data["value"], current[1].data["value"],
                        previous[0], current[0], unit,
                    )
                    elapsed_minutes = (current[0]["monotonic_ms"] - previous[0]["monotonic_ms"]) / 60000
                except ValueError as error:
                    timing_limit = (
                        "Elapsed time unknown across browser reloads or devices, or without capture times. "
                        "Compared in receipt order; no per-minute rate is shown."
                        if previous[0] is None or current[0] is None or previous[0]["clock_id"] != current[0]["clock_id"]
                        else f"Elapsed time unknown: {error} No per-minute rate is shown."
                    )
                    warnings.append(f"Volume comparison for {vessel}: {timing_limit}")
                same_stage = previous[1].data.get("measurement_stage") == current[1].data.get("measurement_stage")
                rate_supported = same_stage and elapsed_minutes is not None and elapsed_minutes >= 1
                calculations.append({
                    "kind": "average_volume_flow" if rate_supported else "volume_change", "vessel": vessel,
                    **({"vessel_id": current[1].data["vessel_id"]} if current[1].data.get("vessel_id") else {}),
                    "volume_basis": basis,
                    **(asdict(result) if rate_supported else {"volume_unit": unit}),
                    "from_volume": previous[1].data["value"], "to_volume": current[1].data["value"],
                    "volume_change": current[1].data["value"] - previous[1].data["value"],
                    "elapsed_minutes": elapsed_minutes,
                    "entry_ids": [previous[1].entry_id, current[1].entry_id],
                    "assumptions": timing_limit or (
                        "Same vessel, unit, stage, and temperature basis; average net volume change, not an instantaneous runoff or pump rate."
                        if rate_supported else
                        "Different brew-day stages; these spot checks do not establish a runoff or pump rate."
                        if not same_stage else "Less than one minute between spot checks; no per-minute rate is shown."
                    ),
                })
        return calculations, list(dict.fromkeys(warnings))

    def download(self, day_id: str, time_zone: str = "UTC", clock_format: str = DEFAULT_CLOCK_FORMAT) -> Download:
        """The brew's ZIP. Its report gives times of day in time_zone, in the form clock_format (CraftBeerPi's clock
        setting) asks for; nothing else in the ZIP depends on the clock setting."""
        try:
            zone = display_zone(time_zone)
        except RuntimeError as error:
            raise SummaryError(str(error)) from error
        clock = read_clock_format(clock_format)
        with self._lock:
            summary, snapshot = self._summary(day_id, time_zone)
            folder = self._folder(day_id)
            zone_suffix = "" if time_zone == "UTC" else (
                "-tz-" + hashlib.sha256(time_zone.encode("utf-8")).hexdigest()
            )
            # A report is kept under a name made of everything it depends on, so one made otherwise is never reused:
            # the entries it has and their timing, BrewScribe's version, the clock setting and the time zone.
            final = folder / (
                f"summary-{snapshot['last_sequence']}-{snapshot['clock_revision']}-{__version__}-{clock}"
                f"{zone_suffix}.zip"
            )
            filename = _download_filename(snapshot["day"], zone)
            if final.is_file():
                return Download(final, "application/zip", filename)

            page, drawn = self._report(day_id, summary, zone, folder, clock)
            if not drawn:
                # Not kept under the usual name, so the next download tries to draw the sheet again.
                final = final.with_name(final.stem + "-plain.zip")
            descriptor, name = tempfile.mkstemp(dir=folder, suffix=".zip")
            os.close(descriptor)
            temporary = Path(name)
            try:
                with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                    self._zip_text(bundle, "summary.json", json.dumps(summary, allow_nan=False, indent=2))
                    self._zip_text(bundle, "summary.html", page)
                    self._zip_text(bundle, "events.csv", self._events_csv(snapshot["entries"]))
                    self._zip_text(
                        bundle, "clock-observations.json",
                        json.dumps(snapshot["clock_observations"], allow_nan=False, indent=2),
                    )
                    # The Pi may believe it is 1970. ZIP dates must not use that clock.
                    info = zipfile.ZipInfo("temperatures.csv")
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with bundle.open(info, "w") as target, (folder / "temperatures.csv").open("rb") as source:
                        for chunk in iter(lambda: source.read(1024 * 1024), b""):
                            target.write(chunk)
                os.replace(temporary, final)
            finally:
                temporary.unlink(missing_ok=True)
            return Download(final, "application/zip", filename)

    def _summary(self, day_id: str, time_zone: str = "UTC") -> tuple[dict, dict]:
        """What the report, the ZIP and Past brews are made from: the brew, every entry, the calculations and the
        archived temperatures' manifest. Returns it with the snapshot it came from."""
        temperature_manifest = self.prepare(day_id)
        snapshot = self.store.snapshot(day_id, include_clock_observations=True)
        calculations, warnings = self._calculations(snapshot["entries"])
        pending = sum(
            prompt["kind"] == "step" and prompt["status"] == "pending"
            and not prompt.get("superseded_by") and not prompt.get("recorded_entries")
            for prompt in snapshot["recipe_prompts"]
        )
        if pending:
            checkpoints = "recipe checkpoint remains" if pending == 1 else "recipe checkpoints remain"
            warnings.append(f"{pending} {checkpoints} unconfirmed. No missing manual readings have been invented.")
        if any(
            entry.timing is None
            or entry.timing["occurred_time_quality"] != "synchronized"
            for entry in snapshot["entries"]
        ):
            warnings.append("Some event times are client-reported, uncertain, or estimated; original timestamps are preserved.")
        summary = {
            "format_version": 1, "brewscribe_version": __version__,
            "display_time_zone": time_zone,
            "day": asdict(snapshot["day"]),
            "last_sequence": snapshot["last_sequence"],
            "clock_revision": snapshot["clock_revision"],
            "entries": [asdict(entry) for entry in snapshot["entries"]],
            "recipe_prompts": snapshot["recipe_prompts"],
            "temperatures": temperature_manifest,
            "calculations": calculations,
            "warnings": list(dict.fromkeys(temperature_manifest["warnings"] + warnings)),
            "scope": (
                f"Includes {len(snapshot['entries'])} entries received through receipt sequence "
                f"#{snapshot['last_sequence']}. Disconnected clients may still hold pending entries; "
                "download again after synchronization."
            ),
        }
        return summary, snapshot

    def _recipe(self, day_id: str, sources: Optional[list] = None, *, sequence: Optional[int] = None,
                current=_UNREAD) -> tuple[Optional[bytes], Optional[str], Optional[dict]]:
        """The recipe file a brew's report, plan and figures use: its bytes; where they're from, the copy kept with
        the brew ("snapshot") or the file as it is now ("current"); and for the recipe's own BeerXML file,
        {source_xml, source_xml_recipe}, else None for beer.xml.

        The kept copy; else the recipe's own file as it is now, the first of the brew's (sources; from its entries,
        as of its latest entry sequence, when not given) that's still there and holds its recipe; else beer.xml as it
        is now (current, when it has been read already)."""
        folder = self._folder(day_id)
        recipe = _read_recipe(folder / "recipe.xml")
        if recipe is not None:
            return recipe, "snapshot", self._kept_source(folder)
        for source in self._brew_sources(day_id, sequence) if sources is None else sources:
            recipe = self._own_file(source)
            if recipe is not None:
                return recipe, "current", source
        recipe = _read_recipe(self.recipe_file) if current is _UNREAD else current
        return recipe, "current" if recipe is not None else None, None

    def _brew_sources(self, day_id: str, sequence: Optional[int] = None) -> list:
        """The recipe's own BeerXML files a brew's entries name (observed_recipe_sources). With its latest entry
        (sequence), they're read from its entries only when it changes: Past brews asks for every finished brew's."""
        if sequence is None:
            return observed_recipe_sources(self.store.entries(day_id))
        known = self._sources.get(day_id)
        if known is None or known[0] != sequence:
            known = (sequence, observed_recipe_sources(self.store.entries(day_id)))
            self._sources[day_id] = known
        return known[1]

    def recipe_plan(self, day_id: str) -> Optional[dict]:
        """What brew day takes from the recipe file the report's targets use. At Final volume / transfer: the recipe's
        planned OG; whether its equipment profile adds top-up water in the fermenter, which the planned OG counts; and
        its yeasts, in the file's order, as that's where the yeast is pitched. In litres, for Brew Day's boxes: the boil
        volume (the report's planned volume before the boil) and the sparge volume (its planned sparge liquor). None
        with no recipe file for the brew. The file's mash pH isn't taken: BeerSmith writes there its mash profile's pH,
        not a target.

        Each yeast gives its fields from the file, and text, the words the page shows: the report's Yeast field without
        the attenuation (yeast_text in report.py), its temperatures in the unit the brew's report will use."""
        entries = self.store.entries(day_id)
        data, _, source = self._recipe(day_id, observed_recipe_sources(entries))
        names = observed_recipe_names(entries) + ([source["source_xml_recipe"]] if source else [])
        recipe = read_recipe(data, names) if data is not None and names else None
        if recipe is None:
            return None
        og, top_up = recipe["og"], recipe["equipment_profile"]["top_up_water_litres"]
        sparge = recipe["sparge_step"]
        unit = self._report_temperature_unit(day_id, recipe)
        yeasts = [{**{key: yeast[key] for key in PLAN_YEAST_FIELDS}, "text": yeast_text(yeast, unit)}
                  for yeast in recipe["yeasts"]]
        return {"og": og if og is not None and 1.0 < og <= 1.2 else None, "top_up": bool(top_up and top_up > 0),
                "boil_litres": recipe["boil_litres"], "sparge_litres": sparge["infuse_litres"] if sparge else None,
                "yeasts": yeasts}

    def brew_day_plan(self, day_id: str) -> Optional[dict]:
        """Extended recipe plan for Brew Day pop-ups: everything in recipe_plan plus post-boil volume/boil-off figures
        (for instant pre-boil gravity fix advice) and BeerXML water-treatment miscs (for inline salts/acid recording)."""
        base = self.recipe_plan(day_id)
        if base is None:
            return None
        entries = self.store.entries(day_id)
        data, _, source = self._recipe(day_id, observed_recipe_sources(entries))
        names = observed_recipe_names(entries) + ([source["source_xml_recipe"]] if source else [])
        recipe = read_recipe(data, names) if data is not None and names else None
        if recipe is None:
            return base
        equip = recipe["equipment_profile"]
        treatments = [
            {
                "name": misc["name"],
                "amount": misc["amount"],
                "amount_text": misc["amount_text"],
                "is_weight": bool(misc.get("is_weight")),
                "use": misc.get("use") or "",
            }
            for misc in recipe["miscs"]
            if water_treatment(misc) and misc.get("name")
        ]
        return {
            **base,
            "batch_litres": recipe["batch_litres"],
            "trub_chiller_loss_litres": equip["trub_chiller_loss_litres"],
            "boil_minutes": recipe["boil_minutes"],
            "evaporation_percent": equip["evaporation_percent"],
            "water_treatments": treatments,
        }

    def addition_recipe(self, day_id: str, recipe: dict) -> Optional[dict]:
        """Use the linked recipe's structured ingredients, not a different brew's saved file."""
        source = source_fields(recipe)
        folder = self._folder(day_id)
        kept = self._kept_source(folder)
        name = source.get("source_xml_recipe") or recipe["name"]
        if source:
            data = _read_recipe(folder / "recipe.xml") if kept == source else self._own_file(source)
        elif not kept:
            data, _, _ = self._recipe(day_id, [])
        else:
            data = self._upload_with(name)
        return read_recipe(data, [name]) if data is not None else None

    def _report_temperature_unit(self, day_id: str, recipe: dict) -> str:
        """The unit an open brew's report will give the recipe file's temperatures in: the one its temperature logs
        share, as chosen when its log opened, since the report's logs are those; else the file's own
        (recipe_file_temperature_unit in report_data.py)."""
        boundaries = self.store.temperature_boundaries(day_id)
        start = boundaries["start"] if boundaries is not None else {}
        logs = start["series"] if start.get("configured") else []
        return recipe_file_temperature_unit(logs_temperature_unit(log["unit"] for log in logs), recipe)

    def _report(self, day_id: str, summary: dict, zone, folder: Path, clock_format: str) -> tuple[str, bool]:
        """The log sheet, and whether it could be drawn. Odd data never stops the ZIP: a sheet that fails to draw
        is replaced by a plain page, and the failure is logged."""
        boundaries = self.store.temperature_boundaries(day_id)
        recipe, origin, source = self._recipe(day_id)
        try:
            return render_report(summary, zone, folder / "temperatures.csv", boundaries, recipe, origin,
                                 clock_format=clock_format, recipe_source=source), True
        except OSError:
            raise
        except Exception:
            logger.exception("Could not draw the log sheet for a brew; its report is a plain page instead")
            return render_plain_report(summary), False

    # Past brews --------------------------------------------------------------------------------------------------

    def history(self, work_seconds: float = HISTORY_WORK_SECONDS) -> dict:
        """Past brews: every finished brew, newest first, with its figures, and the BeerSmith figures. A brew's figures
        are kept beside its archive until it changes. Brews not yet worked out are worked out newest first for about
        work_seconds, at least one each time; the rest wait for the next request."""
        days = sorted((day for day in self.store.list_days(1000) if day.status == "finished"),
                      key=lambda day: day.started_at, reverse=True)
        sequences = self.store.figure_sequences()
        left_out = self.store.left_out()
        current = _read_recipe(self.recipe_file)
        deadline = time.monotonic() + work_seconds
        records, worked = {}, False
        for day in days:
            sequence = sequences.get(day.day_id, 0)
            record = self._kept_figures(day.day_id, self._figures_key(day.day_id, sequence, current))
            if record is None and (not worked or time.monotonic() < deadline):
                record = self._work_out(day.day_id, sequence, current)
                worked = True
            records[day.day_id] = record
        return past_brews(days, records, left_out)

    def _figures_key(self, day_id: str, sequence: int, current: Optional[bytes]) -> Optional[str]:
        """What a brew's figures depend on: BrewScribe's version, its latest entry other than a leave-out, its archived
        temperatures and the recipe file its report uses (_recipe, with beer.xml as current), and which file that is.
        None until its temperatures are archived."""
        folder = self._folder(day_id)
        try:
            manifest = json.loads((folder / "temperatures.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return None
        recipe, origin, source = self._recipe(day_id, sequence=sequence, current=current)
        digest = "none" if recipe is None else hashlib.sha256(recipe).hexdigest()
        checksum = manifest.get("sha256") if isinstance(manifest, dict) else None
        return f"{__version__}|{sequence}|{checksum}|{json.dumps([origin, source], sort_keys=True)}|{digest}"

    def _kept_figures(self, day_id: str, key: Optional[str]) -> Optional[dict]:
        if key is None:
            return None
        try:
            kept = json.loads((self._folder(day_id) / FIGURES_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return None
        if not isinstance(kept, dict) or kept.get("key") != key or not isinstance(kept.get("record"), dict):
            return None
        return kept["record"]

    def _work_out(self, day_id: str, sequence: int, current: Optional[bytes]) -> dict:
        """One brew's figures, from the report's own sheet, kept for next time. A brew whose figures can't be worked
        out gets {"error": True}, the reason goes to the log, and it's tried again next time."""
        try:
            with self._lock:
                summary, _ = self._summary(day_id)
                folder = self._folder(day_id)
                recipe, origin, source = self._recipe(day_id, sequence=sequence, current=current)
                sheet = build(summary, timezone.utc, folder / "temperatures.csv",
                              self.store.temperature_boundaries(day_id), recipe, origin, recipe_source=source)
                record = history_record(sheet)
                key = self._figures_key(day_id, sequence, current)
                if key is not None:
                    _atomic_json(folder / FIGURES_FILE, {"key": key, "record": record})
                return record
        except Exception:  # One brew's odd data or unreadable archive never stops Past brews.
            logger.exception("Could not work out a finished brew's figures for Past brews")
            return {"error": True}

    def view(self, day_id: str, time_zone: str = "UTC", clock_format: str = DEFAULT_CLOCK_FORMAT) -> Asset:
        download = self.download(day_id, time_zone, clock_format)
        try:
            with zipfile.ZipFile(download.path) as bundle:
                content = bundle.read("summary.html")
        except (zipfile.BadZipFile, KeyError) as error:
            raise SummaryError("The archived brew-day report could not be read; retry the review.") from error
        return Asset(content, "text/html; charset=utf-8", REPORT_CONTENT_SECURITY_POLICY, "no-store")

    def temperature_csv(self, day_id: str, time_zone: str = "UTC") -> Download:
        try:
            zone = display_zone(time_zone)
        except RuntimeError as error:
            raise SummaryError(str(error)) from error
        with self._lock:
            manifest = self.prepare(day_id)
            if not manifest["row_count"]:
                raise NotFoundError("No archived temperature rows are available for this brew day.")
            day = self.store.get_day(day_id)
            filename = _download_filename(day, zone).removesuffix(".zip") + " temperatures.csv"
            return Download(
                self._folder(day_id) / "temperatures.csv",
                "text/csv; charset=utf-8",
                filename,
            )

    @staticmethod
    def _zip_text(bundle, name: str, text: str):
        info = zipfile.ZipInfo(name)
        info.compress_type = zipfile.ZIP_DEFLATED
        bundle.writestr(info, text.encode("utf-8"))

    @staticmethod
    def _events_csv(entries) -> str:
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow((
            "sequence", "entry_id", "kind", "raw_occurred_at", "raw_received_at",
            "source_id", "data_json", "estimated_occurred_at", "time_quality",
        ))
        for entry in entries:
            timing = entry.timing or {}
            writer.writerow((
                entry.sequence, entry.entry_id, entry.kind, entry.occurred_at,
                entry.received_at, csv_text(entry.source_id),
                csv_text(json.dumps(entry.data, allow_nan=False, sort_keys=True)),
                timing.get("estimated_occurred_at") or "",
                timing.get("occurred_time_quality", "unknown"),
            ))
        return output.getvalue()
