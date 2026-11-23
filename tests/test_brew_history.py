"""Brew history: brewhouse efficiency, boil-off per hour and mash efficiency, worked out once from a finished brew's
records for the report's Targets box and for Past brews; the BeerSmith figures; and leaving a brew out of them or
counting it again. Every brew here is synthetic, made inside the test."""

import html
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from cbpi4_BrewScribe.beerxml import read_recipe
from cbpi4_BrewScribe.history import history, record as history_record
from cbpi4_BrewScribe.report import render_report
from cbpi4_BrewScribe.report_data import MISSING, SUCROSE_POINTS, water_density
from cbpi4_BrewScribe.service import APIError, BrewDayService
from cbpi4_BrewScribe.store import BrewDayStore, ConflictError, Entry
from cbpi4_BrewScribe.summary import FIGURES_FILE, SummaryManager

from test_report_rendering import RECIPE, Brew, Markup, SheetTestCase, words

GALLON = 3.785411784
POUND = 0.45359237
# The kettle reaches the boil 4 h after the log opens.
REACHED = 4 * 3600
NO_RECIPE = b""
CELLS = ("Volume before the boil Planned", "Volume into the fermenter Planned", "Original gravity Planned",
         "Mash pH Planned", "Mash efficiency Brewed", "Brewhouse efficiency Planned", "Boil Planned", "Boil-off Planned",
         "Bitterness Planned", "After fermentation Planned")


def celsius(fahrenheit):
    return (fahrenheit - 32) * 5 / 9


def fermentable(name, pounds, potential="1.037", kind="Grain", extra=""):
    return (f"<FERMENTABLE><NAME>{name}</NAME><TYPE>{kind}</TYPE><AMOUNT>{pounds * POUND:.10f}</AMOUNT>"
            f"{'' if potential is None else f'<POTENTIAL>{potential}</POTENTIAL>'}{extra}</FERMENTABLE>")


# 19 lb of 2-row and 2 lb of Munich at 37 points a pound, and 1 lb of crystal at 34: 811 points.
MALT = fermentable("Pale 2-Row", 19) + fermentable("Munich", 2) + fermentable("Crystal 40", 1, "1.034")


def equipment(loss="3.7854336", top_up="0", evaporation="3.2608696", boil="87.0649728"):
    """An equipment profile like the brewer's: 1.00 gal of trub and chiller loss, no water added in the fermenter, and
    3.26 % of a 23 gal boil boiled off an hour (0.75 gal/hr)."""
    parts = "".join(f"<{tag}>{value}</{tag}>" for tag, value in (
        ("BOIL_SIZE", boil), ("EVAP_RATE", evaporation), ("TRUB_CHILLER_LOSS", loss), ("TOP_UP_WATER", top_up),
    ) if value is not None)
    return f"<EQUIPMENT><NAME>Kit</NAME>{parts}</EQUIPMENT>"


def recipe_file(fermentables=MALT, profile=None, efficiency="60"):
    """A BeerXML file for the test recipe: a 10.5 gal batch planned at 60 % brewhouse efficiency."""
    profile = equipment() if profile is None else profile
    return (f'<?xml version="1.0" encoding="ISO-8859-1"?><RECIPES><RECIPE><NAME>{RECIPE}</NAME><TYPE>All Grain</TYPE>'
            "<BATCH_SIZE>39.7468</BATCH_SIZE><BOIL_SIZE>48.8318</BOIL_SIZE><BOIL_TIME>60</BOIL_TIME>"
            f"<EFFICIENCY>{efficiency}</EFFICIENCY><FERMENTABLES>{fermentables}</FERMENTABLES>{profile}"
            "</RECIPE></RECIPES>").encode("iso-8859-1")


def kettle_rows(held, pre_temp, after_temp, transfer_temp):
    """The Boil Kettle's log every 30 s: at pre_temp before the boil, boiling from 4:00 for held minutes, then
    after_temp 2 min after the boil and chilled to transfer_temp in the kettle."""
    until = REACHED + held * 60
    points = [(0, 68.0), (REACHED - 3600, pre_temp), (REACHED - 2400, pre_temp), (REACHED - 30, 209.0),
              (REACHED, 211.5), (until - 30, 211.6), (until, 208.0), (until + 120, after_temp),
              (until + 1200, transfer_temp), (until + 4200, transfer_temp)]
    rows = []
    for t in range(0, until + 4200 + 1, 30):
        for (t1, v1), (t2, v2) in zip(points, points[1:]):
            if t1 <= t <= t2:
                rows.append((t, v1 if t2 == t1 else v1 + (v2 - v1) * (t - t1) / (t2 - t1)))
                break
    return rows


def kettle_brew(held=62, timer="60", pre=(12.9, 162.0), pre_gravity=1.048, pre_brix=None, pre_stage="pre_boil",
                after=((11.8, 207.0),), after_gravity=None, after_delay=120, transfer=(11.4, 70.0), og=1.053,
                transfer_vessel=("Boil Kettle", "bk"), logged=True, boil=True, also=()):
    """A brew read the way the brewer reads it, all in the Boil Kettle: Before boil, After boil, then Final volume /
    transfer once the wort is chilled, before it leaves the kettle. pre and transfer are (gal, °F at the reading);
    after holds one (gal, °F) for each After boil volume. pre_brix is (°Bx, its SG estimate, wort correction factor),
    read in place of the Before boil SG. also adds (kind, value, seconds, vessel, vessel ID, stage) readings, each
    optionally with a dict of more data."""
    brew = Brew()
    until = REACHED + held * 60
    kettle = {"vessel": "Boil Kettle", "vessel_id": "bk"}
    if boil:
        brew.step("boil", "Boil", "BoilStep", REACHED - 300, until + 600, Temp="210.2", Timer=timer, Kettle="bk",
                  Sensor="probe-bk")
    if pre is not None:
        brew.reading("volume", pre[0], REACHED - 3000, stage=pre_stage, **kettle)
    if pre_gravity is not None:
        brew.reading("gravity", pre_gravity, REACHED - 2880, stage="pre_boil", **kettle)
    if pre_brix is not None:
        brew.brix(pre_brix[0], REACHED - 2880, pre_brix[1], pre_brix[2], stage="pre_boil", **kettle)
    for index, (volume, _) in enumerate(after):
        brew.reading("volume", volume, until + after_delay + index * 60, stage="post_boil", **kettle)
    if after_gravity is not None:
        brew.reading("gravity", after_gravity, until + after_delay + 30, stage="post_boil", **kettle)
    if transfer is not None:
        brew.reading("volume", transfer[0], until + 3000, stage="transfer", vessel=transfer_vessel[0],
                     vessel_id=transfer_vessel[1])
    if og is not None:
        brew.reading("gravity", og, until + 3120, stage="transfer", **kettle)
    for kind, value, seconds, vessel, vessel_id, stage, *data in also:
        brew.reading(kind, value, seconds, vessel=vessel, vessel_id=vessel_id, stage=stage, **(data[0] if data else {}))
    temperatures = (pre[1] if pre else 160.0, after[0][1] if after else 207.0, transfer[1] if transfer else 70.0)
    brew.probe("probe-bk", "Boil Kettle", kettle_rows(held, *temperatures) if logged else [])
    brew.close(until + 4000)
    return brew


def cells(targets):
    """The Targets box's cells as text, by title, in the order they must appear."""
    starts, start = [], 0
    for title in CELLS:
        start = targets.index(title, start)
        starts.append(start)
    return {title.rsplit(" ", 1)[0]: targets[begin:end].strip()
            for title, begin, end in zip(CELLS, starts, starts[1:] + [len(targets)])}


class FigureTestCase(SheetTestCase):
    def figures(self, brew, recipe=None):
        return self.sheet(brew, recipe=recipe_file() if recipe is None else recipe or None).figures

    def cells(self, brew, recipe=None):
        page = self.page(brew, recipe=recipe_file() if recipe is None else recipe or None)
        return cells(self.section(page, "Targets"))


class RecipeFileTests(unittest.TestCase):
    def test_the_recipe_file_gives_each_fermentables_potential_and_the_equipment_profiles_losses(self):
        data = recipe_file(
            fermentable("Pale 2-Row", 20, "1.0368", extra="<YIELD>80.0</YIELD><ADD_AFTER_BOIL>FALSE</ADD_AFTER_BOIL>")
            + fermentable("Honey", 1, None, "Sugar", "<YIELD>75</YIELD><ADD_AFTER_BOIL>TRUE</ADD_AFTER_BOIL>")
            + fermentable("Odd", 1, "lots", extra="<YIELD>-4</YIELD>")
            + fermentable("Too strong", 1, "1.9", extra="<YIELD>130</YIELD>"),
            profile=equipment(top_up="7.5708672"))
        recipe = read_recipe(data, [RECIPE])
        pale, honey, odd, strong = recipe["fermentables"]
        self.assertEqual((pale["potential"], pale["yield_percent"], pale["after_boil"], pale["type"]),
                         (1.0368, 80.0, False, "grain"))
        self.assertEqual((honey["potential"], honey["yield_percent"], honey["after_boil"], honey["type"]),
                         (None, 75.0, True, "sugar"))
        self.assertEqual([(item["potential"], item["yield_percent"]) for item in (odd, strong)], [(None, None)] * 2)
        profile = recipe["equipment_profile"]
        self.assertAlmostEqual(profile["trub_chiller_loss_litres"], 3.7854336)
        self.assertAlmostEqual(profile["top_up_water_litres"], 7.5708672)
        self.assertAlmostEqual(profile["evaporation_percent"], 3.2608696)
        self.assertAlmostEqual(profile["boil_litres"], 87.0649728)

    def test_a_missing_or_odd_loss_stays_missing_and_a_display_value_stands_in_for_a_bad_one(self):
        display = ("<EQUIPMENT><TRUB_CHILLER_LOSS>x</TRUB_CHILLER_LOSS><DISPLAY_TRUB_CHILLER_LOSS>1.00 gal"
                   "</DISPLAY_TRUB_CHILLER_LOSS></EQUIPMENT>")
        for profile, litres in ((equipment(loss=None), None), (equipment(loss=""), None), ("", None),
                                (equipment(loss="none"), None), (equipment(loss="-1"), None),
                                (equipment(loss="0"), 0.0), (display, GALLON)):
            with self.subTest(profile=profile):
                found = read_recipe(recipe_file(profile=profile), [RECIPE])["equipment_profile"]
                if litres is None:
                    self.assertIsNone(found["trub_chiller_loss_litres"])
                else:
                    self.assertAlmostEqual(found["trub_chiller_loss_litres"], litres)
        odd = read_recipe(recipe_file(profile=equipment(evaporation="140", top_up="lots")), [RECIPE])
        self.assertEqual((odd["equipment_profile"]["evaporation_percent"], odd["equipment_profile"]["top_up_water_litres"]),
                         (None, None))

    def test_a_file_with_a_document_type_or_too_big_is_still_not_read(self):
        hostile = recipe_file().replace(b"<RECIPES>", b'<!DOCTYPE r [<!ENTITY a "x">]><RECIPES>')
        self.assertIsNone(read_recipe(hostile, [RECIPE]))
        self.assertIsNone(read_recipe(recipe_file() + b" " * (2 * 1024 * 1024), [RECIPE]))


class FigureTests(FigureTestCase):
    def test_water_shrinks_about_four_percent_from_boiling_and_the_profile_gives_the_planned_figures(self):
        self.assertAlmostEqual(water_density(100), 958.4, places=1)
        self.assertAlmostEqual(water_density(20), 998.2, places=1)
        self.assertAlmostEqual(1 - water_density(100) / water_density(20), .0399, places=4)
        figures = self.figures(kettle_brew(), recipe_file(fermentable("Pale 2-Row", 20, "1.0368")))
        self.assertAlmostEqual(figures.mashed_points, 736, places=6)
        self.assertAlmostEqual(figures.planned_boil_off, .75, places=4)
        self.assertAlmostEqual(figures.loss_gallons, 1.0, places=4)
        self.assertEqual(figures.planned_efficiency, 60)

    def test_each_figure_is_worked_out_from_the_kettle_at_68_f_or_at_boiling(self):
        figures = self.figures(kettle_brew())
        density = lambda fahrenheit: water_density(celsius(fahrenheit))
        self.assertAlmostEqual(figures.mashed_points, 811, places=6)
        before = 12.9 * density(162) / water_density(20)
        self.assertAlmostEqual(figures.mash_efficiency.value, 48 * before / 811 * 100, places=6)
        into = 11.4 * density(70) / water_density(20) - 3.7854336 / GALLON
        self.assertAlmostEqual(figures.fermenter.value, into, places=6)
        self.assertAlmostEqual(figures.brewhouse_efficiency.value, 53 * into / 811 * 100, places=6)
        boiled = (12.9 * density(162) - 11.8 * density(207)) / water_density(100)
        self.assertAlmostEqual(figures.boil_off.value, boiled / (62 / 60), places=6)
        keys = ("mash_efficiency", "brewhouse_efficiency", "boil_off")
        self.assertEqual([round(figures[key].value, 2) for key in keys], [74.69, 67.95, 1.28])
        self.assertEqual([figures[key].rough for key in keys], [[], [], []])

    def test_the_targets_box_shows_each_figure_with_its_arithmetic_in_order(self):
        shown = self.cells(kettle_brew())
        self.assertEqual(shown["Volume into the fermenter"], (
            "Volume into the fermenter Planned 10.5 gal Brewed 10.4 gal 0.1 gal under 11.4 gal in the Boil Kettle at "
            "Final volume / transfer, 5:52 (Sat 12:52 AM), less the 1.00 gal your equipment profile allows for trub and chiller loss."))
        self.assertEqual(shown["Mash efficiency"], (
            "Mash efficiency Brewed 75 % 1.048 and 12.9 gal at Before boil, 162 °F (12.6 gal at 68 °F): 606 of the "
            "malt's 811 points."))
        self.assertEqual(shown["Brewhouse efficiency"], (
            "Brewhouse efficiency Planned 60 % Brewed 68 % 8 % over 1.053 and 10.4 gal into the fermenter: 551 of the "
            "malt's 811 points."))
        self.assertEqual(shown["Boil-off"], (
            "Boil-off Planned 0.75 gal/hr Brewed 1.28 gal/hr 0.53 gal/hr over 12.9 gal at Before boil (162 °F) to "
            "11.8 gal at After boil (207 °F): 1.32 gal boiled off over the 1 h 02 min boil, with both volumes "
            "corrected to boiling temperature."))

    def test_a_volume_read_hot_is_counted_at_68_f_and_a_late_after_boil_volume_is_named(self):
        hot = kettle_brew(transfer=(11.7, 180.0), after=((12.8, 195.0), (11.5, 180.0)))
        self.assertAlmostEqual(self.figures(hot).fermenter.inputs["cooled"],
                               11.7 * water_density(celsius(180)) / water_density(20), places=6)
        shown = self.cells(hot)
        self.assertIn("11.7 gal in the Boil Kettle at Final volume / transfer, 5:52 (Sat 12:52 AM), at 180 °F (11.4 gal at 68 °F), "
                      "less the 1.00 gal your equipment profile allows for trub and chiller loss.",
                      shown["Volume into the fermenter"])
        self.assertIn("12.9 gal at Before boil (162 °F) to 12.8 gal at After boil (195 °F, the first of 2 After boil "
                      "volumes):", shown["Boil-off"])
        late = self.cells(kettle_brew(after_delay=14 * 60))["Boil-off"]
        self.assertTrue(late.endswith("After boil was read 14 min after the boil ended."), late)
        self.assertNotIn("after the boil ended", self.cells(kettle_brew(after_delay=4 * 60))["Boil-off"])

    def test_the_volume_into_the_fermenter_follows_the_kettle_rule(self):
        no_loss = recipe_file(profile=equipment(loss=None))
        for brew, recipe, planned, expected in (
            (kettle_brew(), recipe_file(profile=equipment(loss="0")), "10.5 gal",
             "Brewed 11.4 gal 0.9 gal over 11.4 gal in the Boil Kettle at Final volume / transfer, 5:52 (Sat 12:52 AM). Your "
             "equipment profile's trub and chiller loss is 0, so all of it counts as going into the fermenter."),
            (kettle_brew(), no_loss, "10.5 gal",
             "Brewed Not worked out 11.4 gal in the Boil Kettle at Final volume / transfer, 5:52 (Sat 12:52 AM). The recipe file "
             "gives no trub and chiller loss, so the volume into the fermenter can't be worked out."),
            (kettle_brew(transfer=(.8, 70.0)), None, "10.5 gal",
             "Brewed Not worked out 0.8 gal in the Boil Kettle at Final volume / transfer, 5:52 (Sat 12:52 AM): no more than the "
             "1.00 gal your equipment profile allows for trub and chiller loss. One of them is probably mistyped."),
            (kettle_brew(transfer_vessel=("Mash Tun", "mt")), None, "10.5 gal",
             "Brewed Not worked out 11.4 gal in the Mash Tun at Final volume / transfer, 5:52 (Sat 12:52 AM). This needs the "
             "volume in the Boil Kettle, read before the transfer."),
            (kettle_brew(), NO_RECIPE, "Not in the recipe file",
             "Brewed Not worked out 11.4 gal in the Boil Kettle at Final volume / transfer, 5:52 (Sat 12:52 AM). No recipe file for "
             "this brew, so the volume into the fermenter can't be worked out."),
            (kettle_brew(transfer=None), None, "10.5 gal",
             "Brewed Not recorded Last volume: 11.8 gal in the Boil Kettle at After boil, 5:04 (Sat 12:04 AM)."),
            (kettle_brew(transfer=None, after=()), None, "10.5 gal",
             "Brewed Not recorded Nothing saved at Final volume / transfer."),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(self.cells(brew, recipe)["Volume into the fermenter"],
                                 f"Volume into the fermenter Planned {planned} {expected}")
        for recipe in (no_loss, recipe_file(profile="")):
            with self.subTest(recipe=recipe):
                figure = self.figures(kettle_brew(), recipe).brewhouse_efficiency
                self.assertEqual((figure.value, figure.missing), (None, "fermenter_no_loss"))

    def test_sugars_count_at_100_percent_off_the_fermenter_and_after_boil_additions_count_nowhere(self):
        recipe = recipe_file(MALT + fermentable("Corn Sugar", 1, "1.046", "Sugar")
                             + fermentable("Light DME", .5, "1.044", "Dry Extract")
                             + fermentable("Lactose", 1, "1.035", "Sugar", "<ADD_AFTER_BOIL>TRUE</ADD_AFTER_BOIL>")
                             + fermentable("Flaked Oats", 1, None, "Adjunct", "<YIELD>70</YIELD>"))
        figures = self.figures(kettle_brew(), recipe)
        oats = 70 * SUCROSE_POINTS / 100
        self.assertAlmostEqual(figures.mashed_points, 811 + oats, places=6)
        self.assertAlmostEqual(figures.sugar_points, 46 + 22, places=6)
        before = 12.9 * water_density(celsius(162)) / water_density(20)
        self.assertAlmostEqual(figures.mash_efficiency.value, 48 * before / (811 + oats) * 100, places=6)
        self.assertAlmostEqual(figures.brewhouse_efficiency.value,
                               (53 * figures.fermenter.value - 68) / (811 + oats) * 100, places=6)
        self.assertEqual(self.cells(kettle_brew(), recipe)["Brewhouse efficiency"], (
            "Brewhouse efficiency Planned 60 % Brewed 57 % 3 % under 1.053 and 10.4 gal into the fermenter: 551 "
            "points. Taking off the 68 from sugar in the boil leaves 483 of the malt's 843 points."))

    def test_the_original_gravity_falls_back_to_after_boil_unless_the_recipe_adds_water_in_the_fermenter(self):
        after = kettle_brew(og=None, after_gravity=1.058)
        self.assertAlmostEqual(self.figures(after).brewhouse_efficiency.inputs["sg"], 1.058)
        self.assertIn("Brewed 74 % 14 % over 1.058 at After boil and 10.4 gal into the fermenter: 603 of the malt's 811 "
                      "points.", self.cells(after)["Brewhouse efficiency"])
        topped = recipe_file(profile=equipment(top_up="7.5708672"))
        both = kettle_brew(og=1.045, after_gravity=1.058)
        self.assertAlmostEqual(self.figures(both, topped).brewhouse_efficiency.inputs["sg"], 1.058)
        self.assertAlmostEqual(self.figures(both).brewhouse_efficiency.inputs["sg"], 1.045)
        self.assertEqual(self.figures(kettle_brew(), topped).brewhouse_efficiency.missing,
                         "brewhouse_needs_after_boil_gravity")

    def test_rough_figures_carry_the_mark_and_say_why(self):
        brix = kettle_brew(pre_gravity=None, pre_brix=(11.9, 1.048, None))
        self.assertEqual(self.figures(brix).mash_efficiency.rough, ["brix"])
        self.assertEqual(self.cells(brix)["Mash efficiency"], (
            "Mash efficiency Brewed ≈75 % 1.048 and 12.9 gal at Before boil, 162 °F (12.6 gal at 68 °F): 606 of the "
            "malt's 811 points. Rough: no wort correction factor was set."))
        factor = kettle_brew(pre_gravity=None, pre_brix=(12.4, 1.048, 1.04))
        self.assertEqual(self.figures(factor).mash_efficiency.rough, [])
        unlogged = kettle_brew(logged=False)
        figures = self.figures(unlogged)
        self.assertEqual([figures[key].rough for key in ("fermenter", "mash_efficiency", "brewhouse_efficiency",
                                                         "boil_off")],
                         [["no_temperature"], ["no_temperature"], ["no_temperature"], ["timer", "no_temperature"]])
        self.assertAlmostEqual(figures.boil_off.value, 12.9 - 11.8, places=6)
        shown = self.cells(unlogged)
        as_read = "Rough: no Boil Kettle temperature was logged, so the volume is used as read."
        self.assertEqual(shown["Volume into the fermenter"], (
            "Volume into the fermenter Planned 10.5 gal Brewed ≈10.4 gal 0.1 gal under 11.4 gal in the Boil Kettle at "
            f"Final volume / transfer, 5:52 (Sat 12:52 AM), less the 1.00 gal your equipment profile allows for trub and chiller "
            f"loss. {as_read}"))
        self.assertEqual(shown["Mash efficiency"], (
            f"Mash efficiency Brewed ≈76 % 1.048 and 12.9 gal at Before boil: 619 of the malt's 811 points. {as_read}"))
        self.assertEqual(shown["Brewhouse efficiency"], (
            "Brewhouse efficiency Planned 60 % Brewed ≈68 % 8 % over 1.053 and 10.4 gal into the fermenter: 551 of the "
            f"malt's 811 points. {as_read}"))
        self.assertEqual(shown["Boil-off"], (
            "Boil-off Planned 0.75 gal/hr Brewed ≈1.10 gal/hr 0.35 gal/hr over 12.9 gal at Before boil to 11.8 gal at "
            "After boil: 1.10 gal boiled off over the 1 h 00 min boil. Rough: the boil is timed by the recipe's 60 min "
            "timer; the kettle's log doesn't show it. No Boil Kettle temperature was logged, so the volume is used as "
            "read."))

    def test_only_the_boil_kettles_volumes_count_and_last_runnings_stands_in_for_before_boil(self):
        elsewhere = kettle_brew(also=[("volume", 6.0, REACHED - 2900, "Mash Tun", "mt", "pre_boil")])
        self.assertEqual(self.figures(elsewhere).mash_efficiency.inputs["volume"].value, 12.9)
        runnings = kettle_brew(pre_stage="last_runnings")
        self.assertEqual(self.figures(runnings).mash_efficiency.inputs["volume"].stage, "last_runnings")
        shown = self.cells(runnings)
        self.assertIn("1.048 at Before boil and 12.9 gal at Last runnings, 162 °F (12.6 gal at 68 °F): 606 of the "
                      "malt's 811 points.", shown["Mash efficiency"])
        self.assertIn("12.9 gal at Last runnings (162 °F) to 11.8 gal at After boil (207 °F):", shown["Boil-off"])

    def test_a_sparge_water_reading_in_the_hlt_changes_only_the_liquor_box(self):
        """Sparge water is what went from the HLT into the mash tun, not what the HLT held. With one in the HLT, the
        Targets box, the HLT's fill and Past brews' figures are the same as without it; only the Liquor box gains it."""
        fill = ("volume", 15.0, 600, "HLT", "hlt", "strike_water")
        sparge = ("volume", 5.4, REACHED - 4200, "HLT", "hlt", "sparge_water", {"level_before": 10.0, "level_after": 4.6})
        without, with_sparge = kettle_brew(also=[fill]), kettle_brew(also=[fill, sparge])
        pages = [self.page(brew, recipe=recipe_file()) for brew in (without, with_sparge)]
        self.assertEqual(self.section(pages[0], "Targets"), self.section(pages[1], "Targets"))
        liquor = [self.section(page, "Liquor") for page in pages]
        self.assertIn("Brewed Not logged Not recorded HLT filled with 15.0 gal at HLT water prep", liquor[0])
        self.assertEqual(liquor[1], liquor[0].replace(
            "Not recorded HLT filled", "5.4 gal HLT 10.0 → 4.6 gal, 2:50 (9:50 PM) HLT filled"))
        records = [history_record(self.sheet(brew, recipe=recipe_file())) for brew in (without, with_sparge)]
        self.assertEqual(records[0], records[1])
        self.assertEqual([round(records[0]["figures"][key]["value"], 2) for key in
                          ("mash_efficiency", "brewhouse_efficiency", "boil_off")], [74.69, 67.95, 1.28])

    def test_every_figure_that_cannot_be_worked_out_says_why(self):
        sugary = recipe_file(MALT + fermentable("Corn Sugar", 3, "1.046", "Sugar"))
        topped = recipe_file(profile=equipment(top_up="7.5708672"))
        brewhouse, mash, boil_off = "Brewhouse efficiency", "Mash efficiency", "Boil-off"
        cases = (
            # (why, brew, recipe file, figure, its short wording for Past brews, its words in the report)
            ("brewhouse_needs_both", kettle_brew(transfer=None, og=None), None, brewhouse,
             "Needs a volume at Final volume / transfer and a gravity",
             "Needs a volume at Final volume / transfer, read in the Boil Kettle before the transfer, and a gravity "
             "there or at After boil."),
            ("fermenter_needs_volume", kettle_brew(transfer=None), None, brewhouse,
             "Needs a volume at Final volume / transfer",
             "Needs a volume at Final volume / transfer, read in the Boil Kettle before the transfer."),
            ("fermenter_elsewhere", kettle_brew(transfer_vessel=("Mash Tun", "mt")), None, brewhouse,
             "Needs a volume at Final volume / transfer",
             "Needs a volume at Final volume / transfer, read in the Boil Kettle before the transfer. The 11.4 gal "
             "there was recorded in the Mash Tun."),
            ("brewhouse_needs_gravity", kettle_brew(og=None), None, brewhouse, "Needs an original gravity",
             "Needs a gravity at Final volume / transfer or After boil."),
            ("brewhouse_needs_after_boil_gravity", kettle_brew(), topped, brewhouse, "Needs an After boil gravity",
             "The recipe adds water in the fermenter, so this needs the kettle's gravity, at After boil."),
            ("no_recipe", kettle_brew(), NO_RECIPE, brewhouse, "No recipe file",
             "No recipe file for this brew."),
            ("no_amount", kettle_brew(), recipe_file("<FERMENTABLE><NAME>Weightless</NAME><TYPE>Grain</TYPE>"
                                                     "<POTENTIAL>1.037</POTENTIAL></FERMENTABLE>"), mash,
             "No amount for Weightless", "The recipe file gives no amount for Weightless."),
            ("no_potential", kettle_brew(), recipe_file(fermentable("Mystery Malt", 19, None)), brewhouse,
             "No potential for Mystery Malt", "The recipe file gives no potential for Mystery Malt."),
            ("no_malt", kettle_brew(), recipe_file(fermentable("Corn Sugar", 2, "1.046", "Sugar")), mash,
             "No malt is mashed", "No malt is mashed in this recipe."),
            ("fermenter_no_loss", kettle_brew(), recipe_file(profile=equipment(loss=None)), brewhouse,
             "No trub and chiller loss in the recipe",
             "The recipe file gives no trub and chiller loss, so BrewScribe can't tell how much of the 11.4 gal in the "
             "Boil Kettle at Final volume / transfer went into the fermenter. For later brews, set it in your "
             "BeerSmith equipment profile."),
            ("fermenter_below_loss", kettle_brew(transfer=(.8, 70.0)), None, brewhouse,
             "Check the volume at Final volume / transfer",
             "The 0.8 gal in the Boil Kettle at Final volume / transfer is no more than the 1.00 gal your equipment "
             "profile allows for trub and chiller loss. One of them is probably mistyped."),
            ("brewhouse_over", kettle_brew(og=1.090), None, brewhouse, "Over 100 %: check the readings",
             "Works out at 115 %, which can't be right: check the volume and gravity at Final volume / transfer."),
            ("brewhouse_over_after_boil", kettle_brew(og=None, after_gravity=1.090), None, brewhouse,
             "Over 100 %: check the readings",
             "Works out at 115 %, which can't be right: check the volume at Final volume / transfer and the gravity "
             "at After boil."),
            ("brewhouse_under", kettle_brew(og=1.010), sugary, brewhouse, "Below 0 %: check the readings",
             "Works out at -4 %, which can't be right: check the volume and gravity at Final volume / transfer."),
            ("brewhouse_under_after_boil", kettle_brew(og=None, after_gravity=1.010), sugary, brewhouse,
             "Below 0 %: check the readings",
             "Works out at -4 %, which can't be right: check the volume at Final volume / transfer and the gravity "
             "at After boil."),
            ("mash_needs_both", kettle_brew(pre=None, pre_gravity=None), None, mash,
             "Needs a Before boil volume and gravity", "Needs a volume and a gravity at Before boil."),
            ("mash_needs_gravity", kettle_brew(pre_gravity=None), None, mash, "Needs a Before boil gravity",
             "Needs a gravity at Before boil."),
            ("mash_needs_volume", kettle_brew(pre=None), None, mash, "Needs a Before boil volume",
             "Needs a volume at Before boil, in the Boil Kettle."),
            ("mash_over", kettle_brew(pre_gravity=1.080), None, mash, "Over 100 %: check the readings",
             "Works out at 124 %, which can't be right: check the volume and gravity at Before boil."),
            ("mash_over_last_runnings", kettle_brew(pre_gravity=1.080, pre_stage="last_runnings"), None, mash,
             "Over 100 %: check the readings",
             "Works out at 124 %, which can't be right: check the volume at Last runnings and the gravity at Before "
             "boil."),
            ("mash_under", kettle_brew(pre_gravity=.998), None, mash, "Below 0 %: check the readings",
             "Works out at -3 %, which can't be right: check the gravity at Before boil."),
            ("boil_off_needs_both", kettle_brew(pre=None, after=()), None, boil_off,
             "Needs Before and After boil volumes", "Needs a volume at Before boil and at After boil."),
            ("boil_off_needs_before", kettle_brew(pre=None), None, boil_off, "Needs a Before boil volume",
             "Needs a volume at Before boil, in the Boil Kettle."),
            ("boil_off_needs_after", kettle_brew(after=()), None, boil_off, "Needs an After boil volume",
             "Needs a volume at After boil, in the Boil Kettle."),
            ("boil_off_no_boil_step", kettle_brew(boil=False), None, boil_off, "No boil step to time it",
             "No boil step in the recipe, so the boil's length is unknown."),
            ("boil_off_no_length", kettle_brew(logged=False, timer=""), None, boil_off, "Boil length unknown",
             "The kettle's log doesn't show the boil, and the boil step has no timer."),
            ("boil_off_more_after", kettle_brew(after=((13.5, 207.0),)), None, boil_off,
             "Check the volumes: more after the boil",
             "The After boil volume (13.5 gal) is no less than the Before boil volume (12.9 gal) once both are "
             "counted at boiling. One of them is probably mistyped."),
        )
        keys = {brewhouse: "brewhouse_efficiency", mash: "mash_efficiency", boil_off: "boil_off"}
        for code, brew, recipe, title, short, long in cases:
            with self.subTest(code=code):
                figure = self.figures(brew, recipe)[keys[title]]
                self.assertEqual((figure.value, figure.missing, figure.short), (None, code, short))
                cell = self.cells(brew, recipe)[title]
                self.assertTrue(cell.endswith(f"Brewed Not worked out {long}"), cell)
        self.assertEqual({case[0] for case in cases}, set(MISSING))

    def test_names_from_the_brew_and_the_recipe_file_are_escaped(self):
        hostile = '<img src=x onerror=alert(1)>'
        brew = kettle_brew(transfer_vessel=(hostile, "other"))
        page = self.page(brew, recipe=recipe_file(fermentable(html.escape(hostile), 19, None)))
        self.assertNotIn("img", Markup(page).tags)
        escaped = html.escape(hostile)
        self.assertIn(f"The 11.4 gal there was recorded in the {escaped}.", page)
        self.assertIn(f"The recipe file gives no potential for {escaped}.", page)

    def test_leaving_a_brew_out_never_changes_its_report(self):
        summary, zone, temperatures = self.inputs(kettle_brew())
        before = render_report(summary, zone, temperatures, None, recipe_file(), "snapshot")
        last = summary["entries"][-1]
        summary["entries"].append({**last, "sequence": last["sequence"] + 1, "entry_id": str(uuid4()),
                                   "kind": "history", "data": {"action": "leave_out", "reason": "Stuck sparge"}})
        self.assertEqual(render_report(summary, zone, temperatures, None, recipe_file(), "snapshot"), before)


def record(*, simulator=False, brewhouse=None, boil_off=None, mash=None, rough=None, missing=None, loss=1.0,
           unit="us_gal", nothing=False, planned=60.0, planned_boil_off=.75):
    """A brew's figures as Past brews keeps them, in US gallons. A figure without a value lacks a Before boil gravity
    unless missing says otherwise."""
    rough, missing = rough or {}, missing or {}
    details = {"malt": "Rye Malt", "kettle": "Boil Kettle"}

    def figure(key, value):
        code = "" if value is not None else missing.get(key, "mash_needs_gravity")
        short, _, lacks, thing = MISSING[code] if code else ("", "", (), "")
        return {"value": value, "rough": rough.get(key, []), "missing": code, "short": short.format(**details),
                "lacks": [phrase.format(**details) for phrase in lacks], "thing": thing.format(**details)}

    return {"simulator": simulator, "volume_unit": unit, "nothing_recorded": nothing, "planned_efficiency": planned,
            "planned_boil_off": planned_boil_off, "loss": loss,
            "figures": {"brewhouse_efficiency": figure("brewhouse_efficiency", brewhouse),
                        "boil_off": figure("boil_off", boil_off), "mash_efficiency": figure("mash_efficiency", mash)}}


def finished(*names):
    """Finished brews, newest first, a week apart."""
    start = datetime(2026, 11, 1, 17, tzinfo=timezone.utc)
    return [SimpleNamespace(day_id=f"day-{index}", name=name, started_at=(start - timedelta(days=7 * index)).isoformat())
            for index, name in enumerate(names)]


class PastBrewsTests(unittest.TestCase):
    def brews(self):
        """Nine brews, newest first: two on the simulator, then real ones, one left out after a stuck sparge."""
        days = finished("MySuperBrewDay", "Brew day", "Citra Pale Ale", "Oktoberfest", "Brown Ale", "Rye IPA",
                        "Kölsch", "Irish Red", "Summer Blonde")
        rough = {"brewhouse_efficiency": ["no_temperature"], "boil_off": ["timer", "no_temperature"],
                 "mash_efficiency": ["no_temperature"]}
        records = dict(zip((day.day_id for day in days), (
            record(simulator=True, boil_off=2.384, missing={"brewhouse_efficiency": "fermenter_needs_volume"}),
            record(simulator=True, nothing=True),
            record(brewhouse=67.95, boil_off=1.277, mash=74.69),
            record(brewhouse=66.6, boil_off=1.163, mash=73.2),
            record(brewhouse=68.6, boil_off=1.052),
            record(brewhouse=52.8, boil_off=1.152, mash=58.2),
            record(brewhouse=69.0, boil_off=1.131, mash=75.0, rough=rough),
            record(brewhouse=70.8, boil_off=1.112, mash=77.6,
                   rough={"brewhouse_efficiency": ["brix"], "mash_efficiency": ["brix"]}),
            record(brewhouse=64.5, boil_off=1.031, mash=70.2),
        )))
        return days, records, {"day-5": {"reason": "Stuck sparge"}}

    @staticmethod
    def lines(result):
        return {line["key"]: line for line in result["beersmith"]["lines"]}

    def test_the_five_latest_real_brews_not_left_out_make_the_beersmith_figures(self):
        result = history(*self.brews())
        self.assertEqual([brew["status"] for brew in result["brews"]], [
            "simulator", "simulator", "counted", "counted", "counted", "left_out", "counted", "counted", "older"])
        self.assertEqual(result["brews"][5]["reason"], "Stuck sparge")
        self.assertTrue(result["complete"])
        lines = self.lines(result)
        brewhouse, boil_off, mash = (lines[key] for key in ("brewhouse_efficiency", "boil_off", "mash_efficiency"))
        self.assertAlmostEqual(brewhouse["value"], (67.95 + 66.6 + 68.6 + 69.0 + 70.8) / 5)
        self.assertEqual((brewhouse["label"], brewhouse["shown"], brewhouse["unit"], brewhouse["rough"]),
                         ("Brewhouse Efficiency", "69", "%", False))
        self.assertEqual(brewhouse["note"], (
            "Replaces the 60 % in your latest recipe file. Uses the 1.00 gal trub and chiller loss in your equipment "
            "profile. From 5 brews, 67 to 71 %. Rough (≈): Kölsch, no kettle temperature logged; Irish Red, Brix with "
            "no wort correction factor."))
        self.assertEqual((boil_off["label"], boil_off["shown"], boil_off["unit"]), ("Boil Off", "1.15", "gal/hr"))
        self.assertEqual(boil_off["note"], (
            "Replaces the 0.75 gal/hr in your latest recipe file. From 5 brews, 1.05 to 1.28. Rough (≈): Kölsch, boil "
            "timed by the recipe's timer and no kettle temperature logged."))
        self.assertEqual((mash["label"], mash["shown"]), ("Mash efficiency", "75"))
        self.assertEqual(mash["note"], (
            "Not in the equipment profile: compare it with BeerSmith's Est Mash Efficiency. From 4 of them, 73 to "
            "78 %: Brown Ale has no Before boil gravity. Rough (≈): Kölsch, no kettle temperature logged; Irish Red, "
            "Brix with no wort correction factor."))
        citra, kolsch = result["brews"][2]["figures"], result["brews"][6]["figures"]
        self.assertEqual([(cell["shown"], cell["unit"], cell["rough"]) for cell in citra],
                         [("68", "%", False), ("1.28", "gal/hr", False), ("75", "%", False)])
        self.assertEqual([cell["rough"] for cell in kolsch], [True, True, True])
        self.assertEqual(result["brews"][0]["figures"][0]["short"], "Needs a volume at Final volume / transfer")
        self.assertTrue(result["brews"][1]["nothing_recorded"])

    def test_leaving_out_and_counting_again_move_the_five_brews_counted(self):
        days, records, left_out = self.brews()
        left_out["day-4"] = {"reason": ""}
        result = history(days, records, left_out)
        self.assertEqual([brew["status"] for brew in result["brews"]][2:], [
            "counted", "counted", "left_out", "left_out", "counted", "counted", "counted"])
        self.assertIn("From 5 brews, 70 to 78 %.", self.lines(result)["mash_efficiency"]["note"])
        statuses = [brew["status"] for brew in history(days, records, {})["brews"]]
        self.assertEqual(statuses[2:], ["counted"] * 5 + ["older"] * 2)

    def test_simulator_brews_are_listed_but_never_counted(self):
        days = finished("Fast one", "Fast two")
        records = {"day-0": record(simulator=True, brewhouse=70, boil_off=1, mash=75),
                   "day-1": record(simulator=True, brewhouse=72, boil_off=1, mash=75)}
        result = history(days, records, {})
        self.assertEqual([brew["status"] for brew in result["brews"]], ["simulator", "simulator"])
        self.assertEqual(result["beersmith"], {"counted": [], "lines": []})

    def test_a_beersmith_figure_is_rough_only_when_every_brew_behind_it_is(self):
        result = history(finished("Only"), {"day-0": record(brewhouse=66.4, boil_off=1.2, mash=74,
                                                             rough={"brewhouse_efficiency": ["brix"]})}, {})
        lines = self.lines(result)
        self.assertTrue(lines["brewhouse_efficiency"]["rough"])
        self.assertFalse(lines["boil_off"]["rough"])
        self.assertTrue(lines["brewhouse_efficiency"]["note"].endswith(
            "From 1 brew. Rough (≈): Only, Brix with no wort correction factor."))
        days, records, left_out = self.brews()
        self.assertFalse(self.lines(history(days, records, left_out))["brewhouse_efficiency"]["rough"])

    def test_when_no_counted_brew_has_a_figure_its_line_says_what_most_of_them_lack(self):
        def lacking(*codes):
            return {f"day-{index}": record(boil_off=1.1, mash=70, missing={"brewhouse_efficiency": code})
                    for index, code in enumerate(codes)}

        for codes, expected in (
            (("fermenter_no_loss", "fermenter_needs_volume", "fermenter_needs_volume"),
             "None of the 3 counted brews has a volume at Final volume / transfer yet."),
            (("fermenter_no_loss", "fermenter_no_loss", "fermenter_needs_volume"),
             "None of the 3 counted brews has a trub and chiller loss in its recipe file yet."),
            (("fermenter_no_loss", "fermenter_needs_volume"),
             "None of the 2 counted brews has a volume at Final volume / transfer yet."),
            (("fermenter_no_loss",), "Your 1 counted brew doesn't have a trub and chiller loss in its recipe file yet."),
        ):
            with self.subTest(codes=codes):
                line = history(finished(*"ABC"[:len(codes)]), lacking(*codes), {})["beersmith"]["lines"][0]
                self.assertEqual((line["shown"], line["empty"]), ("", expected))

    def test_brews_still_to_be_worked_out_hold_back_the_figures_only_while_they_could_change_them(self):
        days, records, left_out = self.brews()
        result = history(days, {**records, "day-3": None}, left_out)
        self.assertIsNone(result["beersmith"])
        self.assertFalse(result["complete"])
        self.assertEqual([brew["status"] for brew in result["brews"]][2:6],
                         ["counted", "pending", "pending", "left_out"])
        result = history(days, {**records, "day-8": None}, left_out)
        self.assertEqual((result["brews"][8]["status"], result["complete"]), ("pending", False))
        self.assertEqual(self.lines(result)["brewhouse_efficiency"]["shown"], "69")
        result = history(days, {**records, "day-2": {"error": True}}, left_out)
        self.assertEqual((result["brews"][2]["state"], result["brews"][2]["status"]), ("error", "counted"))
        self.assertIn("From 4 of them, 67 to 71 %: Citra Pale Ale couldn't be worked out.",
                      self.lines(result)["brewhouse_efficiency"]["note"])

    def test_every_brew_shows_in_the_newest_real_brews_volume_unit(self):
        days = finished("Litre brew", "Gallon brew")
        records = {"day-0": record(unit="l", brewhouse=70, boil_off=1.0, mash=75, loss=.25),
                   "day-1": record(brewhouse=70, boil_off=1.2, mash=75)}
        result = history(days, records, {})
        self.assertEqual(result["volume_unit"], "l")
        self.assertEqual((result["brews"][1]["figures"][1]["shown"], result["brews"][1]["figures"][1]["unit"]),
                         ("4.5", "L/hr"))
        lines = self.lines(result)
        self.assertEqual((lines["boil_off"]["shown"], lines["boil_off"]["unit"]), ("4.2", "L/hr"))
        self.assertEqual(lines["boil_off"]["note"], "Replaces the 2.8 L/hr in your latest recipe file. From 2 brews, "
                         "3.8 to 4.5.")
        self.assertIn("Uses the trub and chiller loss in each brew's recipe file, 0.95 to 3.79 L.",
                      lines["brewhouse_efficiency"]["note"])


class ServerBrewCase(unittest.TestCase):
    """Brews kept by BrewScribe's own store, worked out and listed by the server."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 11, 1, 17, tzinfo=timezone.utc)
        self.store = BrewDayStore(self.root / "brewday.sqlite3", clock=lambda: self.now)
        (self.root / "beer.xml").write_bytes(recipe_file())
        self.manager = SummaryManager(self.store, self.root / "archives", recipe_file=self.root / "beer.xml")
        self.service = BrewDayService(self.store, self.manager)

    def brew(self, name, rate=None):
        """A finished brew with no temperature log: a 60 min boil step, then the Boil Kettle's readings. With rate,
        CraftBeerPi's clock runs that many times faster than real time."""
        start = self.now
        day = self.manager.start_day(name=name)
        step = {"id": "boil", "name": "Boil", "type": "BoilStep", "props": {"Kettle": "bk", "Timer": "60"}}
        for seconds, status in ((600, "A"), (4200, "D")):
            self.now = start + timedelta(seconds=seconds)
            native = None if rate is None else {"event": "step_started", "brewing_at": start.timestamp() + seconds * rate}
            self.store.observe_recipe({"name": RECIPE, "steps": [{**step, "status": status}]}, native_observation=native)
        for index, (kind, stage, data) in enumerate((
            ("volume", "pre_boil", {"value": 12.9, "unit": "us_gal"}),
            ("gravity", "pre_boil", {"value": 1.048, "scale": "sg", "instrument": "hydrometer"}),
            ("volume", "post_boil", {"value": 11.8, "unit": "us_gal"}),
            ("volume", "transfer", {"value": 11.4, "unit": "us_gal"}),
            ("gravity", "transfer", {"value": 1.053, "scale": "sg", "instrument": "hydrometer"}),
        )):
            self.now = start + timedelta(seconds=300 + index * 900)
            self.store.append(day.day_id, [Entry(str(uuid4()), kind, self.now.isoformat(), "phone", {
                "vessel": "Boil Kettle", "vessel_id": "bk", "measurement_stage": stage, **data})])
        self.now = start + timedelta(hours=2)
        self.manager.finish_day(day.day_id, "manual")
        self.now = start + timedelta(days=1)
        return day.day_id

    def history(self):
        """Past brews once every brew is worked out."""
        for _ in range(20):
            _, result = self.service.handle("GET", "/api/history")
            if result["complete"]:
                return result
        self.fail("Past brews never finished working out its brews")

    def leave_out(self, day_id, entry_id=None, action="leave_out", **extra):
        body = {"entry_id": entry_id or str(uuid4()), "action": action, **extra}
        return self.service.handle("POST", f"/api/days/{day_id}/history", body)[1]


class LeaveOutEntryTests(ServerBrewCase):
    def test_leaving_out_and_counting_again_add_entries_to_the_finished_brew(self):
        day_id = self.brew("Pale")
        before = self.store.entries(day_id)
        first = self.store.append_history(day_id, str(uuid4()), "leave_out", "  Stuck sparge ")
        self.assertEqual((first.kind, first.source_id, first.data),
                         ("history", "server", {"action": "leave_out", "reason": "Stuck sparge"}))
        self.assertEqual(self.store.left_out()[day_id]["reason"], "Stuck sparge")
        again = self.store.append_history(day_id, str(uuid4()), "count_again")
        self.assertEqual(again.data, {"action": "count_again"})
        self.assertEqual(self.store.left_out(), {})
        after = self.store.entries(day_id)
        self.assertEqual(after[:len(before)], before)
        self.assertEqual([entry.entry_id for entry in after[len(before):]], [first.entry_id, again.entry_id])
        self.assertEqual(self.store.get_day(day_id).status, "finished")
        self.store.append_history(day_id, str(uuid4()), "leave_out", " ")
        self.assertEqual(self.store.left_out()[day_id]["reason"], "")

    def test_only_a_finished_brew_takes_them_and_never_twice_in_a_row(self):
        day = self.store.start_day(name="Still brewing")
        with self.assertRaisesRegex(ConflictError, "Only a finished brew"):
            self.store.append_history(day.day_id, str(uuid4()), "leave_out")
        self.store.finish_day(day.day_id)
        with self.assertRaisesRegex(ConflictError, "already in the BeerSmith figures"):
            self.store.append_history(day.day_id, str(uuid4()), "count_again")
        self.store.append_history(day.day_id, str(uuid4()), "leave_out")
        with self.assertRaisesRegex(ConflictError, "already left out"):
            self.store.append_history(day.day_id, str(uuid4()), "leave_out", "Again")
        for action, reason in (("forget", None), ("count_again", "Why"), ("leave_out", "x" * 201), ("leave_out", 3)):
            with self.subTest(action=action, reason=reason), self.assertRaises(ValueError):
                self.store.append_history(day.day_id, str(uuid4()), action, reason)

    def test_sending_the_same_entry_again_is_safe_and_a_reused_id_is_refused(self):
        day_id = self.brew("Pale")
        entry_id = str(uuid4())
        first = self.store.append_history(day_id, entry_id, "leave_out", "Stuck sparge")
        self.now += timedelta(minutes=5)
        self.assertEqual(self.store.append_history(day_id, entry_id, "leave_out", "Stuck sparge"), first)
        with self.assertRaisesRegex(ConflictError, "different content"):
            self.store.append_history(day_id, entry_id, "leave_out", "Another reason")
        self.assertEqual(len([entry for entry in self.store.entries(day_id) if entry.kind == "history"]), 1)

    def test_a_brew_day_sync_cannot_add_them(self):
        day_id = self.brew("Pale")
        with self.assertRaisesRegex(ValueError, "from Past brews"):
            self.store.append(day_id, [Entry(str(uuid4()), "history", self.now.isoformat(), "phone",
                                             {"action": "leave_out"})])

    def test_leaving_out_never_counts_as_a_change_to_the_brews_figures(self):
        day_id = self.brew("Pale")
        sequence = self.store.figure_sequences()[day_id]
        self.store.append_history(day_id, str(uuid4()), "leave_out")
        self.assertEqual(self.store.figure_sequences()[day_id], sequence)
        late = self.store.append(day_id, [Entry(str(uuid4()), "note", self.now.isoformat(), "phone", {"text": "Late"})])
        self.assertEqual(self.store.figure_sequences()[day_id], late[0].sequence)


class PastBrewsAPITests(ServerBrewCase):
    def test_past_brews_lists_each_finished_brew_with_its_figures_newest_first(self):
        older = self.brew("Older pale")
        newer = self.brew("Newer pale")
        self.store.start_day(name="Still brewing")
        result = self.history()
        self.assertEqual([brew["day_id"] for brew in result["brews"]], [newer, older])
        brew = result["brews"][0]
        self.assertEqual((brew["name"], brew["state"], brew["simulator"], brew["status"]),
                         ("Newer pale", "ready", False, "counted"))
        self.assertEqual(brew["started_at"], self.store.get_day(newer).started_at)
        self.assertEqual([(cell["key"], cell["shown"], cell["rough"]) for cell in brew["figures"]], [
            ("brewhouse_efficiency", "68", True), ("boil_off", "1.10", True), ("mash_efficiency", "76", True)])
        self.assertEqual(result["beersmith"]["counted"], [newer, older])
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)

    def test_leave_out_and_count_again_answer_with_past_brews_worked_out_again(self):
        day_id = self.brew("Pale")
        entry_id = str(uuid4())
        result = self.leave_out(day_id, entry_id, reason="Stuck sparge")
        self.assertEqual(result["entry"]["data"], {"action": "leave_out", "reason": "Stuck sparge"})
        brew = result["history"]["brews"][0]
        self.assertEqual((brew["status"], brew["reason"]), ("left_out", "Stuck sparge"))
        self.assertEqual(result["history"]["beersmith"], {"counted": [], "lines": []})
        self.assertEqual(self.leave_out(day_id, entry_id, reason="Stuck sparge")["entry"], result["entry"])
        counted = self.leave_out(day_id, action="count_again")
        self.assertEqual(counted["history"]["brews"][0]["status"], "counted")
        self.assertEqual(counted["history"]["beersmith"]["counted"], [day_id])

    def test_bad_requests_are_refused_and_change_nothing(self):
        day_id = self.brew("Pale")
        open_day = self.store.start_day(name="Still brewing").day_id
        history = f"/api/days/{day_id}/history"
        for status, method, path, body in (
            (405, "POST", "/api/history", {}),
            (400, "GET", "/api/history?all=1", None),
            (405, "GET", history, None),
            (400, "POST", history, {"entry_id": str(uuid4()), "action": "forget"}),
            (400, "POST", history, {"entry_id": "not-an-id", "action": "leave_out"}),
            (400, "POST", history, {"action": "leave_out"}),
            (400, "POST", history, {"entry_id": str(uuid4()), "action": "leave_out", "extra": 1}),
            (400, "POST", history, {"entry_id": str(uuid4()), "action": "leave_out", "reason": 4}),
            (400, "POST", history, {"entry_id": str(uuid4()), "action": "leave_out", "reason": "x" * 201}),
            (404, "POST", f"/api/days/{uuid4()}/history", {"entry_id": str(uuid4()), "action": "leave_out"}),
            (409, "POST", f"/api/days/{open_day}/history", {"entry_id": str(uuid4()), "action": "leave_out"}),
            (409, "POST", history, {"entry_id": str(uuid4()), "action": "count_again"}),
        ):
            with self.subTest(method=method, path=path, body=body):
                with self.assertRaises(APIError) as caught:
                    self.service.handle(method, path, body)
                self.assertEqual(caught.exception.status, status)
        self.assertEqual(self.store.left_out(), {})
        self.assertFalse([entry for entry in self.store.entries(day_id) if entry.kind == "history"])

    def test_figures_are_kept_until_the_brew_changes_and_leaving_out_is_not_a_change(self):
        day_id = self.brew("Pale")
        first = self.history()
        kept = json.loads((self.root / "archives" / day_id / FIGURES_FILE).read_text(encoding="utf-8"))
        self.assertEqual(kept["record"]["figures"]["brewhouse_efficiency"]["value"],
                         first["brews"][0]["figures"][0]["value"])
        with patch("cbpi4_BrewScribe.summary.build", side_effect=AssertionError("The brew must not be read again")):
            self.assertEqual(self.history(), first)
            self.leave_out(day_id)
            self.leave_out(day_id, action="count_again")
        self.store.append(day_id, [Entry(str(uuid4()), "volume", self.now.isoformat(), "phone", {
            "vessel": "Boil Kettle", "vessel_id": "bk", "measurement_stage": "transfer", "value": 11.0,
            "unit": "us_gal"})])
        self.assertEqual(self.history()["brews"][0]["figures"][0]["shown"], "65")

    def test_brews_are_worked_out_a_few_at_a_time_newest_first(self):
        ids = [self.brew(f"Brew {index}") for index in range(3)]
        states = []
        for _ in range(3):
            result = self.manager.history(work_seconds=0)
            states.append([brew["state"] for brew in result["brews"]])
        self.assertEqual([brew["day"].day_id for brew in result["brews"]], ids[::-1])
        self.assertEqual(states, [["ready", "pending", "pending"], ["ready", "ready", "pending"], ["ready"] * 3])
        self.assertTrue(result["complete"])

    def test_a_brew_that_cannot_be_worked_out_says_so_and_the_rest_still_show(self):
        broken = self.brew("Broken")
        fine = self.brew("Fine")
        original = SummaryManager._summary

        def failing(manager, day_id, *args, **kwargs):
            if day_id == broken:
                raise ValueError("Odd data")
            return original(manager, day_id, *args, **kwargs)

        with patch.object(SummaryManager, "_summary", failing), self.assertLogs("cbpi4_BrewScribe.summary", "ERROR"):
            result = self.history()
        self.assertEqual({brew["day_id"]: brew["state"] for brew in result["brews"]}, {broken: "error", fine: "ready"})
        self.assertFalse((self.root / "archives" / broken / FIGURES_FILE).exists())
        self.assertEqual(self.history()["brews"][1]["state"], "ready")

    def test_a_brew_on_a_simulator_is_listed_but_not_counted(self):
        simulated = self.brew("Simulated", rate=60)
        real = self.brew("Real")
        result = self.history()
        self.assertEqual({brew["day_id"]: (brew["simulator"], brew["status"]) for brew in result["brews"]},
                         {simulated: (True, "simulator"), real: (False, "counted")})
        self.assertEqual(result["beersmith"]["counted"], [real])


if __name__ == "__main__":
    unittest.main()
