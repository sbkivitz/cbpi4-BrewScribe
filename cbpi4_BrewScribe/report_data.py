"""What the finished-brew log sheet shows, worked out from a closed brew's saved records.

The inputs are what the server has when it makes the report: the summary (the day, its entries, recipe prompts,
calculations and temperature manifest), the viewer's time zone, the archived temperatures.csv, the day's
temperature-log boundaries and the recipe file. Only the CSV handed in is read, and nothing is kept between calls.
Missing or odd data leaves a part of the sheet empty; it never raises.

Every time on the sheet is seconds since the log opened, on CraftBeerPi's clock. CraftBeerPi writes its log rows in
the host's local time from its own clock, which runs faster than real time on a simulator. BrewScribe's entries carry
the server's wall-clock time. The step changes that both clocks saw (native observations) line the two up.
"""

from __future__ import annotations

import bisect
import csv
import math
import re
from array import array
from datetime import datetime, timedelta, timezone
from typing import Optional

from .beerxml import KILOGRAMS, LITRES, leading, read_recipe, recipe_names
from .recipe_reference import mash_ph_target
from .recipes import recipe_identity, source_fields
from .store import HISTORY_KIND, superseded_entries
from .temperature_logs import clock_move

# Long quiet stretches are left out of the graphs and drawn hatched. False draws the whole log on one scale.
LEAVE_OUT_QUIET_STRETCHES = True
# BeerSmith fills in a taste rating of 30 and measured gravities of OG 1.046 and FG 1.010 in every new recipe, and they
# stay until the brewer types his own. True leaves them out of the report, with the ABV, efficiency and calories
# BeerSmith works out from those gravities. False shows them as BeerSmith's values.
LEAVE_OUT_BEERSMITH_STARTING_VALUES = True
BEERSMITH_START_RATING = 30.0
BEERSMITH_START_GRAVITIES = (1.046, 1.010)
QUIET_STRETCH_SECONDS = 2 * 3600
QUIET_MARGIN_SECONDS = 15 * 60
LEFT_OUT_SHARE = 5.0
QUIET_RANGE_F = 2.0
# How a step's target counts as reached and held.
REACHED_WITHIN_F = .5
HELD_WITHIN_F = 2.0
HELD_OUT_SECONDS = 120
# Log rows further apart than this break the line; a reading's vessel temperature needs rows this close.
LOG_GAP_SECONDS = 300
NEAREST_ROWS_SECONDS = 120
COLUMNS = 1400
MOMENT_SECONDS = 2
ANCHOR_SPACING_SECONDS = 5
SIMULATOR_RATE_DIFFERENCE = .05
STEP_GAP_SECONDS = 120
# No brewing probe reads beyond this; such a row is a fault, and it would only flatten the graph.
TEMPERATURE_LIMIT = 10000.0
WHOLE_LOG_TICK_HOURS = (1, 2, 3, 6, 12, 24)
WHOLE_LOG_MAX_TICKS = 10
# The graphs go in this order of the vessels' brewing roles (brewing_role), followed by any other vessels.
BREWING_ROLES = ("liquor", "mash", "boil")

NO_STAGE = "no_stage"
STAGES = {
    "strike_water": "HLT water prep", "mash_start": "Early mash", "mash": "During mash", "mash_end": "End of mash",
    "sparge_water": "Sparge water", "first_runnings": "First runnings", "last_runnings": "Last runnings",
    "pre_boil": "Before boil", "boil": "Boil", "post_boil": "After boil", "transfer": "Final volume / transfer",
}
MASH_STAGES = ("strike_water", NO_STAGE, "mash_start", "mash", "mash_end", "sparge_water", "first_runnings",
               "last_runnings")
# A Sparge water volume is the water that went from the HLT into the mash tun: the HLT's level before the sparge less
# its level after, never what a vessel held. Nothing that reads a vessel's volume may count it as one.
SPARGE_WATER = "sparge_water"
BOIL_STAGES = ("pre_boil", "boil", NO_STAGE)
KNOCK_OUT_STAGES = ("post_boil", "transfer", NO_STAGE)
# Stages that only older brews could choose; each shows only when a brew saved readings in it.
OLD_STAGES = {"mash"}
# Stages the readings tables show only when a brew saved readings in them: the old stages, and Sparge water, which brews
# logged before it was a stage couldn't have. A brew without one still shows its sparge as "Not recorded" in the Liquor
# box.
SHOWN_WITH_READINGS = OLD_STAGES | {SPARGE_WATER}
CONFIRMED_COMPENSATION = {"atc_confirmed", "at_calibration_temperature"}
MASHED = {"grain", "adjunct", ""}
_LOG_TIME = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}):(\d{2}(?:\.\d{1,6})?)")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def number(value) -> Optional[float]:
    """A finite number from saved data, or None; booleans and text are not numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def loose_number(value) -> Optional[float]:
    """A number CraftBeerPi may keep as text in a step's properties ("126", "40")."""
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    return number(value)


def text(value) -> str:
    return value if isinstance(value, str) else ""


def sparge_levels(data) -> Optional[tuple[float, float]]:
    """The HLT's levels before and after the sparge that a Sparge water volume was worked out from, in the reading's
    unit, or None for a sparge volume typed as it is."""
    before, after = number(data.get("level_before")), number(data.get("level_after"))
    return None if before is None or after is None else (before, after)


def trim(value: float, places: int = 1) -> str:
    """A number with up to `places` decimals and no trailing zeros: 126, 210.2."""
    shown = f"{value:.{places}f}"
    if "." in shown:
        shown = shown.rstrip("0").rstrip(".")
    return "0" if shown in ("-0", "") else shown


def minutes(seconds: float) -> int:
    return math.floor(seconds / 60)


def hm(seconds: float) -> str:
    """h:mm since the log opened, rounded down to the minute."""
    value = minutes(seconds)
    sign = "-" if value < 0 else ""
    value = abs(value)
    return f"{sign}{value // 60}:{value % 60:02d}"


def duration(count: int) -> str:
    count = max(0, count)
    return f"{count} min" if count < 60 else f"{count // 60} h {count % 60:02d} min"


def span(start: float, end: float) -> str:
    """How long from start to end, as the difference of the two printed times, so the two always agree."""
    return duration(minutes(end) - minutes(start))


def wall_seconds(value) -> Optional[float]:
    """Seconds since 1970 for a saved instant ("2026-11-13T22:07:09.251000Z"); None when it has no time zone."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.utcoffset() is None:
        return None
    return (parsed - _EPOCH).total_seconds()


def local_time(seconds: float, zone):
    try:
        moment = _EPOCH + timedelta(seconds=seconds)
    except (OverflowError, ValueError):
        return None
    try:
        return moment.astimezone(zone)
    except (OverflowError, ValueError, OSError):
        return moment


def date_text(moment) -> str:
    """"Fri 13 Nov 2026"."""
    if moment is None:
        return ""
    return f"{_WEEKDAYS[moment.weekday()]} {moment.day} {_MONTHS[moment.month - 1]} {moment.year}"


def weekday_text(moment) -> str:
    return "" if moment is None else _WEEKDAYS[moment.weekday()]


def degrees(unit: str) -> str:
    return {"f": "°F", "c": "°C"}.get(unit, "°")


def in_unit(fahrenheit: float, unit: str) -> float:
    """A rule's tolerance, written in °F, for a log in this unit."""
    return fahrenheit * 5 / 9 if unit == "c" else fahrenheit


def convert_temperature(value: float, unit: str, wanted: str) -> float:
    if unit == wanted or wanted not in {"c", "f"}:
        return value
    return value * 9 / 5 + 32 if wanted == "f" else (value - 32) * 5 / 9


def logs_temperature_unit(units) -> str:
    """The unit all of a brew's temperature logs are in, from each log's unit: "c" or "f"; "unknown" when they differ,
    when none is known, or with no logs."""
    units = {unit if unit in {"c", "f"} else "unknown" for unit in units}
    return units.pop() if len(units) == 1 and units != {"unknown"} else "unknown"


def recipe_file_temperature_unit(logs_unit: str, recipe: Optional[dict]) -> str:
    """The unit the report gives the recipe file's temperatures in: the brew's temperature logs' (logs_unit, from
    logs_temperature_unit), else the unit the file shows its mash steps in, else °C. recipe is the file's recipe as
    read_recipe gives it, or None."""
    if logs_unit in {"c", "f"}:
        return logs_unit
    for step in (recipe or {}).get("mash_steps", []):
        for shown in (step.get("display_step_temp"), step.get("infuse_temp")):
            if shown:
                return shown[1]
    return "c"


def observed_recipe_names(entries) -> list[str]:
    """The CraftBeerPi recipe names a brew's step entries saw, in the order first seen: what its recipe file must be
    named to be the brew's. A recipe from CraftBeerPi's Recipe Book gives the NAME of its recipe in its own BeerXML file
    (source_xml_recipe) too, ahead of its name: that stays the same when the recipe is renamed."""
    names = []
    for entry in entries:
        if entry.kind != "step" or not isinstance(entry.data, dict):
            continue
        recipe = entry.data.get("recipe")
        recipe = recipe if isinstance(recipe, dict) else {}
        for name in (source_fields(recipe).get("source_xml_recipe"), recipe.get("name"), entry.data.get("recipe_name")):
            if isinstance(name, str) and name.strip() and name.strip() not in names:
                names.append(name.strip())
    return names


def observed_recipe_sources(entries) -> list[dict]:
    """The recipe's own BeerXML files a brew's step entries name, as {source_xml, source_xml_recipe}, in the order
    first seen."""
    sources = []
    for entry in entries:
        if entry.kind != "step" or not isinstance(entry.data, dict):
            continue
        source = source_fields(entry.data.get("recipe"))
        if source and source not in sources:
            sources.append(source)
    return sources


def logged_recipe(entries) -> Optional[dict]:
    """The CraftBeerPi recipe a brew's targets come from, as BrewScribe's page and Brew Day take it while the brew is
    open (recipeForLog in app.js): while the log has a recipe link, the latest snapshot CraftBeerPi showed the log of
    that recipe (recipe_identity), with its settings as they were last seen, else the recipe the link confirmed; with
    no link, the latest recipe CraftBeerPi showed the log. None when the log saw no recipe. entries are in the order
    they were saved."""
    link, observed = None, []
    for entry in entries:
        event = entry.data.get("event") if entry.kind == "step" and isinstance(entry.data, dict) else None
        if event in ("recipe_link_confirmed", "recipe_link_removed"):
            link = entry.data.get("recipe")
        elif event == "recipe_observed" and isinstance(entry.data.get("recipe"), dict):
            observed.append(entry.data["recipe"])
    if isinstance(link, dict):
        return next((recipe for recipe in reversed(observed) if _same_recipe(recipe, link)), link)
    return observed[-1] if observed else None


def _same_recipe(first: dict, second: dict) -> bool:
    """Whether two recipe snapshots are the same recipe (recipe_identity); False for a snapshot that isn't one."""
    try:
        return recipe_identity(first) == recipe_identity(second)
    except (KeyError, TypeError, AttributeError):
        return False


def starting_gravities(measured) -> bool:
    """True when BeerSmith's measured OG and FG are still its starting values, 1.046 and 1.010."""
    og, fg = measured.get("og"), measured.get("fg")
    return og is not None and fg is not None and (round(og, 3), round(fg, 3)) == BEERSMITH_START_GRAVITIES


class BrewClock:
    """CraftBeerPi's clock as a function of the server's wall clock, from the step changes both clocks saw."""

    def __init__(self, anchors):
        self.anchors = sorted(anchors)
        self.walls = [wall for wall, _ in self.anchors]
        rates = sorted(
            (brew_2 - brew_1) / (wall_2 - wall_1)
            for (wall_1, brew_1), (wall_2, brew_2) in zip(self.anchors, self.anchors[1:])
            if wall_2 - wall_1 > ANCHOR_SPACING_SECONDS
        )
        rate = rates[len(rates) // 2] if rates and len(self.anchors) > 1 else 1.0
        self.rate = rate if math.isfinite(rate) and rate > 0 else 1.0

    def __call__(self, wall: float) -> float:
        anchors = self.anchors
        if not anchors:
            return wall
        if len(anchors) == 1:
            return anchors[0][1] + (wall - anchors[0][0])
        index = bisect.bisect_right(self.walls, wall)
        if index == 0:
            return anchors[0][1] - (anchors[0][0] - wall) * self.rate
        if index == len(anchors):
            return anchors[-1][1] + (wall - anchors[-1][0]) * self.rate
        (wall_1, brew_1), (wall_2, brew_2) = anchors[index - 1], anchors[index]
        return brew_1 if wall_2 == wall_1 else brew_1 + (wall - wall_1) * (brew_2 - brew_1) / (wall_2 - wall_1)


class Entry:
    def __init__(self, raw: dict):
        self.raw = raw
        self.sequence = raw.get("sequence") if isinstance(raw.get("sequence"), int) else None
        self.entry_id = text(raw.get("entry_id"))
        self.kind = text(raw.get("kind"))
        self.data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        self.wall = wall_seconds(raw.get("occurred_at"))
        self.received = wall_seconds(raw.get("received_at"))
        self.t = None


class Vessel:
    """One temperature log, as the manifest lists it; the sheet calls it by its label, never its sensor ID."""

    def __init__(self, sensor_id: str, label: str, unit: str):
        self.sensor_id = sensor_id
        self.label = label
        self.unit = unit if unit in {"c", "f"} else "unknown"
        self.times = array("d")
        self.values = array("d")
        self.lost_start = False
        self.no_file = False
        self.order = None

    @property
    def names(self) -> list[str]:
        return [part.strip() for part in self.label.split(" / ") if part.strip()]

    @property
    def starts(self) -> Optional[float]:
        return self.times[0] if self.times else None

    def window(self, start: float, end: float) -> tuple[int, int]:
        return bisect.bisect_left(self.times, start), bisect.bisect_right(self.times, end)

    def at(self, t: float) -> Optional[float]:
        """The logged temperature at t, between the two nearest rows when they're close enough together."""
        times = self.times
        index = bisect.bisect_left(times, t)
        if index == 0 or index >= len(times) or times[index] - times[index - 1] > NEAREST_ROWS_SECONDS:
            return None
        before, after = times[index - 1], times[index]
        low, high = self.values[index - 1], self.values[index]
        return low if after == before else low + (high - low) * (t - before) / (after - before)

    def range(self, start: float, end: float) -> Optional[tuple[float, float]]:
        first, last = self.window(start, end)
        if first >= last:
            return None
        values = self.values[first:last]
        return min(values), max(values)


class Step:
    def __init__(self, step_id: str, start: float):
        self.step_id = step_id
        self.start = start
        self.end = None
        self.status = "A"
        self.name = ""
        self.type = ""
        self.props = {}
        self.n = 0
        self.vessel = None
        self.vessel_name = ""
        self.target = None
        self.timer = None
        self.first = self.last = None
        self.covered = False
        self.hit = None
        self.hold = None

    @property
    def is_boil(self) -> bool:
        return self.type.lower().endswith("boilstep")

    @property
    def is_mash_in(self) -> bool:
        return self.type.lower().endswith("mashinstep")

    @property
    def is_sparge(self) -> bool:
        return self.type.lower().endswith("spargestep")

    @property
    def is_message(self) -> bool:
        return self.type.lower().endswith("notificationstep")


class Reading:
    def __init__(self, entry: Entry, stage: str):
        data = entry.data
        self.entry = entry
        self.kind = entry.kind
        self.t = entry.t
        self.wall = entry.wall
        self.stage = stage
        self.vessel = text(data.get("vessel")).strip()
        self.vessel_id = text(data.get("vessel_id"))
        self.value = number(data.get("value"))
        self.unit = text(data.get("unit")) if self.kind == "volume" else text(data.get("scale"))
        self.instrument = text(data.get("instrument"))
        self.sg = None
        self.wort_factor = None
        self.compensation_confirmed = True
        self.series = None
        self.temp = None
        self.group = None


def series_for(name: str, vessel_id: str, vessels: list, kettle_sensor: dict) -> Optional[Vessel]:
    by_id = {vessel.sensor_id: vessel for vessel in vessels}
    if vessel_id and kettle_sensor.get(vessel_id) in by_id:
        return by_id[kettle_sensor[vessel_id]]
    if name:
        for vessel in vessels:
            if vessel.label == name or name in vessel.names:
                return vessel
    return None


def brewing_role(kind: str, after_boil: bool) -> Optional[int]:
    """Which of BREWING_ROLES a step's type gives the vessel it controls: a sparge step the liquor vessel, mash-in
    and mash steps the mash vessel, and the boil step, with the whirlpool and message steps after it, the boil
    vessel. None for any other step."""
    kind = kind.lower()
    if kind.endswith("spargestep"):
        return BREWING_ROLES.index("liquor")
    if kind.endswith("boilstep") or after_boil and (kind.endswith("notificationstep") or "whirlpool" in kind):
        return BREWING_ROLES.index("boil")
    if kind.endswith(("mashinstep", "mashstep")):
        return BREWING_ROLES.index("mash")
    return None


class Segment:
    def __init__(self, kind: str, start: float, end: float):
        self.kind = kind
        self.start = start
        self.end = end
        self.x0 = self.x1 = 0.0

    @property
    def left_out(self) -> bool:
        return self.kind == "left_out"


class Sheet:
    """Everything the log sheet prints, worked out once."""

    def __init__(self, summary: dict, zone, temperatures=None, boundaries=None, recipe_xml=None,
                 recipe_origin: Optional[str] = None, leave_out_quiet: bool = LEAVE_OUT_QUIET_STRETCHES,
                 recipe_source: Optional[dict] = None):
        self.zone = zone
        self.summary = summary if isinstance(summary, dict) else {}
        day = self.summary.get("day")
        self.day = day if isinstance(day, dict) else {}
        self.name = text(self.day.get("name")) or "Brew day"
        self.day_id = text(self.day.get("day_id"))
        self.version = text(self.summary.get("brewscribe_version"))
        raw_entries = self.summary.get("entries")
        # Leaving a brew out of the BeerSmith figures changes Past brews only, so the sheet never sees those entries.
        self.entries = [
            Entry(raw) for raw in raw_entries if isinstance(raw, dict) and raw.get("kind") != HISTORY_KIND
        ] if isinstance(raw_entries, list) else []
        self.gone = superseded_entries([entry.raw for entry in self.entries])
        self.temperature_moves = self._read_clock_moves(temperatures)
        self.clock_moves = sorted({move for moves in self.temperature_moves.values() for move in moves})
        self._clock()
        self.steps = self._steps()
        self._step_names()
        self.vessels = self._vessels(boundaries)
        self._read_temperatures(temperatures)
        self.temperature_unit = self._temperature_unit()
        self._step_vessels()
        self.vessels.sort(key=lambda vessel: vessel.order)
        self._holds()
        self.readings, self.additions, self.notes = self._manual_entries()
        self.volume_unit = self._volume_unit()
        self.recipe_names = self._observed_recipe_names()
        # The recipe's own BeerXML file, {source_xml, source_xml_recipe}, when that's the file given; None for beer.xml.
        # Its recipe is found by the name it was kept for too.
        self.recipe_source = (source_fields(recipe_source) or None) if recipe_xml else None
        names = self.recipe_names + ([self.recipe_source["source_xml_recipe"]] if self.recipe_source else [])
        self.recipe = read_recipe(recipe_xml, names) if recipe_xml else None
        # The planned mash pH: the mash_ph_target of the recipe the brew followed, as the page and Brew Day showed it
        # while the brew was open. The recipe file's mash pH is its mash profile's, never a target.
        self.mash_ph_target = mash_ph_target(logged_recipe(self.entries))
        self.recipe_origin = recipe_origin if recipe_xml else None
        self.recipe_file_given = bool(recipe_xml)
        self.recipe_file_readable = bool(recipe_xml) and bool(recipe_names(recipe_xml))
        self.boil = next((step for step in self.steps if step.is_boil), None)
        self.leave_out_quiet = leave_out_quiet
        self._stretches()
        self.groups = self._groups()
        self._figures = None

    # Clocks ----------------------------------------------------------------------------------------------------

    def _clock(self):
        anchors = []
        for entry in self.entries:
            native = entry.data.get("native_observation")
            brewing = number(native.get("brewing_at")) if isinstance(native, dict) else None
            if brewing is not None and entry.received is not None:
                anchors.append((entry.received, self._moved_time(brewing, entry.received)))
        # Simulator speed changes reset its clock to the host time, which the marker records.
        anchors.extend((wall, self._moved_time(wall, wall)) for wall, _ in self.clock_moves)
        self.clock = BrewClock(anchors)
        self.anchor_count = len(anchors)
        self.rate = self.clock.rate
        lifecycle = {}
        for entry in self.entries:
            action = entry.data.get("action") if entry.kind == "lifecycle" else None
            if isinstance(action, str) and entry.wall is not None:
                lifecycle.setdefault(action, entry.wall)
        walls = [entry.wall for entry in self.entries if entry.wall is not None]
        started = lifecycle.get("started", wall_seconds(self.day.get("started_at")))
        if started is None:
            started = min(walls) if walls else 0.0
        closed = lifecycle.get("finished", wall_seconds(self.day.get("finished_at")))
        if closed is None or closed < started:
            closed = max(walls + [started])
        self.start_wall, self.close_wall = started, closed
        self.t0 = self.clock(started)
        self.close = max(self.clock(closed) - self.t0, 0.0)
        for entry in self.entries:
            entry.t = None if entry.wall is None else self.clock(entry.wall) - self.t0

    def local(self, wall: float):
        return local_time(wall, self.zone)

    def at_brew_time(self, entry: Entry) -> Optional[float]:
        native = entry.data.get("native_observation")
        brewing = number(native.get("brewing_at")) if isinstance(native, dict) else None
        return entry.t if brewing is None else self._moved_time(brewing, entry.received) - self.t0

    def _moved_time(self, brewing, wall):
        return brewing + sum(delta for at, delta in self.clock_moves if wall is not None and at > wall)

    def _read_clock_moves(self, path):
        moves = {}
        if path is None:
            return moves
        try:
            source = open(path, encoding="utf-8", errors="replace", newline="")
        except OSError:
            return moves
        with source:
            for row in csv.DictReader(source):
                delta = clock_move(row.get("raw_value", ""))
                match = _LOG_TIME.fullmatch(row.get("raw_timestamp") or "")
                if delta is None or match is None:
                    continue
                base = self._local_minute(match[1])
                if base is not None:
                    moves.setdefault(row.get("sensor_id"), []).append((base + float(match[2]), delta))
        return moves

    @property
    def simulator(self) -> bool:
        return abs(self.rate - 1) > SIMULATOR_RATE_DIFFERENCE

    # Recipe steps ----------------------------------------------------------------------------------------------

    def _step_dicts(self):
        """Every step CraftBeerPi showed BrewScribe, in the order it was seen."""
        for entry in self.entries:
            if entry.kind != "step":
                continue
            recipe = entry.data.get("recipe")
            if isinstance(recipe, dict) and isinstance(recipe.get("steps"), list):
                for step in recipe["steps"]:
                    if isinstance(step, dict):
                        yield step
            if isinstance(entry.data.get("step"), dict):
                yield entry.data["step"]

    def _steps(self) -> list[Step]:
        order = {}
        for entry in self.entries:
            recipe = entry.data.get("recipe") if entry.kind == "step" else None
            if isinstance(recipe, dict) and isinstance(recipe.get("steps"), list):
                for position, step in enumerate(recipe["steps"], 1):
                    if isinstance(step, dict) and isinstance(step.get("id"), str):
                        order[step["id"]] = position
        spans, latest = [], {}
        for entry in self.entries:
            step = entry.data.get("step")
            if entry.kind != "step" or entry.data.get("event") != "step_state_observed" or not isinstance(step, dict):
                continue
            step_id, status = step.get("id"), step.get("status")
            at = self.at_brew_time(entry)
            if not isinstance(step_id, str) or at is None:
                continue
            current = latest.get(step_id)
            if status == "A":
                if current is not None and current.end is None:
                    pass
                elif current is not None and current.status in {"S", "E", "I"}:
                    current.end, current.status = None, "A"
                else:
                    current = latest[step_id] = Step(step_id, at)
                    spans.append(current)
            elif status in {"D", "S", "E", "I"} and current is not None:
                if current.end is None:
                    current.end = at
                current.status = status
            if current is not None:
                current.name = text(step.get("name")) or current.name
                current.type = text(step.get("type")) or current.type
                if isinstance(step.get("props"), dict):
                    current.props = step["props"]
        spans.sort(key=lambda span: span.start)
        known = all(span.step_id in order for span in spans)
        self.recipe_positions = order if known else {}
        for index, span in enumerate(spans, 1):
            if span.end is None:
                span.end = max(self.close, span.start)
            span.end = max(span.end, span.start)
            span.n = order[span.step_id] if known else index
            target = loose_number(span.props.get("Temp"))
            span.target = target if target is not None and abs(target) <= TEMPERATURE_LIMIT else None
            timer = loose_number(span.props.get("Timer"))
            span.timer = timer if timer and timer > 0 else None
        return spans

    def _step_names(self):
        self.kettle_sensor, self.kettle_names = {}, {}
        for step in self._step_dicts():
            props = step.get("props") if isinstance(step.get("props"), dict) else {}
            kettle, sensor = props.get("Kettle"), props.get("Sensor")
            if isinstance(kettle, str) and kettle and isinstance(sensor, str) and sensor:
                self.kettle_sensor.setdefault(kettle, sensor)
        for entry in self.entries:
            vessel_id, name = entry.data.get("vessel_id"), entry.data.get("vessel")
            if isinstance(vessel_id, str) and vessel_id and isinstance(name, str) and name.strip():
                self.kettle_names.setdefault(vessel_id, name.strip())

    @property
    def recipe_done(self) -> Optional[float]:
        return max((step.end for step in self.steps), default=None)

    def step_at(self, t: float) -> Optional[Step]:
        return next((step for step in self.steps if step.start <= t <= step.end), None)

    # Temperature logs ------------------------------------------------------------------------------------------

    def _vessels(self, boundaries) -> list[Vessel]:
        manifest = self.summary.get("temperatures")
        listed = manifest.get("series") if isinstance(manifest, dict) else None
        vessels, seen = [], set()
        for item in listed if isinstance(listed, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("sensor_id"), str) or item["sensor_id"] in seen:
                continue
            seen.add(item["sensor_id"])
            vessels.append(Vessel(item["sensor_id"], text(item.get("label")), text(item.get("unit"))))
        if isinstance(boundaries, dict) and isinstance(boundaries.get("start"), dict):
            starts = self._boundary_series(boundaries["start"])
            ends = self._boundary_series(boundaries.get("end"))
            for vessel in vessels:
                start, end = starts.get(vessel.sensor_id), ends.get(vessel.sensor_id)
                if start is None or end is None:
                    continue
                end_files = {item.get("file_id") for item in end["files"] if isinstance(item, dict)}
                active = next((
                    item for item in start["files"]
                    if isinstance(item, dict) and item.get("name") == f"sensor_{vessel.sensor_id}.log"
                ), None)
                vessel.no_file = not end_files
                vessel.lost_start = bool(end_files) and active is not None and active.get("file_id") not in end_files
        return vessels

    @staticmethod
    def _boundary_series(boundary) -> dict:
        series = boundary.get("series") if isinstance(boundary, dict) else None
        return {
            item["sensor_id"]: {"files": item["files"] if isinstance(item.get("files"), list) else []}
            for item in series if isinstance(item, dict) and isinstance(item.get("sensor_id"), str)
        } if isinstance(series, list) else {}

    def _read_temperatures(self, path):
        """Stream the archived CSV, keeping each log's (time, temperature) pairs in compact arrays."""
        if path is None:
            return
        by_key = {self._csv_text(vessel.sensor_id): vessel for vessel in self.vessels}
        bases, t0 = {}, self.t0
        remaining = {key: sum(delta for _, delta in moves) for key, moves in self.temperature_moves.items()}
        unordered = set()
        try:
            source = open(path, encoding="utf-8", errors="replace", newline="")
        except OSError:
            return
        with source:
            reader = csv.reader(source)
            header = next(reader, None)
            if not header:
                return
            columns = {name: index for index, name in enumerate(header)}
            needed = ("sensor_id", "label", "unit", "raw_timestamp", "temperature")
            if any(name not in columns for name in needed):
                return
            sensor_at, label_at, unit_at, time_at, value_at = (columns[name] for name in needed)
            width = max(sensor_at, label_at, unit_at, time_at, value_at)
            try:
                for row in reader:
                    if len(row) <= width:
                        continue
                    raw_at = columns.get("raw_value")
                    move = clock_move(row[raw_at]) if raw_at is not None and len(row) > raw_at else None
                    if move is not None:
                        remaining[row[sensor_at]] = remaining.get(row[sensor_at], 0) - move
                        continue
                    if not row[value_at]:
                        continue
                    vessel = by_key.get(row[sensor_at])
                    if vessel is None:
                        vessel = self._unlisted(row[sensor_at], row[label_at], row[unit_at], by_key)
                    if row[unit_at] != vessel.unit and vessel.unit != "unknown":
                        continue
                    match = _LOG_TIME.fullmatch(row[time_at])
                    if match is None:
                        continue
                    minute = match.group(1)
                    base = bases.get(minute, False)
                    if base is False:
                        base = bases[minute] = self._local_minute(minute)
                    if base is None:
                        continue
                    try:
                        value = float(row[value_at])
                    except ValueError:
                        continue
                    if not -TEMPERATURE_LIMIT <= value <= TEMPERATURE_LIMIT:
                        continue
                    t = base + float(match.group(2)) + remaining.get(row[sensor_at], 0) - t0
                    if vessel.times and t < vessel.times[-1]:
                        unordered.add(vessel.sensor_id)
                    vessel.times.append(t)
                    vessel.values.append(value)
            except csv.Error:
                pass
        for vessel in self.vessels:
            if vessel.sensor_id in unordered:
                pairs = sorted(zip(vessel.times, vessel.values))
                vessel.times = array("d", (t for t, _ in pairs))
                vessel.values = array("d", (value for _, value in pairs))

    @staticmethod
    def _local_minute(minute: str) -> Optional[float]:
        """CraftBeerPi writes host-local times with no zone; this machine wrote them, so its own rules read them."""
        try:
            return datetime.strptime(minute, "%Y-%m-%d %H:%M").timestamp()
        except (ValueError, OverflowError, OSError):
            return None

    @staticmethod
    def _csv_text(value: str) -> str:
        return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value

    def _unlisted(self, key, label, unit, by_key) -> Vessel:
        """A log in the CSV that the manifest doesn't list, as in a recovered archive."""
        if label.startswith("'") and label[1:2] in ("=", "+", "-", "@", "\t", "\r", "\n"):
            label = label[1:]
        sensor_id = key[1:] if key.startswith("'") and key[1:2] in ("=", "+", "-", "@", "\t", "\r", "\n") else key
        vessel = Vessel(sensor_id, label if label != sensor_id else "", unit)
        self.vessels.append(vessel)
        by_key[key] = vessel
        return vessel

    def _temperature_unit(self) -> str:
        return logs_temperature_unit(vessel.unit for vessel in self.vessels)

    def _step_vessels(self):
        by_id = {vessel.sensor_id: vessel for vessel in self.vessels}
        for index, vessel in enumerate(self.vessels):
            if not vessel.label.strip() or vessel.label == vessel.sensor_id:
                vessel.label = f"Probe {index + 1}"
        for step in self.steps:
            kettle = step.props.get("Kettle")
            step.vessel = self._controlled(step.props, by_id)
            step.vessel_name = (self.kettle_names.get(kettle if isinstance(kettle, str) else "")
                                or (step.vessel.label if step.vessel else ""))
        self._order_vessels(by_id)

    def _controlled(self, props: dict, by_id: dict) -> Optional[Vessel]:
        """The log of the vessel a step controls: its own sensor's, else its kettle's sensor's, else the log named
        like its kettle."""
        sensor, kettle = props.get("Sensor"), props.get("Kettle")
        kettle = kettle if isinstance(kettle, str) else ""
        vessel = by_id.get(sensor) if isinstance(sensor, str) else None
        if vessel is None and kettle in self.kettle_sensor:
            vessel = by_id.get(self.kettle_sensor[kettle])
        if vessel is None and kettle in self.kettle_names:
            vessel = series_for(self.kettle_names[kettle], "", self.vessels, {})
        return vessel

    def _order_vessels(self, by_id: dict):
        """Graphs go in brewing order, by the role of the recipe steps that control each vessel (brewing_role). A
        vessel with several roles takes its earliest; within a role, the vessel whose step comes first in the recipe
        goes first. Vessels no such step controls follow in the manifest's order."""
        uses = [(step.n, step.type, step.vessel) for step in self.steps]
        ran = {step.step_id for step in self.steps}
        unrun = {}
        for step in self._step_dicts():
            step_id = step.get("id")
            if isinstance(step_id, str) and step_id in self.recipe_positions and step_id not in ran:
                unrun[step_id] = step
        for step_id, step in unrun.items():
            props = step.get("props") if isinstance(step.get("props"), dict) else {}
            uses.append((self.recipe_positions[step_id], text(step.get("type")), self._controlled(props, by_id)))
        boil = min((n for n, kind, _ in uses if kind.lower().endswith("boilstep")), default=None)
        firsts = {}
        for n, kind, vessel in uses:
            role = brewing_role(kind, boil is not None and n > boil)
            if vessel is not None and role is not None:
                key = (role, n)
                firsts[vessel.sensor_id] = min(key, firsts.get(vessel.sensor_id, key))
        for index, vessel in enumerate(self.vessels):
            vessel.order = firsts.get(vessel.sensor_id, (len(BREWING_ROLES), index))

    def tolerance(self, vessel: Optional[Vessel], fahrenheit: float) -> float:
        return in_unit(fahrenheit, vessel.unit if vessel else self.temperature_unit)

    def _holds(self):
        """Reached: the first row within half a degree of the target, coming from the side the vessel started on.
        Held: from then until the vessel has been more than 2 °F from the target (for a boil, below it) for 2 min."""
        for step in self.steps:
            vessel = step.vessel
            if vessel is None:
                continue
            first, last = vessel.window(step.start, step.end)
            if first >= last:
                continue
            times, values = vessel.times, vessel.values
            step.first, step.last = values[first], values[last - 1]
            step.covered = times[first] - step.start < NEAREST_ROWS_SECONDS
            target = step.target
            if target is None:
                continue
            reach, band = self.tolerance(vessel, REACHED_WITHIN_F), self.tolerance(vessel, HELD_WITHIN_F)
            rising = step.is_boil or values[first] < target
            hit = next((
                index for index in range(first, last)
                if (values[index] >= target - reach if rising else values[index] <= target + reach)
            ), None)
            if hit is None:
                continue
            until, out_since, broke = step.end, None, False
            for index in range(hit, last):
                value = values[index]
                inside = value >= target - band if step.is_boil else abs(value - target) <= band
                if inside:
                    out_since = None
                elif out_since is None:
                    out_since = times[index]
                elif times[index] - out_since >= HELD_OUT_SECONDS:
                    until, broke = out_since, True
                    break
            # The row that left the band isn't part of the hold, so the held range stays within the band.
            held = [values[index] for index in range(hit, last)
                    if (times[index] < until if broke else times[index] <= until)] or [values[hit]]
            step.hit = times[hit]
            step.hold = (min(held), max(held), until)

    # Readings, additions and notes -----------------------------------------------------------------------------

    def _manual_entries(self):
        estimates = {}
        calculations = self.summary.get("calculations")
        for item in calculations if isinstance(calculations, list) else []:
            if isinstance(item, dict) and item.get("kind") == "refractometer_sg_estimate" \
                    and isinstance(item.get("entry_ids"), list) and item["entry_ids"]:
                estimates[item["entry_ids"][0]] = item
        readings, additions, notes = [], [], []
        for entry in self.entries:
            if entry.entry_id in self.gone or entry.t is None:
                continue
            stage = entry.data.get("measurement_stage")
            stage = stage if stage in STAGES else NO_STAGE
            if entry.kind in {"volume", "gravity", "ph"}:
                reading = Reading(entry, stage)
                if reading.value is None:
                    continue
                estimate = estimates.get(entry.entry_id)
                if entry.kind == "gravity" and reading.unit == "brix" and estimate is not None:
                    reading.sg = number(estimate.get("estimated_sg"))
                    reading.wort_factor = number(estimate.get("wort_correction_factor"))
                    reading.compensation_confirmed = estimate.get("temperature_status") in CONFIRMED_COMPENSATION
                reading.series = series_for(reading.vessel, reading.vessel_id, self.vessels, self.kettle_sensor)
                reading.temp = reading.series.at(reading.t) if reading.series else None
                readings.append(reading)
            elif entry.kind == "addition":
                amount = number(entry.data.get("amount"))
                if amount is not None and text(entry.data.get("name")).strip():
                    additions.append(entry)
            elif entry.kind == "note" and text(entry.data.get("text")).strip():
                notes.append(entry)
        readings.sort(key=lambda reading: (reading.t, reading.entry.sequence or 0))
        additions.sort(key=lambda entry: entry.t)
        notes.sort(key=lambda entry: entry.t)
        return readings, additions, notes

    def _volume_unit(self) -> str:
        units = [reading.unit for reading in self.readings if reading.kind == "volume" and reading.unit in {"us_gal", "l"}]
        if units:
            return max(("us_gal", "l"), key=units.count)
        return ""

    def _observed_recipe_names(self) -> list[str]:
        return observed_recipe_names(self.entries)

    @property
    def recipe_name(self) -> str:
        if self.recipe is not None and self.recipe["name"]:
            return self.recipe["name"]
        return self.recipe_names[-1] if self.recipe_names else ""

    @property
    def us_units(self) -> bool:
        if self.volume_unit:
            return self.volume_unit == "us_gal"
        return bool(self.recipe and self.recipe["us_units"])

    def volume_from_litres(self, litres: float) -> float:
        return litres / LITRES["gal"] if self.us_units else litres

    @property
    def volume_word(self) -> str:
        return "gal" if self.us_units else "L"

    @property
    def recipe_temperature_unit(self) -> str:
        return recipe_file_temperature_unit(self.temperature_unit, self.recipe)

    def recipe_temperature(self, celsius: Optional[float]) -> Optional[float]:
        return None if celsius is None else convert_temperature(celsius, "c", self.recipe_temperature_unit)

    # The time axis ---------------------------------------------------------------------------------------------

    def _stretches(self):
        """Visible stretches and left-out quiet ones. One mapping places dots, ribbon, graphs and axis alike."""
        end = self.close if self.close > 0 else 1.0
        self.axis_end = end
        events = sorted({0.0, end} | {step.start for step in self.steps} | {step.end for step in self.steps} | {
            min(max(item.t, 0.0), end) for item in self.readings + self.additions + self.notes
        })
        segments, current = [], 0.0
        if self.leave_out_quiet:
            for start, stop in zip(events, events[1:]):
                if stop - start > QUIET_STRETCH_SECONDS and self._quiet(start, stop):
                    low, high = start + QUIET_MARGIN_SECONDS, (stop if stop >= end else stop - QUIET_MARGIN_SECONDS)
                    if low > current:
                        segments.append(Segment("visible", current, low))
                    segments.append(Segment("left_out", low, high))
                    current = high
        if current < end:
            segments.append(Segment("visible", current, end))
        visible = sum(segment.end - segment.start for segment in segments if not segment.left_out) or 1.0
        left_out = sum(segment.left_out for segment in segments)
        x = 0.0
        for segment in segments:
            width = LEFT_OUT_SHARE if segment.left_out else (
                (segment.end - segment.start) / visible * (100 - left_out * LEFT_OUT_SHARE)
            )
            segment.x0, segment.x1 = x, x + width
            x += width
        self.segments = segments

    def _quiet(self, start: float, end: float) -> bool:
        """Nothing was recorded from start to end, and either no step ran or every vessel stayed within 2 °F."""
        if any(step.start < end and step.end > start for step in self.steps):
            for vessel in self.vessels:
                values = vessel.range(start, end)
                if values and values[1] - values[0] > self.tolerance(vessel, QUIET_RANGE_F):
                    return False
        return True

    @property
    def visible(self) -> list[Segment]:
        return [segment for segment in self.segments if not segment.left_out]

    @property
    def left_out(self) -> list[Segment]:
        return [segment for segment in self.segments if segment.left_out]

    def x(self, t: float) -> float:
        """Position on the shared time axis, in % of the plot width."""
        for segment in self.segments:
            if segment.start <= t <= segment.end:
                width = segment.end - segment.start
                return segment.x0 + ((t - segment.start) / width * (segment.x1 - segment.x0) if width else 0.0)
        return 100.0 if t > self.axis_end else 0.0

    def ticks(self) -> list[tuple[int, float, int]]:
        """Axis ticks as (hour, x, index): hourly inside visible stretches when some are left out; otherwise the
        smallest of 1, 2, 3, 6, 12 or 24 hours that gives at most ten."""
        if self.left_out:
            step_hours = 1
        else:
            step_hours = next(
                (hours for hours in WHOLE_LOG_TICK_HOURS if self.axis_end / (hours * 3600) < WHOLE_LOG_MAX_TICKS + 1),
                WHOLE_LOG_TICK_HOURS[-1],
            )
        ticks = []
        for segment in self.visible:
            if segment.x1 - segment.x0 <= 15:
                continue
            first = math.ceil(segment.start / (step_hours * 3600))
            last = int(segment.end // (step_hours * 3600))
            for index in range(max(first, 0), last + 1):
                hour = index * step_hours
                x = self.x(hour * 3600)
                if segment.x0 + 3 <= x <= segment.x1 - 3:
                    ticks.append((hour, x, index))
        return ticks

    @staticmethod
    def thin(times, values, first: int, last: int, start: float, end: float) -> list[tuple[float, float]]:
        """Each screen column keeps its first, lowest, highest and last log row; nothing is interpolated."""
        width = end - start
        if width <= 0 or first >= last:
            return []
        points, column = [], None
        low = high = opening = closing = None
        for index in range(first, last):
            t, value = times[index], values[index]
            current = min(COLUMNS - 1, int((t - start) / width * COLUMNS))
            if current != column:
                if column is not None:
                    points.extend(sorted({opening, low, high, closing}))
                column = current
                opening = low = high = closing = (t, value)
            else:
                closing = (t, value)
                if value < low[1]:
                    low = (t, value)
                if value > high[1]:
                    high = (t, value)
        points.extend(sorted({opening, low, high, closing}))
        return points

    @staticmethod
    def gaps(times, first: int, last: int, start: float, end: float) -> list[tuple[float, float]]:
        """Stretches more than five minutes long with no log row."""
        found, previous = [], start
        for index in range(first, last):
            if times[index] - previous > LOG_GAP_SECONDS:
                found.append((previous, times[index]))
            previous = times[index]
        if end - previous > LOG_GAP_SECONDS:
            found.append((previous, end))
        return found

    # Stages and the moments readings were saved ----------------------------------------------------------------

    def _groups(self) -> list[dict]:
        """Readings grouped by stage; readings saved with no stage are grouped by the step they were saved in."""
        groups = {}
        for reading in self.readings:
            if reading.stage == NO_STAGE:
                step = self.step_at(reading.t)
                key = (NO_STAGE, step.start if step else None, step.step_id if step else "")
                title = f"At step {step.n}, {step.name}" if step else "No stage chosen"
                phase = self.phase(reading.t)
            else:
                key = (reading.stage,)
                title = STAGES[reading.stage]
                phase = None
            group = groups.get(key)
            if group is None:
                group = groups[key] = {
                    "key": reading.stage, "title": title, "readings": [], "no_stage": reading.stage == NO_STAGE,
                    "phase": phase,
                }
            group["readings"].append(reading)
            reading.group = group
        for group in groups.values():
            group["moments"] = self.moments(group["readings"])
            group["vessels"] = list(dict.fromkeys(reading.vessel for reading in group["readings"] if reading.vessel))
        return sorted(groups.values(), key=lambda group: group["readings"][0].t)

    def phase(self, t: float) -> str:
        boil = self.boil
        if boil is None or t < boil.start:
            return "mash"
        return "boil" if t <= boil.end else "knock_out"

    @staticmethod
    def moments(readings) -> list[list[Reading]]:
        """Readings saved together, in one vessel within two seconds, share a moment."""
        found = []
        for reading in sorted(readings, key=lambda item: item.t):
            first = found[-1][0] if found else None
            if first is not None and reading.vessel == first.vessel and reading.wall is not None \
                    and first.wall is not None and abs(reading.wall - first.wall) <= MOMENT_SECONDS:
                found[-1].append(reading)
            else:
                found.append([reading])
        return found

    def stage_readings(self, stage: str, kind: str) -> list[Reading]:
        return [reading for reading in self.readings if reading.stage == stage and reading.kind == kind]

    # Planned additions -----------------------------------------------------------------------------------------

    def planned_additions(self) -> list[dict]:
        """The recipe's boil and whirlpool additions, each with the time it was due on the log's clock."""
        recipe = self.recipe
        if recipe is None:
            return []
        boil = self.boil
        start = None if boil is None else (boil.hit if boil.hit is not None else boil.start)
        timer = (boil.timer if boil is not None and boil.timer else None) or recipe["boil_minutes"]
        after = None if boil is None else next(
            (step for step in self.steps if step is not boil and step.start >= boil.end - 1), None,
        )
        planned = []

        def due(minutes_left):
            if start is None or timer is None or minutes_left is None:
                return None
            return start + (timer - minutes_left) * 60

        for hop in recipe["hops"]:
            if not hop["name"]:
                continue
            amount = hop["amount_text"] or self.mass(hop["kilograms"])
            plan = " · ".join(part for part in (
                amount, f"{hop['alpha']:.1f} % AA" if hop["alpha"] is not None else "",
            ) if part)
            if hop["use"] == "boil":
                when = None if hop["minutes"] is None else f"{trim(hop['minutes'], 1)} min left in the boil"
                planned.append(self._planned(hop, "hop", due(hop["minutes"]), plan, when))
            elif hop["use"] in {"aroma", "whirlpool"}:
                if after is not None:
                    planned.append(self._planned(hop, "hop", after.start, plan, f"In step {after.n}, {after.name}"))
                else:
                    planned.append(self._planned(hop, "hop", boil.end if boil else None, plan, "After the boil"))
            elif hop["use"] == "first wort":
                planned.append(self._planned(hop, "hop", boil.start if boil else None, plan, "First wort, before the boil"))
        for misc in recipe["miscs"]:
            if misc["name"] and misc["use"] == "boil":
                when = None if misc["minutes"] is None else f"{trim(misc['minutes'], 1)} min left in the boil"
                planned.append(self._planned(misc, "misc", due(misc["minutes"]), self.misc_amount(misc), when))
        return planned

    @staticmethod
    def _planned(item, kind, due, plan, when) -> dict:
        return {"name": item["name"], "form": item.get("form", ""), "kind": kind, "use": item["use"],
                "minutes": item.get("minutes"), "due": due, "plan": plan, "when": when or "", "recorded": []}

    def mass(self, kilograms) -> str:
        if kilograms is None or kilograms < 0:
            return ""
        if self.us_units:
            ounces = kilograms / KILOGRAMS["oz"]
            return f"{ounces / 16:.2f} lb" if ounces >= 16 else f"{ounces:.2f} oz"
        return f"{kilograms:.2f} kg" if kilograms >= 1 else f"{trim(kilograms * 1000, 1)} g"

    def misc_amount(self, misc) -> str:
        value, unit = leading(misc["amount_text"])
        if value is not None and unit.lower() in {"item", "items", "each"}:
            noun = "tablet" if "tablet" in misc["name"].lower() else "item"
            return f"{trim(value, 2)} {noun}{'' if value == 1 else 's'}"
        if misc["amount_text"]:
            return misc["amount_text"]
        if misc["amount"] is None:
            return ""
        return self.mass(misc["amount"]) if misc["is_weight"] else f"{trim(misc['amount'] * 1000, 1)} ml"

    def match_additions(self, planned: list[dict]) -> list[Entry]:
        """Tick each planned addition the brewer recorded: through the recipe slot a one-click addition names,
        otherwise by name, ignoring case. Returns the recorded additions that match nothing in the recipe."""
        props = {}
        for step in self._step_dicts():
            if isinstance(step.get("id"), str) and isinstance(step.get("props"), dict):
                props[step["id"]] = step["props"]
        unmatched = []
        for entry in self.additions:
            if entry.data.get("addition_type") == "water":
                continue
            name = text(entry.data.get("recipe_addition_name") or entry.data.get("name")).strip().casefold()
            key = text(entry.data.get("recipe_hop_key") or entry.data.get("recipe_addition_key"))
            candidates = []
            if ":" in key:
                step_id, field = key.rsplit(":", 1)
                field = field.split("#", 1)[0]
                slot = props.get(step_id, {})
                written = text(slot.get(field)).casefold()
                slot_minutes = loose_number(slot.get(field[:-len("_text")])) if field.endswith("_text") else None
                candidates = [
                    item for item in planned
                    if item["name"].casefold() in (written or name) or item["name"].casefold() == name
                ]
                if slot_minutes is not None:
                    timed = [item for item in candidates if item["minutes"] is not None
                             and abs(item["minutes"] - slot_minutes) < .5 and item["use"] == "boil"]
                    candidates = timed or candidates
                if field == "Notification":
                    candidates = [item for item in candidates if item["use"] != "boil"] or candidates
            if not candidates:
                candidates = [item for item in planned if item["name"].casefold() == name]
            if not candidates:
                unmatched.append(entry)
                continue
            free = [item for item in candidates if not item["recorded"]] or candidates
            chosen = min(free, key=lambda item: math.inf if item["due"] is None else abs(item["due"] - entry.t))
            chosen["recorded"].append(entry)
        return unmatched

    # Lists of the vessels whose log lost its start -------------------------------------------------------------

    @property
    def lost_start(self) -> list[Vessel]:
        return [vessel for vessel in self.vessels if vessel.lost_start and not vessel.no_file]

    @property
    def no_file(self) -> list[Vessel]:
        return [vessel for vessel in self.vessels if vessel.no_file]

    # Corrections -----------------------------------------------------------------------------------------------

    def corrections(self) -> tuple[int, int]:
        replaced = sum(how == "replaced" for how, _ in self.gone.values())
        withdrawn = sum(how == "withdrawn" for how, _ in self.gone.values())
        return replaced, withdrawn

    # Brew history figures ----------------------------------------------------------------------------------------

    @property
    def figures(self) -> "Figures":
        """Brewhouse efficiency, boil-off per hour and mash efficiency, worked out once for the report's Targets box
        and for Past brews."""
        if self._figures is None:
            self._figures = Figures(self)
        return self._figures


# Brew history figures ----------------------------------------------------------------------------------------------

POUNDS_PER_KILOGRAM = 1 / KILOGRAMS["lb"]
# Points per pound per gallon of sucrose. A fermentable's YIELD, the percent of sucrose's points it gives, stands in
# for a missing POTENTIAL.
SUCROSE_POINTS = 46.21
BOIL_SUGARS = {"sugar", "extract", "dry extract"}
# Sugar is counted in wort as it would measure at 68 °F. Boil-off compares volumes as they'd measure at boiling, as
# BeerSmith does, so the 4 % that wort shrinks as it cools stays out of it.
REFERENCE_C, BOILING_C = 20.0, 100.0
# An After boil volume read this long after the boil ended includes steam from a whirlpool or cooling.
LATE_AFTER_BOIL_MINUTES = 5
FIGURE_KEYS = ("brewhouse_efficiency", "boil_off", "mash_efficiency")

# What a figure says when it can't be worked out, in the order the checks run: (short, for Past brews' table; long,
# for the report's source line, where {transfer}, {pre_boil}, {post_boil}, {last_runnings} and any *_stage are stages,
# drawn bold there; what a brew lacks, singular and plural, for the For BeerSmith note; and what's missing, for "None
# of the 5 counted brews has … yet").
MISSING = {
    "brewhouse_needs_both": (
        "Needs a volume at Final volume / transfer and a gravity",
        "Needs a volume at {transfer}, read in the {kettle} before the transfer, and a gravity there or at {post_boil}.",
        ("has no volume or gravity at Final volume / transfer", "have no volume or gravity at Final volume / transfer"),
        "a volume at Final volume / transfer"),
    "fermenter_needs_volume": (
        "Needs a volume at Final volume / transfer",
        "Needs a volume at {transfer}, read in the {kettle} before the transfer.",
        ("has no volume at Final volume / transfer", "have no volume at Final volume / transfer"),
        "a volume at Final volume / transfer"),
    "fermenter_elsewhere": (
        "Needs a volume at Final volume / transfer",
        "Needs a volume at {transfer}, read in the {kettle} before the transfer. The {volume} there was recorded in "
        "the {vessel}.",
        ("has no volume at Final volume / transfer in the {kettle}",
         "have no volume at Final volume / transfer in the {kettle}"),
        "a volume at Final volume / transfer"),
    "brewhouse_needs_gravity": (
        "Needs an original gravity", "Needs a gravity at {transfer} or {post_boil}.",
        ("has no original gravity", "have no original gravity"), "an original gravity"),
    "brewhouse_needs_after_boil_gravity": (
        "Needs an After boil gravity",
        "The recipe adds water in the fermenter, so this needs the kettle's gravity, at {post_boil}.",
        ("has no After boil gravity", "have no After boil gravity"), "an After boil gravity"),
    "mash_needs_both": (
        "Needs a Before boil volume and gravity", "Needs a volume and a gravity at {pre_boil}.",
        ("has no Before boil volume or gravity", "have no Before boil volume or gravity"),
        "a Before boil volume and gravity"),
    "mash_needs_gravity": (
        "Needs a Before boil gravity", "Needs a gravity at {pre_boil}.",
        ("has no Before boil gravity", "have no Before boil gravity"), "a Before boil gravity"),
    "mash_needs_volume": (
        "Needs a Before boil volume", "Needs a volume at {pre_boil}, in the {kettle}.",
        ("has no Before boil volume", "have no Before boil volume"), "a Before boil volume"),
    "boil_off_needs_both": (
        "Needs Before and After boil volumes", "Needs a volume at {pre_boil} and at {post_boil}.",
        ("has no Before or After boil volume", "have no Before or After boil volumes"),
        "Before and After boil volumes"),
    "boil_off_needs_before": (
        "Needs a Before boil volume", "Needs a volume at {pre_boil}, in the {kettle}.",
        ("has no Before boil volume", "have no Before boil volume"), "a Before boil volume"),
    "boil_off_needs_after": (
        "Needs an After boil volume", "Needs a volume at {post_boil}, in the {kettle}.",
        ("has no After boil volume", "have no After boil volume"), "an After boil volume"),
    "no_recipe": (
        "No recipe file", "No recipe file for this brew.",
        ("has no recipe file", "have no recipe file"), "a recipe file"),
    "no_amount": (
        "No amount for {malt}", "The recipe file gives no amount for {malt}.",
        ("has no amount for {malt} in its recipe file", "have no amount for {malt} in their recipe files"),
        "an amount for {malt} in its recipe file"),
    "no_potential": (
        "No potential for {malt}", "The recipe file gives no potential for {malt}.",
        ("has no potential for {malt} in its recipe file", "have no potential for {malt} in their recipe files"),
        "a potential for {malt} in its recipe file"),
    "no_malt": (
        "No malt is mashed", "No malt is mashed in this recipe.",
        ("mashes no malt", "mash no malt"), "mashed malt in its recipe"),
    "fermenter_no_loss": (
        "No trub and chiller loss in the recipe",
        "The recipe file gives no trub and chiller loss, so BrewScribe can't tell how much of the {volume} in the "
        "{kettle} at {transfer} went into the fermenter. For later brews, set it in your BeerSmith equipment profile.",
        ("has no trub and chiller loss in its recipe file", "have no trub and chiller loss in their recipe files"),
        "a trub and chiller loss in its recipe file"),
    "fermenter_below_loss": (
        "Check the volume at Final volume / transfer",
        "The {volume} in the {kettle} at {transfer} is no more than the {loss} your equipment profile allows for "
        "trub and chiller loss. One of them is probably mistyped.",
        ("has a volume at Final volume / transfer to check", "have volumes at Final volume / transfer to check"),
        "a volume at Final volume / transfer above its trub and chiller loss"),
    "boil_off_no_boil_step": (
        "No boil step to time it", "No boil step in the recipe, so the boil's length is unknown.",
        ("has no boil step", "have no boil step"), "a boil step"),
    "boil_off_no_length": (
        "Boil length unknown", "The kettle's log doesn't show the boil, and the boil step has no timer.",
        ("has no boil length", "have no boil length"), "a boil length"),
    "brewhouse_over": (
        "Over 100 %: check the readings",
        "Works out at {percent} %, which can't be right: check the volume and gravity at {transfer}.",
        ("works out over 100 %", "work out over 100 %"), "a figure under 100 %"),
    "brewhouse_over_after_boil": (
        "Over 100 %: check the readings",
        "Works out at {percent} %, which can't be right: check the volume at {transfer} and the gravity at "
        "{post_boil}.", ("works out over 100 %", "work out over 100 %"), "a figure under 100 %"),
    "brewhouse_under": (
        "Below 0 %: check the readings",
        "Works out at {percent} %, which can't be right: check the volume and gravity at {transfer}.",
        ("works out below 0 %", "work out below 0 %"), "a figure above 0 %"),
    "brewhouse_under_after_boil": (
        "Below 0 %: check the readings",
        "Works out at {percent} %, which can't be right: check the volume at {transfer} and the gravity at "
        "{post_boil}.", ("works out below 0 %", "work out below 0 %"), "a figure above 0 %"),
    "mash_over": (
        "Over 100 %: check the readings",
        "Works out at {percent} %, which can't be right: check the volume and gravity at {pre_boil}.",
        ("works out over 100 %", "work out over 100 %"), "a figure under 100 %"),
    "mash_over_last_runnings": (
        "Over 100 %: check the readings",
        "Works out at {percent} %, which can't be right: check the volume at {last_runnings} and the gravity at "
        "{pre_boil}.", ("works out over 100 %", "work out over 100 %"), "a figure under 100 %"),
    "mash_under": (
        "Below 0 %: check the readings",
        "Works out at {percent} %, which can't be right: check the gravity at {pre_boil}.",
        ("works out below 0 %", "work out below 0 %"), "a figure above 0 %"),
    "boil_off_more_after": (
        "Check the volumes: more after the boil",
        "The {post_boil} volume ({after}) is no less than the {before_stage} volume ({before}) once both are counted "
        "at boiling. One of them is probably mistyped.",
        ("has more wort after the boil than before", "have more wort after the boil than before"),
        "less wort after the boil than before"),
}
STAGE_PLACEHOLDERS = ("transfer", "pre_boil", "post_boil", "last_runnings")


def water_density(celsius: float) -> float:
    """Water's density in kg/m³ (Kell, 1975), 0 to 150 °C. Wort expands almost exactly like water."""
    t = celsius
    return ((999.83952 + 16.945176 * t - 7.9870401e-3 * t ** 2 - 46.170461e-6 * t ** 3 + 105.56302e-9 * t ** 4
             - 280.54253e-12 * t ** 5) / (1 + 16.879850e-3 * t))


def volume_at(volume: float, celsius: float, wanted_celsius: float) -> float:
    """The volume the same wort fills at another temperature."""
    return volume * water_density(celsius) / water_density(wanted_celsius)


def sucrose_sg(degrees: float) -> Optional[float]:
    """SG from Brix or Plato on the sucrose relation the app uses, 0 to 40."""
    if not 0 <= degrees <= 40:
        return None
    return 1 + degrees / (258.6 - (degrees / 258.2) * 227.1)


def points_per_pound(item: dict) -> Optional[float]:
    """A fermentable's points per pound per gallon: from its POTENTIAL, else its YIELD."""
    if item.get("potential") is not None:
        return (item["potential"] - 1) * 1000
    if item.get("yield_percent") is not None:
        return item["yield_percent"] * SUCROSE_POINTS / 100
    return None


class Figure:
    """One figure. value is a percent, or for boil-off US gallons an hour (for the volume into the fermenter, US
    gallons). When it can't be worked out, value is None and missing is a MISSING key, with details filling in its
    words. inputs hold what the worked-out figure came from; rough says which of its inputs are rough."""

    def __init__(self, key: str):
        self.key = key
        self.value = None
        self.rough = []
        self.missing = ""
        self.details = {}
        self.inputs = {}

    def lacking(self, code: str, **details) -> "Figure":
        self.value, self.missing, self.details = None, code, details
        return self

    def roughly(self, *reasons):
        for reason in reasons:
            if reason and reason not in self.rough:
                self.rough.append(reason)

    def _words(self, part):
        return MISSING[self.missing][part].format(**self.details) if self.missing else ""

    @property
    def short(self) -> str:
        return self._words(0)

    @property
    def lacks(self) -> list[str]:
        return [phrase.format(**self.details) for phrase in MISSING[self.missing][2]] if self.missing else []

    @property
    def thing(self) -> str:
        return MISSING[self.missing][3].format(**self.details) if self.missing else ""

    def long(self, stage=lambda key: STAGES[key], value=lambda text: text) -> str:
        """The report's words for a missing figure. stage draws a stage's name and value any other value, so the
        report can make stage names bold and escape the rest."""
        if not self.missing:
            return ""
        words = {key: stage(key) for key in STAGE_PLACEHOLDERS}
        for key, detail in self.details.items():
            words[key] = stage(detail) if key.endswith("_stage") else value(detail)
        return MISSING[self.missing][1].format(**words)


class Figures:
    """The brew's three figures, and the volume into the fermenter that brewhouse efficiency shares with the report's
    Volume into the fermenter. Readings are the ones that stand. "The kettle" is the boil step's vessel; with no boil
    step, or one that names no vessel, any vessel counts."""

    def __init__(self, sheet: "Sheet"):
        self.sheet = sheet
        recipe = sheet.recipe or {}
        equipment = recipe.get("equipment_profile") or {}
        self.unit = "us_gal" if sheet.us_units else "l"
        self.nothing_recorded = not any(reading.kind in {"volume", "gravity"} for reading in sheet.readings)
        self.kettle = self._kettle_name()
        self.mashed_points, self.sugar_points, self.recipe_problem = self._potential()
        self.loss_gallons = self.from_litres(equipment.get("trub_chiller_loss_litres"))
        self.topped_up = (equipment.get("top_up_water_litres") or 0) > 0
        self.planned_efficiency = recipe.get("efficiency")
        boil_litres = equipment.get("boil_litres") or recipe.get("boil_litres")
        evaporation = equipment.get("evaporation_percent")
        self.planned_boil_off = (None if evaporation is None or boil_litres is None
                                 else self.from_litres(evaporation / 100 * boil_litres))
        self.fermenter = self._fermenter()
        self.mash_efficiency = self._mash_efficiency()
        self.brewhouse_efficiency = self._brewhouse_efficiency()
        self.boil_off = self._boil_off()

    def __getitem__(self, key: str) -> Figure:
        return getattr(self, key)

    # Units -------------------------------------------------------------------------------------------------------

    @staticmethod
    def from_litres(litres) -> Optional[float]:
        return None if litres is None else litres / LITRES["gal"]

    def shown(self, gallons: float) -> float:
        """US gallons in the brew's own volume unit."""
        return gallons if self.unit == "us_gal" else gallons * LITRES["gal"]

    @property
    def word(self) -> str:
        return "gal" if self.unit == "us_gal" else "L"

    def volume_text(self, gallons: float, places: int = 1) -> str:
        return f"{self.shown(gallons):.{places}f} {self.word}"

    # Readings ----------------------------------------------------------------------------------------------------

    def _kettle_name(self) -> str:
        boil = self.sheet.boil
        if boil is None:
            return "boil kettle"
        return boil.vessel_name or (boil.vessel.label if boil.vessel is not None else "") or "boil kettle"

    def in_kettle(self, reading: Reading) -> bool:
        boil = self.sheet.boil
        if boil is None:
            return True
        kettle = boil.props.get("Kettle")
        if isinstance(kettle, str) and kettle and reading.vessel_id:
            return reading.vessel_id == kettle
        if boil.vessel_name and reading.vessel:
            return reading.vessel == boil.vessel_name
        if boil.vessel is not None and reading.series is not None:
            return reading.series is boil.vessel
        return True

    @staticmethod
    def gallons(reading: Reading) -> Optional[float]:
        if reading.value is None or reading.value < 0 or reading.unit not in {"us_gal", "l"}:
            return None
        return reading.value if reading.unit == "us_gal" else reading.value / LITRES["gal"]

    @staticmethod
    def celsius(reading: Reading) -> Optional[float]:
        """The vessel's logged temperature when the reading was saved, in °C, or None."""
        if reading.temp is None or reading.series is None or reading.series.unit not in {"c", "f"}:
            return None
        return convert_temperature(reading.temp, reading.series.unit, "c")

    @staticmethod
    def gravity(reading: Reading) -> tuple[Optional[float], Optional[str]]:
        """A gravity reading's SG, with "brix" when it's from a refractometer with no wort correction factor."""
        if reading.value is None:
            return None, None
        if reading.unit == "sg":
            return (reading.value, None) if 0.9 <= reading.value <= 1.5 else (None, None)
        if reading.unit not in {"brix", "plato"}:
            return None, None
        if reading.sg is not None:
            return reading.sg, None if reading.wort_factor is not None else "brix"
        if reading.instrument != "refractometer":
            return sucrose_sg(reading.value), None
        if reading.unit == "brix":
            return None, None
        factor = number(reading.entry.data.get("wort_correction_factor"))
        factor = factor if factor is not None and factor > 0 else None
        return sucrose_sg(reading.value / factor if factor else reading.value), None if factor else "brix"

    def volumes(self, stage: str, kettle: bool = True) -> list[Reading]:
        return [reading for reading in self.sheet.stage_readings(stage, "volume")
                if (not kettle or self.in_kettle(reading)) and self.gallons(reading) is not None]

    def gravities(self, stage: str) -> list[Reading]:
        return [reading for reading in self.sheet.stage_readings(stage, "gravity")
                if self.gravity(reading)[0] is not None]

    def before_boil_volume(self) -> Optional[Reading]:
        found = self.volumes("pre_boil") or self.volumes("last_runnings")
        return found[-1] if found else None

    def kettle_gallons(self, reading: Reading, celsius: float, figure: Figure) -> float:
        """A kettle volume as it would read at celsius, from the kettle's logged temperature at that reading; as read,
        and rough, when none was logged."""
        measured = self.celsius(reading)
        if measured is None:
            figure.roughly("no_temperature")
            return self.gallons(reading)
        return volume_at(self.gallons(reading), measured, celsius)

    # The malt's potential ----------------------------------------------------------------------------------------

    def _potential(self) -> tuple[Optional[float], float, Optional[tuple]]:
        """The points the mashed malt can give (pounds × points per pound per gallon), the points of the sugars and
        extracts boiled with it, which count at 100 %, and what's wrong when the recipe file can't say. Anything added
        after the boil is in neither reading, so it's left out."""
        recipe = self.sheet.recipe
        if recipe is None:
            return None, 0.0, ("no_recipe", {})
        mashed = sugar = 0.0
        for item in recipe.get("fermentables", []):
            kind = item.get("type", "")
            if item.get("after_boil") or kind not in MASHED | BOIL_SUGARS:
                continue
            name = item.get("name") or "an unnamed fermentable"
            if item.get("kilograms") is None:
                return None, 0.0, ("no_amount", {"malt": name})
            points = points_per_pound(item)
            if points is None:
                return None, 0.0, ("no_potential", {"malt": name})
            if kind in MASHED:
                mashed += item["kilograms"] * POUNDS_PER_KILOGRAM * points
            else:
                sugar += item["kilograms"] * POUNDS_PER_KILOGRAM * points
        if mashed <= 0:
            return None, 0.0, ("no_malt", {})
        return mashed, sugar, None

    # The volume into the fermenter -------------------------------------------------------------------------------

    def _fermenter(self) -> Figure:
        """BeerSmith's batch volume, from the kettle: the last volume at Final volume / transfer in the kettle, read
        before the transfer, at 68 °F, less the trub and chiller loss in the recipe file's equipment profile."""
        figure = Figure("fermenter")
        found = self.volumes("transfer")
        if not found:
            elsewhere = self.volumes("transfer", kettle=False)
            if elsewhere:
                figure.inputs = {"elsewhere": elsewhere[-1]}
                return figure.lacking("fermenter_elsewhere", kettle=self.kettle, vessel=elsewhere[-1].vessel,
                                      volume=self.volume_text(self.gallons(elsewhere[-1])))
            return figure.lacking("fermenter_needs_volume", kettle=self.kettle)
        reading = found[-1]
        figure.inputs = {"reading": reading}
        read = self.volume_text(self.gallons(reading))
        if self.sheet.recipe is None:
            return figure.lacking("no_recipe")
        if self.loss_gallons is None:
            return figure.lacking("fermenter_no_loss", kettle=self.kettle, volume=read)
        cooled = self.kettle_gallons(reading, REFERENCE_C, figure)
        figure.inputs.update(cooled=cooled, loss=self.loss_gallons)
        if cooled - self.loss_gallons <= 0:
            return figure.lacking("fermenter_below_loss", kettle=self.kettle, volume=read,
                                  loss=self.volume_text(self.loss_gallons, 2))
        figure.value = cooled - self.loss_gallons
        return figure

    # Mash efficiency ---------------------------------------------------------------------------------------------

    def _mash_efficiency(self) -> Figure:
        """(Before boil SG − 1) × 1000 × Before boil gallons at 68 °F ÷ the malt's potential. Nothing is taken off:
        the boil's sugars aren't in the kettle yet."""
        figure = Figure("mash_efficiency")
        volume = self.before_boil_volume()
        found = self.gravities("pre_boil")
        gravity = found[-1] if found else None
        if volume is None and gravity is None:
            return figure.lacking("mash_needs_both")
        if gravity is None:
            return figure.lacking("mash_needs_gravity")
        if volume is None:
            return figure.lacking("mash_needs_volume", kettle=self.kettle)
        if self.recipe_problem:
            return figure.lacking(self.recipe_problem[0], **self.recipe_problem[1])
        sg, rough = self.gravity(gravity)
        figure.roughly(rough)
        cooled = self.kettle_gallons(volume, REFERENCE_C, figure)
        points = (sg - 1) * 1000 * cooled
        figure.inputs = {"sg": sg, "gravity": gravity, "volume": volume, "cooled": cooled, "points": points,
                         "potential": self.mashed_points}
        value = points / self.mashed_points * 100
        if value > 100:
            return figure.lacking("mash_over" if volume.stage == "pre_boil" else "mash_over_last_runnings",
                                  percent=f"{value:.0f}")
        if value <= 0:
            return figure.lacking("mash_under", percent=f"{value:.0f}")
        figure.value = value
        return figure

    # Brewhouse efficiency ----------------------------------------------------------------------------------------

    def _brewhouse_efficiency(self) -> Figure:
        """((OG − 1) × 1000 × gallons into the fermenter − the boil's sugar points) ÷ the malt's potential. OG is the
        last gravity at Final volume / transfer, else After boil. When the recipe adds water in the fermenter, only the
        After boil gravity goes with the kettle's volume: a transfer gravity may have been read after the water."""
        figure = Figure("brewhouse_efficiency")
        fermenter = self.fermenter
        volume = fermenter.inputs.get("reading")
        found = self.gravities("post_boil") if self.topped_up else (
            self.gravities("transfer") or self.gravities("post_boil"))
        gravity = found[-1] if found else None
        if volume is None and gravity is None:
            return figure.lacking("brewhouse_needs_both", kettle=self.kettle)
        if volume is None:
            return figure.lacking(fermenter.missing, **fermenter.details)
        if gravity is None:
            return figure.lacking("brewhouse_needs_after_boil_gravity" if self.topped_up
                                  else "brewhouse_needs_gravity")
        if self.recipe_problem:
            return figure.lacking(self.recipe_problem[0], **self.recipe_problem[1])
        if fermenter.value is None:
            return figure.lacking(fermenter.missing, **fermenter.details)
        sg, rough = self.gravity(gravity)
        figure.roughly(rough, *fermenter.rough)
        points = (sg - 1) * 1000 * fermenter.value
        figure.inputs = {"sg": sg, "gravity": gravity, "gallons": fermenter.value, "points": points,
                         "sugar": self.sugar_points, "potential": self.mashed_points}
        value = (points - self.sugar_points) / self.mashed_points * 100
        after_boil = gravity.stage != "transfer"
        if value > 100:
            return figure.lacking("brewhouse_over_after_boil" if after_boil else "brewhouse_over",
                                  percent=f"{value:.0f}")
        if value <= 0:
            return figure.lacking("brewhouse_under_after_boil" if after_boil else "brewhouse_under",
                                  percent=f"{value:.0f}")
        figure.value = value
        return figure

    # Boil-off ----------------------------------------------------------------------------------------------------

    def _boil_off(self) -> Figure:
        """(The kettle before the boil − the kettle after it) ÷ the boil's hours, both volumes as they'd read at
        boiling. The boil lasts as long as the kettle held its boil (the report's hold rule), else the boil step's
        timer, which makes the figure rough."""
        figure = Figure("boil_off")
        before = self.before_boil_volume()
        after_boil = self.volumes("post_boil")
        after = after_boil[0] if after_boil else None
        boil = self.sheet.boil
        if before is None and after is None:
            return figure.lacking("boil_off_needs_both")
        if before is None:
            return figure.lacking("boil_off_needs_before", kettle=self.kettle)
        if after is None:
            return figure.lacking("boil_off_needs_after", kettle=self.kettle)
        if boil is None:
            return figure.lacking("boil_off_no_boil_step")
        held = None if boil.hold is None or boil.hit is None else minutes(boil.hold[2]) - minutes(boil.hit)
        if held is not None and held > 0:
            hours, ended = held / 60, boil.hold[2]
        elif boil.timer:
            hours, ended = boil.timer / 60, None
            figure.roughly("timer")
        else:
            return figure.lacking("boil_off_no_length")
        start = self.kettle_gallons(before, BOILING_C, figure)
        end = self.kettle_gallons(after, BOILING_C, figure)
        figure.inputs = {"before": before, "after": after, "start": start, "end": end, "hours": hours,
                         "timer": boil.timer if ended is None else None, "after_count": len(after_boil),
                         "late": None if ended is None else minutes(after.t) - minutes(ended), "ended": ended}
        if end >= start:
            return figure.lacking("boil_off_more_after", before_stage=before.stage,
                                  before=self.volume_text(self.gallons(before)),
                                  after=self.volume_text(self.gallons(after)))
        figure.value = (start - end) / hours
        return figure


def build(summary, zone, temperatures=None, boundaries=None, recipe_xml=None, recipe_origin=None,
          leave_out_quiet: bool = LEAVE_OUT_QUIET_STRETCHES, recipe_source=None) -> Sheet:
    return Sheet(summary, zone, temperatures, boundaries, recipe_xml, recipe_origin, leave_out_quiet, recipe_source)
