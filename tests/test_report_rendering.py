"""The finished-brew report: the log sheet, built from small synthetic brews made inside each test."""

import csv
import html
import io
import json
import re
import tempfile
import unittest
import zipfile
from array import array
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import unquote
from uuid import uuid4
from zoneinfo import ZoneInfoNotFoundError

from cbpi4_BrewScribe.report import Page, display_timestamp, display_zone, render_plain_report, render_report
from cbpi4_BrewScribe.report_data import Sheet, build
from cbpi4_BrewScribe.store import BrewDayStore, Entry
from cbpi4_BrewScribe.summary import SummaryError, SummaryManager
from cbpi4_BrewScribe.temperature_logs import TEMPERATURE_COLUMNS, TemperatureLogs, csv_text
from zoneinfo import ZoneInfo

BASE = datetime(2026, 10, 30, 19, 0, tzinfo=timezone.utc)
BASE_SECONDS = BASE.timestamp()
DAY = "6b0f6c4e-0c39-4c3a-9a57-6c1c1b2b0d11"
RECIPE = "Test Recipe"


def instant(seconds):
    return (BASE + timedelta(seconds=seconds)).isoformat(timespec="microseconds").replace("+00:00", "Z")


def log_time(seconds, milliseconds=True):
    """A log row's time as CraftBeerPi writes it: this host's local time, from CraftBeerPi's clock, with no zone."""
    text = datetime.fromtimestamp(BASE_SECONDS + seconds).strftime("%Y-%m-%d %H:%M:%S.%f")
    return text[:-3] if milliseconds else text[:19]


INLINE = re.compile(r"</?(?:a|b|i)(?:\s[^>]*)?>")
TIME_OF_DAY = re.compile(r'<span class="tod">([^<]*)</span>')
NO_BREAK = re.compile(r'<span class="nw">([^<]*)</span>')


def words(page):
    """The page's text as one line. Bold, italic and link tags, a time of day's brackets and a span that keeps words on
    one line join their words; every other tag separates them."""
    body = INLINE.sub("", NO_BREAK.sub(r"\1", TIME_OF_DAY.sub(r"\1", page.split("<body>", 1)[-1])))
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body))).strip()


def ramp(start, stop, every, value):
    return [(t, value(t)) for t in range(start, stop + 1, every)]


class Markup(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.tags, self.attributes = [], []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attributes.extend(attrs)


class Brew:
    """A synthetic closed brew. Times are seconds since the log opened, on CraftBeerPi's clock, which runs `rate`
    times faster than the server's."""

    def __init__(self, rate=1.0, name="Test brew"):
        self.rate, self.name = rate, name
        self.entries, self.calculations, self.series, self.rows = [], [], [], {}
        self.status = "not_configured"
        self.add("lifecycle", {"action": "started", "origin": "manual"}, 0, "server")

    def add(self, kind, data, seconds, source="phone", native=None):
        wall = instant(seconds / self.rate)
        if native is not None:
            data = {**data, "native_observation": {"brewing_at": BASE_SECONDS + native[0], "event": native[1]}}
        entry = {
            "sequence": len(self.entries) + 1, "entry_id": str(uuid4()), "day_id": DAY, "kind": kind,
            "occurred_at": wall, "received_at": wall, "source_id": source, "data": data,
            "timing": {"occurred_time_quality": "client_reported"},
        }
        self.entries.append(entry)
        return entry

    def recipe(self, *steps):
        """The recipe as CraftBeerPi listed it: (id, name, type) for each step, optionally with its properties."""
        self.add("step", {"event": "recipe_observed", "recipe": {"name": RECIPE, "steps": [
            {"id": step[0], "name": step[1], "type": step[2], "status": "I", "props": step[3] if len(step) > 3 else {}}
            for step in steps
        ]}}, 0, "server")

    def step(self, step_id, name, kind, start, end, status="D", **props):
        step = {"id": step_id, "name": name, "type": kind, "props": props}
        data = {"event": "step_state_observed", "recipe_name": RECIPE}
        self.add("step", {**data, "step": {**step, "status": "A"}}, start, "server", (start, "step_started"))
        if end is not None:
            self.add("step", {**data, "step": {**step, "status": status}}, end, "server", (end, "step_done"))

    def reading(self, kind, value, seconds, vessel="Mash Tun", stage=None, **extra):
        data = {"vessel": vessel, "value": value, **extra}
        if stage:
            data["measurement_stage"] = stage
        if kind == "volume":
            data.setdefault("unit", "us_gal")
        if kind == "gravity":
            data.setdefault("scale", "sg")
            data.setdefault("instrument", "hydrometer")
        return self.add(kind, data, seconds)

    def brix(self, value, seconds, sg, factor=None, status="needs_temperature", **extra):
        entry = self.reading("gravity", value, seconds, scale="brix", instrument="refractometer", **extra)
        self.calculations.append({"kind": "refractometer_sg_estimate", "entry_ids": [entry["entry_id"]],
                                  "estimated_sg": sg, "wort_correction_factor": factor, "temperature_status": status})
        return entry

    def probe(self, sensor_id, label, rows, unit="f"):
        self.series.append({"sensor_id": sensor_id, "label": label, "unit": unit})
        self.rows[sensor_id] = (label, unit, rows)
        self.status = "complete"

    def close(self, seconds):
        self.add("lifecycle", {"action": "finished", "reason": "manual"}, seconds, "server")

    def summary(self):
        return {
            "format_version": 1, "brewscribe_version": "test", "display_time_zone": "UTC",
            "day": {"day_id": DAY, "name": self.name, "origin": "manual", "status": "finished",
                    "started_at": instant(0), "finished_at": self.entries[-1]["occurred_at"],
                    "recipe": {}, "targets": {}, "equipment": {}},
            "entries": self.entries, "recipe_prompts": [], "calculations": self.calculations,
            "temperatures": {"series": self.series, "temperature_status": self.status, "warnings": []},
        }

    def csv(self, folder):
        path = Path(folder) / "temperatures.csv"
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=TEMPERATURE_COLUMNS)
            writer.writeheader()
            for sensor_id, (label, unit, rows) in self.rows.items():
                for order, (seconds, value) in enumerate(rows, 1):
                    writer.writerow({
                        "sensor_id": csv_text(sensor_id), "label": csv_text(label), "unit": unit,
                        "source_file": f"sensor_{sensor_id}.log", "source_order": order,
                        "raw_timestamp": log_time(seconds), "raw_value": value, "temperature": value,
                        "time_quality": "source_timestamp_unverified",
                    })
        return path


def beer_xml(name=RECIPE, style="Style", boil_size="87.0649728", extra="", hop="Magnum"):
    return f"""<?xml version="1.0" encoding="ISO-8859-1"?><RECIPES><RECIPE>
<NAME>{name}</NAME><TYPE>All Grain</TYPE><BREWER>Example Brewer</BREWER>
<BATCH_SIZE>75.708672</BATCH_SIZE><BOIL_SIZE>{boil_size}</BOIL_SIZE><BOIL_TIME>60</BOIL_TIME>
<EFFICIENCY>72</EFFICIENCY><DATE>1 Nov 2026</DATE><EST_OG>1.050 SG</EST_OG><EST_FG>1.010 SG</EST_FG>
<EST_ABV>5.2 %</EST_ABV><EST_COLOR>6.0 SRM</EST_COLOR><IBU>40.0 IBUs</IBU><IBU_METHOD>Tinseth</IBU_METHOD>
<DISPLAY_BATCH_SIZE>20.00 gal</DISPLAY_BATCH_SIZE>
<STYLE><NAME>{style}</NAME></STYLE><EQUIPMENT><NAME>Kit - 20 gallon - Test</NAME></EQUIPMENT>
<HOPS>
<HOP><NAME>{hop}</NAME><ALPHA>12.0</ALPHA><AMOUNT>0.0283495</AMOUNT><USE>Boil</USE><TIME>60</TIME><FORM>Pellet</FORM>
<DISPLAY_AMOUNT>1.00 oz</DISPLAY_AMOUNT></HOP>
<HOP><NAME>Cascade</NAME><ALPHA>5.5</ALPHA><AMOUNT>0.056699</AMOUNT><USE>Boil</USE><TIME>15</TIME><FORM>Pellet</FORM>
<DISPLAY_AMOUNT>2.00 oz</DISPLAY_AMOUNT></HOP>
<HOP><NAME>Citra</NAME><ALPHA>13.0</ALPHA><AMOUNT>0.0283495</AMOUNT><USE>Aroma</USE><TIME>20</TIME><FORM>Pellet</FORM>
<DISPLAY_AMOUNT>1.00 oz</DISPLAY_AMOUNT></HOP>
</HOPS>
<FERMENTABLES><FERMENTABLE><NAME>Pale malt</NAME><TYPE>Grain</TYPE><AMOUNT>4.5359237</AMOUNT>
<DISPLAY_AMOUNT>10 lbs</DISPLAY_AMOUNT><DISPLAY_COLOR>2.0 SRM</DISPLAY_COLOR></FERMENTABLE></FERMENTABLES>
<MISCS><MISC><NAME>Whirlfloc Tablet</NAME><TYPE>Fining</TYPE><USE>Boil</USE><AMOUNT>1</AMOUNT><TIME>15</TIME>
<DISPLAY_AMOUNT>1.00 Items</DISPLAY_AMOUNT></MISC></MISCS>
<MASH><PH>5.40</PH><SPARGE_TEMP>75.5555556</SPARGE_TEMP><MASH_STEPS>
<MASH_STEP><NAME>Saccharification</NAME><INFUSE_AMOUNT>15.1416</INFUSE_AMOUNT><STEP_TEMP>65.5555556</STEP_TEMP>
<INFUSE_TEMP>163.0 F</INFUSE_TEMP><DISPLAY_INFUSE_AMT>16.00 qt</DISPLAY_INFUSE_AMT><WATER_GRAIN_RATIO>1.250 qt/lb</WATER_GRAIN_RATIO></MASH_STEP>
<MASH_STEP><NAME>Sparge</NAME><INFUSE_AMOUNT>9.463584</INFUSE_AMOUNT><STEP_TEMP>75.5555556</STEP_TEMP>
<DISPLAY_INFUSE_AMT>10.00 qt</DISPLAY_INFUSE_AMT></MASH_STEP>
</MASH_STEPS></MASH>{extra}
</RECIPE></RECIPES>""".encode("iso-8859-1")


class SheetTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def inputs(self, brew):
        return brew.summary(), timezone.utc, brew.csv(self.root) if brew.rows else None

    def sheet(self, brew, boundaries=None, recipe=None, origin="snapshot", quiet=True, source=None):
        return build(*self.inputs(brew), boundaries, recipe, origin, quiet, source)

    def page(self, brew, boundaries=None, recipe=None, origin="snapshot", quiet=True, clock_format="12-hour",
             source=None):
        """The sheet's page. Its times of day are 12-hour, CraftBeerPi's own default, unless clock_format says. source
        is the recipe's own BeerXML file the recipe file is, {source_xml, source_xml_recipe}; None for beer.xml."""
        return render_report(*self.inputs(brew), boundaries, recipe, origin, quiet, clock_format=clock_format,
                             recipe_source=source)

    @staticmethod
    def section(page, title):
        """A box's contents as text, below its heading."""
        heading = "h-" + "".join(character for character in title.lower() if character.isalnum())
        start = page.index("</h2>", page.index(f'aria-labelledby="{heading}"')) + len("</h2>")
        return words(page[start:page.index("</section>", start)])

    @staticmethod
    def cards(page, label):
        start = page.rindex("<ol", 0, page.index(f'aria-label="{label}"'))
        return words(page[start:page.index("</ol>", start)])


class ClockTests(SheetTestCase):
    def test_explicit_clock_moves_align_old_and_new_temperature_rows_and_step_events(self):
        brew = Brew()
        brew.add("step", {"event": "snapshot"}, 0, "server", (40, "snapshot"))
        brew.add("step", {"event": "snapshot"}, 30, "server", (30, "snapshot"))
        for sensor, label in (("hlt", "HLT"), ("bk", "Boil Kettle")):
            brew.probe(sensor, label, [(40, 68), (50, 70), (20, "clock moved -40"), (21, 71), (30, 75)])
        brew.close(30)
        sheet = self.sheet(brew)
        self.assertAlmostEqual(sheet.close, 30, places=3)
        for vessel in sheet.vessels:
            self.assertEqual(list(vessel.times), [0, 10, 21, 30])
            self.assertEqual(list(vessel.values), [68, 70, 71, 75])
        self.assertEqual(len(sheet.clock_moves), 1, "The same marker in two probes must only move step times once")
        observed = next(entry for entry in sheet.entries if entry.kind == "step")
        self.assertAlmostEqual(sheet.at_brew_time(observed), 0, places=3)

    def test_multiple_clock_moves_apply_only_to_the_rows_written_before_each_marker(self):
        brew = Brew()
        brew.add("step", {"event": "snapshot"}, 0, "server", (50, "snapshot"))
        brew.add("step", {"event": "snapshot"}, 40, "server", (40, "snapshot"))
        brew.probe("hlt", "HLT", [(50, 68), (60, 70), (20, "clock moved -40"),
                                  (25, 72), (30, "clock moved -10"), (35, 75), (40, 78)])
        brew.close(40)
        sheet = self.sheet(brew)
        self.assertEqual(list(sheet.vessels[0].times), [0, 10, 15, 35, 40])
        self.assertEqual(list(sheet.vessels[0].values), [68, 70, 72, 75, 78])
        self.assertAlmostEqual(sheet.close, 40, places=3)

    def test_entries_line_up_by_the_median_rate_of_the_step_changes_both_clocks_saw(self):
        brew = Brew(rate=60)
        brew.step("mash", "Rest", "MashStep", 600, 3600, Temp="150")
        # A step change whose CraftBeerPi time disagrees with the rest: the median rate ignores it.
        brew.add("step", {"event": "step_state_observed", "step": {"id": "odd", "name": "Odd", "type": "MashStep",
                                                                   "status": "S", "props": {}}},
                 5400, "server", (4000, "snapshot"))
        brew.step("boil", "Boil", "BoilStep", 7200, 9000, Temp="210")
        brew.reading("ph", 5.4, 1200, stage="mash_start")
        brew.close(10800)
        sheet = self.sheet(brew)
        self.assertAlmostEqual(sheet.rate, 60, places=6)
        self.assertAlmostEqual(sheet.readings[0].t, 1200, places=3)
        self.assertAlmostEqual(sheet.close, 10800, places=3)
        self.assertIn(
            "Simulator: CraftBeerPi's clock ran 60× faster than real time, so this 3 min session reads as 3 h 00 min, "
            "and your own waits look 60× longer. Times on this sheet are h:mm since the start of the log (0:00 is "
            "7:00 PM).", words(self.page(brew)))

    def test_one_step_change_gives_the_offset_and_none_leaves_the_server_clock(self):
        brew = Brew()
        brew.add("step", {"event": "step_state_observed", "step": {"id": "m", "name": "Rest", "type": "MashStep",
                                                                   "status": "A", "props": {}}},
                 100, "server", (5000, "step_started"))
        brew.reading("ph", 5.4, 200)
        brew.close(300)
        sheet = self.sheet(brew)
        self.assertEqual(sheet.rate, 1)
        self.assertAlmostEqual(sheet.steps[0].start, 100, places=3)
        self.assertAlmostEqual(sheet.readings[0].t, 200, places=3)
        self.assertNotIn("Simulator", words(self.page(brew)))
        older = Brew()
        older.add("step", {"event": "step_state_observed", "step": {"id": "m", "name": "Rest", "type": "MashStep",
                                                                    "status": "A", "props": {}}}, 100, "server")
        older.reading("ph", 5.4, 200)
        older.close(300)
        self.assertEqual([step.start for step in self.sheet(older).steps], [100])
        self.assertIn("BrewScribe saw no step change", words(self.page(older)))

    def test_the_simulator_note_needs_a_clock_more_than_five_percent_off(self):
        for rate, shown in ((1.04, False), (1.2, True)):
            with self.subTest(rate=rate):
                brew = Brew(rate=rate)
                brew.step("a", "Rest", "MashStep", 600, 6000)
                brew.close(7200)
                self.assertEqual("Simulator: CraftBeerPi's clock ran 1.2× faster" in words(self.page(brew)), shown)


class TimeOfDayTests(SheetTestCase):
    """Times are h:mm since the start, on CraftBeerPi's clock. On a real brew every point in time printed, sentences
    included, is followed by the time of day in brackets: the start, rounded down to the minute, plus the printed h:mm,
    so each pair adds up. A simulator's clock runs fast, so a simulator brew gets no time of day."""

    def brew(self, rate=1.0):
        # The log opens at 19:00 UTC on a Friday: 3:00 PM in New York, 4:00 AM on Saturday in Tokyo.
        brew = Brew(rate=rate)
        brew.step("mash", "Rest", "MashStep", 600, 3600, Temp="150", Kettle="mt")
        brew.step("boil", "Boil", "BoilStep", 4 * 3600, 5 * 3600, Temp="210", Timer="60", Kettle="bk",
                  Sensor="probe-bk")
        brew.reading("volume", 20, 300, vessel="HLT", stage="strike_water")
        brew.reading("ph", 5.4, 83 * 60, stage="mash_start", vessel_id="mt")
        brew.add("note", {"text": "Smells right"}, 2 * 3600)
        brew.reading("volume", 13, 3 * 3600 + 50 * 60, vessel="Boil Kettle", vessel_id="bk", stage="pre_boil")
        for minute in (8 * 60 + 10, 8 * 60 + 20):
            brew.reading("volume", 6.5, minute * 60, vessel="Boil Kettle", vessel_id="bk", stage="post_boil")
        for minute in (8 * 60 + 50, 9 * 60 + 5):
            brew.reading("volume", 6.0, minute * 60, vessel="Boil Kettle", vessel_id="bk", stage="transfer")
        brew.close(10 * 3600)
        brew.probe("probe-bk", "Boil Kettle", ramp(4 * 3600, 4 * 3600 + 1140, 60, lambda t: 190 + (t - 4 * 3600) / 60)
                   + ramp(4 * 3600 + 1200, 5 * 3600, 60, lambda t: 211))
        return brew

    @staticmethod
    def opening(seconds, *readings, close=5 * 3600):
        """A brew whose log opens seconds after 19:00 UTC, with pH readings at (seconds after it opens, stage)."""
        brew = Brew()
        brew.entries[0]["occurred_at"] = brew.entries[0]["received_at"] = instant(seconds)
        for after, stage in readings:
            brew.reading("ph", 5.4, seconds + after, stage=stage)
        brew.close(seconds + close)
        return brew

    def page_in(self, brew, zone="America/New_York", clock_format="12-hour"):
        summary, _, temperatures = self.inputs(brew)
        return render_report(summary, ZoneInfo(zone), temperatures, None, beer_xml(), "snapshot",
                             clock_format=clock_format)

    @staticmethod
    def when(elapsed, day):
        return f'{elapsed} <span class="tod">({day.replace(" ", chr(160))})</span>'

    def test_a_real_brew_gives_the_time_of_day_in_brackets_in_every_time_cell_and_card(self):
        page = self.page_in(self.brew())
        for elapsed, day in (("0:10", "3:10 PM"), ("1:23", "4:23 PM"), ("4:00", "7:00 PM"), ("4:20", "7:20 PM"),
                             ("5:05", "8:05 PM"), ("8:10", "11:10 PM"), ("8:50", "11:50 PM"), ("9:05", "Sat 12:05 AM")):
            self.assertIn(f'<th scope="row" class="t">{self.when(elapsed, day)}</th>', page)
        self.assertIn(f'<span class="cw">{self.when("8:10–8:20", "11:10–11:20 PM")}</span>', page)
        self.assertIn(f'<span class="cw">{self.when("8:50–9:05", "11:50 PM–Sat 12:05 AM")}</span>', page)
        self.assertIn(f'<span class="cw">{self.when("1:23", "4:23 PM")}</span>', page)

    def test_sentences_get_the_time_of_day_too_but_the_axis_and_ribbon_keep_h_mm_alone(self):
        brew = self.brew()
        page = self.page_in(brew)
        text = words(page)
        for sentence in (
            "Boil Kettle at Before boil, 3:50 (6:50 PM).",
            "Early mash 1:23 (4:23 PM); 1 reading.",
            "From 4:20 (7:20 PM), when the kettle reached 210 °F, to 5:00 (8:00 PM).",
            "6.0 gal in the Boil Kettle at Final volume / transfer, 9:05 (Sat 12:05 AM). The recipe file gives",
            "Reached 210 °F after 20 min, at 4:20 (7:20 PM); 211.0–211.0 °F for 40 min, to 5:00 (8:00 PM).",
            "HLT filled with 20.0 gal at HLT water prep, 0:05 (3:05 PM); its temperature wasn't logged then.",
            "No step ran for 3 h 00 min, from 1:00 (4:00 PM) to 4:00 (7:00 PM), before the boil.",
            "Recipe finished at 5:00 (8:00 PM).",
            "2:00 (5:00 PM) · Smells right",
            "5:15 (8:15 PM) to 7:55 (10:55 PM), 2 h 40 min: the recipe had finished and nothing was recorded.",
            "Boil Kettle from 4:00 (7:00 PM).",
        ):
            self.assertIn(sentence, text)
        self.assertIn("<desc id=\"g1-d\">Boil Kettle, 0:00 (3:00\u00a0PM) to 5:15 (8:15\u00a0PM): between 190 and "
                      "211 °F. Reached Boil 210 °F.</desc>", page)
        drawn = Page(self.sheet(brew))
        self.assertNotIn("tod", drawn.axis() + drawn.ribbon())
        self.assertIn('<span class="r" style="left:100%">Close 10:00</span>', drawn.axis())
        self.assertIn('<span class="l" style="left:0%">0:00</span>', drawn.axis())

    def test_each_pair_adds_up_from_the_start_rounded_down_to_the_minute(self):
        # The log opens at 7:07:40 PM; a reading 1 h 22 min 50 s later reads 1:22, so its time of day is 8:29 PM,
        # not the 8:30 PM the unrounded times would give.
        page = self.page_in(self.opening(460, (50, "mash_start"), (82 * 60 + 50, "mash_end")), "UTC")
        self.assertIn("Log open 7:07 PM to", words(page))
        for elapsed, day in (("0:00", "7:07 PM"), ("1:22", "8:29 PM")):
            self.assertIn(f'<th scope="row" class="t">{self.when(elapsed, day)}</th>', page)
        self.assertIn("h:mm since the start of the log, with the time of day in brackets; 0:00 is 7:07 PM.", words(page))

    def test_minutes_are_added_to_the_start_so_the_end_of_daylight_saving_time_is_right(self):
        # The log opens at 11:00 PM on Saturday in New York; clocks go back from 2:00 to 1:00 AM during the brew.
        page = self.page_in(self.opening(32 * 3600, (2 * 3600 + 30 * 60, "boil"), (3 * 3600 + 30 * 60, "post_boil")))
        for elapsed in ("2:30", "3:30"):
            self.assertIn(f'<th scope="row" class="t">{self.when(elapsed, "Sun 1:30 AM")}</th>', page)

    def test_the_time_of_day_follows_the_display_zone_and_its_day(self):
        page = self.page_in(self.brew(), "Asia/Tokyo")
        for elapsed, day in (("1:23", "5:23 AM"), ("9:05", "1:05 PM")):
            self.assertIn(f'<th scope="row" class="t">{self.when(elapsed, day)}</th>', page)

    def test_the_timeline_says_where_0_00_is_or_how_fast_a_simulators_clock_ran(self):
        self.assertIn("Timeline and temperatures h:mm since the start at 3:00 PM · °F", words(self.page_in(self.brew())))
        simulated = words(self.page_in(self.brew(rate=60)))
        self.assertIn("Timeline and temperatures h:mm since the start · CraftBeerPi's clock ran 60× faster · °F",
                      simulated)
        slow = Brew(rate=.5)
        slow.step("mash", "Rest", "MashStep", 600, 6000, Temp="150")
        slow.close(7200)
        self.assertIn("Timeline and temperatures h:mm since the start · CraftBeerPi's clock ran 2× slower",
                      words(self.page_in(slow)))

    def test_a_simulator_brew_gives_the_time_since_the_start_only_and_says_so(self):
        page = self.page_in(self.brew(rate=60))
        self.assertNotIn('class="tod"', page)
        self.assertNotIn(" days", re.search(r'<table class="sheet sched[^"]*"', page).group(0))
        for elapsed in ("1:23", "8:50", "9:05"):
            self.assertIn(f'<th scope="row" class="t">{elapsed}</th>', page)
        self.assertIn('<span class="cw">8:50–9:05</span>', page)
        text = words(page)
        self.assertIn("Times on this sheet are h:mm since the start of the log (0:00 is 3:00 PM).",
                      text)
        self.assertIn("CraftBeerPi's clock, as h:mm since the start of the log (0:00 is 3:00 PM). It ran 60× faster than "
                      "real time, so no time of day is shown.", text)
        self.assertIn("Boil Kettle at Before boil, 3:50.", text)

    def test_time_columns_are_headed_since_start_and_the_entry_log_keeps_its_own_clock(self):
        for rate in (1.0, 60):
            with self.subTest(rate=rate):
                page = self.page_in(self.brew(rate))
                self.assertEqual(page.count('<th scope="col" class="t">Since start</th>'), 5)
                self.assertIn('<th scope="col" class="n">Since start</th><th scope="col" class="n">Your clock</th>', page)
                self.assertNotRegex(page, r">Time</th>")

    def test_in_24_hour_form_every_time_of_day_has_two_digit_hours_and_no_am_or_pm(self):
        page = self.page_in(self.brew(), clock_format="24-hour")
        for elapsed, day in (("0:10", "15:10"), ("1:23", "16:23"), ("4:00", "19:00"), ("8:10", "23:10"),
                             ("9:05", "Sat 00:05")):
            self.assertIn(f'<th scope="row" class="t">{self.when(elapsed, day)}</th>', page)
        # A range on one day shares nothing, and one past midnight leads its end with the weekday.
        self.assertIn(f'<span class="cw">{self.when("8:10–8:20", "23:10–23:20")}</span>', page)
        self.assertIn(f'<span class="cw">{self.when("8:50–9:05", "23:50–Sat 00:05")}</span>', page)
        self.assertIn('<td class="n">9:05</td><td class="n">Sat 00:05</td>', page)
        text = words(page)
        for phrase in (
            "Log open 15:00 to Sat 01:00", "Length 10 h 00 min CraftBeerPi's clock",
            "Timeline and temperatures h:mm since the start at 15:00 · °F", "Early mash 1:23 (16:23); 1 reading.",
            "h:mm since the start of the log, on CraftBeerPi's clock, with the time of day in brackets; 0:00 is 15:00.",
            "No step ran for 3 h 00 min, from 1:00 (16:00) to 4:00 (19:00), before the boil.",
        ):
            self.assertIn(phrase, text)
        self.assertIsNone(re.search(r"\d\s?[AP]M\b", text))
        # Durations, the time axis and the step ribbon are the same in either form.
        sheet = self.sheet(self.brew())
        twelve, twenty_four = Page(sheet, "12-hour"), Page(sheet, "24-hour")
        self.assertEqual(twelve.axis() + twelve.ribbon(), twenty_four.axis() + twenty_four.ribbon())
        self.assertIn("Length 10 h 00 min CraftBeerPi's clock", words(self.page_in(self.brew())))

    def test_ranges_share_what_they_can_in_either_form(self):
        # The log opens at 11:50 AM on Saturday.
        drawn = {clock: Page(self.sheet(self.opening(16 * 3600 + 50 * 60, close=20 * 3600)), clock)
                 for clock in ("12-hour", "24-hour")}
        for first, last, twelve, twenty_four in (
            (0, None, "11:50 AM", "11:50"),
            (0, 18 * 60, "11:50 AM–12:08 PM", "11:50–12:08"),
            (10 * 60, 20 * 60, "12:00–12:10 PM", "12:00–12:10"),
            (12 * 3600 + 15 * 60, None, "Sun 12:05 AM", "Sun 00:05"),
            (12 * 3600, 12 * 3600 + 20 * 60, "11:50 PM–Sun 12:10 AM", "23:50–Sun 00:10"),
            (19 * 3600 + 22 * 60, 19 * 3600 + 40 * 60, "Sun 7:12–7:30 AM", "Sun 07:12–07:30"),
        ):
            with self.subTest(first=first, last=last):
                self.assertEqual(drawn["12-hour"].time_of_day(first, last), twelve.replace(" ", "\u00a0"))
                self.assertEqual(drawn["24-hour"].time_of_day(first, last), twenty_four.replace(" ", "\u00a0"))

    def test_a_simulator_brew_says_where_0_00_is_in_the_clock_settings_form(self):
        text = words(self.page_in(self.brew(rate=60), clock_format="24-hour"))
        self.assertIn("Times on this sheet are h:mm since the start of the log (0:00 is 15:00).", text)
        self.assertIn("CraftBeerPi's clock, as h:mm since the start of the log (0:00 is 15:00).", text)


class StepTests(SheetTestCase):
    def brew(self):
        brew = Brew()
        brew.step("rest", "Rest", "MashStep", 600, 3600, Temp="150", Timer="30", Kettle="mt", Sensor="probe-mt")
        brew.step("boil", "Boil", "BoilStep", 3600, 9000, Temp="210", Timer="60", Kettle="bk", Sensor="probe-bk")
        brew.step("hop", "Whirlpool Hop", "NotificationStep", 9000, 9600, Kettle="bk",
                  Notification="Cool down to 170 F. Then add 1.00 oz Citra.")
        brew.step("whirl", "Whirlpool", "WhirlpoolStep", 9600, 10200, Temp="170", Timer="10", Kettle="bk")
        brew.step("hold", "Hold", "ToggleStep", 10200, 10800, Kettle="mt", Sensor="probe-mt")
        brew.step("chill", "Chill", "CooldownStep", 10800, 11400, Temp="70", Sensor="probe-ferm")
        brew.close(12000)
        mash = (ramp(600, 870, 30, lambda t: 140 + (t - 600) / 30) + [(900, 150)]
                + ramp(930, 2400, 30, lambda t: 149.5 if t // 30 % 2 else 151.5) + ramp(2430, 3600, 30, lambda t: 147)
                + ramp(10200, 10800, 60, lambda t: 120))
        kettle = (ramp(3600, 4740, 60, lambda t: 190 + (t - 3600) / 60) + [(4800, 210)]
                  + ramp(4860, 7800, 60, lambda t: 211 if t // 60 % 2 else 216) + ramp(7860, 9000, 60, lambda t: 205)
                  + ramp(9060, 9600, 60, lambda t: 205 - (t - 9000) / 20) + ramp(9660, 10200, 60, lambda t: 174))
        brew.probe("probe-mt", "Mash Tun", mash)
        brew.probe("probe-bk", "Boil Kettle", kettle)
        brew.probe("probe-ferm", "Fermenter", [])
        return brew

    def test_reached_and_held_follow_the_rules_for_a_rest_and_a_boil(self):
        page = words(self.page(self.brew()))
        self.assertIn("Took 50 min. Reached 150 °F after 5 min; held 149.5–151.5 °F for 25 min, then fell to 147 °F by "
                      "the end of the step.", page)
        # A boil only ends its hold by falling 2 °F below the target; boiling hard above it doesn't.
        self.assertIn("Took 1 h 30 min. Reached 210 °F after 20 min, at 1:20 (8:20 PM); 210.0–216.0 °F for 51 min, to "
                      "2:11 (9:11 PM).", page)
        self.assertIn("Planned Not in the recipe file Brewed 51 min From 1:20 (8:20 PM), when the kettle reached 210 °F, "
                      "to 2:11 (9:11 PM). Kettle 210.0–216.0 °F.", page)

    def test_each_kind_of_step_gets_its_own_account_of_what_happened(self):
        page = words(self.page(self.brew()))
        self.assertIn("Cool to 170 °F, then add 1.00 oz Citra Took 10 min. CraftBeerPi only showed a message; it doesn't "
                      "hold a temperature. Boil Kettle 205 → 175 °F while it ran: still above 170 °F when the step "
                      "ended, at 2:40 (9:40 PM).", page)
        self.assertIn("170 °F · 10 min Took 10 min. Not reached: Boil Kettle 175 → 174 °F while it ran.", page)
        self.assertIn("Took 10 min. No temperature target. Mash Tun 120 → 120 °F while it ran.", page)
        self.assertIn("6 Chill Fermenter 70 °F Took 10 min. No temperatures logged.", page)
        self.assertNotIn("No temperature target. Boil Kettle", page)

    def test_a_log_that_starts_after_its_step_did_says_so(self):
        brew = Brew()
        brew.step("sparge", "Sparge", "SpargeStep", 0, 3000, Temp="168", Timer="40", Kettle="hlt", Sensor="probe-hlt")
        brew.close(3600)
        brew.probe("probe-hlt", "HLT", ramp(1800, 3600, 60, lambda t: 120))
        self.assertIn("Not reached in the kept log: HLT 120 °F from 0:30 (7:30 PM), when its log starts, to the end of "
                      "the step.", words(self.page(brew)))


class VesselOrderTests(SheetTestCase):
    def graphs(self, brew):
        order = [vessel.label for vessel in self.sheet(brew).vessels]
        self.assertEqual(re.findall(r'<div class="vessel"><h3>([^<]*)</h3>', self.page(brew)), order)
        return order

    def test_graphs_go_liquor_then_mash_then_boil_then_the_rest_in_the_manifests_order(self):
        brew = Brew()
        for sensor, label in (("p-spare", "Spare"), ("p-ferm", "Fermenter"), ("p-bk", "Boil Kettle"),
                              ("p-mt", "Mash Tun"), ("p-hlt", "HLT")):
            brew.probe(sensor, label, [])
        brew.step("in", "MashIn", "MashInStep", 0, 600, Kettle="mt", Sensor="p-mt")
        brew.step("sparge", "Sparge", "SpargeStep", 600, 1200, Kettle="hlt", Sensor="p-hlt")
        brew.step("boil", "Boil", "BoilStep", 1200, 1800, Kettle="bk", Sensor="p-bk")
        brew.step("whirl", "Whirlpool", "WhirlpoolStep", 1800, 2400, Kettle="bk")
        brew.step("chill", "Chill", "CooldownStep", 2400, 3000, Sensor="p-ferm")
        brew.close(3600)
        self.assertEqual(self.graphs(brew), ["HLT", "Mash Tun", "Boil Kettle", "Spare", "Fermenter"])

    def test_a_vessel_takes_its_earliest_role_and_the_recipe_orders_vessels_within_a_role(self):
        brew = Brew()
        for sensor, label in (("p-tun", "Whirlpool Tun"), ("p-mix", "Mixer"), ("p-kettle", "Kettle"),
                              ("p-cereal", "Cereal Cooker"), ("p-hlt", "HLT")):
            brew.probe(sensor, label, [])
        brew.recipe(("note", "Get ready", "NotificationStep"), ("cereal", "Cereal mash", "MashStep"),
                    ("in", "MashIn", "MashInStep"), ("sparge", "Sparge", "SpargeStep", {"Sensor": "p-hlt"}),
                    ("boil", "Boil", "BoilStep"), ("stand", "Hop stand", "NotificationStep"))
        brew.step("note", "Get ready", "NotificationStep", 0, 300, Sensor="p-mix")
        brew.step("cereal", "Cereal mash", "MashStep", 300, 600, Sensor="p-cereal")
        brew.step("in", "MashIn", "MashInStep", 600, 900, Sensor="p-kettle")
        brew.step("boil", "Boil", "BoilStep", 900, 1500, Sensor="p-kettle")
        brew.step("stand", "Hop stand", "NotificationStep", 1500, 1800, Sensor="p-tun")
        brew.close(2400)
        # The sparge never ran, but the recipe still makes the HLT the liquor vessel. The kettle mashed and boiled,
        # so it's a mash vessel, after the cereal cooker's earlier step. A message before the boil gives no role.
        self.assertEqual(self.graphs(brew), ["HLT", "Cereal Cooker", "Kettle", "Whirlpool Tun", "Mixer"])


class TimeAxisTests(SheetTestCase):
    def quiet_brew(self, moving=False):
        brew = Brew()
        brew.step("in", "MashIn", "MashInStep", 300, 25200, Temp="150", Kettle="mt", Sensor="probe-mt")
        brew.reading("volume", 20, 600, vessel="HLT", stage="strike_water")
        brew.reading("ph", 5.4, 25800, stage="mash_start")
        brew.close(28800)
        steady = lambda t: 150.5 if t // 60 % 2 else 149.5
        brew.probe("probe-mt", "Mash Tun", ramp(0, 28800, 60, (lambda t: 100 + t / 576) if moving else steady))
        return brew

    def test_quiet_stretches_are_left_out_on_one_shared_mapping(self):
        brew = self.quiet_brew()
        sheet = self.sheet(brew)
        self.assertEqual([(segment.kind, segment.start, segment.end) for segment in sheet.segments], [
            ("visible", 0, 1500), ("left_out", 1500, 24300), ("visible", 24300, 28800),
        ])
        self.assertEqual([(round(segment.x0, 3), round(segment.x1, 3)) for segment in sheet.segments],
                         [(0, 23.75), (23.75, 28.75), (28.75, 100)])
        self.assertAlmostEqual(sheet.x(600), 9.5)
        self.assertAlmostEqual(sheet.x(25800), 52.5)
        self.assertEqual([(hour, round(x, 3)) for hour, x, _ in sheet.ticks()], [(7, 43.0)])
        page = self.page(brew)
        self.assertIn('<span class="dot" style="left:9.500%"></span>', page)
        self.assertIn('<span class="bx" style="left:26.250%">left out</span>', page)
        self.assertIn('<span class="bl" style="left:26.250%">6 h<br>20 min</span>', page)
        self.assertIn("Left out of the graphs to keep the steps readable (hatched): 0:25 (7:25 PM) to 6:45 (Sat 1:45 AM), "
                      "6 h 20 min: step 1, MashIn, was running and nothing was recorded. From when each log starts "
                      "until 6:45 (Sat 1:45 AM): Mash Tun 150 °F.", words(page))

    def test_a_running_step_whose_temperature_moved_is_never_left_out(self):
        sheet = self.sheet(self.quiet_brew(moving=True))
        self.assertEqual([segment.kind for segment in sheet.segments], ["visible"])

    def test_a_quiet_end_runs_to_close_and_says_the_vessels_cooled(self):
        brew = Brew()
        brew.step("boil", "Boil", "BoilStep", 0, 3600, Temp="210", Kettle="bk", Sensor="probe-bk")
        brew.close(21600)
        brew.probe("probe-bk", "Boil Kettle", ramp(0, 3600, 60, lambda t: 211)
                   + ramp(3660, 21600, 60, lambda t: 211 - (t - 3600) * 111 / 18000))
        sheet = self.sheet(brew)
        self.assertEqual([(segment.kind, segment.start, segment.end) for segment in sheet.segments],
                         [("visible", 0, 4500), ("left_out", 4500, 21600)])
        page = self.page(brew)
        self.assertIn("1:15 (8:15 PM) to Close at 6:00 (Sat 1:00 AM), 4 h 45 min: the recipe had finished and nothing "
                      "was recorded. The vessels cooled: Boil Kettle 205 → 100 °F.", words(page))
        self.assertNotIn('class="bx"', page)

    def test_the_whole_log_setting_leaves_nothing_out_and_spaces_its_ticks(self):
        sheet = self.sheet(self.quiet_brew(), quiet=False)
        self.assertEqual([segment.kind for segment in sheet.segments], ["visible"])
        self.assertEqual([hour for hour, _, _ in sheet.ticks()], [1, 2, 3, 4, 5, 6, 7])
        page = self.page(self.quiet_brew(), quiet=False)
        self.assertNotIn('class="brk"', page)
        self.assertNotIn("Left out", page)
        long = Brew()
        long.step("in", "MashIn", "MashInStep", 0, 3600)
        long.close(30 * 3600)
        self.assertEqual([hour for hour, _, _ in self.sheet(long, quiet=False).ticks()], [3, 6, 9, 12, 15, 18, 21, 24, 27])

    def test_lines_keep_each_columns_first_lowest_highest_and_last_rows_and_break_at_gaps(self):
        times, values = array("d", [0, .2, .4, .6, .8, 1.5]), array("d", [5, 1, 9, 3, 4, 7])
        self.assertEqual(Sheet.thin(times, values, 0, 6, 0, 1400), [(0, 5), (.2, 1), (.4, 9), (.8, 4), (1.5, 7)])
        brew = Brew()
        brew.close(1800)
        brew.probe("probe-mt", "Mash Tun", ramp(0, 600, 60, lambda t: 100) + ramp(1000, 1600, 60, lambda t: 100))
        page = self.page(brew)
        line = re.search(r'class="pv" d="([^"]+)"', page).group(1)
        self.assertEqual(line.count("M"), 2)
        self.assertEqual({point.split()[1] for point in re.split(r"[ML]", line) if point}, {"50.000"})
        self.assertIn('<rect class="gap" x="333.33" y="0" width="222.22" height="100"/>', page)


class ReadingTests(SheetTestCase):
    def brew(self):
        brew = Brew()
        brew.step("mash", "Mash", "MashStep", 0, 3600, Temp="150", Kettle="mt", Sensor="probe-mt")
        brew.step("boil", "Boil", "BoilStep", 3600, 7200, Temp="210", Kettle="bk", Sensor="probe-bk")
        brew.reading("volume", 20, 300, vessel="HLT", stage="strike_water")
        brew.reading("ph", 5.4, 1200)
        brew.brix(12.0, 1201, 1.048)
        brew.reading("volume", 9, 1204)
        brew.reading("ph", 5.3, 2400, stage="mash_end")
        brew.reading("volume", 14, 4000, vessel="Boil Kettle", stage="boil")
        brew.reading("ph", 5.2, 4300, vessel="Boil Kettle")
        brew.reading("volume", 12, 7500, vessel="Boil Kettle", stage="post_boil")
        brew.reading("ph", 5.1, 7800, vessel="Boil Kettle")
        brew.close(8400)
        brew.probe("probe-mt", "Mash Tun", ramp(0, 3600, 60, lambda t: 150))
        return brew

    def test_readings_saved_together_in_one_vessel_share_a_moment(self):
        reading = lambda t, vessel: SimpleNamespace(t=t, wall=t, vessel=vessel)
        moments = Sheet.moments([reading(0, "Mash Tun"), reading(1, "Mash Tun"), reading(1.5, "HLT"),
                                 reading(4, "Mash Tun")])
        self.assertEqual([[(item.t, item.vessel) for item in moment] for moment in moments],
                         [[(0, "Mash Tun"), (1, "Mash Tun")], [(1.5, "HLT")], [(4, "Mash Tun")]])

    def test_stages_go_in_their_tables_and_an_empty_stage_shows_where_nothing_was_recorded(self):
        page = self.page(self.brew())
        self.assertEqual(
            self.section(page, "Mash readings"),
            "Stage Since start Vessel temp Volume gal Gravity pH "
            "HLT water prep HLT 0:05 (7:05 PM) not logged 20.0 "
            "At step 1, Mash Mash Tun · no stage chosen 0:20 (7:20 PM) 150 °F 12.0 °Bx ≈1.048 5.40 0:20 (7:20 PM) "
            "150 °F 9.0 Early mash Nothing recorded End of mash Mash Tun 0:40 (7:40 PM) 150 °F 5.30 "
            "First runnings Nothing recorded Last runnings Nothing recorded")
        self.assertEqual(self.section(page, "Kettle boil"),
                         "Stage Since start Vessel temp Volume gal Gravity pH Before boil Nothing recorded "
                         "Boil Boil Kettle 1:06 (8:06 PM) not logged 14.0 At step 2, Boil Boil Kettle · no stage "
                         "chosen 1:11 (8:11 PM) not logged 5.20")
        self.assertEqual(self.section(page, "Knock out"),
                         "Stage Since start Vessel temp Volume gal Gravity pH "
                         "After boil Boil Kettle 2:05 (9:05 PM) not logged 12.0 Final volume / transfer Nothing "
                         "recorded No stage chosen Boil Kettle · no stage chosen 2:10 (9:10 PM) not logged 5.10")

    def test_cards_put_ph_stages_on_top_and_draw_an_empty_transfer_card(self):
        page = self.page(self.brew())
        self.assertEqual(self.cards(page, "Readings with pH"),
                         "At step 1, Mash 0:20 (7:20 PM) Mash Tun · no stage chosen pH 5.40 12.0 °Bx ≈1.048 9.0 gal "
                         "End of mash 0:40 (7:40 PM) Mash Tun pH 5.30 At step 2, Boil 1:11 (8:11 PM) Boil Kettle · no "
                         "stage chosen pH 5.20 No stage chosen 2:10 (9:10 PM) Boil Kettle · no stage chosen pH 5.10")
        self.assertEqual(self.cards(page, "Volumes and the transfer"),
                         "HLT water prep 0:05 (7:05 PM) HLT 20.0 gal Boil 1:06 (8:06 PM) Boil Kettle 14.0 gal After "
                         "boil 2:05 (9:05 PM) Boil Kettle 12.0 gal Final volume / transfer Into the fermenter Nothing "
                         "recorded No volume, gravity or pH was saved.")
        self.assertIn('<span class="dot hollow" style="left:100.000%"></span>', page)
        self.assertIn('<path class="none" d="M1000.0 0C', page)

    def test_the_approximate_mark_and_its_caption_say_only_what_is_true(self):
        cases = (
            (None, "needs_temperature", "≈ marks an SG worked out from refractometer Brix. It's rough: no wort correction "
                                        "factor was set, and the refractometer's temperature compensation wasn't "
                                        "confirmed.", "From 15.3 °Bx at After boil, 0:10 (7:10 PM). Rough: no wort "
                                                      "correction factor was set."),
            (1.04, "atc_confirmed", "≈ marks an SG worked out from refractometer Brix with your wort correction factor, "
                                    "1.04.", "From 15.3 °Bx at After boil, 0:10 (7:10 PM), with your wort correction "
                                             "factor, 1.04."),
            (None, "atc_confirmed", "≈ marks an SG worked out from refractometer Brix. It's rough: no wort correction "
                                    "factor was set.", "Rough: no wort correction factor was set."),
        )
        for factor, status, caption, source in cases:
            with self.subTest(factor=factor, status=status):
                brew = Brew()
                brew.brix(15.3, 600, 1.0624, factor, status, vessel="Boil Kettle", stage="post_boil")
                brew.close(1200)
                page = words(self.page(brew))
                self.assertIn(caption + " ", page + " ")
                self.assertIn(source, page)
                self.assertIn("Brewed ≈1.062", page)
                self.assertEqual("It's rough" in page, factor is None)
        brew = Brew()
        brew.reading("gravity", 1.05, 600, vessel="Boil Kettle", stage="post_boil")
        brew.close(1200)
        self.assertNotIn("≈", words(self.page(brew)))


class LostStartTests(SheetTestCase):
    def brew(self):
        brew = Brew()
        brew.close(3600)
        brew.probe("SensorMashQ7", "Mash Tun", ramp(1800, 3600, 60, lambda t: 150))
        brew.probe("SensorHotZ9", "HLT", ramp(2400, 3600, 60, lambda t: 168))
        return brew

    @staticmethod
    def boundaries(mash_kept, hot_kept, hot_files=True):
        def side(sensor, start_id, end_ids):
            return ({"sensor_id": sensor, "files": [{"name": f"sensor_{sensor}.log", "file_id": start_id}]},
                    {"sensor_id": sensor, "files": [{"name": f"sensor_{sensor}.log{suffix}", "file_id": file_id}
                                                    for suffix, file_id in end_ids]})
        mash = side("SensorMashQ7", "1:1", [(".1", "1:1"), ("", "1:2")] if mash_kept else [("", "1:2")])
        hot = side("SensorHotZ9", "1:5", ([(".1", "1:5"), ("", "1:6")] if hot_kept else [("", "1:6")])
                   if hot_files else [])
        return {"start": {"configured": True, "series": [mash[0], hot[0]]},
                "end": {"configured": True, "series": [mash[1], hot[1]]}}

    def test_the_lost_start_names_vessels_only_when_a_start_was_really_deleted(self):
        keep = ('To keep more next time, raise "Old log files kept" (SENSOR_LOG_BACKUP_COUNT) in CraftBeerPi\'s '
                "settings.")
        cases = (
            ((False, True), "Temperatures from the start of this brew are gone for Mash Tun: CraftBeerPi had already "
                            f"deleted its oldest log files. Its log starts at 0:30 (7:30 PM). {keep}"),
            ((False, False), "Temperatures from the start of this brew are gone: CraftBeerPi had already deleted its "
                             "oldest log files. The logs start at 0:30 (7:30 PM) for Mash Tun and 0:40 (7:40 PM) for "
                             f"HLT. {keep}"),
            ((True, True), None),
        )
        for kept, sentence in cases:
            with self.subTest(kept=kept):
                page = self.page(self.brew(), self.boundaries(*kept))
                if sentence:
                    self.assertIn(sentence, words(page))
                else:
                    self.assertNotIn("are gone", page)
                self.assertNotIn("SensorMashQ7", page)
                self.assertNotIn("SensorHotZ9", page)
        page = words(self.page(self.brew(), self.boundaries(True, True, hot_files=False)))
        self.assertIn("No temperatures were logged for HLT: CraftBeerPi had no log file for it.", page)
        self.assertNotIn("are gone", page)


class RecipeTests(SheetTestCase):
    def brew(self):
        brew = Brew()
        brew.recipe(("boil", "Boil", "BoilStep"), ("hop", "Whirlpool Hop", "NotificationStep"))
        brew.step("boil", "Boil", "BoilStep", 3600, 9000, Temp="210", Timer="60", Kettle="bk", Sensor="probe-bk",
                  Hop_1=60.0, Hop_1_text="1.00 oz Magnum", Hop_2=15.0, Hop_2_text="2.00 oz Cascade")
        brew.step("hop", "Whirlpool Hop", "NotificationStep", 9000, 9600, Kettle="bk",
                  Notification="Cool down to 170 F. Then add 1.00 oz Citra.")
        brew.add("addition", {"vessel": "HLT", "name": "Gypsum", "amount": 5, "unit": "g", "addition_type": "water",
                              "measurement_stage": "strike_water"}, 300)
        brew.reading("volume", 21.5, 3500, vessel="Boil Kettle", vessel_id="bk", stage="last_runnings")
        brew.add("addition", {"vessel": "Boil Kettle", "vessel_id": "bk", "name": "Magnum", "amount": 1.0, "unit": "oz",
                              "quantity_input": "1.00 oz", "addition_type": "hops", "recipe_hop_key": "boil:Hop_1_text",
                              "recipe_link_id": str(uuid4())}, 4860)
        brew.add("addition", {"vessel": "Boil Kettle", "name": "CASCADE", "amount": 2, "unit": "oz",
                              "addition_type": "hops"}, 7560)
        brew.add("addition", {"vessel": "Boil Kettle", "name": "Irish moss", "amount": 1, "unit": "tsp",
                              "addition_type": "fining"}, 7600)
        brew.close(10800)
        brew.probe("probe-bk", "Boil Kettle", ramp(3600, 4740, 60, lambda t: 190 + (t - 3600) / 60)
                   + ramp(4800, 9600, 60, lambda t: 211))
        return brew

    def test_additions_are_due_from_when_the_kettle_reached_the_boil_and_tick_by_slot_or_name(self):
        page = self.section(self.page(self.brew(), recipe=beer_xml()), "Boil schedule")
        self.assertEqual(page, (
            "Done or recorded ✓ Since start Step or addition Recipe What happened "
            "✓ 1:00 (8:00 PM) 1 Boil Boil Kettle Boil, 210 °F · 60 min Took 1 h 30 min. Reached 210 °F after 20 min, "
            "at 1:20 (8:20 PM); 211.0–211.0 °F for 1 h 10 min, to 2:30 (9:30 PM). "
            "✓ 1:20 (8:20 PM) Magnum pellet 1.00 oz · 12.0 % AA 60 min left in the boil Added 1.00 oz at 1:21 (8:21 PM) "
            "✓ 2:05 (9:05 PM) Cascade pellet 2.00 oz · 5.5 % AA 15 min left in the boil Added 2 oz at 2:06 (9:06 PM) "
            "2:05 (9:05 PM) Whirlfloc Tablet 1 tablet 15 min left in the boil Not recorded "
            "✓ 2:06 (9:06 PM) Irish moss Not in the recipe Added 1 tsp at 2:06 (9:06 PM) "
            "✓ 2:30 (9:30 PM) 2 Whirlpool Hop Boil Kettle Cool to 170 °F, then add 1.00 oz Citra Took 10 min. "
            "CraftBeerPi only showed a message; it doesn't hold a temperature. Boil Kettle 211 → 211 °F while it ran: "
            "still above 170 °F when the step ended, at 2:40 (9:40 PM). "
            "2:30 (9:30 PM) Citra pellet 1.00 oz · 13.0 % AA In step 2, Whirlpool Hop Not recorded "
            "Recipe finished at 2:40 (9:40 PM). Bitterness planned: 40 IBU (Tinseth). Addition times count down from "
            "when the kettle reached its boil temperature."))

    def test_targets_come_from_the_kept_copy_or_a_current_file_for_the_same_recipe(self):
        cases = (
            ("snapshot", beer_xml(), "BrewScribe kept a copy of it for this brew."),
            ("current", beer_xml(), "BrewScribe kept no copy for this brew, so this is the file CraftBeerPi "
                                    "has now; its recipe has the same name."),
        )
        for origin, recipe, source in cases:
            with self.subTest(origin=origin):
                page = words(self.page(self.brew(), recipe=recipe, origin=origin))
                self.assertIn("Volume before the boil Planned 23.0 gal Brewed 21.5 gal 1.5 gal under", page)
                # The file's mash pH, 5.40, is BeerSmith's mash profile's, and the brew's recipe has no target
                self.assertIn("Mash pH Planned No target Brewed Not recorded", page)
                self.assertIn("Recipe file beer.xml, the last BeerXML file uploaded to CraftBeerPi (dated 1 Nov 2026). "
                              f"{source} Equipment Kit 20 gallon (Test).", page)
                self.assertIn("Recipe Test Recipe All grain Style Not named in the recipe Yeast Not in the recipe file "
                              "Equipment Kit 20 gallon (Test) Targets", page)
                self.assertIn("Mash liquor strike water Planned 163 °F, for a 150 °F mash 4.0 gal 16.00 qt in the "
                              "recipe · 1.60 qt/lb", page)
                self.assertIn("Sparge liquor Planned 168 °F 2.5 gal 10.00 qt in the recipe's Sparge step; the file gives "
                              "no other sparge volume", page)
                self.assertIn("Water treatment: none planned in the recipe, recorded, 5 g Gypsum at HLT water prep, "
                              "0:05 (7:05 PM).", page)
                self.assertIn("Total 10 lb (4.54 kg), from the recipe.", page)
                self.assertIn("Date Fri 30 Oct 2026 Brewer Example Brewer Log open", page)

    def test_the_planned_water_treatment_is_the_water_salts_and_acids(self):
        # BeerSmith's water agents, and an acid filed under another type; not acid malt, rice hulls or a fining
        miscs = "".join(
            f"<MISC><NAME>{name}</NAME><TYPE>{kind}</TYPE><USE>{use}</USE>"
            f"<DISPLAY_AMOUNT>{amount}</DISPLAY_AMOUNT></MISC>"
            for name, kind, use, amount in (
                ("Gypsum (Calcium Sulfate)", "Water Agent", "Mash", "5.00 g"),
                ("Citric Acid", "Other", "Sparge", "2.00 g"),
                ("Acid Malt", "Other", "Mash", "4.00 oz"),
                ("Rice Hulls", "Other", "Mash", "8.00 oz")))
        recipe = beer_xml().replace(b"</MISCS>", miscs.encode("iso-8859-1") + b"</MISCS>", 1)
        page = words(self.page(self.brew(), recipe=recipe))
        water = page[page.index("Water treatment:"):]
        self.assertTrue(water.startswith("Water treatment: planned in the recipe, 5.00 g Gypsum (Calcium Sulfate) "
                                         "and 2.00 g Citric Acid, recorded, 5 g Gypsum at HLT water prep"), water)

    def test_without_a_matching_recipe_file_every_planned_value_says_so(self):
        for recipe, why in (
            (beer_xml(name="Another Recipe"), "beer.xml, the last BeerXML file uploaded to CraftBeerPi, is now for "
                                              "another recipe."),
            (beer_xml()[:300], "beer.xml, the last BeerXML file uploaded to CraftBeerPi, is now unreadable."),
            (beer_xml().replace(b"<RECIPES>", b'<!DOCTYPE r [<!ENTITY a "x">]><RECIPES>'), "now unreadable."),
            (beer_xml(extra="<!--" + "x" * (2 * 1024 * 1024) + "-->"), "now unreadable."),
        ):
            with self.subTest(why=why, size=len(recipe)):
                page = self.page(self.brew(), recipe=recipe, origin="current")
                text = words(page)
                self.assertIn(why, text)
                targets = self.section(page, "Targets")
                self.assertEqual(targets.count("Planned Not in the recipe file"), 8)
                # The mash pH target never comes from the file
                self.assertIn("Mash pH Planned No target", targets)
                self.assertIn("Brewed 21.5 gal", targets)
                self.assertIn("Malt or adjunct Colour Not in the recipe file", text)
                self.assertIn("Planned additions: not in the recipe file", text)
                self.assertIn("Recipe Test Recipe", text)

    def test_odd_numbers_and_placeholders_in_the_file_never_stand_in_for_a_value(self):
        page = words(self.page(self.brew(), recipe=beer_xml(style="Amber Ale", boil_size="lots")))
        self.assertIn("Volume before the boil Planned Not in the recipe file Brewed 21.5 gal", page)
        self.assertIn("Style Amber Ale", page)
        self.assertIn("Volume into the fermenter Planned 20.0 gal", page)

    def test_the_planned_mash_ph_is_the_target_of_the_recipe_the_brew_followed_never_the_files(self):
        def recipe(target, name=RECIPE):
            return {"name": name, "steps": [], **({"reference_values": {"mash_ph_target": target}} if target else {})}

        def cell(file_ph, *events):
            """The sheet's Mash pH cell after "Planned", with the recipe file's MASH/PH (None for none, False for no
            file at all) and the recipe entries CraftBeerPi and BrewScribe's page made during the brew, in order: each
            (event, target), or (event, target, recipe name) for another recipe."""
            brew = Brew()
            for seconds, (event, target, *name) in enumerate(events, 1):
                brew.add("step", {"event": event, "recipe": None if target is False else recipe(target, *name)},
                         seconds, "server")
            brew.reading("ph", 5.42, 600, stage="mash_start")
            brew.close(3600)
            mash = b"" if file_ph is None else f"<PH>{file_ph}</PH>".encode()
            xml = None if file_ph is False else beer_xml().replace(b"<PH>5.40</PH>", mash)
            return re.search(r"Mash pH Planned (.+?) Mash efficiency", words(self.page(brew, recipe=xml))).group(1)

        followed, removed, observed = "recipe_link_confirmed", "recipe_link_removed", "recipe_observed"
        cases = (
            ("CraftBeerPi's, whatever the file says", "5.40", "5.2", (followed, 5.4)),
            ("CraftBeerPi's, without one in the file", "5.40", None, (followed, 5.4)),
            ("CraftBeerPi's, with no file", "5.40", False, (followed, 5.4)),
            ("the followed recipe's, not another loaded later", "5.40", None, (followed, 5.4),
             (observed, 5.6, "Another recipe")),
            ("the followed recipe's as CraftBeerPi last had it, when only its settings changed", "5.30", None,
             (followed, 5.4), (observed, 5.3), (observed, 5.6, "Another recipe")),
            ("the recipe CraftBeerPi had last, once the brew stopped following one", "5.60", None, (observed, 5.6),
             (followed, 5.4), (removed, False)),
            ("none, though the file has its mash profile's 5.40", "No target", "5.40", (followed, None)),
            ("none, with no file", "No target", False, (followed, None)),
        )
        for case, shown, file_ph, *events in cases:
            with self.subTest(case=case):
                self.assertTrue(cell(file_ph, *events).startswith(f"{shown} Brewed 5.42 "))
        # A reading is set against a target, and against nothing without one
        self.assertTrue(cell("5.2", (followed, 5.4)).startswith("5.40 Brewed 5.42 0.02 over "))
        self.assertEqual(cell("5.40", (followed, None)), "No target Brewed 5.42 Early mash 0:10 (7:10 PM); 1 reading.")


class SpargeWaterTests(SheetTestCase):
    """Sparge water is what went from the HLT into the mash tun: the Liquor box shows it as the sparge liquor brewed, and
    nothing takes it for what a vessel held."""
    PLANNED = ("Sparge liquor Planned 168 °F 2.5 gal 10.00 qt in the recipe's Sparge step; the file gives no other "
               "sparge volume Brewed Not logged")

    @staticmethod
    def brew(*sparge, mashed_in=None, then=None):
        """A brew whose HLT was filled at HLT water prep, with Sparge water readings (seconds, data) in the HLT, or in
        mashed_in, the (name, ID) of a single vessel that mashed as well. then(brew, readings) adds more before the
        log closes."""
        brew = Brew()
        brew.recipe(("in", "MashIn", "MashInStep"), ("boil", "Boil", "BoilStep"))
        vessel, vessel_id = mashed_in or ("HLT", "hlt")
        brew.step("in", "MashIn", "MashInStep", 0, 600, Kettle=vessel_id if mashed_in else "mt")
        brew.reading("volume", 15, 300, vessel="HLT", vessel_id="hlt", stage="strike_water")
        readings = [brew.reading("volume", data["value"], seconds, vessel=vessel, vessel_id=vessel_id,
                                 stage="sparge_water", **{key: value for key, value in data.items() if key != "value"})
                    for seconds, data in sparge]
        if then:
            then(brew, readings)
        brew.close(7200)
        return brew

    def liquor(self, brew):
        return self.section(self.page(brew, recipe=beer_xml()), "Liquor")

    def test_the_sparge_liquor_brewed_is_the_latest_sparge_water_that_stands(self):
        levels = (3600, {"value": 5.4, "level_before": 10, "level_after": 4.6})
        cases = (
            ("none", (), "Not recorded"),
            ("from the levels", (levels,), "5.4 gal HLT 10.0 → 4.6 gal, 1:00 (8:00 PM)"),
            ("typed", ((3900, {"value": 5.5}),), "5.5 gal 1:05 (8:05 PM)"),
            # The latest, with its numbers as saved, never rounded, so they add up.
            ("several", (levels, (3900, {"value": 5.65, "level_before": 10.25, "level_after": 4.6})),
             "5.65 gal HLT 10.25 → 4.60 gal, 1:05 (8:05 PM)"),
        )
        for case, sparge, brewed in cases:
            with self.subTest(case=case):
                self.assertIn(f"{self.PLANNED} {brewed} HLT filled with 15.0 gal at HLT water prep, 0:05 (7:05 PM)",
                              self.liquor(self.brew(*sparge)))

        def correct(brew, readings):
            brew.add("volume", {**readings[-1]["data"], "value": 5.2, "replaces": readings[-1]["entry_id"]}, 3900)

        def withdraw(brew, readings):
            correct(brew, readings)
            brew.add("withdrawal", {"withdraws": [brew.entries[-1]["entry_id"]]}, 4000)

        # A correction stands in place of the reading it replaces; once it's withdrawn too, the earlier one stands.
        typed = (3900, {"value": 5.0})
        self.assertIn(f"{self.PLANNED} 5.2 gal 1:05 (8:05 PM) HLT filled", self.liquor(self.brew(levels, typed, then=correct)))
        self.assertIn(f"{self.PLANNED} 5.4 gal HLT 10.0 → 4.6 gal, 1:00 (8:00 PM) HLT filled",
                      self.liquor(self.brew(levels, typed, then=withdraw)))

    def test_the_hlts_fill_is_the_latest_hlt_water_prep_volume_that_stands(self):
        def again(brew, readings):
            brew.reading("volume", 20, 420, vessel="HLT", vessel_id="hlt", stage="strike_water")

        def withdrawn(brew, readings):
            gone = brew.reading("volume", 20, 420, vessel="HLT", vessel_id="hlt", stage="strike_water")
            brew.add("withdrawal", {"withdraws": [gone["entry_id"]]}, 480)

        # A new reading is kept as the latest, as Brew Day says; once it's withdrawn, the one before it stands again.
        self.assertIn("HLT filled with 20.0 gal at HLT water prep, 0:07 (7:07 PM)", self.liquor(self.brew(then=again)))
        self.assertIn("HLT filled with 15.0 gal at HLT water prep, 0:05 (7:05 PM)",
                      self.liquor(self.brew(then=withdrawn)))

    def test_the_mash_liquor_never_takes_the_sparge_water_for_the_strike(self):
        brew = self.brew((3900, {"value": 5.4, "level_before": 10, "level_after": 4.6}), mashed_in=("Kettle", "k"))
        text = self.liquor(brew)
        self.assertIn("Mash liquor strike water Planned 163 °F, for a 150 °F mash 4.0 gal 16.00 qt in the recipe · "
                      "1.60 qt/lb Brewed Not logged Not recorded Sparge liquor", text)
        self.assertIn("Brewed Not logged 5.4 gal Kettle 10.0 → 4.6 gal, 1:05 (8:05 PM)", text)

    def test_the_readings_table_shows_sparge_water_only_once_a_brew_has_one(self):
        # Brews logged before Sparge water was a stage couldn't have one, so an empty row would only add noise to them.
        without = self.section(self.page(self.brew(), recipe=beer_xml()), "Mash readings")
        self.assertNotIn("Sparge water", without)
        self.assertIn("End of mash Nothing recorded First runnings", without)
        with_one = self.section(self.page(self.brew((3900, {"value": 5.4, "level_before": 10, "level_after": 4.6})),
                                          recipe=beer_xml()), "Mash readings")
        self.assertIn("Sparge water HLT 1:05 (8:05 PM)", with_one)

    def test_the_entry_log_gives_the_hlts_levels_with_the_sparge_water(self):
        brew = self.brew((3900, {"value": 5.4, "level_before": 10, "level_after": 4.6}), (4200, {"value": 5.5}))
        log = words(self.page(brew, recipe=beer_xml()).split('<details class="entries">')[1])
        self.assertIn("5.4 gal (10.0 → 4.6) · HLT · Sparge water", log)
        self.assertIn("5.5 gal · HLT · Sparge water", log)


class EscapingTests(SheetTestCase):
    def test_every_value_from_the_brew_or_the_recipe_file_is_escaped(self):
        hostile = {
            "day": "<script>alert(1)</script>", "recipe": "Ale <img src=x onerror=alert(2)>",
            "step": "<svg onload=alert(3)>Mash", "note": "</span><script>alert(4)</script>",
            "vessel": '"><img src=y onerror=alert(5)>', "hop": "<b onclick=alert(6)>Hop</b>",
        }
        brew = Brew(name=hostile["day"])
        brew.add("step", {"event": "recipe_observed", "recipe": {"name": hostile["recipe"], "steps": []}}, 0, "server")
        brew.step("mash", hostile["step"], "MashStep", 0, 1800, Temp="150", Sensor="probe")
        brew.add("note", {"text": hostile["note"], "measurement_stage": "mash_start"}, 600)
        brew.reading("volume", 10, 700, vessel=hostile["vessel"], stage="strike_water")
        brew.close(2400)
        brew.probe("probe", hostile["vessel"], ramp(0, 1800, 60, lambda t: 150))
        recipe = beer_xml(name=html.escape(hostile["recipe"]), hop=html.escape(hostile["hop"]))
        page = self.page(brew, recipe=recipe)
        markup = Markup(page)
        self.assertNotIn("script", markup.tags)
        self.assertNotIn("img", markup.tags)
        self.assertFalse([name for name, _ in markup.attributes if name.startswith("on")])
        for value in hostile.values():
            self.assertIn(html.escape(value, quote=True), page)
        self.assertIn(f"<title>{html.escape(hostile['day'])} · brew log · BrewScribe</title>", page)
        self.assertIn(hostile["hop"], words(page))


class MissingDataTests(SheetTestCase):
    def test_a_brew_with_nothing_recorded_still_makes_a_whole_sheet(self):
        brew = Brew()
        brew.close(600)
        page = self.page(brew)
        text = words(page)
        for phrase in ("No notes were saved for this brew.", "No recipe steps were recorded for this brew.",
                       "None: no temperature logs were chosen for this brew.",
                       "None: this brew didn't follow a CraftBeerPi recipe.", "Recipe No recipe",
                       "Final volume / transfer Into the fermenter Nothing recorded", "Length 10 min",
                       "Corrections None.", "Entry log: all 2 entries in the order they were saved"):
            self.assertIn(phrase, text)
        self.assertEqual(Markup(page).tags.count("h1"), 1)
        self.assertIn("Brew day", words(render_report({}, timezone.utc)))

    def test_odd_and_older_entries_never_stop_the_sheet(self):
        brew = Brew()
        brew.step("in", "MashIn", "MashInStep", 0, None, Temp="65", Kettle="mt", Sensor="probe-mt")
        brew.add("ph", None, 30)
        brew.add("volume", {"vessel": "Mash Tun", "value": "lots", "unit": "us_gal"}, 40)
        brew.add("note", {"text": "  "}, 50)
        brew.add("mystery", {"value": 3}, 60)
        broken = brew.add("ph", {"vessel": "Mash Tun", "value": 5.3}, 70)
        broken["occurred_at"] = "not a time"
        brew.reading("ph", 5.4, 80, stage="mash")
        brew.reading("gravity", 12.5, 90, scale="plato")
        brew.reading("volume", 30, 95, unit="l", stage="mash_start")
        brew.reading("ph", 5.5, -600, stage="mash_start")
        brew.close(120)
        brew.probe("probe-mt", "Mash Tun", ramp(0, 120, 10, lambda t: 64.5 + t / 100) + [(60, float("nan"))], unit="c")
        brew.probe("probe-unit", "", ramp(0, 120, 10, lambda t: 20), unit="unknown")
        page = self.page(brew, recipe=beer_xml())
        text = words(page)
        self.assertIn("During mash", text)
        self.assertIn("12.5 °P", text)
        self.assertIn("30.0 L", text)
        self.assertIn("Still running at Close, after 2 min.", text)
        # One log in °C and one in an unknown unit: the key gives no unit rather than a wrong one.
        self.assertIn('<span class="k sv">Recipe target</span>', page)
        self.assertIn("Probe 2", text)
        self.assertNotIn("probe-unit", page)
        # A drawn number that isn't one, in a path, a position or a size. The lookbehind skips attribute names that
        # only end in one of these: id ends in d, and "h-fermentationandpackaging" holds "nan".
        self.assertNotRegex(page, r'(?<![\w-])(?:d|x|width|left|top)="?[^"]*(?:nan|inf)')

    def test_a_celsius_log_uses_degrees_celsius_and_converts_the_tolerances(self):
        brew = Brew()
        brew.step("rest", "Rest", "MashStep", 0, 3600, Temp="65", Timer="40", Kettle="mt", Sensor="probe-mt")
        brew.close(3600)
        # 66.6 °C is 1.6 °C (2.9 °F) from the target: outside the 2 °F band, so the hold ends there.
        brew.probe("probe-mt", "Mash Tun", ramp(0, 1800, 60, lambda t: 64 if t // 60 % 2 else 66)
                   + ramp(1860, 3600, 60, lambda t: 66.6), unit="c")
        page = self.page(brew)
        text = words(page)
        self.assertIn("Recipe target, °C", page)
        self.assertIn("h:mm since the start at 7:00 PM · °C", text)
        self.assertIn("65 °C · 40 min Took 1 h 00 min. Reached 65 °C after 1 min; held 64.0–66.0 °C for 30 min, then "
                      "rose to 67 °C by the end of the step.", text)


class PrintTests(SheetTestCase):
    """A line added on screen must never add a printed page, so lines that are no use on paper show on screen only,
    and the version is About this record's heading aside rather than a line of its own."""

    def brew(self):
        brew = Brew()
        brew.reading("ph", 5.4, 600, stage="mash_start")
        brew.close(3600)
        return brew

    def test_abouts_download_line_shows_on_screen_only(self):
        # It describes the ZIP, which is no use on paper, like the entry log.
        page = self.page(self.brew())
        about = page[page.index('aria-labelledby="h-aboutthisrecord"'):]
        rows = re.findall(r'<div(?: class="([^"]*)")?><dt>([^<]+)</dt>', about)
        self.assertEqual(rows[-1], ("screen-only", "Download"))
        self.assertEqual([label for cls, label in rows if cls], ["Download"])
        self.assertIn("Download The ZIP holds summary.json, events.csv, temperatures.csv", words(page))

    def test_the_version_is_in_about_this_records_heading_and_there_is_no_footer_line(self):
        page = self.page(self.brew())
        self.assertIn('<h2 id="h-aboutthisrecord"><span>About this record</span><span class="aside">BrewScribe test'
                      '</span></h2>', page)
        # About this record, with its entry log, then the printed plan with room to write end the sheet: no line
        # follows them.
        self.assertIn('</details></section><section class="box ferm-sheet print-only"', page)
        self.assertTrue(page.endswith("</td></tr></tbody></table></section>\n</main>\n</body></html>\n"), page[-300:])
        self.assertNotIn("<footer", page)
        # The plain page drawn when a sheet can't be names the BrewScribe that tried, in its own sentence.
        plain = render_plain_report({"brewscribe_version": "9.8.7", "day": {"name": "Plain", "day_id": DAY}})
        self.assertIn("This log sheet couldn't be drawn by BrewScribe 9.8.7.", words(plain))
        self.assertNotIn("<footer", plain)


class TabIconTests(SheetTestCase):
    def test_the_tab_icon_is_the_packaged_svg_inside_the_page_and_its_policy_allows_it(self):
        brew = Brew()
        brew.close(600)
        page = self.page(brew)
        policy = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', page)
        icon = re.search(r'<link rel="icon" href="data:image/svg\+xml,([^"]*)">', page)
        self.assertIn("img-src data:", [directive.strip() for directive in policy.group(1).split(";")])
        # A policy in the page governs only what comes after it.
        self.assertLess(policy.end(), icon.start())
        svg = files("cbpi4_BrewScribe").joinpath("web").joinpath("icon.svg").read_text(encoding="utf-8")
        self.assertEqual(unquote(icon.group(1)), svg)


class ReportDownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = BrewDayStore(self.root / "test.sqlite3", clock=lambda: datetime(2026, 10, 30, 22, tzinfo=timezone.utc))

    def test_json_csv_and_clock_provenance_preserve_full_original_precision(self):
        manager = SummaryManager(self.store, self.root / "archives")
        day = manager.start_day(name="Precision batch")
        original_data = {
            "vessel": "Mash tun", "vessel_id": "opaque-vessel-id", "value": 5.234567890123,
            "temperature": 21.123456789, "temperature_unit": "c", "measurement_stage": "mash_start",
        }
        self.store.append(day.day_id, [Entry(str(uuid4()), "ph", "2026-10-30T21:59:00Z", "phone", original_data)])
        manager.finish_day(day.day_id, "manual")
        before = self.store.snapshot(day.day_id, include_clock_observations=True)
        download = manager.download(day.day_id, "America/Los_Angeles", "12-hour")
        with zipfile.ZipFile(download.path) as bundle:
            summary = json.loads(bundle.read("summary.json"))
            rows = list(csv.DictReader(io.StringIO(bundle.read("events.csv").decode("utf-8"))))
            clocks = json.loads(bundle.read("clock-observations.json"))
            report = bundle.read("summary.html").decode("utf-8")
        self.assertEqual(summary["entries"], [asdict(entry) for entry in before["entries"]])
        self.assertEqual(summary["day"], asdict(before["day"]))
        self.assertEqual(clocks, before["clock_observations"])
        ph = next(row for row in rows if row["kind"] == "ph")
        self.assertEqual(json.loads(ph["data_json"]), original_data)
        self.assertEqual(ph["raw_occurred_at"], before["entries"][1].occurred_at)
        self.assertEqual(ph["raw_received_at"], before["entries"][1].received_at)
        text = words(report)
        for phrase in ("Brew log started", "Brew log closed", "pH 5.23 · Mash tun · Early mash", "Log open 3:00 PM"):
            self.assertIn(phrase, text)
        self.assertNotIn("5.234567890123", report)
        self.assertNotIn("opaque-vessel-id", report)

    def test_linked_manual_receipt_addresses_a_pending_recipe_checkpoint_without_dismissing_it(self):
        manager = SummaryManager(self.store, self.root / "archives")
        day = manager.start_day(name="Recipe receipts")
        self.store.observe_recipe({
            "name": "Stout recipe", "steps": [
                {"id": "mash-step", "name": "Mash rest", "type": "MashStep", "status": "A", "props": {}},
            ],
        })
        prompt = self.store.recipe_prompts(day.day_id)[0]
        entry_id = str(uuid4())
        self.store.append(day.day_id, [Entry(entry_id, "ph", "2026-10-30T21:59:00Z", "phone", {
            "vessel": "Mash tun", "value": 5.2, "recipe_prompt_id": prompt["prompt_id"],
        })])
        manager.finish_day(day.day_id, "manual")
        with zipfile.ZipFile(manager.download(day.day_id).path) as bundle:
            summary = json.loads(bundle.read("summary.json"))
        saved = summary["recipe_prompts"][0]
        self.assertEqual(saved["status"], "pending")
        self.assertEqual(saved["recorded_entries"], [entry_id])
        self.assertFalse(any("unconfirmed" in warning for warning in summary["warnings"]))

    def test_a_withdrawn_reading_no_longer_answers_its_checkpoint_but_a_correction_does(self):
        day = SummaryManager(self.store, self.root / "archives").start_day(name="Taken back")
        self.store.observe_recipe({"name": "Stout recipe", "steps": [
            {"id": "mash-step", "name": "Mash rest", "type": "MashStep", "status": "A", "props": {}},
        ]})
        prompt_id = self.store.recipe_prompts(day.day_id)[0]["prompt_id"]
        reading = lambda value, **extra: Entry(str(uuid4()), "ph", "2026-10-30T21:59:00Z", "phone", {
            "vessel": "Mash tun", "value": value, "recipe_prompt_id": prompt_id, **extra,
        })
        first = reading(5.42)
        self.store.append(day.day_id, [first])
        fixed = reading(5.24, replaces=first.entry_id)
        self.store.append(day.day_id, [fixed])
        self.assertEqual(self.store.recipe_prompts(day.day_id)[0]["recorded_entries"], [fixed.entry_id])
        self.store.append(day.day_id, [Entry(str(uuid4()), "withdrawal", "2026-10-30T22:00:00Z", "phone", {
            "withdraws": [fixed.entry_id],
        })])
        self.assertEqual(self.store.recipe_prompts(day.day_id)[0]["recorded_entries"], [])

    def close_with_log(self, text, sensor_id="BK", label="Kettle"):
        logs = self.root / "logs"
        logs.mkdir(exist_ok=True)
        (logs / f"sensor_{sensor_id}.log").write_text("before start,140\n", encoding="utf-8")
        manager = SummaryManager(self.store, self.root / "archives",
                                 TemperatureLogs(logs, [{"sensor_id": sensor_id, "label": label, "unit": "f"}]))
        day = manager.start_day(day_id=str(uuid4()), started_at="2026-10-30T21:00:00Z", name="Logged brew")
        with (logs / f"sensor_{sensor_id}.log").open("a", encoding="utf-8") as output:
            output.write(text)
        manager.finish_day(day.day_id, "manual")
        return manager, day.day_id, logs

    def test_a_late_upload_redownloads_with_the_original_temperatures_and_graph(self):
        stamp = lambda minutes: log_time(-BASE_SECONDS + datetime(2026, 10, 30, 21, minutes, tzinfo=timezone.utc).timestamp())
        manager, day_id, logs = self.close_with_log(f"{stamp(1)},150\n{stamp(2)},151\n")
        first = manager.download(day_id)
        with zipfile.ZipFile(first.path) as bundle:
            before = {name: bundle.read(name) for name in bundle.namelist()}
        (logs / "sensor_BK.log").write_text("rewritten,999\n", encoding="utf-8")
        self.store.append(day_id, [Entry(str(uuid4()), "note", "2026-10-30T21:05:00Z", "phone", {"text": "Late note"})])
        restarted = SummaryManager(BrewDayStore(self.store.path), self.root / "archives")
        with patch.object(TemperatureLogs, "copy_interval", side_effect=AssertionError("Must not recopy")):
            later = restarted.download(day_id)
        with zipfile.ZipFile(later.path) as bundle:
            after = {name: bundle.read(name) for name in bundle.namelist()}
        self.assertNotEqual(first.path, later.path)
        self.assertEqual(before["temperatures.csv"], after["temperatures.csv"])
        graph = lambda files: re.search(rb'<div class="vessel">.*?</div></div></div></div>', files["summary.html"], re.S).group(0)
        self.assertEqual(graph(before), graph(after))
        self.assertIn(b"Late note", after["summary.html"])
        self.assertNotIn(b"999", after["temperatures.csv"])

    def test_a_spreadsheet_safe_sensor_id_still_finds_its_rows_and_never_shows(self):
        stamp = log_time(-BASE_SECONDS + datetime(2026, 10, 30, 21, 1, tzinfo=timezone.utc).timestamp())
        manager, day_id, _ = self.close_with_log(f"{stamp},152\n", sensor_id="-BK", label="-Kettle")
        with zipfile.ZipFile(manager.download(day_id).path) as bundle:
            page = bundle.read("summary.html").decode()
            rows = list(csv.DictReader(io.StringIO(bundle.read("temperatures.csv").decode())))
        self.assertEqual(rows[0]["sensor_id"], "'-BK")
        self.assertIn("between 152 and 152 °F", page)
        self.assertIn("-Kettle temperature", page)
        self.assertNotIn("-BK", page)

    def test_a_broken_temperature_archive_still_downloads_and_a_read_failure_does_not(self):
        manager, day_id, _ = self.close_with_log("not a time,150\n")
        manager.prepare(day_id)
        folder = self.root / "archives" / day_id
        manifest = json.loads((folder / "temperatures.json").read_text(encoding="utf-8"))
        for broken in (b"wrong,header\n", b"sensor_id,label\n\"unclosed"):
            with self.subTest(broken=broken):
                (folder / "temperatures.csv").write_bytes(broken)
                manifest["sha256"] = __import__("hashlib").sha256(broken).hexdigest()
                (folder / "temperatures.json").write_text(json.dumps(manifest), encoding="utf-8")
                for old in folder.glob("*.zip"):
                    old.unlink()
                with zipfile.ZipFile(manager.download(day_id).path) as bundle:
                    self.assertEqual(bundle.read("temperatures.csv"), broken)
                    self.assertIn(b"Timeline and temperatures", bundle.read("summary.html"))
        for old in folder.glob("*.zip"):
            old.unlink()
        with patch("cbpi4_BrewScribe.summary.render_report", side_effect=OSError("read failure")):
            with self.assertRaisesRegex(OSError, "read failure"):
                manager.download(day_id)
        self.assertFalse(list(folder.glob("*.zip")))

    def test_a_sheet_that_cannot_be_drawn_gives_a_plain_page_and_is_tried_again_next_time(self):
        manager = SummaryManager(self.store, self.root / "archives")
        day = manager.start_day(name="Plain")
        manager.finish_day(day.day_id, "manual")
        with patch("cbpi4_BrewScribe.summary.render_report", side_effect=ValueError("unexpected")), \
                self.assertLogs("cbpi4_BrewScribe.summary", level="ERROR"):
            plain = manager.download(day.day_id)
        with zipfile.ZipFile(plain.path) as bundle:
            self.assertIn(b"couldn't be drawn", bundle.read("summary.html"))
            self.assertEqual(set(bundle.namelist()), {
                "summary.html", "summary.json", "events.csv", "temperatures.csv", "clock-observations.json",
            })
        drawn = manager.download(day.day_id)
        self.assertNotEqual(plain.path, drawn.path)
        with zipfile.ZipFile(drawn.path) as bundle:
            self.assertIn(b"About this record", bundle.read("summary.html"))


class DisplayZoneTests(unittest.TestCase):
    def test_local_display_handles_the_repeated_hour_at_dst_boundary(self):
        zone = display_zone("America/Los_Angeles")
        self.assertEqual(display_timestamp("2026-11-01T08:30:00Z", zone), "2026-11-01 01:30:00 PDT (UTC-07:00)")
        self.assertEqual(display_timestamp("2026-11-01T09:30:00Z", zone), "2026-11-01 01:30:00 PST (UTC-08:00)")
        self.assertEqual(display_timestamp("2026-03-08T10:30:00Z", zone), "2026-03-08 03:30:00 PDT (UTC-07:00)")
        self.assertEqual(display_timestamp("2026-10-30T15:00:00Z", display_zone("Asia/Kolkata")),
                         "2026-10-30 20:30:00 IST (UTC+05:30)")

    def test_an_exact_stamps_clock_follows_the_clock_setting_and_the_rest_stays(self):
        zone = display_zone("America/Los_Angeles")
        for setting, afternoon, repeated in (
            ("12-hour", "2026-11-22 2:41:07 PM PST (UTC-08:00)", "2026-11-01 1:30:00 AM PDT (UTC-07:00)"),
            ("24-hour", "2026-11-22 14:41:07 PST (UTC-08:00)", "2026-11-01 01:30:00 PDT (UTC-07:00)"),
        ):
            with self.subTest(setting=setting):
                self.assertEqual(display_timestamp("2026-11-22T22:41:07Z", zone, setting), afternoon)
                self.assertEqual(display_timestamp("2026-11-01T08:30:00Z", zone, setting), repeated)
        self.assertEqual(display_timestamp("2026-10-30T15:00:00Z", display_zone("Asia/Kolkata"), "12-hour"),
                         "2026-10-30 8:30:00 PM IST (UTC+05:30)")
        self.assertEqual(display_timestamp("2026-11-22T00:00:00Z", timezone.utc, "12-hour"),
                         "2026-11-22 12:00:00 AM UTC (UTC+00:00)")
        self.assertEqual(display_timestamp(None, zone, "12-hour"), "Not recorded")

    def test_missing_timezone_database_is_a_clear_failure_not_local_fallback(self):
        with patch("cbpi4_BrewScribe.report.ZoneInfo", side_effect=ZoneInfoNotFoundError("missing")):
            with self.assertRaisesRegex(RuntimeError, "tzdata dependency"):
                display_zone("America/Los_Angeles")
            self.assertEqual(display_zone("UTC"), timezone.utc)
        for failure in (OSError("cannot read"), ValueError("Invalid TZif data")):
            with patch("cbpi4_BrewScribe.report.ZoneInfo", side_effect=failure):
                with self.assertRaisesRegex(RuntimeError, "could not be read"):
                    display_zone("America/Los_Angeles")


if __name__ == "__main__":
    unittest.main()
