"""Human-readable, script-free reports; display formatting never changes records."""

from __future__ import annotations

import html
import json
import math
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from uuid import UUID

from .temperature_graphs import GRAPH_STYLES
from .recipe_reference import _VOLUMES, _MASSES, _number as _reference_number
from .store import superseded_entries


STAGES = {
    "strike_water": "Strike water",
    "mash_start": "Early mash",
    "mash_end": "End of mash",
    "mash": "During mash (earlier entry)",
    "first_runnings": "First runnings",
    "last_runnings": "Last runnings",
    "pre_boil": "Before boil",
    "boil": "Boil",
    "post_boil": "After boil",
    "transfer": "Final volume / transfer",
}
STEP_STATES = {"I": "not started", "A": "active", "S": "stopped", "D": "done", "E": "error"}
UNITS = {
    "us_gal": "US gal", "l": "L", "ml": "mL",
    "c": "°C", "f": "°F", "sg": "SG", "brix": "°Bx", "plato": "°P",
}
LIFECYCLE = {
    "started": "Brew log started", "finished": "Brew log closed",
    "resumed": "Brew log resumed", "interrupted": "Brew log interrupted",
    "interruption_detected": "Brew log interrupted",
}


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


def _escape(value):
    return html.escape(str(value), quote=True)


def _number(value, places=2, fixed=False, significant=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "Not recorded"
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        return "Outside display range (see original data)"
    if significant is not None:
        return format(value, f".{significant}g")
    if abs(value) >= 1e9 or 0 < abs(value) < 10 ** -places:
        return format(value, ".4g")
    text = format(value, f",.{places}f")
    if not fixed:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _unit(value):
    return UNITS.get(value.lower(), value) if isinstance(value, str) else "unit not recorded"

def _duration(minutes):
    if not isinstance(minutes, (int, float)) or not math.isfinite(minutes) or minutes < 0:
        return "an unknown interval"
    value = minutes * 60
    if 0 < value < 1:
        return "less than 1 second"
    seconds = min(59, math.floor(value + .5)) if value < 60 else math.floor(value + .5)
    hours, seconds = divmod(seconds, 3600)
    mins, seconds = divmod(seconds, 60)
    text = f"{hours} hr {mins} min {seconds} sec" if hours else (
        f"{mins} min {seconds} sec" if mins else f"{seconds} sec"
    )
    return text if value % 1 == 0 else f"about {text}"


def display_timestamp(value, zone):
    """Convert only offset-aware instants; never interpret naive source dates."""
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
    return f"{local:%Y-%m-%d %H:%M:%S} {local.tzname()} (UTC{offset})"


def _time(entry, zone):
    timing = entry.get("timing") or {}
    quality = timing.get("occurred_time_quality", "unknown")
    estimated = timing.get("estimated_occurred_at")
    if quality == "estimated" and estimated:
        return (
            f"Estimated event time: {display_timestamp(estimated, zone)}. "
            f"Original event time: {display_timestamp(entry.get('occurred_at'), zone)} "
            "(unverified; retained unchanged)."
        )
    description = {
        "synchronized": "clock synchronized",
        "client_reported": "client-reported; clock not verified",
        "uncertain": "clock unverified",
        "estimated": "estimate unavailable; original clock unverified",
    }.get(quality, "clock quality unknown")
    return f"{display_timestamp(entry.get('occurred_at'), zone)} — {description}."


def _prompt_name(prompt):
    if not prompt:
        return "Recipe checkpoint name unavailable"
    if prompt.get("step_name"):
        return f"Recipe step: {prompt['step_name']}"
    if prompt.get("kind") == "recipe_complete":
        return "Recipe complete"
    return "Recipe checkpoint name unavailable"


def _context(entry, prompts, recipe_links=None):
    data = entry["data"]
    parts = []
    if data.get("measurement_stage"):
        parts.append(STAGES.get(data["measurement_stage"], "Stage name unavailable"))
    if data.get("recipe_prompt_id"):
        prompt = prompts.get(data["recipe_prompt_id"])
        parts.append(_prompt_name(prompt))
        if prompt and prompt.get("recipe_name"):
            parts.append(f"Recipe: {prompt['recipe_name']}")
    if data.get("recipe_link_id"):
        try:
            link_id = str(UUID(data["recipe_link_id"]))
        except (ValueError, TypeError, AttributeError):
            link_id = None
        recipe = (recipe_links or {}).get(link_id)
        label = f"Recipe: {recipe.get('name') or 'Unnamed recipe'}" if recipe else "Recipe link name unavailable"
        if label not in parts:
            parts.append(label)
    return " · ".join(parts) or "General entry"


def _sample_temperature(data):
    if data.get("temperature") is None:
        return "Sample temperature not recorded."
    return f"Sample temperature: {_number(data['temperature'], 1)} {_unit(data.get('temperature_unit'))}."


def _event_content(entry, prompts):
    data, kind = entry["data"], entry["kind"]
    vessel = data.get("vessel") or "Vessel name not recorded"
    extra = []
    if kind == "volume":
        title = "Volume"
        reading = f"{_number(data.get('value'), 3)} {_unit(data.get('unit'))}"
        basis = {
            "observed": "Observed volume", "temperature_corrected": "Temperature-corrected volume",
        }.get(data.get("basis", "observed"), "Volume basis: see original data")
        extra.append(basis + ".")
        if data.get("temperature") is not None:
            extra.append(f"Reading temperature: {_number(data['temperature'], 1)} {_unit(data.get('temperature_unit'))}.")
    elif kind == "gravity":
        title = "Gravity"
        sg = data.get("scale") == "sg"
        reading = f"{_number(data.get('value'), 3 if sg else 2, fixed=sg)} {_unit(data.get('scale'))}"
        instrument = {"hydrometer": "Hydrometer", "refractometer": "Refractometer"}.get(
            data.get("instrument"), "Instrument not recorded",
        )
        extra.extend((instrument + ".", _sample_temperature(data)))
    elif kind == "ph":
        title, reading = "pH", _number(data.get("value"), 2)
        extra.append(_sample_temperature(data))
    elif kind == "addition":
        title = {"water": "Water addition", "hops": "Hop addition"}.get(data.get("addition_type"), "Addition")
        unit = "tablets" if data.get("unit") == "tablet" and data.get("amount") != 1 else _unit(data.get("unit"))
        reading = f"{_number(data.get('amount'), 3)} {unit} {data.get('name') or 'Ingredient name not recorded'}"
        if data.get("quantity_input"):
            extra.append(f"Typed quantity: {data['quantity_input']}.")
        if data.get("alpha_acid_percent") is not None:
            extra.append(f"Alpha acid: {_number(data['alpha_acid_percent'])}%.")
    elif kind == "note":
        return "Note", str(data.get("text") or "Note text not recorded"), []
    elif kind == "lifecycle":
        title = LIFECYCLE.get(data.get("action") or data.get("event"), "Brew log activity")
        reason = {
            "manual": "Closed by the brewer.", "recipe_complete": "Closed after recipe completion.",
            "inactivity_confirmed": "Closed after inactivity was confirmed.",
            "clean_shutdown": "Closed during a clean shutdown.",
        }.get(data.get("reason"))
        return title, reason or "Log status recorded.", []
    elif kind == "step":
        event = data.get("event")
        if event == "recipe_link_confirmed":
            return "Recipe link confirmed", (data.get("recipe") or {}).get("name") or "Unnamed recipe", [
                "The brewer confirmed following this CraftBeerPi recipe for new entries in this brew log.",
                "This does not confirm earlier stages, readings, or additions.",
            ]
        if event == "recipe_link_removed":
            return "Stopped following recipe", data.get("recipe_name") or "Recipe association removed", [
                "The brewer stopped following the recipe for new entries. Earlier entries and links are unchanged.",
            ]
        if event == "recipe_observed":
            recipe = data.get("recipe") or {}
            names = [
                f"{step['name']} — {STEP_STATES.get(step.get('status'), 'state unknown')}"
                for step in recipe.get("steps", []) if step.get("name")
            ]
            return "Recipe observed", recipe.get("name") or "Recipe name not recorded", names + [
                "State observed by BrewScribe, not a reconstruction of earlier transitions.",
            ]
        if event == "step_state_observed":
            step = data.get("step") or {}
            return "Recipe step observed", (
                f"{step.get('name') or 'Step name unavailable'} — "
                f"{STEP_STATES.get(step.get('status'), 'state unknown')}"
            ), ["Time observed by BrewScribe; intermediate states may be unavailable."]
        if event == "recipe_complete_observed":
            return "Recipe marked done", data.get("recipe_name") or "Recipe name not recorded", [
                "Recipe state is not confirmation of manual readings.",
            ]
        if event == "checkpoint_dismissal_received":
            prompt = prompts.get(data.get("prompt_id"))
            name = _prompt_name(prompt)
            if prompt and prompt.get("measurement_stage"):
                name += f" · {STAGES.get(prompt['measurement_stage'], 'Stage name unavailable')} reminder"
            if prompt and prompt.get("phase") in STEP_STATES:
                name += f" (observed {STEP_STATES[prompt['phase']]})"
            return "Recipe reminder dismissed", name, [
                "Dismissal does not confirm measurements or additions.",
            ]
        return "Recipe activity", "Details retained in original data.", []
    else:
        return "Equipment activity" if kind == "equipment" else "Recorded activity", "Details retained in original data.", []
    return title, f"{vessel} · {reading}", extra


def _recipe_links(summary):
    return {
        entry["entry_id"]: entry["data"]["recipe"]
        for entry in summary["entries"]
        if entry["kind"] == "step" and entry["data"].get("event") == "recipe_link_confirmed"
        and isinstance(entry["data"].get("recipe"), dict)
    }


def _timeline(summary, zone):
    prompts = {prompt["prompt_id"]: prompt for prompt in summary.get("recipe_prompts", [])}
    recipe_links = _recipe_links(summary)
    # Corrections and withdrawals add entries; nothing is edited. Each side says where the other is.
    by_id = {entry["entry_id"]: entry for entry in summary["entries"]}
    gone = superseded_entries(summary["entries"])

    def receipt(entry_id):
        return f"receipt #{by_id[entry_id]['sequence']}" if entry_id in by_id else "an entry not in this report"

    cards = []
    for entry in summary["entries"]:
        if entry["kind"] == "withdrawal":
            title, extra = "Entries withdrawn", [
                "Taken back with Undo or Withdraw. They stay in this log, but readings and calculations leave them out.",
            ]
            reading = "; ".join(
                f"{_event_content(by_id[target], prompts)[1]} ({receipt(target)})" if target in by_id else receipt(target)
                for target in entry["data"].get("withdraws") or ()
            )
            if entry["data"].get("reason"):
                extra.append(f"Reason: {entry['data']['reason']}")
        else:
            title, reading, extra = _event_content(entry, prompts)
            extra = list(extra)
            if entry["data"].get("replaces"):
                extra.append(f"Corrects {receipt(entry['data']['replaces'])}.")
        how = gone.get(entry["entry_id"])
        if how:
            extra.append(
                f"{'Replaced by the correction at' if how[0] == 'replaced' else 'Withdrawn at'} {receipt(how[1])}. "
                "Readings and calculations leave it out."
            )
        cards.append(
            f'<li class="entry{" superseded" if how else ""}"><p class="eyebrow">Receipt #{_escape(entry["sequence"])} · '
            f'{_escape(_context(entry, prompts, recipe_links))}</p>'
            f'<h3>{_escape(title)}</h3><p class="reading">{_escape(reading)}</p>'
            + "".join(f"<p>{_escape(line)}</p>" for line in extra)
            + f'<p class="event-time">{_escape(_time(entry, zone))}</p></li>'
        )
    return '<ol class="timeline">' + "".join(cards) + "</ol>" if cards else "<p>No entries received.</p>"


def _reading_overview(summary):
    prompts = {prompt["prompt_id"]: prompt for prompt in summary.get("recipe_prompts", [])}
    recipe_links = _recipe_links(summary)
    gone = superseded_entries(summary["entries"])
    cards = []
    for kind, label in (("volume", "Volume"), ("gravity", "Gravity"), ("ph", "pH")):
        entry = next((
            entry for entry in reversed(summary["entries"])
            if entry["kind"] == kind and entry["entry_id"] not in gone
        ), None)
        if entry is None:
            cards.append(f'<article class="reading-card"><h3>{label}</h3><p>Not recorded</p></article>')
            continue
        _, reading, extra = _event_content(entry, prompts)
        cards.append(
            f'<article class="reading-card"><h3>{label}</h3><p class="reading">{_escape(reading)}</p>'
            f'<p class="eyebrow">{_escape(_context(entry, prompts, recipe_links))}</p>'
            + "".join(f"<p>{_escape(line)}</p>" for line in extra)
            + f'<p class="event-time">Last received reading · receipt #{_escape(entry["sequence"])}</p></article>'
        )
    return (
        '<section id="reading-overview" aria-labelledby="overview-heading"><h2 id="overview-heading">At a glance</h2>'
        '<p>Last received readings, with their recorded vessel and stage. These are not inferred final results.</p>'
        '<div class="reading-overview">' + "".join(cards) + "</div></section>"
    )


def _calculations(summary):
    entries = {entry["entry_id"]: entry for entry in summary["entries"]}
    prompts = {prompt["prompt_id"]: prompt for prompt in summary.get("recipe_prompts", [])}
    recipe_links = _recipe_links(summary)
    items = []
    for calculation in summary["calculations"]:
        sources = [entries[item] for item in calculation.get("entry_ids", []) if item in entries]
        receipts = ", ".join(f"#{entry['sequence']}" for entry in sources)
        source_text = f"Readings received as {receipts}." if receipts else "Source readings: see original data."
        if calculation["kind"] == "average_volume_flow":
            title = f"Average net volume change · {calculation.get('vessel') or 'Vessel name unavailable'}"
            value = f"about {_number(calculation.get('rate_per_minute'), significant=2)} {_unit(calculation.get('volume_unit'))}/min"
            description = calculation.get("assumptions", "")
            if calculation.get("elapsed_minutes") is not None:
                description += f" Measured interval: {_duration(calculation['elapsed_minutes'])}."
        elif calculation["kind"] == "volume_change":
            title = f"Measured volume change · {calculation.get('vessel') or 'Vessel name unavailable'}"
            unit = _unit(calculation.get("volume_unit"))
            value = (
                f"{_number(calculation.get('from_volume'), 3)} to {_number(calculation.get('to_volume'), 3)} {unit} "
                f"({_number(calculation.get('volume_change'), 3)} {unit} change)"
            )
            value += (
                f" over {_duration(calculation['elapsed_minutes'])}"
                if calculation.get("elapsed_minutes") is not None else "; elapsed time unknown"
            )
            description = calculation.get("assumptions", "")
        elif calculation["kind"] == "refractometer_sg_estimate":
            vessel = sources[-1]["data"].get("vessel") if sources else None
            title = "Estimated specific gravity" + (f" · {vessel}" if vessel else "")
            value = f"{_number(calculation.get('estimated_sg'), 3, fixed=True)} SG"
            description = (
                "Estimate for unfermented wort, not a measured SG. "
                + (
                    f"Wort correction factor: {_number(calculation['wort_correction_factor'], 3)}. "
                    if calculation.get("wort_correction_factor") is not None else
                    "No wort correction factor supplied. "
                )
                + {
                    "atc_confirmed": "Automatic temperature compensation conditions confirmed.",
                    "at_calibration_temperature": "Sample at calibration temperature.",
                    "needs_instrument_correction": "Instrument temperature correction needed; none applied.",
                    "needs_temperature": "Sample temperature or compensation conditions need confirmation.",
                }.get(calculation.get("temperature_status"), "Temperature conditions unknown.")
            )
        else:
            title, value, description = "Calculation", "See original data", "No human-readable display is available for this calculation."
        contexts = list(dict.fromkeys(_context(entry, prompts, recipe_links) for entry in sources))
        context = " · ".join(contexts)
        items.append(
            f'<article class="calculation"><h3>{_escape(title)}</h3>'
            f'<p class="reading">{_escape(value)}</p><p>{_escape(context)}</p>'
            f"<p>{_escape(description)}</p><p>{_escape(source_text)}</p></article>"
        )
    return "".join(items) or "<p>No supported calculations are available from the received readings.</p>"


def _recipe_quantity(recipe, field, quantity):
    fallback = f"{_number(quantity['value'], 3)} {_unit(quantity['unit'])}"
    supplied = recipe.get("reference_input")
    if not isinstance(supplied, dict):
        return fallback
    raw = supplied.get(field, supplied.get("grain_weight") if field == "grist" else None)
    if not isinstance(raw, dict) or not isinstance(raw.get("unit"), str):
        return fallback
    unit = raw["unit"].strip().casefold()
    units = _MASSES if field == "grist" else _VOLUMES
    try:
        amount = _reference_number(raw.get("value"))
    except ValueError:
        return fallback
    if unit not in units or not math.isclose(amount * units[unit], quantity["value"], rel_tol=1e-12, abs_tol=1e-12):
        return fallback
    labels = {
        "l": {1: "L", .001: "mL", 3.785411784: "US gal", .946352946: "US qt"},
        "kg": {1: "kg", .001: "g", .45359237: "lb", .028349523125: "oz"},
    }
    label = labels[quantity["unit"]][units[unit]]
    stated = f"{str(raw['value']).strip()} {label}"
    return stated if units[unit] == 1 else f"{stated} (about {_number(quantity['value'], significant=3)} {_unit(quantity['unit'])})"


def _recipe_references(summary):
    def known(value, minimum=0):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        try:
            return math.isfinite(value) and value >= minimum
        except OverflowError:
            return False

    snapshots = [(summary["day"].get("recipe"), "Saved when the log started")]
    snapshots.extend(
        (entry["data"].get("recipe"), f"Saved at receipt #{entry['sequence']}")
        for entry in summary["entries"] if entry["kind"] == "step"
    )
    sections, seen = [], set()
    for recipe, provenance in snapshots:
        if not isinstance(recipe, dict) or not isinstance(recipe.get("reference_values"), dict):
            continue
        refs = recipe["reference_values"]
        identity = json.dumps({"name": recipe.get("name"), "references": refs,
                               "reference_input": recipe.get("reference_input")}, sort_keys=True)
        if identity in seen:
            continue
        seen.add(identity)
        facts = []
        for field, label, unit in (
            ("mash_water", "Mash water", "l"), ("sparge_water", "Sparge water", "l"),
            ("grist", "Grist", "kg"),
        ):
            quantity = refs.get(field)
            if isinstance(quantity, dict) and quantity.get("unit") == unit and known(quantity.get("value")):
                facts.append((label, _recipe_quantity(recipe, field, quantity)))
        ratio = refs.get("water_grist_ratio")
        if isinstance(ratio, dict):
            ratios = [
                f"{_number(ratio[field], 3)} {unit}"
                for field, unit in (("l_per_kg", "L/kg"), ("us_qt_per_lb", "US qt/lb"))
                if known(ratio.get(field)) and ratio[field] > 0
            ]
            if ratios:
                facts.append(("Water / grist", " · ".join(ratios)))
        ions = refs.get("ions_ppm")
        if isinstance(ions, dict):
            facts.extend(
                (label, f"{_number(ions[field])} ppm")
                for field, label in (
                    ("chloride", "Chloride"), ("sulfate", "Sulfate"), ("calcium", "Calcium"),
                    ("magnesium", "Magnesium"), ("sodium", "Sodium"), ("bicarbonate", "Bicarbonate"),
                ) if known(ions.get(field))
            )
        if known(refs.get("chloride_sulfate_ratio")):
            facts.append(("Chloride : sulfate", f"{_number(refs['chloride_sulfate_ratio'])}:1"))
        if known(refs.get("mash_ph_target")) and refs["mash_ph_target"] <= 14:
            facts.append(("Mash pH target", _number(refs["mash_ph_target"], 2)))
        notices = refs.get("warnings")
        notices = [notice for notice in notices if isinstance(notice, str)] if isinstance(notices, list) else []
        if not facts and not notices:
            continue
        sections.append(
            '<article class="recipe-reference">'
            f'<h3>{_escape(recipe.get("name") or "Recipe name not recorded")}</h3>'
            f'<p class="eyebrow">{_escape(provenance)}</p><dl>'
            + "".join(f"<dt>{_escape(label)}</dt><dd>{_escape(value)}</dd>" for label, value in facts)
            + "</dl>"
            + ("<ul>" + "".join(f"<li>{_escape(notice)}</li>" for notice in notices) + "</ul>" if notices else "")
            + "</article>"
        )
    if not sections:
        return ""
    return (
        '<section aria-labelledby="recipe-reference-heading"><h2 id="recipe-reference-heading">Recipe reference values</h2>'
        "<p>Planned values from saved recipe metadata, not actual readings or recorded additions. "
        "Missing values are not assumed. No salt dose, measured water composition or completed stage is inferred.</p>"
        + "".join(sections) + "</section>"
    )


STYLES = """
*{box-sizing:border-box}body{font:16px/1.55 system-ui,sans-serif;color:#202936;background:#f6f7f9;margin:0}
main{max-width:1100px;margin:2rem auto;padding:0 1rem}h1{font-size:2rem;line-height:1.2}
h2{font-size:1.4rem;margin-top:2rem}h3{font-size:1.1rem;margin:.25rem 0}
p{margin:.5rem 0}header,section,aside,footer{min-width:0}header{margin-bottom:1.5rem}
dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:.5rem 1rem}
dt{font-weight:600}dd{margin:0}.timeline{list-style:none;padding:0}
.entry,.calculation,.recipe-reference{background:white;border:1px solid #d5dbe3;border-radius:12px;padding:1rem;margin:1rem 0}
.eyebrow,.event-time{font-size:.875rem;color:#48576a}.reading{font-size:1.15rem;font-weight:600}
.entry.superseded{background:#f3f5f8}.entry.superseded .reading{text-decoration:line-through;color:#48576a}
aside{border-left:4px solid #8a6413;background:#fff3cd;padding:1rem}aside h2{margin-top:0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.875rem}
details{margin:1rem 0}summary{cursor:pointer;font-weight:600}
a{color:#175ba4;display:inline-flex;align-items:center;min-height:44px}a:focus-visible,summary:focus-visible{outline:3px solid #175ba4;outline-offset:3px}
p,li,dd,h1,h2,h3,a{overflow-wrap:anywhere}table{border-collapse:collapse;width:100%}
td,th{border:1px solid #ccc;padding:.5rem;text-align:left;overflow-wrap:anywhere}
footer{border-top:1px solid #d5dbe3;margin-top:2rem;padding-top:1rem}
.report-navigation{display:flex;flex-wrap:wrap;gap:.5rem;margin:1.5rem 0}
.report-navigation a{display:inline-flex;align-items:center;min-height:44px;padding:.5rem .85rem;
background:white;border:1px solid #d5dbe3;border-radius:8px;text-decoration:none}
.reading-overview{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1rem}
.reading-card{background:white;border:1px solid #d5dbe3;border-radius:12px;padding:1rem;min-width:0}
.reading-card .reading{font-size:1.3rem}.reading-card p{overflow-wrap:anywhere}
@media(max-width:720px){.reading-overview{grid-template-columns:minmax(0,1fr)}}
@media(max-width:480px){main{margin:1rem auto}dl{grid-template-columns:minmax(0,1fr);gap:.25rem}
dd{margin-bottom:.75rem}.entry,.calculation,.recipe-reference{padding:.75rem}}
@media print{body{background:white}main{max-width:none;margin:0}.entry{break-inside:avoid}}
"""


def render_report(summary, temperature_graphs, zone=None):
    zone = display_zone(summary.get("display_time_zone", "UTC")) if zone is None else zone
    day = summary["day"]
    lifecycle = {
        entry["data"].get("action") or entry["data"].get("event"): entry for entry in summary["entries"]
        if entry["kind"] == "lifecycle"
    }

    def day_time(event, key):
        entry = lifecycle.get(event)
        return _time(entry, zone) if entry else (
            display_timestamp(day.get(key), zone) + " — clock quality unknown."
        )

    warnings = "".join(f"<li>{_escape(warning)}</li>" for warning in summary["warnings"])
    warning_block = f'<aside aria-label="Record warnings"><ul>{warnings}</ul></aside>' if warnings else ""
    status = {
        "complete": "Complete", "partial": "Partial",
        "unavailable": "Unavailable", "not_configured": "Not configured",
        "recovered_unverified": "Recovered; completeness unverified",
    }.get(summary["temperatures"]["temperature_status"], "Unknown")
    raw = json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
        f"<title>BrewScribe — {_escape(day['name'])}</title>"
        f"<style>{STYLES}{GRAPH_STYLES}</style></head><body>"
        f'<main data-brewscribe-report="1" data-day-id="{_escape(day["day_id"])}">'
        f'<header><p class="eyebrow">BrewScribe · Finished brew log</p><h1>{_escape(day["name"])}</h1>'
        f'<p>Recorded start: {_escape(day_time("started", "started_at"))}</p></header>'
        f'{_reading_overview(summary)}'
        f'{warning_block}'
        '<details class="report-details"><summary>Times, archive status and record limits</summary>'
        f'<p>Display time zone: <strong>{_escape(summary.get("display_time_zone", "UTC"))}</strong>. '
        "Event times include their UTC offset. Archived temperature timestamps remain exactly as logged.</p>"
        f'<dl><dt>Started</dt><dd>{_escape(day_time("started", "started_at"))}</dd>'
        f'<dt>Closed</dt><dd>{_escape(day_time("finished", "finished_at"))}</dd>'
        f'<dt>Temperature archive</dt><dd>{_escape(status)} · '
        f'{_escape(summary["temperatures"]["point_count"])} numeric points</dd></dl>'
        f'<h2>Record limits and warnings</h2><p>{_escape(summary["scope"])}</p><p>Receipt order is upload order, not necessarily event-time order. '
        "Display values are rounded for reading; saved numeric values, timestamps and clock provenance remain in the data files. "
        "Typed trailing zeros in readings are not retained.</p></details>"
        '<nav class="report-navigation" aria-label="Report sections">'
        '<a href="#reading-overview">Readings</a><a href="#temperature-history">Temperatures</a>'
        '<a href="#calculations-heading">Calculations</a><a href="#entries-heading">Brew-day entries</a></nav>'
        f'<section id="temperature-history">{temperature_graphs}</section>'
        f'{_recipe_references(summary)}'
        '<section aria-labelledby="entries-heading"><h2 id="entries-heading">Brew-day entries in receipt order</h2>'
        f'{_timeline(summary, zone)}</section>'
        '<section aria-labelledby="calculations-heading"><h2 id="calculations-heading">Calculations</h2>'
        f'{_calculations(summary)}</section>'
        '<footer><h2>Original data and downloads</h2><p>This report works offline without scripts or network access.</p>'
        '<p>The downloaded ZIP includes <code>summary.json</code> (full summary), '
        '<code>events.csv</code> (entries), <code>temperatures.csv</code> (archived temperatures) '
        'and <code>clock-observations.json</code> (clock observations).</p>'
        '<details class="raw-details"><summary>Original entries, IDs and clock provenance</summary>'
        f"<pre>{_escape(raw)}</pre></details></footer></main></body></html>"
    )
