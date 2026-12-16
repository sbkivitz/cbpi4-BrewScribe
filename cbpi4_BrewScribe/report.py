"""The finished-brew report: the brewer's log sheet, filled in, as one self-contained, script-free HTML page.

It is dark on screen, like the rest of BrewScribe, and prints as a white paper sheet. The page carries its own CSS,
SVG graphs, fonts and tab icon (the fonts and icon as data: URLs), so it works offline and fetches nothing. Every
value that comes from saved data or the recipe file is escaped. Display formatting never changes records.
"""

from __future__ import annotations

import base64
import html
import math
import re
from datetime import datetime, timedelta, timezone
from importlib.resources import files
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .report_data import (
    BEERSMITH_START_RATING, BOIL_STAGES, KNOCK_OUT_STAGES, LATE_AFTER_BOIL_MINUTES, LEAVE_OUT_BEERSMITH_STARTING_VALUES,
    LEAVE_OUT_QUIET_STRETCHES, LOG_GAP_SECONDS, MASH_STAGES, MASHED, NO_STAGE, SHOWN_WITH_READINGS, SPARGE_WATER,
    STAGES, STEP_GAP_SECONDS, Sheet, build, convert_temperature, date_text, degrees, duration, hm, minutes, number,
    span, sparge_levels, starting_gravities, text, trim, weekday_text,
)
from .reminder_readings import number_text, reading_number
from .time_of_day import DEFAULT_CLOCK_FORMAT, TWENTY_FOUR_HOUR, clock_text, read_clock_format

FONT_FACES = (
    ("Barlow", 400, "Barlow-400-latin"), ("Barlow", 500, "Barlow-500-latin"), ("Barlow", 600, "Barlow-600-latin"),
    ("Barlow Condensed", 500, "BarlowCondensed-500-latin"), ("Barlow Condensed", 600, "BarlowCondensed-600-latin"),
    ("Barlow Condensed", 700, "BarlowCondensed-700-latin"),
)
CONTENT_SECURITY_POLICY = "default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:"
LEADER_HEIGHT = 40
# Leaders link cards to their dots while a row has room: up to six cards above 1100 px and four at 641-1100 px.
# A fuller row wraps two across without them.
LEADERS_WIDE, LEADERS_MEDIUM = 6, 4
VOLUME_UNITS = {"us_gal": "gal", "l": "L"}
GRAVITY_UNITS = {"brix": "°Bx", "plato": "°P", "sg": ""}
STEP_WORDS = {"A": "started", "D": "done", "S": "stopped", "E": "failed", "I": "reset"}
LIFECYCLE = {
    "started": "Brew log started", "finished": "Brew log closed", "resumed": "Brew log resumed",
    "interrupted": "Brew log interrupted", "interruption_detected": "Brew log interrupted",
}
ADDITION_TYPES = {"hops": "Hops", "water": "Water treatment", "fining": "Fining", "yeast": "Yeast"}
AR = '<span class="ar">→</span>'


def display_zone(time_zone):
    """Validate an IANA name, without accepting paths or using host-local time."""
    if (
        not isinstance(time_zone, str) or not 1 <= len(time_zone) <= 128
        or re.fullmatch(r"[A-Za-z0-9._+-]+(?:/[A-Za-z0-9._+-]+)*", time_zone) is None
        or any(part in {".", ".."} for part in time_zone.split("/"))
        or time_zone in {"localtime", "posixrules"}
        or time_zone.startswith(("posix/", "right/"))
    ):
        raise ValueError("time_zone must be a valid IANA time zone, for example America/Los_Angeles")
    if time_zone == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(time_zone)
    except ZoneInfoNotFoundError as error:
        try:
            ZoneInfo("UTC")
        except (ZoneInfoNotFoundError, OSError, ValueError):
            raise RuntimeError(
                "Time zone data is unavailable. Install the tzdata dependency before requesting a named time zone."
            ) from error
        raise ValueError(f"Unknown IANA time zone: {time_zone}") from error
    except (OSError, ValueError) as error:
        raise RuntimeError("Time zone data could not be read; check the tzdata installation.") from error


def display_timestamp(value, zone, clock_format=DEFAULT_CLOCK_FORMAT):
    """An exact stamp, "2026-11-22 14:41:07 PST (UTC-08:00)", or "2026-11-22 2:41:07 PM PST (UTC-08:00)" when the clock
    setting is 12-hour. Convert only offset-aware instants; never interpret naive source dates."""
    if value is None:
        return "Not recorded"
    try:
        if not isinstance(value, str):
            raise ValueError("Not a timestamp")
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.utcoffset() is None:
            raise ValueError("No offset")
        local = parsed.astimezone(zone)
    except (ValueError, OverflowError):
        return f"{value} — original value; time zone unknown or timestamp unreadable"
    offset = local.strftime("%z")
    offset = offset[:3] + ":" + offset[3:]
    return f"{local:%Y-%m-%d} {clock_text(local, clock_format, seconds=True)} {local.tzname()} (UTC{offset})"


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def stage(name) -> str:
    return f'<b class="stg">{esc(name)}</b>'


def none(words) -> str:
    return f'<span class="none">{esc(words)}</span>'


def pair(values, places) -> str:
    """The first and last of several values, "5.39 → 4.99"; one value on its own."""
    shown = [f"{value:.{places}f}" for value in values]
    return shown[0] if len(shown) == 1 else f"{shown[0]}{AR}{shown[-1]}"


def as_saved(*values) -> list[str]:
    """Numbers as BrewScribe's page writes them, never rounded, each with as many decimals as the longest and at least
    one, so a difference adds up on paper: 5.4, 10.0 and 4.6, or 5.65, 10.25 and 4.60."""
    places = max([1] + [len(number_text(value).partition(".")[2]) for value in values
                        if "e" not in number_text(value)])
    return [reading_number(value, places) for value in values]


def unit(value, places, word) -> str:
    return f'{value:.{places}f}<span class="u">{esc(word)}</span>'


def difference(value, word, places=1) -> str:
    if abs(value) < 10 ** -places / 2:
        return "Same as planned"
    return f'{abs(value):.{places}f}{" " + word if word else ""} {"over" if value > 0 else "under"}'


def joined(items) -> str:
    items = list(items)
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def box(title, body, aside="", cls="", heading="") -> str:
    """A ruled box with a heading bar. Its heading id comes from its title, unless heading gives one: two boxes with the
    same title need their own."""
    heading = heading or "h-" + "".join(character for character in title.lower() if character.isalnum())
    aside = f'<span class="aside">{aside}</span>' if aside else ""
    return (f'<section class="{f"box {cls}".strip()}" aria-labelledby="{heading}"><h2 id="{heading}"><span>'
            f'{esc(title)}</span>{aside}</h2>{body}</section>')


def check(label) -> str:
    return f'<span class="chk on" role="img" aria-label="{label}">✓</span>'


def unchecked(label="Not recorded") -> str:
    return f'<span class="chk" role="img" aria-label="{label}"></span>'


NO_RECIPE_FILE = "No recipe file for this brew"
# The style's ranges as shown, in BeerSmith's order: (key, label, decimals, unit).
STYLE_RANGE_TEXT = (("og", "OG", 3, ""), ("fg", "FG", 3, ""), ("colour", "Colour", 1, " SRM"), ("ibu", "IBU", 1, ""),
                    ("abv", "ABV", 1, " %"), ("carbonation", "Carbonation", 1, " vols"))
WATER_SYMBOLS = {"calcium": "Ca", "magnesium": "Mg", "sodium": "Na", "sulfate": "SO4", "chloride": "Cl",
                 "bicarbonate": "HCO3"}


def style_title(style) -> str:
    """"18B American Pale Ale (BJCP 2015)": the category number and letter, unless the name starts with them, the
    name, then the guide."""
    name, code, guide = style["name"], style["code"], style["guide"]
    title = f"{code} {name}" if code and not name.startswith(code) else name
    return f"{title} ({guide})" if guide else title


def style_ranges(style) -> list[str]:
    """"OG 1.045–1.060", "Colour 5–10 SRM" and the rest, for each range the recipe file gives."""
    found = []
    for key, label, places, word in STYLE_RANGE_TEXT:
        if key in style["ranges"]:
            low, high = style["ranges"][key]
            shown = [f"{end:.3f}" if places == 3 else trim(end, places) for end in (low, high)]
            found.append(f"{label} {shown[0]}–{shown[1]}{word}")
    return found


def yeast_words(yeast, unit, attenuation=True) -> tuple[str, list[str]]:
    """A yeast from the recipe file in the report's words: its name with its maker, "Safale American (Fermentis
    US-05)", and its details, ["dry", "2.0 pkg", "78 % attenuation", "ferments 59–75 °F"], then "added in secondary"
    for a yeast the recipe adds to the secondary (ADD_TO_SECONDARY). Temperatures are in unit, "c" or "f".
    attenuation=False leaves the attenuation out. The report's Yeast field and, through yeast_text, Final volume /
    transfer on BrewScribe's page both use these words, so the two never differ."""
    name, product = yeast["name"], yeast["product_id"]
    if product and product.lower() in name.lower():
        product = ""
    maker = " ".join(part for part in (yeast["laboratory"], product) if part)
    title = f"{name} ({maker})" if name and maker else name or maker or "A yeast with no name"
    details = [yeast["form"].lower()] if yeast["form"] else []
    details += [yeast["amount_text"]] if yeast["amount_text"] else []
    if attenuation and yeast["attenuation"]:
        details.append(f'{trim(yeast["attenuation"])} % attenuation')
    low, high = yeast["min_c"], yeast["max_c"]
    if low is not None and high is not None and low <= high:
        low, high = (convert_temperature(celsius, "c", unit) for celsius in (low, high))
        details.append(f"ferments {low:.0f}–{high:.0f} {degrees(unit)}")
    if yeast["add_to_secondary"]:
        details.append("added in secondary")
    return title, details


def yeast_text(yeast, unit) -> str:
    """A yeast on one line, as Final volume / transfer on BrewScribe's page shows it where the yeast is pitched: the
    report's words without the attenuation, "Cablecar (Imperial Yeast L05): liquid, 2.0 pkg, ferments 55–65 °F"."""
    title, details = yeast_words(yeast, unit, attenuation=False)
    return f"{title}: {', '.join(details)}" if details else title


def water_treatment(misc) -> bool:
    """Whether a recipe file's MISC is a water salt or acid, by the rule CraftBeerPi's dough-in and sparge reminders
    use (StepController.is_water_treatment in its core), so the report plans the same water treatment they name:
    BeerSmith's type "Water Agent", or a name with the word acid in it ("Lactic Acid", "Citric Acid"), but not acid
    malt, a grain. Rice hulls, finings and the like aren't water treatment."""
    if misc["type"] == "water agent":
        return True
    name = misc["name"] or ""
    return bool(re.search(r"\bacid\b", name, re.I)) and not re.search(r"\bmalt\b", name, re.I)


def equipment_name(name) -> str:
    """BeerSmith's "eBrew - 20 gallon 3V HERMS - Provisional 60%" as "eBrew 20 gallon 3V HERMS (Provisional 60%)",
    with the bracketed part kept on one line. Returns escaped HTML."""
    parts = name.split(" - ")
    shown = esc(" ".join(parts[:2]))
    if len(parts) > 2:
        shown += f' <span class="nw">({esc(", ".join(parts[2:]))})</span>'
    return shown


def calories_text(calories) -> str:
    """BeerSmith's CALORIES in words: "168.2 kcal/12oz" as "168.2 kcal per 12 oz", any other unit as written."""
    value, word = calories
    if word.replace(" ", "").lower() == "kcal/12oz":
        word = "kcal per 12 oz"
    return f"{trim(value)} {word}".strip()


# Room to write on the printed sheet. BrewScribe records nothing after the log closes, so what the brewer measures
# later has a box on paper beside the value or date it's measured against. Boxes print only: on screen there's nothing
# to type into.

def write_box(kind, extra="") -> str:
    """An empty box to write a value in: kind sets its width, "sg" for a gravity, "date" or "score"."""
    return f'<span class="{f"wb {kind} {extra}".strip()}"></span>'


def write_field(label, kind, after="") -> str:
    """A box with its label before it and, when it has one, its unit after it: "SCORE [  ] of 50"."""
    return f'<span class="wf"><span class="lab">{label}</span>{write_box(kind)}{after}</span>'


# A date in a plan, as dates_html marks it: "Mon 23 Nov", with the year when it isn't the brew's.
PLAN_DATE = re.compile(r"((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2} [A-Z][a-z]{2}(?: \d{4})?)")


class Page:
    """The HTML for one sheet. Its times of day follow clock_format, CraftBeerPi's clock setting."""

    def __init__(self, sheet: Sheet, clock_format=DEFAULT_CLOCK_FORMAT):
        self.sheet = sheet
        self.clock_format = read_clock_format(clock_format)
        self.deg = degrees(sheet.temperature_unit)
        self.planned = sheet.planned_additions()
        self.unmatched = sheet.match_additions(self.planned)
        # Time columns on a real brew carry the time of day, and need more room on a phone.
        self.days = "" if sheet.simulator else " days"

    @staticmethod
    def temp(value, places, vessel) -> str:
        symbol = degrees(vessel.unit if vessel is not None else "")
        return f"{value:.{places}f} {symbol}" if symbol != "°" else f"{value:.{places}f}°"

    def target(self, value, vessel=None) -> str:
        symbol = degrees(vessel.unit) if vessel is not None else self.deg
        return f"{trim(value)} {symbol}" if symbol != "°" else f"{trim(value)}°"

    def volume(self, value, reading_unit) -> tuple[float, str]:
        return value, VOLUME_UNITS.get(reading_unit, reading_unit or self.sheet.volume_word)

    # Times -----------------------------------------------------------------------------------------------------

    def time_text(self, moment) -> str:
        """A time of day as the clock setting writes it: "3:30 PM", or "15:30" in 24-hour form."""
        return clock_text(moment, self.clock_format)

    def clock_at(self, t):
        """The time of day printed with t: the log's start, rounded down to the minute, plus the h:mm printed for t.
        The minutes are added to the start's instant, so a change to or from daylight saving time is handled, 0:00
        matches Log open, and every pair adds up."""
        sheet = self.sheet
        return sheet.local(math.floor(sheet.start_wall / 60) * 60 + minutes(t) * 60)

    def day_clock(self, moment) -> str:
        """"3:30 PM", led by the weekday when it isn't the day the log opened, as Log open is: "Sat 7:12 AM"."""
        start = self.sheet.local(self.sheet.start_wall)
        shown = self.time_text(moment)
        if moment is not None and start is not None and moment.date() != start.date():
            shown = f"{weekday_text(moment)} {shown}"
        return shown

    def time_of_day(self, first, last=None) -> str:
        """What goes in the brackets: "3:30 PM", "Sat 7:12 AM", or a range sharing what it can, "3:30–3:48 PM",
        "11:50 AM–12:08 PM", "11:50 PM–Sat 12:08 AM". In 24-hour form they're "15:30", "Sat 07:12", "15:30–15:48",
        "11:50–12:08" and "23:50–Sat 00:08". Its spaces don't break, so the brackets never split."""
        begin = self.clock_at(first)
        end = begin if last is None else self.clock_at(last)
        if begin is None or end is None:
            return ""
        opened, closed = self.day_clock(begin), self.day_clock(end)
        if opened == closed:
            day = opened
        elif begin.date() != end.date():
            day = f"{opened}–{closed}"
        elif self.clock_format == TWENTY_FOUR_HOUR:
            day = f"{opened}–{self.time_text(end)}"
        elif opened[-2:] == closed[-2:]:
            day = f"{opened[:-3]}–{self.time_text(end)}"
        else:
            day = f"{opened}–{closed}"
        return day.replace(" ", "\u00a0")

    def since(self, first, last=None, markup=True) -> str:
        """A point in time, or a range, as the sheet prints it everywhere but the time axis and the step ribbon: h:mm
        since the start, on CraftBeerPi's clock, then on a real brew the time of day in brackets, small and grey:
        "1:23 (3:30 PM)". A simulator's clock runs fast, so its times don't match the day and get none. markup=False
        gives plain text, for a graph's description."""
        single = last is None or minutes(first) == minutes(last)
        elapsed = hm(first) if single else f"{hm(first)}–{hm(last)}"
        day = "" if self.sheet.simulator else self.time_of_day(first, None if single else last)
        if not day:
            return elapsed
        return f'{elapsed} <span class="tod">({esc(day)})</span>' if markup else f"{elapsed} ({day})"

    # Header ----------------------------------------------------------------------------------------------------

    def header(self) -> str:
        """The brew's own fields (name, date, log open, length), then the recipe file's: the brewer beside Date, the
        recipe with its method, the style with its ranges, the yeast and the equipment. With no recipe file for the
        brew, one line under Recipe says so in place of the rest."""
        sheet = self.sheet
        start, close = sheet.local(sheet.start_wall), sheet.local(sheet.close_wall)
        closed = self.time_text(close)
        if start is not None and close is not None and close.date() != start.date():
            closed = f"{weekday_text(close)} {closed}"
        with_file = sheet.recipe is not None
        fields = [
            ("big", "Name", f'<h1 class="val">{esc(sheet.name)}</h1>'),
            ("", "Date", f'<span class="val">{esc(date_text(start))}</span>'),
        ]
        if with_file:
            fields.append(("brw", "Brewer", self.brewer_field()))
        fields += [
            # Each time stays whole, so a narrow field breaks after "to", never inside "3:13 PM" (report.css .lo)
            ("", "Log open", f'<span class="val lo"><span class="nw">{esc(self.time_text(start))}</span> to '
                             f'<span class="nw">{esc(closed)}</span></span>'),
            ("", "Length", f'<span class="val">{span(0, sheet.close)} <span class="u">CraftBeerPi\'s clock</span></span>'),
            ("rec", "Recipe", self.recipe_field()),
        ]
        if with_file:
            fields += [("full", "Style", self.style_field()), ("pair", "Yeast", self.yeast_field()),
                       ("pair", "Equipment", self.equipment_field())]
        # In print the name shares its row with Date, so its length sets its printed size (report.css)
        chars = f' style="--chars:{len(sheet.name)}"' if with_file else ""
        head = "".join(f'<div class="{f"fl {cls}".strip()}"{chars if label == "Name" else ""}><span class="lab">'
                       f'{label}</span>{value}</div>' for cls, label, value in fields)
        note = ""
        if sheet.simulator:
            faster = sheet.rate >= 1
            factor = trim(sheet.rate if faster else 1 / sheet.rate, 1)
            real = max(sheet.close_wall - sheet.start_wall, 0)
            note = (f'<p class="simnote">Simulator: CraftBeerPi\'s clock ran {factor}× {"faster" if faster else "slower"} '
                    f'than real time, so this {span(0, real)} session reads as {span(0, sheet.close)}, and your own '
                    f'waits look {factor}× {"longer" if faster else "shorter"}. Times on this sheet are h:mm since the '
                    f'start of the log (0:00 is {esc(self.time_text(start))}).</p>')
        return f'<header class="sheet-head{" with-file" if with_file else ""}">{head}</header>{note}'

    def brewer_field(self) -> str:
        """BREWER, then the assistant in grey: "Example Brewer assisted by Example Assistant". The brewer comes from the
        file the report uses, as BeerSmith fills in the same brewer on every recipe; the assistant from the copy kept
        for the brew only, as a current file's may have helped with another brew of the recipe."""
        sheet = self.sheet
        brewer = sheet.recipe["brewer"]
        assistant = sheet.recipe["assistant"] if sheet.recipe_origin == "snapshot" else ""
        if brewer and assistant:
            value = f'{esc(brewer)} <span class="sfx who">assisted by {esc(assistant)}</span>'
        elif brewer:
            value = esc(brewer)
        elif assistant:
            value = f'{esc(assistant)} <span class="sfx who">assistant brewer</span>'
        else:
            value = none("Not in the recipe file")
        return f'<span class="val">{value}</span>'

    # The recipe file's details: style, yeast, water profile, equipment profile, BeerSmith's measured values ------

    @staticmethod
    def details(items) -> str:
        """A value's details, joined by " · ". Lines break only between them, never inside one."""
        return " · ".join(f'<span class="nw">{esc(item)}</span>' for item in items)

    def item(self, title, items=()) -> str:
        """A recipe-file value: its name, then its details in smaller type, on the same line where they fit, otherwise
        under it."""
        more = f'<span class="more">{self.details(items)}</span>' if items else ""
        return f'<span class="item"><span class="v">{esc(title)}</span>{more}</span>'

    def recipe_field(self) -> str:
        sheet, recipe = self.sheet, self.sheet.recipe
        if recipe is not None:
            method = f' <span class="sfx">{esc(recipe["type"].capitalize())}</span>' if recipe["type"] else ""
            return f'<span class="val">{esc(sheet.recipe_name)}{method}</span>'
        if not sheet.recipe_names:
            return f'<span class="val">{none("No recipe")}</span>'
        return (f'<div class="val rfv"><span class="item"><span class="v">{esc(sheet.recipe_name)}</span><span '
                f'class="more">{NO_RECIPE_FILE}, so its brewer, method, style, yeast and equipment aren\'t known.</span>'
                '</span></div>')

    def style_field(self) -> str:
        style = self.sheet.recipe["style"]
        if style is None:
            return f'<span class="val">{none("Not named in the recipe")}</span>'
        return f'<div class="val rfv">{self.item(style_title(style), style_ranges(style))}</div>'

    def yeast_field(self) -> str:
        yeasts = self.sheet.recipe["yeasts"]
        if not yeasts:
            return f'<span class="val">{none("Not in the recipe file")}</span>'
        return f'<div class="val rfv">{"".join(self.yeast_item(yeast) for yeast in yeasts)}</div>'

    def yeast_item(self, yeast) -> str:
        """"Safale American (Fermentis US-05)", then "Dry · 2.0 pkg · 78 % attenuation · ferments 59–75 °F", in
        yeast_words' words, with temperatures in the unit of the sheet's other recipe temperatures."""
        title, details = yeast_words(yeast, self.sheet.recipe_temperature_unit)
        if details:
            details[0] = details[0][:1].upper() + details[0][1:]
        return self.item(title, details)

    def equipment_field(self) -> str:
        if not self.sheet.recipe["equipment_profile"]["present"]:
            return f'<span class="val">{none("Not in the recipe file")}</span>'
        where = ' <span class="sfx">its numbers are in About this record</span>' if self.equipment_numbers() else ""
        return f'<span class="val">{self.equipment_title()}{where}</span>'

    def equipment_title(self) -> str:
        name = self.sheet.recipe["equipment"]
        return equipment_name(name) if name else "An equipment profile with no name"

    def equipment_numbers(self) -> list[str]:
        """The equipment profile's numbers, in brewing order, each the file gives: volumes to 2 decimals in the brew's
        unit, as BeerSmith shows them. Boil-off is EVAP_RATE, a percent of the profile's boil size, per hour."""
        sheet, profile = self.sheet, self.sheet.recipe["equipment_profile"]
        word = sheet.volume_word
        volume = lambda litres: f"{sheet.volume_from_litres(litres):.2f} {word}"
        found = []
        if profile["tun_litres"] is not None:
            found.append(f'mash tun {volume(profile["tun_litres"])}')
        if profile["lauter_deadspace_litres"] is not None:
            found.append(f'lauter dead space {volume(profile["lauter_deadspace_litres"])}')
        if profile["evaporation_percent"] is not None and profile["boil_litres"]:
            per_hour = sheet.volume_from_litres(profile["evaporation_percent"] / 100 * profile["boil_litres"])
            found.append(f"boil-off {per_hour:.2f} {word}/hr")
        if profile["cooling_loss_percent"] is not None:
            found.append(f'cooling shrinkage {trim(profile["cooling_loss_percent"])} %')
        if profile["trub_chiller_loss_litres"] is not None:
            found.append(f'trub and chiller loss {volume(profile["trub_chiller_loss_litres"])}')
        if profile["top_up_water_litres"] is not None:
            found.append(f'top-up water {volume(profile["top_up_water_litres"])}')
        return found

    def water_item(self, water) -> str:
        """"Home tap water, 15.5 gal", then "Ca 38 · Mg 9 · Na 21 · SO4 42 · Cl 30 · HCO3 105 ppm · pH 7.8"."""
        sheet = self.sheet
        title = water["name"] or "A water profile with no name"
        if water["litres"]:
            title += f", {sheet.volume_from_litres(water['litres']):.1f} {sheet.volume_word}"
        found = [f"{WATER_SYMBOLS[key]} {trim(value)}" for key, value in water["ions"].items()]
        if found:
            found[-1] += " ppm"
        if water["ph"] is not None:
            found.append(f'pH {water["ph"]:.1f}')
        return self.item(title, found)

    def water_band(self) -> str:
        """The Liquor box's first line: the recipe file's water profiles, one under the other. A brew that followed
        no CraftBeerPi recipe has none."""
        sheet, recipe = self.sheet, self.sheet.recipe
        if recipe is None and not sheet.recipe_names:
            return ""
        if recipe is not None and recipe["waters"]:
            items = "".join(self.water_item(water) for water in recipe["waters"])
            return f'<div class="band water"><span class="lab">Water</span><span class="rfv">{items}</span></div>'
        missing = NO_RECIPE_FILE + "." if recipe is None else "Not in the recipe file"
        # With no water profile to list, the line tells nothing on paper, and its height can push the whole Liquor
        # box onto the next page, so it shows on screen only.
        return (f'<div class="band water screen-only"><span class="lab">Water</span><span class="val">{none(missing)}'
                '</span></div>')

    def measured_values(self) -> list[str]:
        """BeerSmith's measured values, from the copy kept for the brew only: a current file's may belong
        to any brew of the recipe."""
        sheet = self.sheet
        if sheet.recipe is None or sheet.recipe_origin != "snapshot":
            return []
        return self.beersmith_values()

    def beersmith_values(self) -> list[str]:
        """The measured values BeerSmith saved in the recipe file, then the calories it works out from them.
        EFFICIENCY is the planned brewhouse efficiency and ACTUAL_EFFICIENCY the measured one, so it's called
        brewhouse efficiency. While the OG and FG are still BeerSmith's starting values, none of them is this
        recipe's, so nothing shows."""
        measured, found = self.sheet.recipe["measured"], []
        if LEAVE_OUT_BEERSMITH_STARTING_VALUES and starting_gravities(measured):
            return []
        if measured["og"] is not None:
            found.append(f'OG {measured["og"]:.3f}')
        if measured["fg"] is not None:
            found.append(f'FG {measured["fg"]:.3f}')
        if measured["abv"] is not None:
            found.append(f'ABV {trim(measured["abv"])} %')
        if measured["efficiency"] is not None:
            found.append(f'brewhouse efficiency {trim(measured["efficiency"])} %')
        if found and self.sheet.recipe["calories"] is not None:
            found.append(calories_text(self.sheet.recipe["calories"]))
        return found

    def taste_rating(self):
        """BeerSmith's taste rating, out of 50, or None while it's BeerSmith's starting value of 30."""
        rating = self.sheet.recipe["taste_rating"]
        return None if LEAVE_OUT_BEERSMITH_STARTING_VALUES and rating == BEERSMITH_START_RATING else rating

    def style_line(self, og, rough) -> str:
        """Where the brewed OG sits in the style's OG range, judged on the OG as printed, so the words agree with the
        number above them. Empty with no named style, no OG range or no brewed OG."""
        style = (self.sheet.recipe or {}).get("style")
        if og is None or style is None or "og" not in style["ranges"]:
            return ""
        low, high = (round(end, 3) for end in style["ranges"]["og"])
        shown = round(og, 3)
        where = f'the style\'s <span class="nw">{low:.3f}–{high:.3f}</span>'
        above, below = round((shown - high) * 1000), round((low - shown) * 1000)
        about = "about " if rough else ""
        if above > 0:
            return f"{about}{above} point{'' if above == 1 else 's'} above {where}"
        if below > 0:
            return f"{about}{below} point{'' if below == 1 else 's'} below {where}"
        return f"within {where}"

    # Targets ---------------------------------------------------------------------------------------------------

    @staticmethod
    def cell(title, planned, brewed, diff="", source="", cls="", more="") -> str:
        """A target cell: Planned beside Brewed, then the difference and where the brewed value came from. more goes
        after Brewed, in the same row."""
        brewed = brewed or none("Not recorded")
        return (f'<div class="{f"tc {cls}".strip()}"><h3>{title}</h3><div class="pv"><div class="pl"><span class="lab">'
                f'Planned</span><span class="num">{planned}</span></div><div class="br"><span class="lab">Brewed</span>'
                f'<span class="num">{brewed}</span></div>{more}</div><p class="df">{diff}</p><p class="src">{source}</p>'
                '</div>')

    def volume_cell(self, title, litres, reading, source) -> str:
        """Planned and brewed volume, the planned one in the unit of the reading it's compared with."""
        sheet = self.sheet
        if reading is not None and reading.unit in VOLUME_UNITS:
            word = VOLUME_UNITS[reading.unit]
            planned = None if litres is None else (litres / 3.785411784 if reading.unit == "us_gal" else litres)
        else:
            word = sheet.volume_word
            planned = None if litres is None else sheet.volume_from_litres(litres)
        planned_html = unit(planned, 1, word) if planned is not None else none("Not in the recipe file")
        brewed = diff = ""
        if reading is not None:
            value, shown = self.volume(reading.value, reading.unit)
            brewed = unit(value, 1, shown)
            diff = difference(value - planned, shown) if planned is not None and shown == word else ""
        return self.cell(title, planned_html, brewed, diff, source)

    def targets(self) -> str:
        sheet, recipe = self.sheet, self.sheet.recipe or {}
        cells = []
        before = sheet.stage_readings("pre_boil", "volume") or sheet.stage_readings("last_runnings", "volume")
        reading = before[-1] if before else None
        if reading is not None:
            source = f'{esc(reading.vessel)} at {stage(STAGES[reading.stage])}, {self.since(reading.t)}.'
            if reading.stage != "pre_boil":
                source += f' Nothing saved at {stage("Before boil")}.'
        else:
            source = f'Nothing saved at {stage("Before boil")} or {stage("Last runnings")}.'
        cells.append(self.volume_cell("Volume before the boil", recipe.get("boil_litres"), reading, source))
        cells += [self.fermenter_cell(), self.gravity_cell(), self.ph_cell(), self.mash_efficiency_cell(),
                  self.brewhouse_efficiency_cell(), self.boil_cell(), self.boil_off_cell()]

        planned = unit(recipe["ibu"], 1, "IBU") if recipe.get("ibu") is not None else none("Not in the recipe file")
        hops = any(entry.data.get("addition_type") == "hops" for entry in sheet.additions)
        cells.append(self.cell("Bitterness", planned, none("Not worked out"), "",
                               "BrewScribe doesn't work out IBU." if hops else "No hop additions were recorded.", "wide"))
        expected = [part for part in (
            f'FG {recipe["fg"]:.3f}' if recipe.get("fg") is not None else "",
            f'ABV {recipe["abv_text"]}' if recipe.get("abv_text") else "",
            recipe.get("colour_text") or "",
        ) if part]
        planned = ('<span class="trio">' + "".join(f"<span>{esc(part)}</span>" for part in expected) + "</span>"
                   if expected else none("Not in the recipe file"))
        # On paper, a box for the FG beside the planned one: BrewScribe records nothing after brew day.
        fg_box = (f'<div class="br print-only"><span class="lab">Brewed</span><span class="num"><span class="wl">FG</span>'
                  f'{write_box("sg")}</span></div>')
        cells.append(f'<div class="tc after wide"><h3>After fermentation</h3><div class="pv"><div class="pl"><span '
                     f'class="lab">Planned</span><span class="num">{planned}</span></div>{fg_box}</div><p class="df"></p>'
                     f'<p class="src">BrewScribe doesn\'t record fermentation.</p></div>')
        return box("Targets", f'<div class="targets">{"".join(cells)}</div>',
                   "planned in the recipe · brewed from your readings")

    # The brew history figures: the volume into the fermenter, mash and brewhouse efficiency, and boil-off ------------

    @staticmethod
    def brewed_only(title, brewed, source) -> str:
        """A target the recipe file doesn't plan: only what was brewed."""
        brewed = brewed or none("Not worked out")
        return (f'<div class="tc"><h3>{title}</h3><div class="pv"><div class="br"><span class="lab">Brewed</span>'
                f'<span class="num">{brewed}</span></div></div><p class="df"></p><p class="src">{source}</p></div>')

    def missing_words(self, figure) -> str:
        return figure.long(lambda key: stage(STAGES[key]), esc)

    def rough_words(self, figure) -> str:
        """Why a figure is rough, one sentence for each reason; the first starts "Rough:"."""
        figures = self.sheet.figures
        timer = figure.inputs.get("timer")
        clauses = {
            "brix": "no wort correction factor was set",
            "no_temperature": f"no {esc(figures.kettle)} temperature was logged, so the volume is used as read",
            "timer": f"the boil is timed by the recipe's {trim(timer or 0)} min timer; the kettle's log doesn't show it",
        }
        sentences = [clauses[reason] for reason in figure.rough if reason in clauses]
        if not sentences:
            return ""
        return " " + " ".join(("Rough: " + clause if index == 0 else clause[0].upper() + clause[1:]) + "."
                              for index, clause in enumerate(sentences))

    def reference_temperature(self, vessel) -> str:
        return self.temp(20 if vessel is not None and vessel.unit == "c" else 68, 0, vessel)

    def fermenter_cell(self) -> str:
        """Volume into the fermenter, worked out as brewhouse efficiency uses it: the kettle's volume at Final volume
        / transfer, at 68 °F, less the trub and chiller loss in the recipe file."""
        sheet, figures = self.sheet, self.sheet.figures
        recipe, fermenter = sheet.recipe or {}, figures.fermenter
        word = figures.word
        litres = recipe.get("batch_litres")
        planned = None if litres is None else figures.shown(figures.from_litres(litres))
        planned_html = unit(planned, 1, word) if planned is not None else none("Not in the recipe file")
        at = f'at {stage(STAGES["transfer"])}'
        kettle = esc(figures.kettle)
        reading = fermenter.inputs.get("reading") or fermenter.inputs.get("elsewhere")
        if reading is None:
            after = sheet.stage_readings("post_boil", "volume")
            if after:
                value, shown = self.volume(after[-1].value, after[-1].unit)
                source = (f'Last volume: {value:.1f} {esc(shown)} in the {esc(after[-1].vessel)} at '
                          f'{stage("After boil")}, {self.since(after[-1].t)}.')
            else:
                source = f'Nothing saved {at}.'
            return self.cell("Volume into the fermenter", planned_html, "", "", source)
        read = figures.shown(figures.gallons(reading))
        if fermenter.missing == "fermenter_elsewhere":
            source = (f'{read:.1f} {word} in the {esc(reading.vessel)} {at}, {self.since(reading.t)}. This needs the '
                      f'volume in the {kettle}, read before the transfer.')
            return self.cell("Volume into the fermenter", planned_html, none("Not worked out"), "", source)
        source = f'{read:.1f} {word} in the {kettle} {at}, {self.since(reading.t)}'
        if fermenter.value is None:
            loss = figures.shown(figures.loss_gallons) if figures.loss_gallons is not None else 0
            source += {
                "no_recipe": f". {NO_RECIPE_FILE}, so the volume into the fermenter can't be worked out.",
                "fermenter_no_loss": ". The recipe file gives no trub and chiller loss, so the volume into the fermenter "
                                     "can't be worked out.",
                "fermenter_below_loss": f": no more than the {loss:.2f} {word} your equipment profile allows for trub "
                                        "and chiller loss. One of them is probably mistyped.",
            }.get(fermenter.missing, ".")
            return self.cell("Volume into the fermenter", planned_html, none("Not worked out"), "", source)
        cooled = figures.shown(fermenter.inputs["cooled"])
        if "no_temperature" not in fermenter.rough and f"{cooled:.1f}" != f"{read:.1f}":
            source += (f', at {self.temp(reading.temp, 0, reading.series)} ({cooled:.1f} {word} at '
                       f'{self.reference_temperature(reading.series)})')
        loss = figures.shown(figures.loss_gallons)
        if round(loss, 2) > 0:
            source += f', less the {loss:.2f} {word} your equipment profile allows for trub and chiller loss.'
        else:
            source += (". Your equipment profile's trub and chiller loss is 0, so all of it counts as going into the "
                       "fermenter.")
        value = figures.shown(fermenter.value)
        brewed = ("≈" if fermenter.rough else "") + unit(value, 1, word)
        diff = difference(value - planned, word) if planned is not None else ""
        return self.cell("Volume into the fermenter", planned_html, brewed, diff, source + self.rough_words(fermenter))

    def mash_efficiency_cell(self) -> str:
        figures = self.sheet.figures
        figure = figures.mash_efficiency
        if figure.value is None:
            return self.brewed_only("Mash efficiency", "", self.missing_words(figure))
        inputs, word = figure.inputs, figures.word
        volume = inputs["volume"]
        read = figures.shown(figures.gallons(volume))
        before = stage(STAGES["pre_boil"])
        if volume.stage == "pre_boil":
            source = f'{inputs["sg"]:.3f} and {read:.1f} {word} at {before}'
        else:
            source = f'{inputs["sg"]:.3f} at {before} and {read:.1f} {word} at {stage(STAGES[volume.stage])}'
        if "no_temperature" not in figure.rough:
            source += (f', {self.temp(volume.temp, 0, volume.series)} ({figures.shown(inputs["cooled"]):.1f} {word} at '
                       f'{self.reference_temperature(volume.series)})')
        source += f': {inputs["points"]:.0f} of the malt\'s {inputs["potential"]:.0f} points.'
        brewed = ("≈" if figure.rough else "") + unit(figure.value, 0, "%")
        return self.brewed_only("Mash efficiency", brewed, source + self.rough_words(figure))

    def brewhouse_efficiency_cell(self) -> str:
        sheet, figures = self.sheet, self.sheet.figures
        figure, recipe = figures.brewhouse_efficiency, sheet.recipe or {}
        target = recipe.get("efficiency")
        planned = unit(target, 0, "%") if target is not None else none("Not in the recipe file")
        if figure.value is None:
            return self.cell("Brewhouse efficiency", planned, none("Not worked out"), "", self.missing_words(figure))
        inputs = figure.inputs
        gravity = f'{inputs["sg"]:.3f}'
        if inputs["gravity"].stage != "transfer":
            gravity += f' at {stage(STAGES[inputs["gravity"].stage])}'
        source = f'{gravity} and {figures.shown(inputs["gallons"]):.1f} {figures.word} into the fermenter: '
        if round(inputs["sugar"]) > 0:
            source += (f'{inputs["points"]:.0f} points. Taking off the {inputs["sugar"]:.0f} from sugar in the boil '
                       f'leaves {inputs["points"] - inputs["sugar"]:.0f} of the malt\'s {inputs["potential"]:.0f} points.')
        else:
            source += f'{inputs["points"] - inputs["sugar"]:.0f} of the malt\'s {inputs["potential"]:.0f} points.'
        diff = ""
        if target is not None:
            change = round(figure.value) - round(target)
            diff = f'{abs(change)} % {"over" if change > 0 else "under"}' if change else ""
        brewed = ("≈" if figure.rough else "") + unit(figure.value, 0, "%")
        return self.cell("Brewhouse efficiency", planned, brewed, diff, source + self.rough_words(figure))

    def boil_off_cell(self) -> str:
        figures = self.sheet.figures
        figure, word = figures.boil_off, figures.word
        rate, places = f"{word}/hr", 2 if figures.unit == "us_gal" else 1
        planned_value = None if figures.planned_boil_off is None else figures.shown(figures.planned_boil_off)
        planned = unit(planned_value, places, rate) if planned_value is not None else none("Not in the recipe file")
        if figure.value is None:
            return self.cell("Boil-off", planned, none("Not worked out"), "", self.missing_words(figure))
        inputs = figure.inputs
        before, after = inputs["before"], inputs["after"]
        after_stage = stage(STAGES["post_boil"])

        def side(reading, extra=""):
            parts = [self.temp(reading.temp, 0, reading.series)] if figures.celsius(reading) is not None else []
            parts += [extra] if extra else []
            return f' ({", ".join(parts)})' if parts else ""

        which = f'the first of {inputs["after_count"]} {after_stage} volumes' if inputs["after_count"] > 1 else ""
        source = (f'{figures.shown(figures.gallons(before)):.1f} {word} at {stage(STAGES[before.stage])}{side(before)} '
                  f'to {figures.shown(figures.gallons(after)):.1f} {word} at {after_stage}{side(after, which)}: '
                  f'{figures.shown(inputs["start"] - inputs["end"]):.{places}f} {word} boiled off over the '
                  f'{duration(round(inputs["hours"] * 60))} boil')
        logged = [reading for reading in (before, after) if figures.celsius(reading) is not None]
        if len(logged) == 2:
            source += ", with both volumes corrected to boiling temperature."
        elif logged:
            source += f', with the {stage(STAGES[logged[0].stage])} volume corrected to boiling temperature.'
        else:
            source += "."
        if inputs["late"] is not None and inputs["late"] >= LATE_AFTER_BOIL_MINUTES:
            source += f' {after_stage} was read {duration(inputs["late"])} after the boil ended.'
        value = figures.shown(figure.value)
        diff = difference(value - planned_value, rate, places) if planned_value is not None else ""
        brewed = ("≈" if figure.rough else "") + unit(value, places, rate)
        return self.cell("Boil-off", planned, brewed, diff, source + self.rough_words(figure))

    def gravity_cell(self) -> str:
        """The OG: the newest gravity at Final volume / transfer, else at After boil. On paper the cell has room to
        write the OG going into the fermenter whenever none was saved at Final volume / transfer: with no gravity at
        all the Brewed side is the box; with only an After boil gravity, which is often hot or worked out from Brix,
        the box follows it as "Into the fermenter". A gravity saved at Final volume / transfer, even a rough one from
        Brix, is the brew's OG: no box. The screen shows no box."""
        sheet, recipe = self.sheet, self.sheet.recipe or {}
        og = recipe.get("og")
        planned = f"{og:.3f}" if og is not None else none("Not in the recipe file")
        transfer = sheet.stage_readings("transfer", "gravity")
        readings = transfer or sheet.stage_readings("post_boil", "gravity")
        if not readings:
            source = f'Nothing saved at {stage(STAGES["transfer"])} or {stage("After boil")}.'
            brewed = f'<span class="screen-only">{none("Not recorded")}</span>{write_box("sg", "print-only")}'
            return self.cell("Original gravity", planned, brewed, "", source)
        reading = readings[-1]
        where = f'{stage(STAGES[reading.stage])}, {self.since(reading.t)}'
        about = False
        if reading.unit == "brix" and reading.sg is not None:
            brewed, value, about = f"≈{reading.sg:.3f}", reading.sg, True
            source = (f"From {reading.value:.1f} °Bx at {where}. Rough: no wort correction factor was set."
                      if reading.wort_factor is None else
                      f"From {reading.value:.1f} °Bx at {where}, with your wort correction factor, "
                      f"{trim(reading.wort_factor, 3)}.")
        elif reading.unit == "sg":
            brewed, value, source = f"{reading.value:.3f}", reading.value, f"{where}."
        else:
            brewed, value, source = unit(reading.value, 1, GRAVITY_UNITS.get(reading.unit, "")), None, f"{where}."
        diff = ""
        if value is not None and og is not None:
            points = round((value - og) * 1000)
            if points == 0:
                diff = "About the same as planned" if about else "Same as planned"
            else:
                diff = (f'{"about " if about else ""}{abs(points)} point{"" if abs(points) == 1 else "s"} '
                        f'{"over" if points > 0 else "under"}')
        line = self.style_line(value, about)
        if line:
            diff += f'<span class="sty">{line}</span>'
        into = "" if transfer else (f'<div class="br into print-only"><span class="lab">Into the fermenter</span>'
                                    f'<span class="num">{write_box("sg")}</span></div>')
        return self.cell("Original gravity", planned, brewed, diff, source, more=into)

    def ph_cell(self) -> str:
        """The mash pH: planned is the mash_ph_target of the recipe the brew followed (Sheet.mash_ph_target), or "No
        target", with nothing to set the readings against."""
        sheet = self.sheet
        target = sheet.mash_ph_target
        planned = f"{target:.2f}" if target is not None else none("No target")
        readings = [reading for reading in sheet.readings
                    if reading.kind == "ph" and reading.stage in {"mash_start", "mash", "mash_end"}]
        if not readings:
            source = f'Nothing saved at {stage("Early mash")} or {stage("End of mash")}.'
            return self.cell("Mash pH", planned, "", "", source)
        first, last = readings[0], readings[-1]
        brewed = pair([first.value, last.value] if len(readings) > 1 else [first.value], 2)
        diff = ""
        if target is not None:
            def side(value, when):
                change = value - target
                if abs(change) < .005:
                    return f"as planned {when}"
                return f'{abs(change):.2f} {"over" if change > 0 else "under"} {when}'
            diff = (f'{side(first.value, "at first")}, {side(last.value, "at the end")}' if len(readings) > 1
                    else difference(first.value - target, "", 2))
        count = f'{len(readings)} reading{"" if len(readings) == 1 else "s"}'
        if len(readings) > 1:
            source = (f'{stage(STAGES[first.stage])} {self.since(first.t)} to {stage(STAGES[last.stage])} '
                      f'{self.since(last.t)}; {count}.')
        else:
            source = f'{stage(STAGES[first.stage])} {self.since(first.t)}; {count}.'
        return self.cell("Mash pH", planned, brewed, diff, source)

    def boil_cell(self) -> str:
        sheet, recipe = self.sheet, self.sheet.recipe or {}
        planned_minutes = recipe.get("boil_minutes")
        planned = unit(planned_minutes, 0, "min") if planned_minutes is not None else none("Not in the recipe file")
        boil = sheet.boil
        if boil is None:
            return self.cell("Boil", planned, "", "", "No boil step ran.")
        if boil.hold is None:
            if boil.first is None:
                source = "No temperatures were logged during the boil."
            elif boil.target is None:
                source = "The boil step had no temperature target."
            else:
                source = f"The kettle didn't reach {self.target(boil.target, boil.vessel)} during the boil step."
            return self.cell("Boil", planned, none("Not reached") if boil.first is not None else "", "", source)
        low, high, until = boil.hold
        took = minutes(until) - minutes(boil.hit)
        diff = difference(took - planned_minutes, "min", 0) if planned_minutes is not None and took != planned_minutes \
            else ""
        source = (f'From {self.since(boil.hit)}, when the kettle reached {self.target(boil.target, boil.vessel)}, to '
                  f'{self.since(until)}. Kettle {low:.1f}–{high:.1f} {degrees(boil.vessel.unit)}.')
        return self.cell("Boil", planned, unit(took, 0, "min"), diff, source)

    # Timeline cards --------------------------------------------------------------------------------------------

    def card(self, group) -> dict:
        sheet = self.sheet
        readings = sorted(group["readings"], key=lambda reading: reading.t)
        first_t, last_t = readings[0].t, readings[-1].t
        when = self.since(first_t, last_t)
        vessels = ", ".join(group["vessels"]) + (" · no stage chosen" if group["no_stage"] else "")
        ph = [reading for reading in readings if reading.kind == "ph"]
        gravity = [reading for reading in readings if reading.kind == "gravity"]
        volume = [reading for reading in readings if reading.kind == "volume"]
        more, hero = [], ""
        if ph:
            hero = f'<span class="hl">pH</span>{pair([reading.value for reading in ph], 2)}'
            more.extend(self.volume_lines(volume))
        elif volume:
            hero = self.volume_hero(volume)
            first = volume[0]
            if first.temp is not None:
                more.append(f'{esc(first.vessel)} at {self.temp(first.temp, 0, first.series)}')
        gravity_lines = self.gravity_lines(gravity)
        if not hero and gravity_lines:
            hero, gravity_lines = gravity_lines[0], gravity_lines[1:]
        more[0:0] = gravity_lines
        xs = [sheet.x(moment[0].t) for moment in sheet.moments(readings)]
        return {"row": "top" if ph else "bottom", "title": group["title"], "when": when, "vessel": vessels,
                "hero": hero, "more": more, "xs": xs, "x": (min(xs) + max(xs)) / 2, "empty": False}

    def volume_hero(self, volume) -> str:
        if len({reading.unit for reading in volume}) == 1:
            word = self.volume(0, volume[0].unit)[1]
            return f'{pair([reading.value for reading in volume], 1)}<span class="u">{esc(word)}</span>'
        return AR.join(f'{reading.value:.1f}<span class="u">{esc(self.volume(0, reading.unit)[1])}</span>'
                       for reading in (volume[0], volume[-1]))

    def volume_lines(self, volume) -> list[str]:
        if not volume:
            return []
        if len({reading.unit for reading in volume}) == 1:
            return [f'{pair([reading.value for reading in volume], 1)} {esc(self.volume(0, volume[0].unit)[1])}']
        return [AR.join(f'{reading.value:.1f} {esc(self.volume(0, reading.unit)[1])}'
                        for reading in (volume[0], volume[-1]))]

    @staticmethod
    def gravity_lines(gravity) -> list[str]:
        lines = []
        brix = [reading for reading in gravity if reading.unit == "brix"]
        if brix:
            lines.append(f'{pair([reading.value for reading in brix], 1)} °Bx')
            if all(reading.sg is not None for reading in brix):
                lines.append("≈" + pair([reading.sg for reading in brix], 3))
        plato = [reading for reading in gravity if reading.unit == "plato"]
        if plato:
            lines.append(f'{pair([reading.value for reading in plato], 1)} °P')
        sg = [reading for reading in gravity if reading.unit == "sg"]
        if sg:
            lines.append(pair([reading.value for reading in sg], 3))
        return lines

    def cards(self) -> list[dict]:
        sheet = self.sheet
        found = [self.card(group) for group in sheet.groups]
        if not any(reading.stage == "transfer" for reading in sheet.readings):
            found.append({"row": "bottom", "title": STAGES["transfer"], "when": "Into the fermenter", "vessel": "",
                          "hero": "Nothing recorded", "more": ["No volume, gravity or pH was saved."],
                          "xs": [100.0], "x": 100.0, "empty": True})
        return found

    @staticmethod
    def crowded(row) -> str:
        if len(row) > LEADERS_WIDE:
            return " many"
        return " some" if len(row) > LEADERS_MEDIUM else ""

    @staticmethod
    def cards_html(row, label) -> str:
        """The cards of one row. A card's time is markup already, from since()."""
        items = []
        for card in row:
            more = "".join(f"<span>{line}</span>" for line in card["more"])
            items.append(f'<li class="card{" empty" if card["empty"] else ""}"><span class="ct">{esc(card["title"])}'
                         f'</span><span class="cw">{card["when"]}</span><span class="cv">{esc(card["vessel"])}'
                         f'</span><span class="hero">{card["hero"]}</span><span class="more">{more}</span></li>')
        return f'<ol class="cards" style="--n:{len(row)}" aria-label="{label}">{"".join(items)}</ol>'

    @staticmethod
    def leaders(row, down) -> str:
        paths = []
        for index, card in enumerate(row):
            centre, dots = (index + .5) / len(row) * 1000, card["x"] * 10
            start, finish = (centre, dots) if down else (dots, centre)
            cls = ' class="none"' if card["empty"] else ""
            paths.append(f'<path{cls} d="M{start:.1f} 0C{start:.1f} {LEADER_HEIGHT * .55:.1f} {finish:.1f} '
                         f'{LEADER_HEIGHT * .45:.1f} {finish:.1f} {LEADER_HEIGHT}"/>')
        return (f'<svg class="lead" viewBox="0 0 1000 {LEADER_HEIGHT}" preserveAspectRatio="none" aria-hidden="true">'
                f'{"".join(paths)}</svg>')

    @staticmethod
    def dots(row) -> str:
        found = []
        for card in row:
            if len(card["xs"]) > 1:
                low, high = min(card["xs"]), max(card["xs"])
                found.append(f'<span class="rng" style="left:{low:.3f}%;width:{high - low:.3f}%"></span>')
            hollow = " hollow" if card["empty"] else ""
            found.extend(f'<span class="dot{hollow}" style="left:{x:.3f}%"></span>' for x in card["xs"])
        return "".join(found)

    @staticmethod
    def trow(cls, inner, label="", hidden=False) -> str:
        aria = ' aria-hidden="true"' if hidden else ""
        return f'<div class="trow {cls}"{aria}><div class="yl">{label}</div><div class="plot">{inner}</div></div>'

    # Ribbon, graphs and axis -----------------------------------------------------------------------------------

    def ribbon(self) -> str:
        sheet, found = self.sheet, []
        for segment in sheet.segments:
            if segment.left_out:
                count = minutes(segment.end) - minutes(segment.start)
                found.append(f'<span class="bl" style="left:{(segment.x0 + segment.x1) / 2:.3f}%">{count // 60} h<br>'
                             f'{count % 60:02d} min</span>')
                continue
            for step in sheet.steps:
                start, end = max(step.start, segment.start), min(step.end, segment.end)
                if end <= start:
                    continue
                x0, x1 = sheet.x(start), sheet.x(end)
                # Names show where they fit at the widest layout; narrow screens hide them in CSS.
                name = (f'<i>{esc(step.name)}</i>'
                        if (x1 - x0) / 100 * 1180 >= 14 + 6.8 * len(f"{step.n} {step.name}") else "")
                found.append(f'<span class="sb{" alt" if step.n % 2 else ""}" style="left:{x0:.3f}%;width:'
                             f'{x1 - x0:.3f}%"><b>{step.n}</b>{name}</span>')
        return "".join(found)

    @staticmethod
    def scale(values) -> tuple[int, int, int]:
        """Steps of 5, 10, 20, 25 or 50 degrees, the smallest giving at most five intervals, with 1 degree to spare."""
        low, high = min(values), max(values)
        for factor in (1, 10, 100, 1000, 10000):
            for base in (5, 10, 20, 25, 50):
                size = base * factor
                if (high - low) / size <= 5:
                    return math.floor((low - 1) / size) * size, math.ceil((high + 1) / size) * size, size
        return math.floor(low) - 1, math.ceil(high) + 1, max(1, math.ceil((high - low) / 5))

    def graph(self, vessel, index) -> str:
        sheet = self.sheet
        visible = sheet.visible
        logged = []
        for segment in visible:
            values = vessel.range(segment.start, segment.end)
            if values:
                logged.extend(values)
        targets = [step.target for step in sheet.steps if step.vessel is vessel and step.target is not None
                   and any(step.start < segment.end and step.end > segment.start for segment in visible)]
        low, high, size = self.scale(logged + targets) if logged or targets else (0, 100, 25)
        y = lambda value: (high - value) / (high - low) * 100
        main = max(visible, key=lambda segment: segment.end - segment.start, default=None)
        cells = []
        for segment in sheet.segments:
            if segment.left_out:
                cells.append('<div class="brk"></div>')
                continue
            start, end = segment.start, segment.end
            width = (end - start) or 1.0
            x = lambda t: (t - start) / width * 1000
            first, last = vessel.window(start, end)
            svg = [f'<path class="grid" d="M0 {y(value):.3f}H1000"/>' for value in range(low, high + 1, size)]
            for gap_start, gap_end in sheet.gaps(vessel.times, first, last, start, end):
                svg.append(f'<rect class="gap" x="{x(gap_start):.2f}" y="0" width="{x(gap_end) - x(gap_start):.2f}" '
                           'height="100"/>')
            svg.extend(f'<path class="step" d="M{x(step.start):.2f} 0V100"/>' for step in sheet.steps
                       if start < step.start < end)
            labels, previous = [], None
            for step in sheet.steps:
                if step.vessel is not vessel or step.target is None or not (step.start < end and step.end > start):
                    continue
                left, right = max(step.start, start), min(step.end, end)
                svg.append(f'<path class="{"bp" if step.is_boil else "sv"}" d="M{x(left):.2f} {y(step.target):.3f}'
                           f'H{x(right):.2f}"/>')
                if step.target != previous:
                    measured = vessel.at(left + 30)
                    below = " below" if measured is not None and measured > step.target else ""
                    labels.append(f'<span class="tgl{" bp" if step.is_boil else ""}{below}" style="left:'
                                  f'{x(left) / 10:.2f}%;top:{y(step.target):.2f}%">{trim(step.target)}</span>')
                previous = step.target
            line, before = [], None
            for t, value in sheet.thin(vessel.times, vessel.values, first, last, start, end):
                line.append(f'{"M" if before is None or t - before > LOG_GAP_SECONDS else "L"}{x(t):.2f} {y(value):.3f}')
                before = t
            if line:
                svg.append(f'<path class="pv" d="{" ".join(line)}"/>')
            if segment is main:
                label = (f'role="img" aria-labelledby="g{index}-t g{index}-d"><title id="g{index}-t">'
                         f'{esc(vessel.label)} temperature</title><desc id="g{index}-d">'
                         f'{esc(self.description(vessel, start, end))}</desc>')
            else:
                label = 'aria-hidden="true">'
            cells.append(f'<div class="seg"><svg viewBox="0 0 1000 100" preserveAspectRatio="none" {label}'
                         f'{"".join(svg)}</svg>{"".join(labels)}</div>')
        ticks = "".join(f'<span style="top:{y(value):.2f}%">{value}</span>' for value in range(low, high + 1, size))
        columns = " ".join(f"minmax(0,{(segment.x1 - segment.x0) * 10:.2f}fr)" for segment in sheet.segments)
        return (f'<div class="vessel"><h3>{esc(vessel.label)}</h3><div class="trow graph"><div class="yl" '
                f'aria-hidden="true">{ticks}</div><div class="plot"><div class="cells" '
                f'style="grid-template-columns:{columns}">{"".join(cells)}</div></div></div></div>')

    def description(self, vessel, start, end) -> str:
        """A graph's description for screen readers, as plain text."""
        values = vessel.range(start, end)
        stretch = f"{vessel.label}, {self.since(start, markup=False)} to {self.since(end, markup=False)}"
        if values is None:
            return f"{stretch}: no temperatures logged."
        held = [f"{step.name} {self.target(step.target, vessel)}" for step in self.sheet.steps
                if step.vessel is vessel and step.hold]
        return (f"{stretch}: between {values[0]:.0f} and {values[1]:.0f} {degrees(vessel.unit)}."
                + (f" Reached {', '.join(held)}." if held else ""))

    def axis(self) -> str:
        sheet = self.sheet
        found = ['<span class="l" style="left:0%">0:00</span>']
        for segment in sheet.left_out:
            if segment.end < sheet.axis_end - 1:
                found.append(f'<span class="bx" style="left:{(segment.x0 + segment.x1) / 2:.3f}%">left out</span>')
        for hour, x, index in sheet.ticks():
            cls = ("odd" if index % 2 else "even") + (" late" if x > 75 else "")
            found.append(f'<span class="{cls}" style="left:{x:.3f}%">{hour}:00</span>')
        found.append(f'<span class="r" style="left:100%">Close {hm(sheet.close)}</span>')
        return "".join(found)

    def key(self) -> str:
        sheet = self.sheet
        items = [("pv", "Measured")] if any(vessel.times for vessel in sheet.vessels) else []
        if any(step.target is not None and step.vessel is not None and not step.is_boil for step in sheet.steps):
            items.append(("sv", f"Recipe target, {self.deg}" if self.deg != "°" else "Recipe target"))
        if any(step.is_boil and step.target is not None and step.vessel is not None for step in sheet.steps):
            items.append(("bp", "Boil point"))
        if sheet.readings or not any(reading.stage == "transfer" for reading in sheet.readings):
            items.append(("dt", "Reading saved"))
        if sheet.left_out:
            items.append(("ht", "Left out"))
        if any(sheet.gaps(vessel.times, *vessel.window(segment.start, segment.end), segment.start, segment.end)
               for vessel in sheet.vessels for segment in sheet.visible):
            items.append(("gp", "No log"))
        return ('<p class="key" aria-hidden="true">'
                + "".join(f'<span class="k {cls}">{label}</span>' for cls, label in items) + "</p>")

    def caption(self) -> str:
        sheet, parts = self.sheet, []
        lost, missing = sheet.lost_start, sheet.no_file
        if lost:
            starts = sorted((vessel.starts, vessel.label) for vessel in lost if vessel.starts is not None)
            logged = [vessel for vessel in sheet.vessels if not vessel.no_file]
            everything = len(lost) > 1 and len(lost) == len(logged)
            sentence = ("Temperatures from the start of this brew are gone" + (
                "" if everything else f" for {esc(joined([vessel.label for vessel in lost]))}"
            ) + ": CraftBeerPi had already deleted its oldest log files.")
            if len(lost) == 1 and starts:
                sentence += f" Its log starts at {self.since(starts[0][0])}."
            elif starts:
                # Each vessel follows its time with "for", since a real brew's time of day is in brackets.
                listed = joined([f"{self.since(t)} for {esc(label)}" for t, label in starts])
                sentence += f" {'The' if everything else 'Their'} logs start at {listed}."
            parts.append(f'<p>{sentence} To keep more next time, raise "Old log files kept" (SENSOR_LOG_BACKUP_COUNT) '
                         "in CraftBeerPi's settings.</p>")
        if missing:
            one = len(missing) == 1
            parts.append(f"<p>No temperatures were logged for {esc(joined([vessel.label for vessel in missing]))}: "
                         f"CraftBeerPi had no {'log file for it' if one else 'log files for them'}.</p>")
        if sheet.left_out:
            items = "".join(f"<li>{self.left_out_item(segment)}</li>" for segment in sheet.left_out)
            parts.append(f"<p>Left out of the graphs to keep the steps readable (hatched):</p><ul>{items}</ul>")
        estimated = [reading for reading in sheet.readings if reading.unit == "brix" and reading.sg is not None]
        if estimated:
            factors = sorted({reading.wort_factor for reading in estimated if reading.wort_factor is not None})
            sentence = "<b>≈</b> marks an SG worked out from refractometer Brix"
            if factors:
                sentence += (f" with your wort correction factor, {trim(factors[0], 3)}" if len(factors) == 1 else
                             f" with your wort correction factors, {joined([trim(value, 3) for value in factors])}")
            clauses = []
            if any(reading.wort_factor is None for reading in estimated):
                clauses.append("no wort correction factor was set" + (" for some readings" if factors else ""))
            if any(not reading.compensation_confirmed for reading in estimated):
                clauses.append("the refractometer's temperature compensation wasn't confirmed")
            parts.append(f"<p>{sentence}." + (f" It's rough: {', and '.join(clauses)}." if clauses else "") + "</p>")
        return f'<figcaption>{"".join(parts)}</figcaption>' if parts else ""

    def left_out_item(self, segment) -> str:
        sheet = self.sheet
        start, end = segment.start, segment.end
        running = [step for step in sheet.steps if step.start < end and step.end > start]
        finish = f"Close at {self.since(end)}" if end >= sheet.axis_end - 1 else self.since(end)
        if running:
            readings = [(vessel, vessel.at(end - 30)) for vessel in sheet.vessels]
            temps = "; ".join(f"{esc(vessel.label)} {self.temp(value, 0, vessel)}" for vessel, value in readings
                              if value is not None)
            what = f"step {running[0].n}, {esc(running[0].name)}, was running and nothing was recorded."
            if temps:
                what += f" From when each log starts until {self.since(end)}: {temps}."
        else:
            done = sheet.recipe_done
            what = ("the recipe had finished and nothing was recorded." if done is not None and start >= done
                    else "no step was running and nothing was recorded.")
            changes = [(vessel, vessel.at(start + 30), vessel.at(end - 30)) for vessel in sheet.vessels]
            changes = [(vessel, before, after) for vessel, before, after in changes
                       if before is not None and after is not None]
            if changes:
                cooled = all(after <= before for _, before, after in changes)
                listed = "; ".join(f"{esc(vessel.label)} {before:.0f} → {after:.0f} {degrees(vessel.unit)}"
                                   for vessel, before, after in changes)
                what += f" The vessels {'cooled' if cooled else 'changed'}: {listed}."
        return f"<b>{self.since(start)} to {finish}</b>, {span(start, end)}: {what}"

    def timeline(self) -> str:
        cards = self.cards()
        top = [card for card in cards if card["row"] == "top"]
        bottom = [card for card in cards if card["row"] == "bottom"]
        rows = [self.key()]
        if top:
            crowded = self.crowded(top)
            rows += [self.trow("cards" + crowded, self.cards_html(top, "Readings with pH")),
                     self.trow("leaders" + crowded, self.leaders(top, True), hidden=True),
                     self.trow("dots", self.dots(top), hidden=True)]
        rows.append(self.trow("ribbon", self.ribbon(), '<span class="rl">Step</span>', hidden=True))
        rows += [self.graph(vessel, index) for index, vessel in enumerate(self.sheet.vessels, 1)]
        rows.append(self.trow("axis", self.axis(), '<span class="rl">h:mm</span>', hidden=True))
        if bottom:
            crowded = self.crowded(bottom)
            rows += [self.trow("dots", self.dots(bottom), hidden=True),
                     self.trow("leaders" + crowded, self.leaders(bottom, False), hidden=True),
                     self.trow("cards" + crowded, self.cards_html(bottom, "Volumes and the transfer"))]
        figure = f'<figure class="tl"><div class="tl-body">{"".join(rows)}</div>{self.caption()}</figure>'
        return box("Timeline and temperatures", figure, self.timeline_aside(), cls="timeline")

    def timeline_aside(self) -> str:
        """Where 0:00 is, or how fast a simulator's clock ran: printed, the timeline starts its own page, away from the
        header."""
        sheet = self.sheet
        if sheet.simulator:
            faster = sheet.rate >= 1
            factor = trim(sheet.rate if faster else 1 / sheet.rate, 1)
            label = f"h:mm since the start · CraftBeerPi's clock ran {factor}× {'faster' if faster else 'slower'}"
        else:
            start = self.time_text(sheet.local(sheet.start_wall))
            label = f"h:mm since the start at {esc(start.replace(' ', chr(160)))}"
        return label + (f" · {self.deg}" if self.deg != "°" else "")

    # Malt and liquor -------------------------------------------------------------------------------------------

    def malt(self) -> str:
        sheet, recipe = self.sheet, self.sheet.recipe
        head = ('<thead><tr><th scope="col" class="n">Amount</th><th scope="col">Malt or adjunct</th>'
                '<th scope="col" class="n">Colour</th></tr></thead>')
        if recipe is None or not recipe["fermentables"]:
            body = '<tbody><tr><td colspan="3" class="nr">Not in the recipe file</td></tr></tbody>'
            foot = "BrewScribe doesn't record grain weights."
        else:
            rows = []
            for item in recipe["fermentables"]:
                amount = item["amount_text"].replace("lbs", "lb") if item["amount_text"] else sheet.mass(item["kilograms"])
                colour = item["colour_text"] or (
                    f'{trim(item["colour_lovibond"])} °L' if item["colour_lovibond"] is not None else "")
                rows.append(f'<tr><td class="n v">{esc(amount)}</td><th scope="row">{esc(item["name"])}</th>'
                            f'<td class="n">{esc(colour)}</td></tr>')
            body = f'<tbody>{"".join(rows)}</tbody>'
            kilograms = sum(item["kilograms"] or 0 for item in recipe["fermentables"])
            total = (f"{trim(kilograms / 0.45359237, 1)} lb ({kilograms:.2f} kg)" if sheet.us_units
                     else f"{kilograms:.2f} kg")
            foot = f"Total {total}, from the recipe. BrewScribe doesn't record grain weights."
        return box("Malt and adjuncts", f'<table class="sheet malt">{head}{body}</table><p class="foot">{foot}</p>',
                   cls="malt-box")

    def recipe_temp(self, shown) -> str:
        """A temperature the file writes with its unit ("134.6 F"), in the brewery's unit."""
        value, written = shown
        wanted = self.sheet.recipe_temperature_unit
        if wanted in {"c", "f"} and written != wanted:
            value = value * 9 / 5 + 32 if wanted == "f" else (value - 32) * 5 / 9
            written = wanted
        return f"{trim(value)} {degrees(written)}"

    def recipe_target(self, value) -> str:
        return f"{trim(value)} {degrees(self.sheet.recipe_temperature_unit)}"

    def quoted(self, step, litres) -> str:
        """The strike or sparge volume as the file writes it, "33.04 qt"; otherwise in the sheet's units."""
        if step["infuse_text"]:
            return step["infuse_text"]
        return f"{litres / 0.946352946:.2f} qt" if self.sheet.us_units else f"{litres:.2f} L"

    def ratio(self, litres) -> str:
        """Strike volume over grain weight. BeerXML's own WATER_GRAIN_RATIO isn't used: it can disagree with both."""
        fermentables = self.sheet.recipe["fermentables"]
        kilograms = sum(item["kilograms"] or 0 for item in fermentables if item["type"] in MASHED) or sum(
            item["kilograms"] or 0 for item in fermentables)
        if not kilograms:
            return ""
        if self.sheet.us_units:
            return f"{(litres / 0.946352946) / (kilograms / 0.45359237):.2f} qt/lb"
        return f"{litres / kilograms:.2f} L/kg"

    def liquor(self) -> str:
        sheet, recipe = self.sheet, self.sheet.recipe
        missing = none("Not in the recipe file")
        word = sheet.volume_word
        boil = sheet.boil
        mashing = [step for step in sheet.steps if boil is None or step.start < boil.start]
        mash_step = next((step for step in mashing if step.is_mash_in), None) or next(iter(mashing), None)
        mash_vessel = mash_step.vessel_name if mash_step else ""
        # A Sparge water volume is what went from the HLT into the mash tun, never what a vessel held.
        measured = next((reading for reading in sheet.readings
                         if reading.kind == "volume" and mash_vessel and reading.vessel == mash_vessel
                         and reading.stage != SPARGE_WATER), None)
        first = recipe["mash_steps"][0] if recipe and recipe["mash_steps"] else None
        planned_volume = None
        if first is None:
            planned_temp = planned_html = missing
        else:
            mash_temp = sheet.recipe_temperature(first["step_temp_c"])
            strike = self.recipe_temp(first["infuse_temp"]) if first["infuse_temp"] else ""
            if strike and mash_temp is not None:
                planned_temp = f"{esc(strike)}, for a {esc(self.recipe_target(mash_temp))} mash"
            elif mash_temp is not None:
                planned_temp = f"For a {esc(self.recipe_target(mash_temp))} mash"
            else:
                planned_temp = esc(strike) if strike else missing
            litres = first["infuse_litres"]
            if litres is None:
                planned_html = missing
            else:
                planned_volume = sheet.volume_from_litres(litres)
                note = " · ".join(part for part in (f"{esc(self.quoted(first, litres))} in the recipe",
                                                    self.ratio(litres)) if part)
                planned_html = f'{planned_volume:.1f} {word}<span class="vs">{note}</span>'
        if measured is not None:
            temp = (f"{esc(measured.vessel)} at {self.temp(measured.temp, 0, measured.series)} when you measured"
                    if measured.temp is not None else none("Not logged"))
            value, shown = self.volume(measured.value, measured.unit)
            more = ""
            if planned_volume is not None and shown == word:
                change = value - planned_volume
                more = f' · {abs(change):.1f} {esc(shown)} {"more" if change > 0 else "less"} than planned'
            volume_html = (f'{value:.1f} {esc(shown)}<span class="vs">{esc(measured.vessel)}, '
                           f'{self.since(measured.t)}{more}</span>')
        else:
            temp, volume_html = none("Not logged"), none("Not recorded")
        sparge_planned_temp = missing
        if recipe is not None and recipe["sparge_temp_c"] is not None:
            sparge_planned_temp = esc(self.recipe_target(sheet.recipe_temperature(recipe["sparge_temp_c"])))
        sparge = recipe["sparge_step"] if recipe else None
        if sparge is not None:
            litres = sparge["infuse_litres"]
            sparge_volume = (f'{sheet.volume_from_litres(litres):.1f} {word}<span class="vs">'
                             f'{esc(self.quoted(sparge, litres))} in the recipe\'s {esc(sparge["name"])} step; the file '
                             'gives no other sparge volume</span>')
        else:
            sparge_volume = missing
        sparge_step = next((step for step in sheet.steps if step.is_sparge), None) or next(
            (step for step in sheet.steps if "sparge" in step.name.lower()), None)
        if sparge_step is not None and sparge_step.hold is not None:
            low, high, until = sparge_step.hold
            sparge_temp = (f"{esc(sparge_step.vessel_name)} held {low:.1f}–{high:.1f} {degrees(sparge_step.vessel.unit)} "
                           f"for {span(sparge_step.hit, until)} in step {sparge_step.n}")
        else:
            sparge_temp = none("Not logged")
        sparged = sheet.stage_readings(SPARGE_WATER, "volume")
        rows = [
            ("Mash liquor", "strike water", planned_temp, planned_html),
            (None, None, temp, volume_html),
            ("Sparge liquor", "", sparge_planned_temp, sparge_volume),
            (None, None, sparge_temp, self.sparge_water(sparged[-1]) if sparged else none("Not recorded")),
        ]
        body = []
        for name, sub, temperature, volume in rows:
            head = (f'<th scope="rowgroup" rowspan="2" class="lq">{name}'
                    f'{f"<span class=vs>{sub}</span>" if sub else ""}</th>') if name else ""
            which = "Planned" if name else "Brewed"
            body.append(f'<tr class="{which.lower()}">{head}<td class="pb">{which}</td><td data-l="Temperature">'
                        f'{temperature}</td><td class="n v" data-l="Volume">{volume}</td></tr>')
        table = ('<table class="sheet liq"><thead><tr><th scope="col">Liquor</th><th scope="col"><span class="sr">'
                 'Planned or brewed</span></th><th scope="col">Temperature</th><th scope="col" class="n">Volume</th>'
                 f'</tr></thead><tbody>{"".join(body[:2])}</tbody><tbody>{"".join(body[2:])}</tbody></table>')
        return box("Liquor", f'{self.water_band()}{table}<p class="foot">{self.liquor_foot()}</p>', cls="liquor-box")

    def sparge_water(self, reading) -> str:
        """The Sparge liquor's brewed volume: the latest Sparge water reading that stands, which is the water that went
        from the HLT into the mash tun, with the HLT's levels before and after the sparge when it was worked out from
        them, and when it was saved."""
        shown = self.volume(reading.value, reading.unit)[1]
        levels = sparge_levels(reading.entry.data)
        value, *before_after = as_saved(reading.value, *(levels or ()))
        line = (f"{esc(reading.vessel)} {before_after[0]}{AR}{before_after[1]} {esc(shown)}, " if levels else "")
        return f'{value} {esc(shown)}<span class="vs">{line}{self.since(reading.t)}</span>'

    def liquor_foot(self) -> str:
        sheet, recipe = self.sheet, self.sheet.recipe
        parts = []
        filled = sheet.stage_readings("strike_water", "volume")
        if filled:
            # The latest that stands, as Brew Day and CraftBeerPi's figures take the HLT's fill.
            reading = filled[-1]
            value, shown = self.volume(reading.value, reading.unit)
            sentence = (f'{esc(reading.vessel)} filled with {value:.1f} {esc(shown)} at {stage("HLT water prep")}, '
                        f'{self.since(reading.t)}')
            sentence += (f", at {self.temp(reading.temp, 0, reading.series)}." if reading.temp is not None
                         else "; its temperature wasn't logged then.")
            parts.append(sentence)
        recorded = [
            f'{esc(self.amount(entry))} {esc(text(entry.data.get("name")))} at '
            + (f'{stage(STAGES[entry.data["measurement_stage"]])}, ' if entry.data.get("measurement_stage") in STAGES
               else "") + self.since(entry.t)
            for entry in sheet.additions if entry.data.get("addition_type") == "water"
        ]
        if recipe is None:
            planned_text = "not in the recipe file"
        else:
            planned = [" ".join(part for part in (sheet.misc_amount(misc), misc["name"]) if part)
                       for misc in recipe["miscs"] if water_treatment(misc) and misc["name"]]
            planned_text = f"planned in the recipe, {esc(joined(planned))}" if planned else "none planned in the recipe"
        recorded_text = f"recorded, {joined(recorded)}" if recorded else "none recorded"
        parts.append(f"Water treatment: {planned_text}, {recorded_text}.")
        return " ".join(parts)

    @staticmethod
    def amount(entry) -> str:
        """An addition's amount as saved: "3.00 oz", "1 tablet"."""
        quantity = text(entry.data.get("quantity_input")).strip()
        amount = number(entry.data.get("amount"))
        written = text(entry.data.get("unit"))
        if written.casefold() in {"tablet", "tablets"} and amount is not None:
            return f"{trim(amount, 3)} tablet{'' if amount == 1 else 's'}"
        return quantity or (f"{trim(amount, 3)} {written}".strip() if amount is not None else "")

    # Schedules -------------------------------------------------------------------------------------------------

    def recipe_text(self, step) -> str:
        temp = None if step.target is None else self.target(step.target, step.vessel)
        time = None if step.timer is None else f"{trim(step.timer)} min"
        if step.is_mash_in:
            return f"{temp}, then add the malt" if temp else "Add the malt"
        if step.is_boil:
            return "Boil" + (f", {temp}" if temp else "") + (f" · {time}" if time else "")
        if step.is_sparge:
            return "Sparge water" + (f" {temp}" if temp else "") + (f" · {time}" if time else "")
        if step.is_message:
            message = text(step.props.get("Notification")).strip()
            message = re.sub(r"(\d+(?:\.\d+)?)\s*°?\s*([FC])\b", r"\1 °\2", message)
            message = re.sub(r"\.\s+Then\b", ", then", message)
            message = re.sub(r"\bCool down to\b", "Cool to", message)
            return message.rstrip(". ")
        return " · ".join(part for part in (temp, time) if part)

    def result(self, step) -> str:
        vessel, target = step.vessel, step.target
        name = esc(step.vessel_name or (vessel.label if vessel else ""))
        message = "CraftBeerPi only showed a message; it doesn't hold a temperature."
        if step.first is None:
            return message if step.is_message else "No temperatures logged."
        symbol = degrees(vessel.unit)
        ran = f"{name} {step.first:.0f} → {step.last:.0f} {symbol} while it ran"
        if step.is_message:
            words = f"{message} {ran}"
            goal = re.search(r"(\d+(?:\.\d+)?)\s*°?\s*[FC]\b", text(step.props.get("Notification")))
            if goal:
                value = float(goal.group(1))
                words += (f": {'still above' if step.last > value else 'down to'} {self.target(value, vessel)} when the "
                          f"step ended, at {self.since(step.end)}")
            return words + "."
        if target is None:
            return f"No temperature target. {ran}."
        if step.hit is None:
            if not step.covered:
                return (f"Not reached in the kept log: {name} {step.first:.0f} {symbol} from {self.since(vessel.starts)}, "
                        "when its log starts, to the end of the step.")
            return f"Not reached: {ran}."
        low, high, until = step.hold
        reached = self.target(target, vessel)
        if step.is_boil:
            return (f"Reached {reached} after {span(step.start, step.hit)}, at {self.since(step.hit)}; "
                    f"{low:.1f}–{high:.1f} {symbol} for {span(step.hit, until)}, to {self.since(until)}.")
        words = (f"Reached {reached} after {span(step.start, step.hit)}; held {low:.1f}–{high:.1f} {symbol} for "
                 f"{span(step.hit, until)}")
        if step.end - until > 60:
            words += (f", then {'fell' if step.last < target else 'rose'} to {self.temp(step.last, 0, vessel)} by the "
                      "end of the step")
        return words + "."

    def step_row(self, step) -> str:
        mark = check("Done") if step.status == "D" else unchecked("Not done")
        took = (f"Still running at Close, after {span(step.start, step.end)}." if step.status == "A"
                else f"Took {span(step.start, step.end)}.")
        vessel = f'<span class="vs">{esc(step.vessel_name)}</span>' if step.vessel_name else ""
        return (f'<tr class="stp"><td class="c">{mark}</td><th scope="row" class="t">{self.since(step.start)}</th>'
                f'<td class="w"><b>{step.n} {esc(step.name)}</b>{vessel}</td><td class="p">'
                f'{esc(self.recipe_text(step))}</td><td class="nt"><span class="took">{took}</span> {self.result(step)}'
                '</td></tr>')

    def addition_row(self, item) -> str:
        form = f' <span class="form">{esc(item["form"])}</span>' if item["form"] else ""
        when = f'<span class="vs">{esc(item["when"])}</span>' if item["when"] else ""
        if item["recorded"]:
            mark = check("Recorded")
            what = f'<td class="nt">Added {joined([self.added(entry) for entry in item["recorded"]])}</td>'
        else:
            mark, what = unchecked(), '<td class="nt none">Not recorded</td>'
        time = self.since(item["due"]) if item["due"] is not None else ""
        return (f'<tr class="add"><td class="c">{mark}</td><th scope="row" class="t">{time}</th><td class="w">'
                f'<b>{esc(item["name"])}</b>{form}</td><td class="p">{esc(item["plan"])}{when}</td>{what}</tr>')

    def added(self, entry) -> str:
        return f"{esc(self.amount(entry))} at {self.since(entry.t)}"

    def unmatched_row(self, entry) -> str:
        note = "Not in the recipe" if self.sheet.recipe is not None else "Not in the recipe file"
        return (f'<tr class="add"><td class="c">{check("Recorded")}</td><th scope="row" class="t">{self.since(entry.t)}</th>'
                f'<td class="w"><b>{esc(text(entry.data.get("name")))}</b></td><td class="p none">{note}</td>'
                f'<td class="nt">Added {self.added(entry)}</td></tr>')

    def schedule(self, rows, foot) -> str:
        head = ('<thead><tr><th scope="col" class="c"><span class="sr">Done or recorded</span>✓</th><th scope="col" '
                'class="t">Since start</th><th scope="col">Step or addition</th><th scope="col">Recipe</th><th scope="col">'
                'What happened</th></tr></thead>')
        return (f'<table class="sheet sched{self.days}">{head}<tbody>{"".join(rows)}</tbody></table>'
                + (f'<p class="foot">{foot}</p>' if foot else ""))

    def in_boil(self, t) -> bool:
        return self.sheet.boil is not None and t >= self.sheet.boil.start

    def mash_schedule(self) -> str:
        sheet, boil = self.sheet, self.sheet.boil
        steps = [step for step in sheet.steps if boil is None or step.start < boil.start]
        rows = [(step.start, 0, self.step_row(step)) for step in steps]
        rows += [(entry.t, 1, self.unmatched_row(entry)) for entry in self.unmatched if not self.in_boil(entry.t)]
        rows.sort(key=lambda row: (row[0], row[1]))
        cells = [row[2] for row in rows] or [
            '<tr><td colspan="5" class="nr">No recipe steps were recorded for this brew.</td></tr>']
        foot = ""
        if boil is not None and steps:
            stopped = max(step.end for step in steps)
            if boil.start - stopped > STEP_GAP_SECONDS:
                foot = (f"No step ran for {span(stopped, boil.start)}, from {self.since(stopped)} to "
                        f"{self.since(boil.start)}, before the boil.")
        return box("Mash and sparge schedule", self.schedule(cells, foot), "✓ = CraftBeerPi marked it done",
                   cls="mash-sched")

    def boil_schedule(self) -> str:
        sheet, recipe, boil = self.sheet, self.sheet.recipe, self.sheet.boil
        rows = [] if boil is None else [(step.start, 0, self.step_row(step)) for step in sheet.steps
                                         if step.start >= boil.start]
        rows += [(item["due"] if item["due"] is not None else math.inf, 1, self.addition_row(item))
                 for item in self.planned]
        rows += [(entry.t, 1, self.unmatched_row(entry)) for entry in self.unmatched if self.in_boil(entry.t)]
        rows.sort(key=lambda row: (row[0], row[1]))
        cells = [row[2] for row in rows]
        if recipe is None:
            cells.append('<tr><td colspan="5" class="nr">Planned additions: not in the recipe file</td></tr>')
        elif not cells:
            cells.append('<tr><td colspan="5" class="nr">No boil step ran and no additions were planned.</td></tr>')
        parts = []
        if sheet.recipe_done is not None:
            parts.append(f"Recipe finished at {self.since(sheet.recipe_done)}.")
        if recipe is not None and recipe["ibu"] is not None:
            method = f" ({esc(recipe['ibu_method'])})" if recipe["ibu_method"] else ""
            parts.append(f"Bitterness planned: {trim(recipe['ibu'])} IBU{method}.")
        if any(item["use"] == "boil" and item["due"] is not None for item in self.planned):
            parts.append("Addition times count down from when the kettle reached its boil temperature."
                         if boil.hit is not None else "Addition times count down from the start of the boil step.")
        return box("Boil schedule", self.schedule(cells, " ".join(parts)), "☐ = no addition recorded")

    # Readings tables -------------------------------------------------------------------------------------------

    def readings_table(self, keys, phase) -> str:
        sheet, body = self.sheet, []
        for key in keys:
            if key == NO_STAGE:
                groups = [group for group in sheet.groups if group["no_stage"] and group["phase"] == phase]
            else:
                groups = [group for group in sheet.groups if not group["no_stage"] and group["key"] == key]
                if not groups and key not in SHOWN_WITH_READINGS:
                    body.append(f'<tbody class="empty"><tr><th scope="rowgroup" class="sg">{esc(STAGES[key])}</th>'
                                '<td colspan="5" class="nr">Nothing recorded</td></tr></tbody>')
            body.extend(self.group_rows(group) for group in groups)
        head = ('<thead><tr><th scope="col" class="sg">Stage</th><th scope="col" class="t">Since start</th><th scope="col" '
                'class="n vt">Vessel temp</th><th scope="col" class="n vol">Volume <span class="u">'
                f'{esc(sheet.volume_word)}</span></th><th scope="col" class="n g">Gravity</th><th scope="col" '
                'class="n ph">pH</th></tr></thead>')
        return f'<table class="sheet rd{self.days}">{head}{"".join(body)}</table>'

    def group_rows(self, group) -> str:
        sheet, moments = self.sheet, group["moments"]
        vessels = ", ".join(group["vessels"]) + (" · no stage chosen" if group["no_stage"] else "")
        head = (f'<th scope="rowgroup" class="sg" rowspan="{len(moments)}">{esc(group["title"])}'
                f'<span class="vs">{esc(vessels)}</span></th>')
        lines = []
        for index, moment in enumerate(moments):
            cells = {"volume": "", "gravity": "", "ph": ""}
            for reading in moment:
                if reading.kind == "volume":
                    shown = VOLUME_UNITS.get(reading.unit, reading.unit)
                    cells["volume"] = (f"{reading.value:.1f}" if shown == sheet.volume_word
                                       else f'{reading.value:.1f}<span class="u">{esc(shown)}</span>')
                elif reading.kind == "ph":
                    cells["ph"] = f"{reading.value:.2f}"
                elif reading.unit == "brix":
                    estimate = f' <span class="est">≈{reading.sg:.3f}</span>' if reading.sg is not None else ""
                    cells["gravity"] = f'{reading.value:.1f}<span class="u">°Bx</span>{estimate}'
                elif reading.unit == "plato":
                    cells["gravity"] = f'{reading.value:.1f}<span class="u">°P</span>'
                else:
                    cells["gravity"] = f"{reading.value:.3f}"
            first = moment[0]
            temp = (f'{first.temp:.0f}<span class="u">{degrees(first.series.unit)}</span>' if first.temp is not None
                    else none("not logged"))
            lines.append(f'<tr>{head if index == 0 else ""}<th scope="row" class="t">{self.since(first.t)}</th><td class="n vt">'
                         f'{temp}</td><td class="n vol">{cells["volume"]}</td><td class="n g">{cells["gravity"]}</td>'
                         f'<td class="n ph">{cells["ph"]}</td></tr>')
        return f'<tbody>{"".join(lines)}</tbody>'

    # Notes and the record --------------------------------------------------------------------------------------

    # Fermentation and packaging: BeerSmith's plan after knock out ----------------------------------------------

    def plan_date(self, days) -> str:
        """The day the log closed plus the planned days, as a date: "Mon 23 Nov", with the year when it isn't the year
        the brew started. Closing the log ends the brew day, after knock out, when the yeast goes in."""
        sheet = self.sheet
        start, closed = sheet.local(sheet.start_wall), sheet.local(sheet.close_wall)
        if closed is None:
            return ""
        moment = closed + timedelta(days=days)
        shown = date_text(moment)
        return shown[:-5] if start is not None and moment.year == start.year else shown

    def plan_temperature(self, celsius) -> str:
        """A planned temperature in the recipe's unit, as the sheet's other recipe temperatures: "65 °F"."""
        value = self.sheet.recipe_temperature(celsius)
        return "" if value is None else f"{trim(value)} {degrees(self.sheet.recipe_temperature_unit)}"

    def plan_days(self, days, celsius) -> str:
        """"10 days at 65 °F", or "1 day" with no temperature."""
        count = trim(days)
        shown = f"{count} day{'' if count == '1' else 's'}"
        temperature = self.plan_temperature(celsius)
        return f"{shown} at {temperature}" if temperature else shown

    def plan_rows(self):
        """BeerSmith's plan after knock out, in brewing order, as (stage, plan, dates, kind) rows: each fermentation
        stage ("stage"), packaging with its carbonation ("packaging"), then ageing ("ageing"). Dates count from the day
        the log closed, and stop at the first stage without days. Also returns the planned days from knock out to the
        end of the stages and to the end of ageing, each None when it isn't known."""
        recipe = self.sheet.recipe
        plan, carbonation = recipe["fermentation"], recipe["carbonation"]
        rows, elapsed = [], 0.0
        for step in plan["stages"]:
            days, celsius = step["days"], step["celsius"]
            if days is None:
                # As on the packaging row: what the file gives in bold, what it lacks in grey after it
                temperature = self.plan_temperature(celsius)
                shown = (f'<span class="v">{esc(temperature)}</span><span class="more">length not in the recipe file'
                         '</span>' if temperature else none("Not in the recipe file"))
                dates, elapsed = "", None
            else:
                shown = esc(self.plan_days(days, celsius))
                dates = "" if elapsed is None else f"{self.plan_date(elapsed)} to {self.plan_date(elapsed + days)}"
                if elapsed is not None:
                    elapsed += days
            rows.append((step["name"], shown, dates, "stage"))
        after_stages = elapsed if plan["stages"] else None
        if carbonation is not None:
            details = []
            if carbonation["volumes"] is not None:
                details.append(f'{trim(carbonation["volumes"], 2)} volumes of CO2')
            temperature = self.plan_temperature(carbonation["celsius"])
            if temperature:
                details.append(f"beer at {temperature}")
            if carbonation["used"]:
                shown = f'<span class="v">{esc(carbonation["used"])}</span>'
                shown += f'<span class="more">{self.details(details)}</span>' if details else ""
            else:
                shown = f'<span class="v">{self.details(details)}</span>'
            rows.append(("Packaging", shown, self.plan_date(after_stages) if after_stages is not None else "",
                         "packaging"))
        after_ageing = after_stages
        if plan["ageing"] is not None:
            days, celsius = plan["ageing"]["days"], plan["ageing"]["celsius"]
            dates = ""
            if after_stages is not None:
                dates = f"{self.plan_date(after_stages)} to {self.plan_date(after_stages + days)}"
                after_ageing = after_stages + days
            rows.append(("Ageing", esc(self.plan_days(days, celsius)), dates, "ageing"))
        return rows, after_stages, after_ageing

    @staticmethod
    def dates_html(dates) -> str:
        """Planned dates with each date kept whole, so a narrow column breaks after "to", never inside "Mon 23 Nov"."""
        return PLAN_DATE.sub(r'<span class="nw">\1</span>', esc(dates))

    def fermentation(self) -> str:
        """The plan on screen, after Knock out. It never prints: the printed sheet ends with write_in() instead, the
        same plan with room to write what happened."""
        sheet = self.sheet
        if sheet.recipe is None and not sheet.recipe_names:
            return ""
        if sheet.recipe is None:
            return self.plan_box(NO_RECIPE_FILE + ".")
        rows, _, _ = self.plan_rows()
        if not rows:
            return self.plan_box("Not in the recipe file")
        body = "".join(f'<tr><th scope="row" class="sg">{name}</th><td class="pln">{plan}</td>'
                       f'<td class="d">{self.dates_html(dates)}</td></tr>' for name, plan, dates, _ in rows)
        # No column headings: each cell says what it is, and the heading bar says the dates are planned
        return box("Fermentation and packaging", f'<table class="sheet fp"><tbody>{body}</tbody></table>',
                   "BeerSmith's plan · dates count from knock out", cls="ferm screen-only")

    @staticmethod
    def plan_box(missing) -> str:
        return box("Fermentation and packaging", f'<p class="pad none">{esc(missing)}</p>',
                   "BeerSmith's plan · dates count from knock out", cls="ferm screen-only")

    def write_in(self) -> str:
        """The printed sheet's last box: BeerSmith's plan with room beside each step to write what happened after brew
        day, then the tasting. Every brew gets it, plan or not: each is fermented, packaged and tasted. It doesn't
        split, so it moves whole to a new page when the last page hasn't room for it."""
        sheet = self.sheet
        rows, after_stages, after_ageing = [], None, None
        if sheet.recipe is not None:
            rows, after_stages, after_ageing = self.plan_rows()
        if rows:
            aside = "BeerSmith's plan · dates count from knock out · write in what happened"
            if not any(kind == "stage" for *_, kind in rows):
                rows.insert(0, ("Primary", none("Not in the recipe file"), "", "stage"))
            if not any(kind == "packaging" for *_, kind in rows):
                where = next((index for index, row in enumerate(rows) if row[3] == "ageing"), len(rows))
                rows.insert(where, ("Packaging", none("Not in the recipe file"),
                                    self.plan_date(after_stages) if after_stages is not None else "", "packaging"))
            rows.append(("Tasting", "", f"from {self.plan_date(after_ageing)}" if after_ageing is not None else "",
                         "tasting"))
        else:
            if sheet.recipe is not None:
                aside = "No plan in the recipe file · write in what happened"
            elif sheet.recipe_names:
                aside = f"{NO_RECIPE_FILE} · write in what happened"
            else:
                aside = "Write in what happened"
            rows = [("Primary", "", "", "stage"), ("Secondary", "", "", "stage"), ("Packaging", "", "", "packaging"),
                    ("Tasting", "", "", "tasting")]
        planned = any(plan or dates for _, plan, dates, _ in rows)
        cells = []
        for index, (name, plan, dates, kind) in enumerate(rows):
            if kind == "stage":
                what = (write_field("Pitched", "date") if index == 0 else
                        write_field("Racked", "date") + write_field("SG", "sg"))
            elif kind == "packaging":
                what = write_field("Packaged", "date") + '<span class="wh">Write the FG in Targets</span>'
            elif kind == "tasting":
                what = write_field("Tasted", "date") + write_field("Score", "score", '<span class="u">of 50</span>')
            else:
                what = ""
            plan_cells = (f'<td class="pln">{plan}</td><td class="d">{self.dates_html(dates)}</td>' if planned
                          else "")
            cells.append(f'<tr><th scope="row" class="sg">{name}</th>{plan_cells}<td class="act">{what}</td></tr>')
        notes = '<span class="wn"><span></span><span></span><span></span></span>'
        cells.append(f'<tr><th scope="row" class="sg">Taste notes</th><td class="act" colspan="{3 if planned else 1}">'
                     f'{notes}</td></tr>')
        table = f'<table class="sheet fp wi{"" if planned else " np"}"><tbody>{"".join(cells)}</tbody></table>'
        return box("Fermentation and packaging", table, aside, cls="ferm-sheet print-only",
                   heading="h-fermentationandpackaging-sheet")

    def notes(self) -> str:
        """The brewer's own notes, in time order, then BeerSmith's recipe notes and tasting, ruled off. A box with
        neither only says nothing was saved, which tells nothing on paper, so like the Water line it shows on screen
        only."""
        sheet = self.sheet
        beersmith = self.beersmith_notes()
        if not sheet.notes:
            body = '<p class="pad none">No notes were saved for this brew.</p>'
            return box("Notes", body + beersmith, cls="notes" if beersmith else "notes screen-only")
        items = []
        for entry in sheet.notes:
            where = STAGES.get(entry.data.get("measurement_stage"))
            if where is None:
                step = sheet.step_at(entry.t)
                where = f"At step {step.n}, {step.name}" if step else ""
            label = f"{stage(where)} · " if where else ""
            items.append(f'<p class="note">{label}{self.since(entry.t)} · <span class="nx">'
                         f'{esc(text(entry.data.get("text")).strip())}</span></p>')
        return box("Notes", f'<div class="pad">{"".join(items)}</div>{beersmith}', cls="notes")

    def beersmith_notes(self) -> str:
        """BeerSmith's recipe notes, taste notes and taste rating, from the copy kept for the brew only:
        BeerSmith saved them before this brew, so they're about the recipe and earlier brews, and a current file's may
        come from a later one."""
        sheet = self.sheet
        if sheet.recipe is None or sheet.recipe_origin != "snapshot":
            return ""
        recipe, rating, lines = sheet.recipe, self.taste_rating(), []
        if recipe["notes"]:
            lines.append(("Recipe notes", f'<span class="nx">{esc(recipe["notes"])}</span>'))
        if recipe["taste_notes"]:
            lines.append(("Taste notes", f'<span class="nx">{esc(recipe["taste_notes"])}</span>'))
        if rating is not None:
            lines.append(("Taste rating", f"{esc(trim(rating))} of 50"))
        if not lines:
            return ""
        listed = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in lines)
        return ('<div class="bsn"><p class="cap">From BeerSmith: saved before this brew started, so they\'re about the '
                f'recipe and earlier brews, not this one.</p><dl class="facts">{listed}</dl></div>')

    def about(self) -> str:
        sheet = self.sheet
        start = esc(self.time_text(sheet.local(sheet.start_wall)))
        if sheet.simulator:
            faster = sheet.rate >= 1
            factor = trim(sheet.rate if faster else 1 / sheet.rate, 1)
            times = (f"CraftBeerPi's clock, as h:mm since the start of the log (0:00 is {start}). It ran {factor}× "
                     f"{'faster' if faster else 'slower'} than real time, so no time of day is shown. BrewScribe lines "
                     "your entries up with it using the moments both saw each step change.")
        elif sheet.anchor_count:
            times = (f"h:mm since the start of the log, on CraftBeerPi's clock, with the time of day in brackets; 0:00 "
                     f"is {start}. BrewScribe lines your entries up with that clock using the moments both saw each "
                     "step change.")
        else:
            times = (f"h:mm since the start of the log, with the time of day in brackets; 0:00 is {start}. BrewScribe "
                     "saw no step change, so it takes CraftBeerPi's clock to be its own.")
        replaced, withdrawn = sheet.corrections()
        if not replaced and not withdrawn:
            corrections = "None."
        else:
            parts = []
            if replaced:
                parts.append(f"{replaced} {'entry was' if replaced == 1 else 'entries were'} corrected")
            if withdrawn:
                parts.append(f"{withdrawn} withdrawn" if replaced
                             else f"{withdrawn} {'entry was' if withdrawn == 1 else 'entries were'} withdrawn")
            corrections = " and ".join(parts) + ". This sheet shows the latest values; the entry log keeps every version."
        count = len(sheet.entries)
        late = sum(entry.received is not None and entry.received > sheet.close_wall + 1 for entry in sheet.entries)
        noun = "entry" if count == 1 else "entries"
        included = (f"All {count} {noun} BrewScribe had received when the brew was closed." if not late else
                    f"All {count} {noun} BrewScribe had received when this sheet was made, {late} of them after the "
                    "brew was closed.")
        facts = [
            ("Times", times),
            ("Temperatures", self.temperature_source()),
            ("Recipe file", self.recipe_file_source()),
        ]
        if sheet.recipe is not None:
            facts.append(("Equipment", self.equipment_source()))
            measured = self.measured_values()
            if measured:
                facts.append(("BeerSmith", f"{self.details(measured)}. These are the measured values saved in BeerSmith "
                                           "before this brew started, so they aren't this brew's."))
        facts += [
            ("Corrections", corrections),
            ("Included", included),
        ]
        listed = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in facts)
        # What the ZIP holds is no use on paper, so like the entry log this line shows on screen only.
        listed += ('<div class="screen-only"><dt>Download</dt><dd>The ZIP holds summary.json, events.csv, '
                   '<a href="temperatures.csv">temperatures.csv</a> (every logged temperature, as CraftBeerPi wrote it) '
                   "and clock-observations.json.</dd></div>")
        # The version sits in the heading bar, so it never takes a printed line, or a page, of its own.
        version = f"BrewScribe {esc(sheet.version)}" if sheet.version else ""
        return box("About this record", f'<dl class="facts">{listed}</dl>{self.entry_log()}', version, cls="about")

    def temperature_source(self) -> str:
        sheet = self.sheet
        if not sheet.vessels:
            manifest = sheet.summary.get("temperatures")
            if isinstance(manifest, dict) and manifest.get("temperature_status") == "not_configured":
                return "None: no temperature logs were chosen for this brew."
            return "None: no temperature logs were copied for this brew."
        starts = ", ".join(f"{esc(vessel.label)} from {self.since(vessel.starts)}" if vessel.starts is not None
                           else f"{esc(vessel.label)}, none" for vessel in sheet.vessels)
        return (f"CraftBeerPi's own sensor logs, copied when the brew was closed: {starts}. Each line passes through "
                "every logged reading; where one screen column holds several, its first, lowest, highest and last are "
                "drawn.")

    def recipe_file(self, start=False) -> str:
        """The recipe file the sheet was given, by name: the recipe's own BeerXML file, where it is in CraftBeerPi's
        config folder, or beer.xml. start begins a sentence with it."""
        source = self.sheet.recipe_source
        if source is None:
            return "beer.xml, the last BeerXML file uploaded to CraftBeerPi"
        return (f"{'The' if start else 'the'} recipe's own BeerXML file from CraftBeerPi's Recipe Book, "
                f"config/{esc(source['source_xml'])}")

    def recipe_file_source(self) -> str:
        """Which recipe file the report used, by name, and whether it's the copy BrewScribe kept or the file as it is
        now; or, with none, why. With the file as it is now, the parts that may come from another brew of the recipe,
        and so are left out, are named: the assistant brewer, and BeerSmith's notes, tasting and measured values."""
        sheet, recipe = self.sheet, self.sheet.recipe
        if recipe is not None:
            dated = f" (dated {esc(recipe['date'])})" if recipe["date"] else ""
            words = f"{self.recipe_file(start=True)}{dated}."
            if sheet.recipe_origin == "snapshot":
                return f"{words} BrewScribe kept a copy of it for this brew."
            words += " BrewScribe kept no copy for this brew, so this is the file " + (
                "as it is now." if sheet.recipe_source else "CraftBeerPi has now; its recipe has the same name.")
            beersmith = [label for label, present in (
                ("recipe notes", recipe["notes"]), ("taste notes", recipe["taste_notes"]),
                ("taste rating", self.taste_rating() is not None), ("measured values", self.beersmith_values()),
            ) if present]
            left_out = ["the assistant brewer"] if recipe["assistant"] else []
            if beersmith:
                left_out.append("BeerSmith's " + joined(beersmith))
            if left_out:
                words += (" This sheet leaves out what may come from another brew of the recipe: "
                          f"{', and '.join(left_out)}.")
            return words
        if not sheet.recipe_names:
            return "None: this brew didn't follow a CraftBeerPi recipe."
        if sheet.recipe_origin == "snapshot":
            return (f"None: BrewScribe kept a copy of {self.recipe_file()}, for this brew, but it " +
                    ("is for another recipe." if sheet.recipe_file_readable else "couldn't be read."))
        if not sheet.recipe_file_given:
            return ("None: BrewScribe kept no copy of the recipe file for this brew, and CraftBeerPi has none "
                    "now.")
        return (f"None: BrewScribe kept no copy of the recipe file for this brew, and {self.recipe_file()}, "
                "is now " + ("for another recipe." if sheet.recipe_file_readable else "unreadable."))

    def equipment_source(self) -> str:
        """The equipment profile's numbers, which BeerSmith plans the recipe's volumes from."""
        recipe = self.sheet.recipe
        if not recipe["equipment_profile"]["present"]:
            return "Not in the recipe file."
        numbers = self.equipment_numbers()
        if not numbers:
            return f"{self.equipment_title()}. The recipe file gives none of its numbers."
        return (f"{self.equipment_title()}: {self.details(numbers)}. BeerSmith works out a recipe's planned volumes "
                "from these.")

    def entry_log(self) -> str:
        sheet, rows = self.sheet, []
        by_id = {entry.entry_id: entry for entry in sheet.entries}
        first_day = sheet.local(sheet.start_wall)

        def numbered(entry_id):
            entry = by_id.get(entry_id)
            return f"#{entry.sequence}" if entry is not None and entry.sequence is not None else "an entry not in this log"

        for entry in sheet.entries:
            what = self.entry_text(entry, numbered)
            fate = sheet.gone.get(entry.entry_id)
            if fate:
                what += f" (replaced by {numbered(fate[1])})" if fate[0] == "replaced" else \
                    f" (withdrawn by {numbered(fate[1])})"
            t = sheet.at_brew_time(entry)
            moment = sheet.local(entry.wall) if entry.wall is not None else None
            wall = self.time_text(moment)
            if moment is not None and first_day is not None and moment.date() != first_day.date():
                wall = f"{weekday_text(moment)} {wall}"
            sequence = f"#{entry.sequence}" if entry.sequence is not None else ""
            rows.append(f'<tr><td class="n">{sequence}</td><td class="n">{hm(t) if t is not None else ""}</td>'
                        f'<td class="n">{esc(wall)}</td><td>{what}</td></tr>')
        count = len(sheet.entries)
        return ('<details class="entries"><summary>Entry log: all '
                f'{count} {"entry" if count == 1 else "entries"} in the order they were saved</summary>'
                '<table class="sheet log"><thead><tr><th scope="col" class="n">Entry</th><th scope="col" class="n">'
                'Since start</th><th scope="col" class="n">Your clock</th><th scope="col">What</th></tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table></details>')

    def entry_text(self, entry, numbered) -> str:
        """What was saved, in a few words, escaped."""
        data, kind = entry.data, entry.kind
        where = STAGES.get(data.get("measurement_stage"), "no stage")
        vessel = text(data.get("vessel")).strip()
        corrects = f" (corrects {numbered(data['replaces'])})" if data.get("replaces") else ""
        if kind in {"volume", "gravity", "ph"}:
            value = number(data.get("value"))
            if value is None:
                reading = "A reading with no number"
            elif kind == "volume":
                word = VOLUME_UNITS.get(text(data.get('unit')), text(data.get('unit')))
                levels = sparge_levels(data) if data.get("measurement_stage") == SPARGE_WATER else None
                if levels:
                    # The sparge water, with the HLT's levels before and after the sparge it was worked out from.
                    shown, before, after = as_saved(value, *levels)
                    reading = f"{shown} {word} ({before} → {after})"
                else:
                    reading = f"{value:.1f} {word}"
            elif kind == "ph":
                reading = f"pH {value:.2f}"
            elif data.get("scale") == "sg":
                reading = f"{value:.3f}"
            else:
                reading = f"{value:.1f} {GRAVITY_UNITS.get(text(data.get('scale')), text(data.get('scale')))}"
            return esc(" · ".join(part for part in (reading.strip(), vessel, where) if part)) + corrects
        if kind == "addition":
            title = ADDITION_TYPES.get(data.get("addition_type"), "Addition")
            words = f"{title}: {self.amount(entry)} {text(data.get('name'))}".strip()
            return esc(" · ".join(part for part in (words, vessel) if part)) + corrects
        if kind == "note":
            return esc(f"Note: {text(data.get('text')).strip()}") + corrects
        if kind == "withdrawal":
            targets = data.get("withdraws") if isinstance(data.get("withdraws"), list) else []
            return "Took back " + (joined([numbered(target) for target in targets]) if targets else "nothing")
        if kind == "lifecycle":
            return esc(LIFECYCLE.get(data.get("action") or data.get("event"), "Brew log activity"))
        if kind == "step":
            event = data.get("event")
            if event == "step_state_observed" and isinstance(data.get("step"), dict):
                step = data["step"]
                found = next((item for item in self.sheet.steps if item.step_id == step.get("id")), None)
                label = f"Step {found.n} " if found is not None else "Step "
                return esc(f"{label}{text(step.get('name'))} {STEP_WORDS.get(step.get('status'), 'changed')}")
            if event == "recipe_link_confirmed":
                recipe = data.get("recipe") if isinstance(data.get("recipe"), dict) else {}
                why = ", loaded before any step had run" if data.get("automatic") is True else ""
                return esc(f"Following recipe: {text(recipe.get('name')) or 'Unnamed recipe'}{why}")
            if event == "recipe_link_removed":
                name = text(data.get("recipe_name"))
                return esc(f"Stopped following {name}" if name else "Stopped following the recipe")
            if event == "recipe_observed" and data.get("settings_changed") is True:
                return "Recipe settings changed in CraftBeerPi"
            return {
                "recipe_observed": "Recipe read from CraftBeerPi", "recipe_complete_observed": "Recipe finished",
                "checkpoint_dismissal_received": "Reminder dismissed",
            }.get(event, "Recipe activity")
        return "Equipment activity" if kind == "equipment" else "Other activity"

    # The page --------------------------------------------------------------------------------------------------

    def body(self) -> str:
        return "".join([
            self.header(),
            self.targets(),
            self.timeline(),
            f'<div class="phase">{self.malt()}{self.liquor()}{self.mash_schedule()}'
            f'{box("Mash readings", self.readings_table(MASH_STAGES, "mash"), cls="mash-read")}</div>',
            f'<div class="row2">{self.boil_schedule()}<div class="stack">'
            f'{box("Kettle boil", self.readings_table(BOIL_STAGES, "boil"))}'
            f'{box("Knock out", self.readings_table(KNOCK_OUT_STAGES, "knock_out"), "into the fermenter")}'
            f'{self.fermentation()}'
            "</div></div>",
            self.notes(),
            self.about(),
            self.write_in(),
        ])


def fonts() -> str:
    folder = files(__package__).joinpath("web").joinpath("fonts")
    faces = []
    for family, weight, name in FONT_FACES:
        data = base64.b64encode(folder.joinpath(f"{name}.woff2").read_bytes()).decode("ascii")
        faces.append(f"@font-face{{font-family:'{family}';font-style:normal;font-weight:{weight};font-display:swap;"
                     f"src:url(data:font/woff2;base64,{data}) format('woff2')}}")
    return "\n".join(faces)


def icon() -> str:
    """The packaged icon.svg as a data: URL for the report's tab, since the report fetches nothing. Characters with a
    meaning in an HTML attribute or a URL (quotes, &, <, >, #, %) and line breaks are percent-encoded."""
    svg = files(__package__).joinpath("web").joinpath("icon.svg").read_text(encoding="utf-8")
    return "data:image/svg+xml," + quote(svg, safe=" /:=;,'()")


def document(name: str, day_id: str, body: str) -> str:
    css = files(__package__).joinpath("report.css").read_text(encoding="utf-8")
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{CONTENT_SECURITY_POLICY}">\n'
        f'<link rel="icon" href="{icon()}">\n'
        f'<title>{esc(name)} · brew log · BrewScribe</title>\n<style>\n{fonts()}\n{css}</style></head>\n'
        f'<body>\n<main data-brewscribe-report="1" data-day-id="{esc(day_id)}">\n{body}\n</main>\n</body></html>\n'
    )


def render_report(summary, zone, temperatures=None, boundaries=None, recipe_xml=None, recipe_origin=None,
                  leave_out_quiet: bool = LEAVE_OUT_QUIET_STRETCHES, clock_format=DEFAULT_CLOCK_FORMAT,
                  recipe_source=None) -> str:
    """The log sheet as one HTML page. temperatures is the archived CSV's path, boundaries the day's
    temperature-log boundaries, and recipe_xml the recipe file's bytes; recipe_origin says whether that file is
    the copy kept for the brew ("snapshot") or the file as it is now ("current"), and recipe_source which
    file it is: the recipe's own BeerXML file from CraftBeerPi's Recipe Book, {source_xml, source_xml_recipe}, or
    beer.xml with None. Its times of day follow clock_format, CraftBeerPi's clock setting."""
    sheet = build(summary, zone, temperatures, boundaries, recipe_xml, recipe_origin, leave_out_quiet, recipe_source)
    return document(sheet.name, sheet.day_id, Page(sheet, clock_format).body())


def render_plain_report(summary) -> str:
    """A page that always renders, for a brew whose log sheet can't be drawn, so its ZIP still downloads. It names
    the BrewScribe version that tried."""
    day = summary.get("day") if isinstance(summary, dict) and isinstance(summary.get("day"), dict) else {}
    name = text(day.get("name")) or "Brew day"
    version = text(summary.get("brewscribe_version")) if isinstance(summary, dict) else ""
    by = f" by BrewScribe {esc(version)}" if version else ""
    body = (f'<header class="sheet-head"><div class="fl big"><span class="lab">Name</span><h1 class="val">{esc(name)}'
            f'</h1></div></header><p class="simnote">This log sheet couldn\'t be drawn{by}. The ZIP download holds '
            'every entry and logged temperature.</p>')
    return document(name, text(day.get("day_id")), body)
