"""Past brews: every finished brew's brewhouse efficiency, boil-off per hour and mash efficiency, and For BeerSmith,
the figures to type into BeerSmith's equipment profile, averaged over the latest real brews.

The figures come from the report's own code (report_data.Figures). record() keeps what Past brews needs from one brew
as a small JSON-ready dictionary in US gallons, so the brew's temperature log is read again only when the brew changes.
history() puts the brews together: which are counted, the averages, and the words of the For BeerSmith notes.
"""

from __future__ import annotations

from collections import Counter
from typing import Optional

from .beerxml import LITRES
from .report_data import FIGURE_KEYS, MISSING, Sheet

# The BeerSmith figures average this many of the latest real brews that aren't left out.
WINDOW = 5
LABELS = {"brewhouse_efficiency": "Brewhouse Efficiency", "boil_off": "Boil Off", "mash_efficiency": "Mash efficiency"}
REASONS = {"brix": "Brix with no wort correction factor", "no_temperature": "no kettle temperature logged",
           "timer": "boil timed by the recipe's timer"}
# A brew whose figures couldn't be worked out, or with no volume or gravity at all, lacks every figure.
WHOLE_BREW = {
    "nothing_recorded": (("has no volumes or gravities", "have no volumes or gravities"), "any volumes or gravities"),
    "error": (("couldn't be worked out", "couldn't be worked out"), "figures that could be worked out"),
}
CHECK_ORDER = [*MISSING, *WHOLE_BREW]


def record(sheet: Sheet) -> dict:
    """What Past brews needs from one brew. Volumes are US gallons; the words of a missing figure are its short
    wording for the table, and what the brew lacks for the For BeerSmith note."""
    figures = sheet.figures
    return {
        "simulator": sheet.simulator,
        "volume_unit": figures.unit,
        "nothing_recorded": figures.nothing_recorded,
        "planned_efficiency": figures.planned_efficiency,
        "planned_boil_off": figures.planned_boil_off,
        "loss": figures.loss_gallons,
        "figures": {
            key: {"value": figures[key].value, "rough": list(figures[key].rough), "missing": figures[key].missing,
                  "short": figures[key].short, "lacks": figures[key].lacks, "thing": figures[key].thing}
            for key in FIGURE_KEYS
        },
    }


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


class Units:
    """Every brew shown in one volume unit: the newest real brew's."""

    def __init__(self, unit: str):
        self.unit = unit if unit in {"us_gal", "l"} else "us_gal"
        self.word = "gal" if self.unit == "us_gal" else "L"
        self.rate = f"{self.word}/hr"
        self.places = 2 if self.unit == "us_gal" else 1

    def volume(self, gallons: float) -> float:
        return gallons if self.unit == "us_gal" else gallons * LITRES["gal"]

    def value(self, key: str, value: float) -> float:
        return self.volume(value) if key == "boil_off" else value

    def shown(self, key: str, value: float) -> str:
        return f"{value:.{self.places}f}" if key == "boil_off" else f"{value:.0f}"

    def unit_of(self, key: str) -> str:
        return self.rate if key == "boil_off" else "%"


def history(days: list, records: dict, left_out: dict) -> dict:
    """Past brews from the finished brews (newest first), each one's record (None while it's still to be worked out,
    {"error": True} when it couldn't be) and the brews left out of the BeerSmith figures with their reasons.

    Simulator brews are listed but never counted. The 5 latest of the rest that aren't left out are counted; a brew's
    figures can't change which brews those are. Until every brew that could change them is worked out, the figures
    aren't averaged and "beersmith" is None."""
    ready = [(day, records[day.day_id]) for day in days
             if records.get(day.day_id) is not None and not records[day.day_id].get("error")]
    newest = next((record for _, record in ready if not record["simulator"]), ready[0][1] if ready else None)
    units = Units(newest["volume_unit"] if newest else "us_gal")
    brews, counted, settled = [], [], True
    for day in days:
        record = records.get(day.day_id)
        state = "pending" if record is None else "error" if record.get("error") else "ready"
        simulator = record["simulator"] if state == "ready" else None
        if simulator:
            status = "simulator"
        elif day.day_id in left_out:
            status = "left_out"
        elif state == "pending":
            # Until it's worked out, nobody knows whether it ran on a simulator, so whether it takes a place.
            status = "pending"
            settled = settled and len(counted) >= WINDOW
        elif not settled:
            status = "pending"
        elif len(counted) < WINDOW:
            status = "counted"
            counted.append((day, record))
        else:
            status = "older"
        brews.append({
            "day": day, "state": state, "simulator": simulator, "status": status,
            "reason": left_out[day.day_id]["reason"] if status == "left_out" else "",
            "nothing_recorded": state == "ready" and record["nothing_recorded"],
            "figures": _cells(record, units) if state == "ready" else None,
        })
    real = next((record for _, record in ready if not record["simulator"]), None)
    return {
        "window": WINDOW,
        "volume_unit": units.unit,
        "complete": all(brew["state"] != "pending" for brew in brews),
        "brews": brews,
        "beersmith": _beersmith(counted, real, units) if settled else None,
    }


def _cells(record: dict, units: Units) -> list[dict]:
    cells = []
    for key in FIGURE_KEYS:
        figure = record["figures"][key]
        value = figure["value"]
        cells.append({
            "key": key, "value": None if value is None else units.value(key, value),
            "shown": "" if value is None else units.shown(key, units.value(key, value)),
            "unit": units.unit_of(key), "rough": bool(figure["rough"]) and value is not None, "short": figure["short"],
        })
    return cells


def _lacking(day, record: dict, key: str) -> Optional[tuple]:
    """(name, what the brew lacks singular and plural, its check, what's missing) for a counted brew without the
    figure, or None when it has it."""
    for whole in ("error", "nothing_recorded"):
        if record.get(whole):
            lacks, thing = WHOLE_BREW[whole]
            return day.name, lacks, whole, thing
    figure = record["figures"][key]
    if figure["value"] is not None:
        return None
    return day.name, tuple(figure["lacks"]), figure["missing"], figure["thing"]


def _beersmith(counted: list, latest: Optional[dict], units: Units) -> Optional[dict]:
    """The three For BeerSmith lines, each with its average, or the words for what none of the counted brews has.
    latest is the newest real brew's record: the values the figures replace come from its recipe file."""
    if not counted:
        return {"counted": [], "lines": []}
    lines = []
    for key in FIGURE_KEYS:
        rows, lacking = [], []
        for day, record in counted:
            missing = _lacking(day, record, key)
            if missing is None:
                figure = record["figures"][key]
                rows.append((day, record, units.value(key, figure["value"]), figure["rough"]))
            else:
                lacking.append(missing)
        line = {"key": key, "label": LABELS[key], "unit": units.unit_of(key), "shown": "", "rough": False,
                "note": "", "empty": ""}
        if not rows:
            line["empty"] = _none_yet(len(counted), lacking)
        else:
            values = [value for _, _, value, _ in rows]
            average = sum(values) / len(values)
            line.update(value=average, shown=units.shown(key, average), rough=all(rough for *_, rough in rows),
                        note=_note(key, rows, lacking, latest, units))
        lines.append(line)
    return {"counted": [day.day_id for day, _ in counted], "lines": lines}


def _none_yet(count: int, lacking: list) -> str:
    """"None of the 5 counted brews has … yet", naming what most of them lack; the earlier check wins a tie."""
    tally = Counter((missing[2], missing[3]) for missing in lacking)
    (_, thing), _ = min(tally.items(), key=lambda item: (-item[1], CHECK_ORDER.index(item[0][0])
                                                         if item[0][0] in CHECK_ORDER else len(CHECK_ORDER)))
    if count == 1:
        return f"Your 1 counted brew doesn't have {thing} yet."
    return f"None of the {count} counted brews has {thing} yet."


def _note(key: str, rows: list, lacking: list, latest: Optional[dict], units: Units) -> str:
    parts = []
    if key == "brewhouse_efficiency":
        if latest and latest["planned_efficiency"] is not None:
            parts.append(f"Replaces the {latest['planned_efficiency']:.0f} % in your latest recipe file.")
        losses = sorted({round(units.volume(record["loss"]), 2) for _, record, _, _ in rows if record["loss"] is not None})
        if len(losses) == 1:
            parts.append(f"Uses the {losses[0]:.2f} {units.word} trub and chiller loss in your equipment profile.")
        elif losses:
            parts.append(f"Uses the trub and chiller loss in each brew's recipe file, {losses[0]:.2f} to "
                         f"{losses[-1]:.2f} {units.word}.")
    elif key == "boil_off":
        if latest and latest["planned_boil_off"] is not None:
            planned = units.shown(key, units.volume(latest["planned_boil_off"]))
            parts.append(f"Replaces the {planned} {units.rate} in your latest recipe file.")
    else:
        parts.append("Not in the equipment profile: compare it with BeerSmith's Est Mash Efficiency.")
    values = [value for _, _, value, _ in rows]
    low, high = units.shown(key, min(values)), units.shown(key, max(values))
    percent = " %" if key != "boil_off" else ""
    spread = "" if len(rows) == 1 else f", all {low}{percent}" if low == high else f", {low} to {high}{percent}"
    if not lacking:
        parts.append(f"From {len(rows)} brew{'' if len(rows) == 1 else 's'}{spread}.")
    else:
        groups = {}
        for name, lacks, *_ in lacking:
            groups.setdefault(tuple(lacks), []).append(name)
        clauses = "; ".join(f"{_join(names)} {lacks[0] if len(names) == 1 else lacks[1]}"
                            for lacks, names in groups.items())
        parts.append(f"From {len(rows)} of them{spread}: {clauses}.")
    rough = [(day.name, reasons) for day, _, _, reasons in rows if reasons]
    if rough:
        parts.append("Rough (≈): " + "; ".join(
            f"{name}, {' and '.join(REASONS.get(reason, reason) for reason in reasons)}" for name, reasons in rough) + ".")
    return " ".join(parts)
