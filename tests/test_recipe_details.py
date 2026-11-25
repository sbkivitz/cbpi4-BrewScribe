"""The recipe file's details in the finished-brew report: the brewer, the style with its ranges and the yeast in the
header, the brewed OG against the style's OG range in Targets, the water profile at the top of the Liquor box,
BeerSmith's fermentation and packaging plan, BeerSmith's notes and tasting under the brewer's own notes, the equipment
profile's numbers and BeerSmith's measured values in About this record, and the printed sheet's boxes for what's
measured after brew day. Every recipe file here is made up inside the test."""

import codecs
import html
import json
import re
import unittest
from unittest.mock import patch

from cbpi4_BrewScribe.beerxml import MAX_BYTES, read_recipe, recipe_names

from test_brew_history import cells, kettle_brew
from test_report_rendering import RECIPE, Brew, Markup, SheetTestCase, ramp, words

# A complete recipe's details, written as BeerSmith writes them: some numbers carry their unit.
APA = {"name": "American Pale Ale", "category_number": "18", "style_letter": "B", "style_guide": "BJCP 2015",
       "og_min": "1.0450000", "og_max": "1.0600000", "fg_min": "1.010 SG", "fg_max": "1.015 SG",
       "color_min": "5.0000000", "color_max": "10.0000000", "ibu_min": "30.0000000", "ibu_max": "50.0000000",
       "abv_min": "4.5 %", "abv_max": "6.2 %", "carb_min": "2.3000000", "carb_max": "2.8000000"}
# BeerSmith's placeholder when no style was chosen. Its ranges aren't the beer's.
PLACEHOLDER = {"name": "Style", "og_min": "1.0000000", "og_max": "1.1500000", "ibu_min": "0.0000000",
               "ibu_max": "150.0000000"}
US05 = {"name": "Safale American", "laboratory": "Fermentis", "product_id": "US-05", "form": "Dry",
        "display_amount": "2.0 pkg", "attenuation": "78.0000000", "min_temperature": "15.0000000",
        "max_temperature": "23.8888889"}
TAP = {"name": "Home tap water", "amount": "58.6738826", "calcium": "38.0000000", "magnesium": "9.0000000",
       "sodium": "21.0000000", "sulfate": "42.0000000", "chloride": "30.0000000", "bicarbonate": "105.0000000",
       "ph": "7.8000000"}
KIT = {"name": "eBrew - 20 gallon 3V HERMS - Provisional 60%", "boil_size": "87.0649728", "tun_volume": "75.7086720",
       "lauter_deadspace": "0.0000000", "cooling_loss_pct": "4.0000000", "trub_chiller_loss": "3.7854336",
       "top_up_water": "0.0000000", "evap_rate": "3.2608696"}
MEASURED = {"og": "1.0510000", "fg": "1.0120000", "abv": "5.1 %", "actual_efficiency": "64.0 %"}
SPARSE_MEASURED = {"og": "1.0460000", "fg": "1.0100000", "abv": "4.7 %", "actual_efficiency": "31.3 %"}
# The rest of the recipe: the brewers, BeerSmith's notes and tasting, and its plan after knock out. Its count of 3
# stages with days for the primary only leaves Secondary and Tertiary without any.
REST_OF_FILE = ("<BREWER>Example Brewer</BREWER><ASST_BREWER>Example Assistant</ASST_BREWER>"
                "<NOTES>Example recipe notes</NOTES><TASTE_NOTES>Example taste notes</TASTE_NOTES>"
                "<TASTE_RATING>41.75</TASTE_RATING><FERMENTATION_STAGES>3</FERMENTATION_STAGES>"
                "<PRIMARY_AGE>17.25</PRIMARY_AGE><PRIMARY_TEMP>19.25</PRIMARY_TEMP><AGE>33.25</AGE>"
                "<AGE_TEMP>12.75</AGE_TEMP><CARBONATION>2.65</CARBONATION>"
                "<PRIMING_SUGAR_NAME>Example priming sugar</PRIMING_SUGAR_NAME>")
# A two-stage plan for bottling, as BeerSmith writes one: it keeps an unused tertiary's values, and writes
# FORCED_CARBONATION TRUE though the beer is bottled.
BOTTLED = ("<FERMENTATION_STAGES>2</FERMENTATION_STAGES><PRIMARY_AGE>10.0000000</PRIMARY_AGE>"
           "<PRIMARY_TEMP>18.3333333</PRIMARY_TEMP><SECONDARY_AGE>10.0000000</SECONDARY_AGE>"
           "<SECONDARY_TEMP>18.3333333</SECONDARY_TEMP><TERTIARY_AGE>7.0000000</TERTIARY_AGE>"
           "<TERTIARY_TEMP>18.3333333</TERTIARY_TEMP><AGE>7.0000000</AGE><AGE_TEMP>18.3333333</AGE_TEMP>"
           "<CARBONATION>2.3000000</CARBONATION><FORCED_CARBONATION>TRUE</FORCED_CARBONATION>"
           "<PRIMING_SUGAR_NAME>Corn Sugar</PRIMING_SUGAR_NAME><CARBONATION_TEMP>21.1111111</CARBONATION_TEMP>"
           "<KEG_PRIMING_FACTOR>1.0000000</KEG_PRIMING_FACTOR><PRIMING_SUGAR_EQUIV>1.0000000</PRIMING_SUGAR_EQUIV>"
           "<CARBONATION_USED>Bottle with 15.51 oz Corn Sugar</CARBONATION_USED>")
BOTTLED_PLAN = [
    ("Primary", "10 days at 65 °F", "Fri 30 Oct to Mon 9 Nov"),
    ("Secondary", "10 days at 65 °F", "Mon 9 Nov to Thu 19 Nov"),
    ("Packaging", "Bottle with 15.51 oz Corn Sugar 2.3 volumes of CO2 · beer at 70 °F", "Thu 19 Nov"),
    ("Ageing", "7 days at 65 °F", "Thu 19 Nov to Thu 26 Nov"),
]
# The boxes beside each printed step, as (label, kind) pairs
PITCHED, RACKED = [("Pitched", "date")], [("Racked", "date"), ("SG", "sg")]
PACKAGED, TASTED = [("Packaged", "date")], [("Tasted", "date"), ("Score", "score")]
SPARSE_ABOUT_EQUIPMENT = (
    "eBrew 20 gallon 3V HERMS (Provisional 60%): mash tun 20.00 gal · lauter dead space 0.00 gal · boil-off 0.75 gal/hr "
    "· cooling shrinkage 4 % · trub and chiller loss 1.00 gal · top-up water 0.00 gal. BeerSmith works out a recipe's "
    "planned volumes from these.")
BEERSMITH = "These are the measured values saved in BeerSmith before this brew started, so they aren't this brew's."
KEPT = "beer.xml, the last BeerXML file uploaded to CraftBeerPi. BrewScribe kept a copy of it for this brew."
CURRENT = ("beer.xml, the last BeerXML file uploaded to CraftBeerPi. BrewScribe kept no copy for this brew, "
           "so this is the file CraftBeerPi has now; its recipe has the same name.")
# The recipe's own BeerXML file from CraftBeerPi's Recipe Book, as the brew steps name it after LOAD
OWN = {"source_xml": "recipes/test-recipe-id.xml", "source_xml_recipe": RECIPE}
OWN_FILE = "The recipe's own BeerXML file from CraftBeerPi's Recipe Book, config/recipes/test-recipe-id.xml."
FROM_BEERSMITH = ("From BeerSmith: saved before this brew started, so they're about the recipe and earlier brews, not "
                  "this one.")


def children(values):
    return "".join(f"<{key.upper()}>{value}</{key.upper()}>" for key, value in values.items() if value is not None)


def recipe_xml(name=RECIPE, style=APA, yeasts=(US05,), waters=(TAP,), equipment=KIT, measured=MEASURED,
               batch="10.50 gal", method="All Grain", rest=""):
    """A BeerXML file for the test recipe, planning an OG of 1.049, with the details given. None or () leaves a detail
    out of the file, and so does a None value inside one. batch is BeerSmith's display batch size, which gives the
    recipe's volume unit. rest is more of the recipe's own fields, as written in the file."""
    parts = [f"<NAME>{name}</NAME><TYPE>{method}</TYPE><BATCH_SIZE>39.7465735</BATCH_SIZE>"
             f"<DISPLAY_BATCH_SIZE>{batch}</DISPLAY_BATCH_SIZE><BOIL_TIME>60</BOIL_TIME><EFFICIENCY>60</EFFICIENCY>"
             f"<EST_OG>1.049 SG</EST_OG>{rest}"]
    if style is not None:
        parts.append(f"<STYLE>{children(style)}</STYLE>")
    if equipment is not None:
        parts.append(f"<EQUIPMENT>{children(equipment)}</EQUIPMENT>")
    if yeasts:
        parts.append("<YEASTS>" + "".join(f"<YEAST>{children(yeast)}</YEAST>" for yeast in yeasts) + "</YEASTS>")
    if waters:
        parts.append("<WATERS>" + "".join(f"<WATER>{children(water)}</WATER>" for water in waters) + "</WATERS>")
    parts.append(children(measured or {}))
    return ('<?xml version="1.0" encoding="UTF-8"?><RECIPES><RECIPE>' + "".join(parts) +
            "</RECIPE></RECIPES>").encode("utf-8")


def brewed(og=None, brix=None, plato=None, celsius=False, stage="transfer", close=3600):
    """A short brew of the test recipe with a logged kettle, its OG read at Final volume / transfer (or the stage given)
    as an SG, as (°Bx, the SG estimate) from a refractometer with no wort correction factor, or in °P. Its log closes
    close seconds after it opened."""
    brew = Brew()
    brew.recipe(("boil", "Boil", "BoilStep"))
    kettle = {"vessel": "Boil Kettle", "stage": stage}
    if og is not None:
        brew.reading("gravity", og, 3000, **kettle)
    if brix is not None:
        brew.brix(brix[0], 3000, brix[1], **kettle)
    if plato is not None:
        brew.reading("gravity", plato, 3000, scale="plato", **kettle)
    brew.close(close)
    brew.probe("probe-bk", "Boil Kettle", ramp(0, 3600, 60, lambda t: 20.0 if celsius else 68.0),
               unit="c" if celsius else "f")
    return brew


class RecipeDetailsTestCase(SheetTestCase):
    def show(self, recipe=None, brew=None, origin="snapshot", source=None):
        return self.page(brewed() if brew is None else brew, recipe=recipe_xml() if recipe is None else recipe,
                         origin=origin, source=source)

    @staticmethod
    def fields(page):
        """The header's fields, in order: (layout class, label, the value's text)."""
        head = page[page.index('<header class="sheet-head'):page.index("</header>")]
        found = []
        for part in head.split('<div class="fl')[1:]:
            label = re.search(r'<span class="lab">([^<]*)</span>', part)
            found.append((part[:part.index('"')].strip(), label.group(1), words(part[label.end():])))
        return found

    def field(self, page, wanted):
        return next(text for _, label, text in self.fields(page) if label == wanted)

    @staticmethod
    def about(page):
        """About this record's lines, in order: (label, text)."""
        box = page[page.index('aria-labelledby="h-aboutthisrecord"'):]
        return [(words(label), words(value))
                for label, value in re.findall(r'<div(?: class="[^"]*")?><dt>(.*?)</dt><dd>(.*?)</dd></div>', box)]

    @staticmethod
    def water(page):
        band = re.search(r'<div class="band water(?: screen-only)?">(.*?)</div>', page)
        return words(band.group(1)) if band else None

    @staticmethod
    def og_line(page):
        cell = page[page.index("<h3>Original gravity</h3>"):]
        line = re.search(r'<span class="sty">(.*)</span>$', re.search(r'<p class="df">(.*?)</p>', cell).group(1))
        return words(line.group(1)) if line else None

    @staticmethod
    def plan(page, printed=False):
        """The Fermentation and packaging box's classes and rows, or (None, []) with no box. On screen a row is
        (stage, plan, dates). Printed, a row ends with its boxes as (label, kind) pairs, and without plan columns
        it's only (stage, boxes)."""
        heading = "h-fermentationandpackaging" + ("-sheet" if printed else "")
        found = re.search(f'<section class="([^"]*)" aria-labelledby="{heading}">(.*?)</section>', page, re.S)
        if found is None:
            return None, []
        rows = []
        for row in re.findall(r"<tr>(.*?)</tr>", found.group(2), re.S):
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)
            if not printed:
                rows.append(tuple(words(cell) for cell in cells))
                continue
            boxes = re.findall(r'<span class="lab">([^<]+)</span><span class="wb ([a-z]+)"></span>', cells[-1])
            rows.append(tuple(words(cell) for cell in cells[:-1]) + (boxes,))
        return found.group(1), rows

    @staticmethod
    def target(page, title):
        """A Targets cell's HTML, by its title."""
        start = page.rindex('<div class="tc', 0, page.index(f"<h3>{title}</h3>"))
        end = page.find('<div class="tc', start + 1)
        return page[start:end if end != -1 else page.index("</section>", start)]

    @staticmethod
    def box_words(page, heading):
        """A box's text, by its heading id."""
        start = page.rindex("<section", 0, page.index(f'aria-labelledby="{heading}"'))
        return words(page[start:page.index("</section>", start)])


class RecipeFileReadingTests(unittest.TestCase):
    def test_the_style_yeasts_water_profiles_equipment_and_measured_values_are_read(self):
        recipe = read_recipe(recipe_xml(), [RECIPE])
        self.assertEqual(recipe["style"], {"name": "American Pale Ale", "code": "18B", "guide": "BJCP 2015", "ranges": {
            "og": (1.045, 1.06), "fg": (1.01, 1.015), "colour": (5.0, 10.0), "ibu": (30.0, 50.0), "abv": (4.5, 6.2),
            "carbonation": (2.3, 2.8)}})
        self.assertEqual(recipe["yeasts"], [{
            "name": "Safale American", "laboratory": "Fermentis", "product_id": "US-05", "form": "Dry",
            "amount_text": "2.0 pkg", "attenuation": 78.0, "min_c": 15.0, "max_c": 23.8888889,
            "add_to_secondary": False}])
        self.assertEqual(recipe["waters"], [{"name": "Home tap water", "litres": 58.6738826, "ions": {
            "calcium": 38.0, "magnesium": 9.0, "sodium": 21.0, "sulfate": 42.0, "chloride": 30.0, "bicarbonate": 105.0},
            "ph": 7.8}])
        profile = recipe["equipment_profile"]
        self.assertTrue(profile["present"])
        self.assertEqual((profile["tun_litres"], profile["lauter_deadspace_litres"], profile["cooling_loss_percent"]),
                         (75.708672, 0.0, 4.0))
        self.assertEqual(recipe["measured"], {"og": 1.051, "fg": 1.012, "abv": 5.1, "efficiency": 64.0})

    def test_a_style_that_isnt_named_is_no_style_whatever_its_ranges(self):
        for style in (PLACEHOLDER, {**PLACEHOLDER, "name": "STYLE"}, {**APA, "name": ""}, {**APA, "name": None}, None):
            with self.subTest(style=style):
                self.assertIsNone(read_recipe(recipe_xml(style=style), [RECIPE])["style"])

    def test_a_yeast_is_added_in_the_secondary_only_when_the_file_says_true(self):
        for written, added in (("TRUE", True), ("true", True), ("True", True), (" TRUE\n", True), ("FALSE", False),
                               ("", False), ("yes", False), ("1", False), (None, False)):
            with self.subTest(written=written):
                recipe = read_recipe(recipe_xml(yeasts=({**US05, "add_to_secondary": written},)), [RECIPE])
                self.assertIs(recipe["yeasts"][0]["add_to_secondary"], added)

    def test_odd_or_impossible_values_are_left_out(self):
        recipe = read_recipe(recipe_xml(
            style={**APA, "og_max": None, "fg_min": "1.020", "ibu_max": "0", "color_min": "pale", "abv_min": "4,5 %"},
            yeasts=({"name": "Odd", "attenuation": "140", "min_temperature": "warm", "max_temperature": "500"},),
            waters=({"name": "Odd", "amount": "-3", "calcium": "hard", "magnesium": "-2", "sodium": "0", "ph": "15"},),
            equipment={"name": "Odd", "tun_volume": "-1", "cooling_loss_pct": "140", "evap_rate": "fast"},
            measured={"og": "1.0000000", "fg": "0", "abv": "-1 %", "actual_efficiency": "140 %"}), [RECIPE])
        self.assertEqual(recipe["style"]["ranges"], {"abv": (4.5, 6.2), "carbonation": (2.3, 2.8)})
        self.assertEqual([recipe["yeasts"][0][key] for key in ("attenuation", "min_c", "max_c")], [None, None, None])
        self.assertEqual(recipe["waters"][0], {"name": "Odd", "litres": None, "ions": {"sodium": 0.0}, "ph": None})
        profile = recipe["equipment_profile"]
        self.assertEqual([profile[key] for key in ("tun_litres", "cooling_loss_percent", "evaporation_percent")],
                         [None, None, None])
        self.assertEqual(recipe["measured"], {"og": None, "fg": None, "abv": None, "efficiency": None})

    def test_the_brewers_notes_tasting_and_plan_are_read_but_never_the_other_parts_notes(self):
        notes = {"notes": "Private notes"}
        data = recipe_xml(style={**APA, **notes}, yeasts=({**US05, **notes},), waters=({**TAP, **notes},),
                          equipment={**KIT, **notes}, rest=REST_OF_FILE)
        recipe = read_recipe(data, [RECIPE])
        self.assertEqual((recipe["brewer"], recipe["assistant"]), ("Example Brewer", "Example Assistant"))
        self.assertEqual((recipe["notes"], recipe["taste_notes"], recipe["taste_rating"]),
                         ("Example recipe notes", "Example taste notes", 41.75))
        self.assertEqual(recipe["fermentation"], {"stages": [
            {"name": "Primary", "days": 17.25, "celsius": 19.25}, {"name": "Secondary", "days": None, "celsius": None},
            {"name": "Tertiary", "days": None, "celsius": None}], "ageing": {"days": 33.25, "celsius": 12.75}})
        self.assertEqual(recipe["carbonation"], {"used": "Primed with Example priming sugar", "volumes": 2.65,
                                                 "celsius": None})
        self.assertNotIn("Private notes", json.dumps(recipe))

    def test_the_plan_is_read_as_beersmith_writes_it(self):
        recipe = read_recipe(recipe_xml(rest=BOTTLED), [RECIPE])
        # Two stages: the tertiary's days and temperature are an unused stage's
        self.assertEqual(recipe["fermentation"], {"stages": [
            {"name": "Primary", "days": 10.0, "celsius": 18.3333333},
            {"name": "Secondary", "days": 10.0, "celsius": 18.3333333}], "ageing": {"days": 7.0, "celsius": 18.3333333}})
        # FORCED_CARBONATION is TRUE, but BeerSmith's own sentence says the beer is bottled
        self.assertEqual(recipe["carbonation"], {"used": "Bottle with 15.51 oz Corn Sugar", "volumes": 2.3,
                                                 "celsius": 21.1111111})
        self.assertEqual(read_recipe(recipe_xml(), [RECIPE])["fermentation"], {"stages": [], "ageing": None})

    def test_without_a_usable_stage_count_the_stages_with_days_count_in_order(self):
        stages = "<PRIMARY_AGE>10</PRIMARY_AGE><SECONDARY_AGE>0</SECONDARY_AGE><TERTIARY_AGE>7</TERTIARY_AGE>"
        for count, names in (("3", ["Primary", "Secondary", "Tertiary"]), ("1", ["Primary"]), ("", ["Primary"]),
                             ("2.5", ["Primary"]), ("4", ["Primary"]), ("two", ["Primary"])):
            with self.subTest(count=count):
                plan = read_recipe(recipe_xml(rest=f"<FERMENTATION_STAGES>{count}</FERMENTATION_STAGES>{stages}"),
                                   [RECIPE])["fermentation"]
                self.assertEqual([stage["name"] for stage in plan["stages"]], names)
        # 0 days, or more than two years, and a temperature off the scale, count as missing
        plan = read_recipe(recipe_xml(rest="<FERMENTATION_STAGES>2</FERMENTATION_STAGES><PRIMARY_AGE>800</PRIMARY_AGE>"
                                           "<PRIMARY_TEMP>75</PRIMARY_TEMP><AGE>0</AGE>"), [RECIPE])["fermentation"]
        self.assertEqual(plan, {"stages": [{"name": "Primary", "days": None, "celsius": None},
                                           {"name": "Secondary", "days": None, "celsius": None}], "ageing": None})

    def test_carbonation_comes_from_beersmiths_sentence_else_the_priming_sugar(self):
        for fields, carbonation in (
            ("<CARBONATION_USED>Keg with 13.72 PSI</CARBONATION_USED><CARBONATION>2.4</CARBONATION>",
             {"used": "Keg with 13.72 PSI", "volumes": 2.4, "celsius": None}),
            ("<CARBONATION_USED>-</CARBONATION_USED><PRIMING_SUGAR_NAME>Forced Carbonation</PRIMING_SUGAR_NAME>",
             {"used": "Forced carbonation", "volumes": None, "celsius": None}),
            ("<PRIMING_SUGAR_NAME>Corn  Sugar</PRIMING_SUGAR_NAME>", {"used": "Primed with Corn Sugar", "volumes": None,
                                                                     "celsius": None}),
            ("<CARBONATION>2.4</CARBONATION><CARBONATION_TEMP>7.2222222</CARBONATION_TEMP>",
             {"used": "", "volumes": 2.4, "celsius": 7.2222222}),
            ("<CARBONATION_USED>-</CARBONATION_USED><CARBONATION>12</CARBONATION>", None),
            ("", None),
        ):
            with self.subTest(fields=fields):
                self.assertEqual(read_recipe(recipe_xml(rest=fields), [RECIPE])["carbonation"], carbonation)

    def test_the_taste_rating_and_calories_are_read_only_when_they_make_sense(self):
        for fields, rating, calories in (
            ("<TASTE_RATING>38.0000000</TASTE_RATING><CALORIES>168.2 kcal/12oz</CALORIES>", 38.0, (168.2, "kcal/12oz")),
            ("<TASTE_RATING>0</TASTE_RATING><CALORIES>0 kcal/12oz</CALORIES>", None, None),
            ("<TASTE_RATING>51</TASTE_RATING><CALORIES>lots</CALORIES>", None, None),
            ("", None, None),
        ):
            with self.subTest(fields=fields):
                recipe = read_recipe(recipe_xml(rest=fields), [RECIPE])
                self.assertEqual((recipe["taste_rating"], recipe["calories"]), (rating, calories))

    def test_notes_keep_their_line_breaks(self):
        # The XML parser turns a written line break into one newline; a CR written as a character reference stays
        notes = "First line  \r\nsecond line&#13;&#10;&#13;&#10;&#13;&#10;&#13;after a gap&#13;last line\n\n"
        recipe = read_recipe(recipe_xml(rest=f"<NOTES>\n {notes}</NOTES><BREWER> Example\n  Brewer </BREWER>"),
                             [RECIPE])
        self.assertEqual(recipe["notes"], "First line\nsecond line\n\nafter a gap\nlast line")
        self.assertEqual(recipe["brewer"], "Example Brewer")


class RecipeFileCharacterTests(unittest.TestCase):
    """A recipe file is read whatever encoding its characters turn out to be in, and its recipe is found by name the
    way CraftBeerPi compares recipe names. A file too big, or with a document type or entity, is never read."""

    # "Kölsch" as Windows-1252 and Latin-1 write it, with ö as the single byte F6.
    KOLSCH = b"<RECIPE><NAME>K\xf6lsch</NAME><EST_OG>1.048 SG</EST_OG></RECIPE>"

    @staticmethod
    def file(recipes, encoding=None):
        """A recipe file holding recipes' bytes as they are, declaring encoding if one is given."""
        declaration = b"" if encoding is None else f'<?xml version="1.0" encoding="{encoding}"?>'.encode("ascii")
        return declaration + b"<RECIPES>" + recipes + b"</RECIPES>"

    def test_a_name_saved_in_windows_1252_is_read_whatever_the_file_declares_and_matched_as_craftbeerpi_does(self):
        cases = (("UTF-8 declared", self.file(self.KOLSCH, "UTF-8")), ("nothing declared", self.file(self.KOLSCH)),
                 ("after a UTF-8 byte order mark", codecs.BOM_UTF8 + self.file(self.KOLSCH)))
        for case, data in cases:
            with self.subTest(case=case):
                self.assertEqual(recipe_names(data), ["Kölsch"])
                for name in ("Kölsch", "Kolsch", "KÖLSCH", "  kölsch "):
                    self.assertEqual(read_recipe(data, [name])["og"], 1.048, name)
                self.assertIsNone(read_recipe(data, ["Kolsch Ale"]))

    def test_a_file_in_the_encoding_it_declares_reads_as_before(self):
        step = (b"<MASH><MASH_STEPS><MASH_STEP><NAME>Rest</NAME><DISPLAY_STEP_TEMP>152 \xb0F</DISPLAY_STEP_TEMP>"
                b"</MASH_STEP></MASH_STEPS></MASH>")
        recipe = read_recipe(self.file(self.KOLSCH.replace(b"</RECIPE>", step + b"</RECIPE>"), "ISO-8859-1"),
                             ["Kölsch"])
        self.assertEqual((recipe["name"], recipe["mash_steps"][0]["display_step_temp"]), ("Kölsch", (152.0, "f")))

    def test_bytes_windows_1252_leaves_undefined_are_read_as_latin_1(self):
        for byte in (0x81, 0x8D, 0x8F, 0x90, 0x9D):
            with self.subTest(byte=hex(byte)):
                odd = self.KOLSCH.replace(b"</RECIPE>", b"<NOTES>Odd " + bytes([byte]) + b"</NOTES></RECIPE>")
                recipe = read_recipe(self.file(odd, "UTF-8"), ["Kolsch"])
                self.assertEqual((recipe["name"], recipe["notes"]), ("Kölsch", "Odd " + chr(byte)))

    def test_a_file_that_says_iso_8859_1_or_latin_1_is_read_as_windows_1252(self):
        # BeerSmith on Windows says ISO-8859-1 but writes an apostrophe as Windows-1252's 0x92
        brewers = self.KOLSCH.replace(b"</RECIPE>", b"<NOTES>Brewer\x92s choice</NOTES></RECIPE>")
        for declared in ("ISO-8859-1", "latin-1"):
            with self.subTest(declared=declared):
                recipe = read_recipe(self.file(brewers, declared), ["Kölsch"])
                self.assertEqual((recipe["name"], recipe["notes"]), ("Kölsch", "Brewer\u2019s choice"))
        # A byte Windows-1252 has no character for leaves the file to UTF-8, then Latin-1, which reads every byte
        odd = self.KOLSCH.replace(b"</RECIPE>", b"<NOTES>Odd \x81</NOTES></RECIPE>")
        recipe = read_recipe(self.file(odd, "ISO-8859-1"), ["Kolsch"])
        self.assertEqual((recipe["name"], recipe["notes"]), ("Kölsch", "Odd \x81"))
        # With no declaration, or UTF-8 declared, a file reads as before: as UTF-8 when it is, else as Windows-1252
        utf8 = "<RECIPE><NAME>Kölsch</NAME><NOTES>Brewer\u2019s choice</NOTES></RECIPE>".encode("utf-8")
        for declared in (None, "UTF-8"):
            with self.subTest(declared=declared):
                for data in (self.file(brewers, declared), self.file(utf8, declared)):
                    recipe = read_recipe(data, ["Kölsch"])
                    self.assertEqual((recipe["name"], recipe["notes"]), ("Kölsch", "Brewer\u2019s choice"))

    def test_a_file_that_says_us_ascii_but_holds_other_bytes_is_read_as_utf_8_then_windows_1252(self):
        # Read as Windows-1252 first, UTF-8's "Kölsch" would be "KÃ¶lsch", and its recipe wouldn't be found
        utf8 = "<RECIPE><NAME>Kölsch</NAME><NOTES>Brewer\u2019s choice</NOTES></RECIPE>".encode("utf-8")
        brewers = self.KOLSCH.replace(b"</RECIPE>", b"<NOTES>Brewer\x92s choice</NOTES></RECIPE>")
        for case, recipes in (("UTF-8", utf8), ("Windows-1252", brewers)):
            with self.subTest(case=case):
                data = self.file(recipes, "US-ASCII")
                self.assertEqual(recipe_names(data), ["Kölsch"])
                recipe = read_recipe(data, ["Kölsch"])
                self.assertEqual((recipe["name"], recipe["notes"]), ("Kölsch", "Brewer\u2019s choice"))

    def test_a_name_exactly_the_same_comes_before_one_the_same_but_for_accents_case_or_spaces(self):
        data = self.file("<RECIPE><NAME>Kolsch</NAME><EST_OG>1.044</EST_OG></RECIPE>"
                         "<RECIPE><NAME>Kölsch</NAME><EST_OG>1.048</EST_OG></RECIPE>".encode("utf-8"), "UTF-8")
        self.assertEqual([read_recipe(data, [name])["og"] for name in ("Kölsch", "Kolsch", "KOLSCH")],
                         [1.048, 1.044, 1.044])

    def test_a_file_with_a_document_type_or_entity_or_over_the_size_limit_is_never_read(self):
        hostile = '<!DOCTYPE R [<!ENTITY e "x">]><RECIPES><RECIPE><NAME>A&e;</NAME></RECIPE></RECIPES>'
        files = {encoding: f'<?xml version="1.0" encoding="{encoding}"?>{hostile}'.encode(encoding)
                 for encoding in ("UTF-8", "ISO-8859-1", "UTF-16")}
        # UTF-7 can write < as +ADw-, so a check of the bytes alone never sees the document type.
        files["UTF-7"] = b'<?xml version="1.0" encoding="UTF-7"?>' + hostile.replace("<!", "+ADw-!").encode("ascii")
        # Only the fallback reads this one: it declares UTF-8 but holds Windows-1252's ö.
        self.assertEqual(recipe_names(self.file(self.KOLSCH, "UTF-8")), ["Kölsch"])
        files["fallback"] = b'<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE RECIPES>' + self.file(self.KOLSCH)
        for case, data in files.items():
            with self.subTest(case=case):
                self.assertEqual(recipe_names(data), [])
                self.assertIsNone(read_recipe(data, ["A", "Ax", "Kölsch"]))
        # Up to 2 MB is read; a byte more isn't.
        data = self.file(self.KOLSCH, "UTF-8")
        data += b" " * (MAX_BYTES - len(data))
        self.assertEqual((recipe_names(data), recipe_names(data + b" ")), (["Kölsch"], []))


class HeaderTests(RecipeDetailsTestCase):
    def test_the_header_gives_the_brews_fields_then_the_recipe_files(self):
        page = self.show()
        self.assertEqual([(cls, label) for cls, label, _ in self.fields(page)], [
            ("big", "Name"), ("", "Date"), ("brw", "Brewer"), ("", "Log open"), ("", "Length"), ("rec", "Recipe"),
            ("full", "Style"), ("pair", "Yeast"), ("pair", "Equipment")])
        self.assertIn('<header class="sheet-head with-file">', page)
        self.assertEqual(self.field(page, "Brewer"), "Not in the recipe file")
        self.assertEqual(self.field(page, "Recipe"), "Test Recipe All grain")
        self.assertEqual(self.field(page, "Style"), (
            "18B American Pale Ale (BJCP 2015) OG 1.045–1.060 · FG 1.010–1.015 · Colour 5–10 SRM · IBU 30–50 · "
            "ABV 4.5–6.2 % · Carbonation 2.3–2.8 vols"))
        self.assertEqual(self.field(page, "Yeast"),
                         "Safale American (Fermentis US-05) Dry · 2.0 pkg · 78 % attenuation · ferments 59–75 °F")
        self.assertEqual(self.field(page, "Equipment"),
                         "eBrew 20 gallon 3V HERMS (Provisional 60%) its numbers are in About this record")
        # The method and the pointer move to the next line whole; a detail and the bracketed part never break inside.
        self.assertIn('Test Recipe <span class="sfx">All grain</span>', page)
        self.assertIn('HERMS <span class="nw">(Provisional 60%)</span> <span class="sfx">its numbers are in About this '
                      'record</span>', page)
        self.assertIn('<span class="nw">ABV 4.5–6.2 %</span> · <span class="nw">Carbonation 2.3–2.8 vols</span>', page)
        # Log open's times never break inside
        self.assertIn('<span class="lab">Log open</span><span class="val lo"><span class="nw">7:00 PM</span> to <span '
                      'class="nw">8:00 PM</span></span>', page)

    def test_the_brewer_comes_from_the_file_used_and_the_assistant_from_the_kept_copy_only(self):
        both = "<BREWER>Example  Brewer\n</BREWER><ASST_BREWER>Example Assistant</ASST_BREWER>"
        assistant = "<ASST_BREWER>Example Assistant</ASST_BREWER>"
        for rest, origin, shown in (
            (both, "snapshot", 'Example Brewer <span class="sfx who">assisted by Example Assistant</span>'),
            ("<BREWER>Example Brewer</BREWER>", "snapshot", "Example Brewer"),
            (assistant, "snapshot", 'Example Assistant <span class="sfx who">assistant brewer</span>'),
            ("", "snapshot", '<span class="none">Not in the recipe file</span>'),
            # A current file's assistant may have helped with another brew of the recipe
            (both, "current", "Example Brewer"),
            (assistant, "current", '<span class="none">Not in the recipe file</span>'),
        ):
            with self.subTest(rest=rest, origin=origin):
                page = self.show(recipe_xml(rest=rest), origin=origin)
                self.assertIn(f'<div class="fl brw"><span class="lab">Brewer</span><span class="val">{shown}</span>'
                              '</div>', page)

    def test_the_name_field_carries_the_names_length_for_its_printed_size(self):
        brew = brewed()
        brew.name = "Citra Pale Ale, second batch with more Munich"
        self.assertIn('<div class="fl big" style="--chars:45"><span class="lab">Name</span>', self.show(brew=brew))
        # With no recipe file the header keeps its layout, and the name its printed size
        page = self.page(brew, recipe=None)
        self.assertIn('<header class="sheet-head"><div class="fl big"><span class="lab">Name</span>', page)
        self.assertNotIn('style="--chars', page)

    def test_the_style_shows_its_code_name_and_guide_and_only_ranges_that_make_sense(self):
        for style, shown in (
            ({**APA, "name": "18B American Pale Ale", "og_max": None, "fg_min": "1.020", "ibu_max": "0",
              "color_min": None}, "18B American Pale Ale (BJCP 2015) ABV 4.5–6.2 % · Carbonation 2.3–2.8 vols"),
            ({"name": "American Pale Ale", "style_guide": "BJCP 2015"}, "American Pale Ale (BJCP 2015)"),
            ({"name": "American Pale Ale", "category_number": "18", "style_letter": "B"}, "18B American Pale Ale"),
            (PLACEHOLDER, "Not named in the recipe"),
            (None, "Not named in the recipe"),
        ):
            with self.subTest(style=style):
                page = self.show(recipe_xml(style=style))
                self.assertEqual(self.field(page, "Style"), shown)
                self.assertNotIn("1.000–1.150", words(page))

    def test_each_yeast_gives_its_maker_and_details_one_under_the_other(self):
        yeasts = (US05,
                  {"name": "Wyeast 1318 London Ale III", "laboratory": "Wyeast", "product_id": "1318", "form": "Liquid",
                   "display_amount": "1.0 pkg"},
                  {"laboratory": "Fermentis", "product_id": "S-04", "attenuation": "75.5"},
                  {"form": "DRY", "min_temperature": "20", "max_temperature": "18"},
                  {"name": "Champagne Yeast", "laboratory": "White Labs", "product_id": "WLP715", "form": "Liquid",
                   "display_amount": "1.0 pkg", "attenuation": "85.0000000", "min_temperature": "18.3333333",
                   "max_temperature": "23.8888889", "add_to_secondary": "TRUE"})
        page = self.show(recipe_xml(yeasts=yeasts))
        # A yeast the recipe adds in the secondary says so last, after its attenuation
        self.assertEqual(self.field(page, "Yeast"), (
            "Safale American (Fermentis US-05) Dry · 2.0 pkg · 78 % attenuation · ferments 59–75 °F "
            "Wyeast 1318 London Ale III (Wyeast) Liquid · 1.0 pkg Fermentis S-04 75.5 % attenuation "
            "A yeast with no name Dry "
            "Champagne Yeast (White Labs WLP715) Liquid · 1.0 pkg · 85 % attenuation · ferments 65–75 °F · "
            "added in secondary"))
        yeast = page[page.index('<span class="lab">Yeast</span>'):page.index('<span class="lab">Equipment</span>')]
        self.assertEqual(yeast.count('<span class="item">'), 5)
        self.assertEqual(self.field(self.show(recipe_xml(yeasts=())), "Yeast"), "Not in the recipe file")

    def test_the_equipment_points_to_its_numbers_only_when_the_file_gives_some(self):
        for equipment, header, about in (
            ({"name": KIT["name"]}, "eBrew 20 gallon 3V HERMS (Provisional 60%)",
             "eBrew 20 gallon 3V HERMS (Provisional 60%). The recipe file gives none of its numbers."),
            ({"name": "Pot", "evap_rate": "10", "boil_size": "0", "tun_volume": "37.8541178"},
             "Pot its numbers are in About this record",
             "Pot: mash tun 10.00 gal. BeerSmith works out a recipe's planned volumes from these."),
            ({"cooling_loss_pct": "4.5"}, "An equipment profile with no name its numbers are in About this record",
             "An equipment profile with no name: cooling shrinkage 4.5 %. BeerSmith works out a recipe's planned "
             "volumes from these."),
            (None, "Not in the recipe file", "Not in the recipe file."),
        ):
            with self.subTest(equipment=equipment):
                page = self.show(recipe_xml(equipment=equipment))
                self.assertEqual(self.field(page, "Equipment"), header)
                self.assertEqual(dict(self.about(page))["Equipment"], about)


class TargetsTests(RecipeDetailsTestCase):
    def test_the_og_cell_says_where_the_brewed_og_sits_in_the_styles_range(self):
        for brew, line in (
            (brewed(og=1.0604), "within the style's 1.045–1.060"),
            (brewed(og=1.045), "within the style's 1.045–1.060"),
            (brewed(og=1.061), "1 point above the style's 1.045–1.060"),
            (brewed(og=1.062), "2 points above the style's 1.045–1.060"),
            (brewed(og=1.044), "1 point below the style's 1.045–1.060"),
            (brewed(brix=(11.2, 1.044)), "about 1 point below the style's 1.045–1.060"),
            (brewed(brix=(12.4, 1.050)), "within the style's 1.045–1.060"),
        ):
            with self.subTest(line=line):
                page = self.show(brew=brew)
                self.assertEqual(self.og_line(page), line)
                self.assertIn('the style\'s <span class="nw">1.045–1.060</span>', page)
        self.assertIn("Original gravity Planned 1.049 Brewed 1.060 11 points over within the style's 1.045–1.060 "
                      "Final volume / transfer", words(self.show(brew=brewed(og=1.0604))))

    def test_no_og_line_without_a_named_style_an_og_range_or_a_brewed_og(self):
        for recipe, brew in (
            (recipe_xml(style=PLACEHOLDER), brewed(og=1.062)),
            (recipe_xml(style={**APA, "og_min": None}), brewed(og=1.062)),
            (recipe_xml(), brewed()),
            (recipe_xml(), brewed(plato=12.5)),
        ):
            with self.subTest(recipe=recipe[-200:], brew=len(brew.entries)):
                self.assertIsNone(self.og_line(self.show(recipe, brew)))

    def test_one_point_from_the_plan_is_one_point(self):
        for brew, difference in ((brewed(og=1.050), "1 point over"), (brewed(og=1.048), "1 point under"),
                                 (brewed(brix=(12.4, 1.050)), "about 1 point over")):
            with self.subTest(difference=difference):
                cell = words(self.target(self.show(brew=brew), "Original gravity"))
                self.assertIn(f" {difference} ", cell + " ")

    def test_on_paper_the_fg_and_an_og_not_saved_at_transfer_have_boxes_to_write_in(self):
        fg = ('<div class="br print-only"><span class="lab">Brewed</span><span class="num"><span class="wl">FG</span>'
              '<span class="wb sg"></span></span></div>')
        as_brewed = ('<span class="lab">Brewed</span><span class="num"><span class="screen-only"><span class="none">Not '
                     'recorded</span></span><span class="wb sg print-only"></span></span>')
        into = ('<div class="br into print-only"><span class="lab">Into the fermenter</span><span class="num"><span '
                'class="wb sg"></span></span></div>')
        for brew, box in (
            (brewed(), as_brewed),
            # An After boil sample is often hot or worked out from Brix, so there's room for the OG into the fermenter
            (brewed(og=1.061, stage="post_boil"), into),
            (brewed(brix=(15.3, 1.062), stage="post_boil"), into),
            # A gravity saved at Final volume / transfer is the brew's OG, even a rough one
            (brewed(og=1.053), None),
            (brewed(brix=(12.4, 1.050)), None),
        ):
            with self.subTest(box=box, entries=[entry["data"].get("value") for entry in brew.entries]):
                page = self.show(brew=brew)
                cell = self.target(page, "Original gravity")
                self.assertEqual(cell.count('class="wb '), 0 if box is None else 1)
                if box is not None:
                    self.assertIn(box, cell)
                self.assertIn(fg, self.target(page, "After fermentation"))
        page = self.show(brew=brewed())
        self.assertIn("Original gravity Planned 1.049 Brewed Not recorded Nothing saved at Final volume / transfer or "
                      "After boil.", words(page))


class LiquorTests(RecipeDetailsTestCase):
    def test_the_water_profiles_open_the_liquor_box(self):
        distilled = {"name": "Distilled water", "amount": "24.6", "calcium": "0", "magnesium": "0", "sodium": "0",
                     "sulfate": "0", "chloride": "0", "bicarbonate": "0"}
        tap = "Home tap water, 15.5 gal Ca 38 · Mg 9 · Na 21 · SO4 42 · Cl 30 · HCO3 105 ppm · pH 7.8"
        for waters, shown in (
            ((TAP,), f"Water {tap}"),
            ((TAP, distilled), f"Water {tap} Distilled water, 6.5 gal Ca 0 · Mg 0 · Na 0 · SO4 0 · Cl 0 · HCO3 0 ppm"),
            (({"calcium": "50", "chloride": "70", "ph": "0"},), "Water A water profile with no name Ca 50 · Cl 70 ppm"),
            (({"name": "Spring water", "ph": "7.31"},), "Water Spring water pH 7.3"),
            ((), "Water Not in the recipe file"),
        ):
            with self.subTest(shown=shown):
                page = self.show(recipe_xml(waters=waters))
                self.assertEqual(self.water(page), shown)
                self.assertTrue(self.section(page, "Liquor").startswith(shown + " Liquor Planned or brewed"))

    def test_in_print_the_water_line_appears_only_when_it_lists_a_water_profile(self):
        # On paper a line that lists no profile tells nothing, and its height can push the Liquor box, which doesn't
        # split, onto the next page.
        for recipe, origin, listed in (
            (recipe_xml(), "snapshot", True),
            (recipe_xml(waters=()), "snapshot", False),
            (recipe_xml(name="Another Recipe"), "snapshot", False),
            (recipe_xml(waters=()), "current", False),
        ):
            with self.subTest(origin=origin, listed=listed):
                band = re.search(r'<div class="band water( screen-only)?">', self.show(recipe, origin=origin))
                self.assertEqual(band.group(1) is None, listed)


class AboutTests(RecipeDetailsTestCase):
    def test_about_names_the_file_then_lists_the_equipment_and_beersmiths_values(self):
        lines = self.about(self.show(recipe_xml(rest="<CALORIES>168.2 kcal/12oz</CALORIES>")))
        self.assertEqual([label for label, _ in lines], [
            "Times", "Temperatures", "Recipe file", "Equipment", "BeerSmith", "Corrections", "Included", "Download"])
        about = dict(lines)
        self.assertEqual(about["Recipe file"], KEPT)
        self.assertEqual(about["Equipment"], SPARSE_ABOUT_EQUIPMENT)
        self.assertEqual(about["BeerSmith"],
                         f"OG 1.051 · FG 1.012 · ABV 5.1 % · brewhouse efficiency 64 % · 168.2 kcal per 12 oz. {BEERSMITH}")

    def test_a_sparse_file_shows_what_it_has_and_says_what_it_lacks(self):
        page = self.show(recipe_xml(style=PLACEHOLDER, yeasts=(), waters=(), measured=SPARSE_MEASURED),
                         brewed(og=1.062))
        self.assertEqual([text for _, _, text in self.fields(page)][2:], [
            "Not in the recipe file", "7:00 PM to 8:00 PM", "1 h 00 min CraftBeerPi's clock", "Test Recipe All grain",
            "Not named in the recipe", "Not in the recipe file",
            "eBrew 20 gallon 3V HERMS (Provisional 60%) its numbers are in About this record"])
        self.assertEqual(self.water(page), "Water Not in the recipe file")
        self.assertIsNone(self.og_line(page))
        about = dict(self.about(page))
        self.assertEqual(about["Recipe file"], KEPT)
        self.assertEqual(about["Equipment"], SPARSE_ABOUT_EQUIPMENT)
        # Its measured OG and FG are still BeerSmith's starting values
        self.assertNotIn("BeerSmith", about)
        self.assertEqual(self.plan(page)[1], [])
        self.assertIn("Fermentation and packaging BeerSmith's plan · dates count from knock out Not in the recipe file",
                      words(page))

    def test_beersmiths_values_come_only_from_the_kept_copy_and_only_those_that_make_sense(self):
        current = dict(self.about(self.show(recipe_xml(rest="<CALORIES>168.2 kcal/12oz</CALORIES>"), origin="current")))
        self.assertNotIn("BeerSmith", current)
        self.assertEqual(current["Recipe file"], CURRENT + " This sheet leaves out what may come from another brew of "
                                                           "the recipe: BeerSmith's measured values.")
        some = dict(self.about(self.show(recipe_xml(measured={"og": "1.000", "fg": "0", "actual_efficiency": "31.3 %"},
                                                    rest="<CALORIES>98.1 kcal/12oz</CALORIES>"))))
        self.assertEqual(some["BeerSmith"], f"brewhouse efficiency 31.3 % · 98.1 kcal per 12 oz. {BEERSMITH}")
        # BeerSmith works the calories out from its measured values, so alone they aren't shown
        none = dict(self.about(self.show(recipe_xml(measured={"og": "0.990", "fg": "-1", "abv": "0 %"},
                                                    rest="<CALORIES>168.2 kcal/12oz</CALORIES>"))))
        self.assertNotIn("BeerSmith", none)
        self.assertEqual(none["Recipe file"], KEPT)
        odd = dict(self.about(self.show(recipe_xml(rest="<CALORIES>150 Cal per pint</CALORIES>"))))
        self.assertTrue(odd["BeerSmith"].startswith("OG 1.051 · FG 1.012 · ABV 5.1 % · brewhouse efficiency 64 % · 150 "
                                                    "Cal per pint."))

    def test_about_names_the_recipes_own_file_from_the_recipe_book_kept_or_as_it_is_now(self):
        kept = dict(self.about(self.show(source=OWN)))
        self.assertEqual(kept["Recipe file"], f"{OWN_FILE} BrewScribe kept a copy of it for this brew.")
        self.assertIn("BeerSmith", kept)
        current = dict(self.about(self.show(recipe_xml(rest=REST_OF_FILE), origin="current", source=OWN)))
        self.assertEqual(current["Recipe file"], (
            f"{OWN_FILE} BrewScribe kept no copy for this brew, so this is the file as it is now. This sheet "
            "leaves out what may come from another brew of the recipe: the assistant brewer, and BeerSmith's recipe "
            "notes, taste notes, taste rating and measured values."))
        self.assertNotIn("BeerSmith", current)
        other = dict(self.about(self.show(recipe_xml(name="Another Recipe"), source=OWN)))
        self.assertEqual(other["Recipe file"], (
            "None: BrewScribe kept a copy of the recipe's own BeerXML file from CraftBeerPi's Recipe Book, "
            "config/recipes/test-recipe-id.xml, for this brew, but it is for another recipe."))

    def test_a_kept_copy_of_the_recipes_own_file_is_found_by_the_name_it_was_kept_for(self):
        # The brew's entries call the recipe Test Recipe; its own file, and the copy's record, still call it Kölsch.
        kolsch = recipe_xml(name="Kölsch")
        self.assertEqual(self.field(self.show(kolsch, source={**OWN, "source_xml_recipe": "Kölsch"}), "Recipe"),
                         "Kölsch All grain")
        self.assertTrue(dict(self.about(self.show(kolsch)))["Recipe file"].endswith("but it is for another recipe."))

    def test_a_litre_and_celsius_brew_gives_litres_and_degrees_celsius(self):
        page = self.show(recipe_xml(batch="39.75 L"), brewed(celsius=True))
        self.assertTrue(self.field(page, "Yeast").endswith("ferments 15–24 °C"))
        self.assertTrue(self.water(page).startswith("Water Home tap water, 58.7 L Ca 38"))
        self.assertEqual(dict(self.about(page))["Equipment"], (
            "eBrew 20 gallon 3V HERMS (Provisional 60%): mash tun 75.71 L · lauter dead space 0.00 L · boil-off 2.84 L/hr "
            "· cooling shrinkage 4 % · trub and chiller loss 3.79 L · top-up water 0.00 L. BeerSmith works out a "
            "recipe's planned volumes from these."))

    def test_the_brewers_notes_tasting_and_plan_show_but_never_the_other_parts_notes(self):
        notes = {"notes": "Private notes"}
        page = self.show(recipe_xml(style={**APA, **notes}, yeasts=({**US05, **notes},), waters=({**TAP, **notes},),
                                    equipment={**KIT, **notes}, rest=REST_OF_FILE))
        self.assertEqual(self.field(page, "Brewer"), "Example Brewer assisted by Example Assistant")
        # The count of 3 stages gives Secondary and Tertiary rows without days, so nothing after them has dates
        self.assertEqual(self.plan(page)[1], [
            ("Primary", "17.2 days at 66.7 °F", "Fri 30 Oct to Tue 17 Nov"),
            ("Secondary", "Not in the recipe file", ""), ("Tertiary", "Not in the recipe file", ""),
            ("Packaging", "Primed with Example priming sugar 2.65 volumes of CO2", ""),
            ("Ageing", "33.2 days at 55 °F", "")])
        self.assertIn(f"Notes No notes were saved for this brew. {FROM_BEERSMITH} Recipe notes Example recipe notes "
                      "Taste notes Example taste notes Taste rating 41.8 of 50 About this record", words(page))
        self.assertNotIn("Private notes", page)


class PlanTests(RecipeDetailsTestCase):
    def test_beersmiths_plan_follows_knock_out_on_screen_with_dates_from_the_day_the_log_closed(self):
        page = self.show(recipe_xml(rest=BOTTLED))
        classes, rows = self.plan(page)
        self.assertEqual(classes, "box ferm screen-only")
        self.assertEqual(rows, BOTTLED_PLAN)
        self.assertIn('<h2 id="h-fermentationandpackaging"><span>Fermentation and packaging</span><span class="aside">'
                      "BeerSmith's plan · dates count from knock out</span></h2>", page)
        self.assertLess(page.index('aria-labelledby="h-knockout"'), page.index('aria-labelledby="h-fermentation'))
        self.assertLess(page.index('aria-labelledby="h-fermentation'), page.index('aria-labelledby="h-notes"'))
        # Each date stays whole, and the details move under BeerSmith's sentence whole
        self.assertIn('<td class="d"><span class="nw">Fri 30 Oct</span> to <span class="nw">Mon 9 Nov</span></td>', page)
        self.assertIn('<span class="v">Bottle with 15.51 oz Corn Sugar</span><span class="more"><span class="nw">2.3 '
                      'volumes of CO2</span> · <span class="nw">beer at 70 °F</span></span>', page)

    def test_dates_count_from_the_close_name_a_later_year_and_stop_at_a_stage_without_days(self):
        stages = "<FERMENTATION_STAGES>2</FERMENTATION_STAGES><PRIMARY_AGE>60</PRIMARY_AGE><SECONDARY_AGE>10</SECONDARY_AGE>"
        for close, rows in (
            (3600, [("Primary", "60 days", "Fri 30 Oct to Tue 29 Dec"),
                    ("Secondary", "10 days", "Tue 29 Dec to Fri 8 Jan 2027")]),
            # Closed after midnight, the next day
            (5 * 3600, [("Primary", "60 days", "Sat 31 Oct to Wed 30 Dec"),
                        ("Secondary", "10 days", "Wed 30 Dec to Sat 9 Jan 2027")]),
        ):
            with self.subTest(close=close):
                self.assertEqual(self.plan(self.show(recipe_xml(rest=stages), brewed(close=close)))[1], rows)
        page = self.show(recipe_xml(rest="<FERMENTATION_STAGES>3</FERMENTATION_STAGES><PRIMARY_AGE>7</PRIMARY_AGE>"
                                         "<SECONDARY_TEMP>2.2222222</SECONDARY_TEMP><TERTIARY_AGE>14</TERTIARY_AGE>"
                                         "<CARBONATION>2.4</CARBONATION><AGE>14</AGE>"))
        self.assertEqual(self.plan(page)[1], [
            ("Primary", "7 days", "Fri 30 Oct to Fri 6 Nov"), ("Secondary", "36 °F length not in the recipe file", ""),
            ("Tertiary", "14 days", ""), ("Packaging", "2.4 volumes of CO2", ""), ("Ageing", "14 days", "")])
        self.assertIn('<span class="v">36 °F</span><span class="more">length not in the recipe file</span>', page)

    def test_the_plan_says_when_there_is_none(self):
        self.assertEqual(self.plan(self.show())[1], [])
        self.assertIn("Fermentation and packaging BeerSmith's plan · dates count from knock out Not in the recipe file "
                      "Notes", words(self.show()))
        self.assertIn("Fermentation and packaging BeerSmith's plan · dates count from knock out No recipe file for this "
                      "brew. Notes", words(self.page(kettle_brew(og=1.062), recipe=None)))
        brew = Brew()
        brew.reading("ph", 5.4, 600, stage="mash_start")
        brew.close(3600)
        self.assertNotIn('aria-labelledby="h-fermentationandpackaging"', self.page(brew, recipe=recipe_xml()))


class BeerSmithNotesTests(RecipeDetailsTestCase):
    def test_beersmiths_notes_follow_the_brewers_own_under_a_caption_and_keep_their_line_breaks(self):
        brew = brewed()
        brew.add("note", {"text": "Mash smelled great", "measurement_stage": "mash_start"}, 600)
        recipe = recipe_xml(rest="<NOTES>Example recipe notes&#13;\n&lt;b&gt;second&lt;/b&gt; line</NOTES>"
                                 "<TASTE_NOTES>Example taste notes</TASTE_NOTES><TASTE_RATING>38</TASTE_RATING>")
        page = self.show(recipe, brew)
        self.assertIn('</div><div class="bsn"><p class="cap">', page)
        self.assertIn("<div><dt>Recipe notes</dt><dd><span class=\"nx\">Example recipe notes\n&lt;b&gt;second&lt;/b&gt; "
                      "line</span></dd></div>", page)
        self.assertTrue(self.box_words(page, "h-notes").endswith(
            f"Mash smelled great {FROM_BEERSMITH} Recipe notes Example recipe notes <b>second</b> line Taste notes "
            "Example taste notes Taste rating 38 of 50"))
        self.assertIn('<section class="box notes" aria-labelledby="h-notes">', page)

    def test_notes_and_tasting_come_only_from_the_kept_copy_and_never_a_line_with_nothing_in_it(self):
        for rest, origin, lines in (
            (REST_OF_FILE, "current", None),
            ("<NOTES>  \n </NOTES><TASTE_NOTES>Example taste notes</TASTE_NOTES>", "snapshot",
             "Taste notes Example taste notes"),
            ("<TASTE_RATING>41.5</TASTE_RATING>", "snapshot", "Taste rating 41.5 of 50"),
            ("<NOTES></NOTES><TASTE_RATING>60</TASTE_RATING>", "snapshot", None),
        ):
            with self.subTest(rest=rest, origin=origin):
                notes = self.box_words(self.show(recipe_xml(rest=rest), origin=origin), "h-notes")
                self.assertEqual(notes, "Notes No notes were saved for this brew." +
                                 (f" {FROM_BEERSMITH} {lines}" if lines else ""))

    def test_an_empty_notes_box_shows_on_screen_only(self):
        # It would only say nothing was saved, which tells nothing on paper
        self.assertIn('<section class="box notes screen-only" aria-labelledby="h-notes">', self.show())
        self.assertIn('<section class="box notes" aria-labelledby="h-notes">',
                      self.show(recipe_xml(rest="<TASTE_RATING>38</TASTE_RATING>")))

    def test_beersmiths_starting_values_are_left_out_while_the_setting_is_on(self):
        recipe = recipe_xml(measured=SPARSE_MEASURED,
                            rest="<TASTE_RATING>30.0000000</TASTE_RATING><CALORIES>154.6 kcal/12oz</CALORIES>")
        page = self.show(recipe)
        self.assertNotIn("BeerSmith", dict(self.about(page)))
        self.assertNotIn("Taste rating", words(page))
        self.assertNotIn("From BeerSmith", words(page))
        self.assertEqual(dict(self.about(self.show(recipe, origin="current")))["Recipe file"], CURRENT)
        # A typed FG with the starting OG isn't a starting pair
        typed = dict(self.about(self.show(recipe_xml(measured={**SPARSE_MEASURED, "fg": "1.0120000"}))))
        self.assertTrue(typed["BeerSmith"].startswith("OG 1.046 · FG 1.012 · ABV 4.7 %"))
        with patch("cbpi4_BrewScribe.report.LEAVE_OUT_BEERSMITH_STARTING_VALUES", False):
            page = self.show(recipe)
        self.assertEqual(dict(self.about(page))["BeerSmith"],
                         f"OG 1.046 · FG 1.010 · ABV 4.7 % · brewhouse efficiency 31.3 % · 154.6 kcal per 12 oz. {BEERSMITH}")
        self.assertIn("Taste rating 30 of 50", words(page))

    def test_with_the_current_file_about_names_what_the_sheet_leaves_out(self):
        leaves_out = " This sheet leaves out what may come from another brew of the recipe: "
        for rest, measured, said in (
            (REST_OF_FILE, MEASURED, "the assistant brewer, and BeerSmith's recipe notes, taste notes, taste rating and "
                                     "measured values."),
            ("<ASST_BREWER>Example Assistant</ASST_BREWER>", SPARSE_MEASURED, "the assistant brewer."),
            ("<TASTE_RATING>38</TASTE_RATING>", SPARSE_MEASURED, "BeerSmith's taste rating."),
            ("<TASTE_RATING>30</TASTE_RATING><NOTES> </NOTES>", SPARSE_MEASURED, None),
        ):
            with self.subTest(said=said):
                page = self.show(recipe_xml(measured=measured, rest=rest), origin="current")
                self.assertEqual(dict(self.about(page))["Recipe file"], CURRENT + (leaves_out + said if said else ""))
                self.assertNotIn("From BeerSmith", words(page))
                self.assertNotIn("Example Assistant", words(page))


class RoomToWriteTests(RecipeDetailsTestCase):
    def test_the_printed_plan_is_the_last_box_with_room_beside_each_step(self):
        page = self.show(recipe_xml(rest=BOTTLED))
        classes, rows = self.plan(page, printed=True)
        self.assertEqual(classes, "box ferm-sheet print-only")
        self.assertEqual(rows, [
            (*BOTTLED_PLAN[0], PITCHED), (*BOTTLED_PLAN[1], RACKED), (*BOTTLED_PLAN[2], PACKAGED),
            (*BOTTLED_PLAN[3], []), ("Tasting", "", "from Thu 26 Nov", TASTED), ("Taste notes", [])])
        self.assertIn('<h2 id="h-fermentationandpackaging-sheet"><span>Fermentation and packaging</span><span '
                      "class=\"aside\">BeerSmith's plan · dates count from knock out · write in what happened</span>"
                      "</h2>", page)
        self.assertTrue(page.endswith('<span class="wn"><span></span><span></span><span></span></span></td></tr></tbody>'
                                      "</table></section>\n</main>\n</body></html>\n"), page[-300:])
        self.assertLess(page.index('aria-labelledby="h-aboutthisrecord"'),
                        page.index('aria-labelledby="h-fermentationandpackaging-sheet"'))
        self.assertIn('<span class="wh">Write the FG in Targets</span>', page)
        self.assertIn('<span class="lab">Score</span><span class="wb score"></span><span class="u">of 50</span>', page)
        self.assertIn('<td class="act" colspan="3"><span class="wn">', page)

    def test_a_plan_missing_its_stages_or_packaging_gets_those_rows_on_paper(self):
        for rest, rows in (
            ("<AGE>14</AGE>", [("Primary", "Not in the recipe file", "", PITCHED),
                               ("Packaging", "Not in the recipe file", "", PACKAGED), ("Ageing", "14 days", "", []),
                               ("Tasting", "", "", TASTED), ("Taste notes", [])]),
            ("<FERMENTATION_STAGES>1</FERMENTATION_STAGES><PRIMARY_AGE>7</PRIMARY_AGE><AGE>14</AGE>",
             [("Primary", "7 days", "Fri 30 Oct to Fri 6 Nov", PITCHED),
              ("Packaging", "Not in the recipe file", "Fri 6 Nov", PACKAGED),
              ("Ageing", "14 days", "Fri 6 Nov to Fri 20 Nov", []), ("Tasting", "", "from Fri 20 Nov", TASTED),
              ("Taste notes", [])]),
            ("<FERMENTATION_STAGES>1</FERMENTATION_STAGES><PRIMARY_AGE>7</PRIMARY_AGE><CARBONATION>2.4</CARBONATION>",
             [("Primary", "7 days", "Fri 30 Oct to Fri 6 Nov", PITCHED),
              ("Packaging", "2.4 volumes of CO2", "Fri 6 Nov", PACKAGED), ("Tasting", "", "from Fri 6 Nov", TASTED),
              ("Taste notes", [])]),
        ):
            with self.subTest(rest=rest):
                self.assertEqual(self.plan(self.show(recipe_xml(rest=rest)), printed=True)[1], rows)

    def test_with_no_plan_the_printed_box_has_the_usual_steps_and_says_why(self):
        no_recipe = Brew()
        no_recipe.reading("ph", 5.4, 600, stage="mash_start")
        no_recipe.close(3600)
        for page, aside in (
            (self.show(), "No plan in the recipe file · write in what happened"),
            (self.page(kettle_brew(og=1.062), recipe=None), "No recipe file for this brew · write in what happened"),
            (self.page(no_recipe), "Write in what happened"),
        ):
            with self.subTest(aside=aside):
                classes, rows = self.plan(page, printed=True)
                self.assertEqual(classes, "box ferm-sheet print-only")
                self.assertEqual(rows, [("Primary", PITCHED), ("Secondary", RACKED), ("Packaging", PACKAGED),
                                        ("Tasting", TASTED), ("Taste notes", [])])
                self.assertIn(f'<span class="aside">{aside}</span>', page)
                self.assertIn('<table class="sheet fp wi np">', page)
                self.assertIn('<td class="act" colspan="1"><span class="wn">', page)

    def test_every_heading_id_is_unique(self):
        for page in (self.show(recipe_xml(rest=BOTTLED)), self.page(kettle_brew(og=1.062), recipe=None)):
            ids = re.findall(r' id="([^"]+)"', page)
            self.assertEqual(len(ids), len(set(ids)), sorted(ids))


class NoRecipeFileTests(RecipeDetailsTestCase):
    def test_with_no_recipe_file_for_the_brew_every_part_that_needs_one_says_so(self):
        for recipe, origin, why in (
            (recipe_xml(name="Another Recipe"), "snapshot",
             "None: BrewScribe kept a copy of beer.xml, the last BeerXML file uploaded to CraftBeerPi, for this brew, "
             "but it is for another recipe."),
            (b"<RECIPES>", "snapshot", "None: BrewScribe kept a copy of beer.xml, the last BeerXML file uploaded to "
                                       "CraftBeerPi, for this brew, but it couldn't be read."),
            (None, "snapshot",
             "None: BrewScribe kept no copy of the recipe file for this brew, and CraftBeerPi has none now."),
            (recipe_xml(name="Another Recipe"), "current", "None: BrewScribe kept no copy of the recipe file for this "
                                                           "brew, and beer.xml, the last BeerXML file uploaded "
                                                           "to CraftBeerPi, is now for another recipe."),
        ):
            with self.subTest(why=why):
                page = self.page(kettle_brew(og=1.062), recipe=recipe, origin=origin)
                self.assertEqual([label for _, label, _ in self.fields(page)],
                                 ["Name", "Date", "Log open", "Length", "Recipe"])
                self.assertEqual(self.field(page, "Recipe"), (
                    "Test Recipe No recipe file for this brew, so its brewer, method, style, yeast and equipment aren't "
                    "known."))
                self.assertEqual(self.water(page), "Water No recipe file for this brew.")
                targets = cells(self.section(page, "Targets"))
                self.assertTrue(targets["Volume into the fermenter"].endswith(
                    "No recipe file for this brew, so the volume into the fermenter can't be worked out."))
                for title in ("Mash efficiency", "Brewhouse efficiency"):
                    self.assertTrue(targets[title].endswith("No recipe file for this brew."), targets[title])
                self.assertIsNone(self.og_line(page))
                self.assertNotIn("kept with this brew", words(page))
                about = dict(self.about(page))
                self.assertEqual(about["Recipe file"], why)
                self.assertNotIn("Equipment", about)
                self.assertNotIn("BeerSmith", about)

    def test_a_brew_that_followed_no_craftbeerpi_recipe_has_no_recipe_file_parts(self):
        brew = Brew()
        brew.reading("ph", 5.4, 600, stage="mash_start")
        brew.close(3600)
        page = self.page(brew, recipe=recipe_xml())
        self.assertEqual([label for _, label, _ in self.fields(page)], ["Name", "Date", "Log open", "Length", "Recipe"])
        self.assertEqual(self.field(page, "Recipe"), "No recipe")
        self.assertIsNone(self.water(page))
        about = dict(self.about(page))
        self.assertEqual(about["Recipe file"], "None: this brew didn't follow a CraftBeerPi recipe.")
        self.assertNotIn("Equipment", about)


class RecipeDetailsEscapingTests(RecipeDetailsTestCase):
    def test_every_detail_from_the_recipe_file_is_escaped(self):
        hostile = '"><img src=x onerror=alert(1)>'
        written = html.escape(hostile)
        rest = "".join(f"<{tag}>{written}</{tag}>" for tag in ("BREWER", "ASST_BREWER", "NOTES", "TASTE_NOTES",
                                                                "CARBONATION_USED", "CALORIES"))
        recipe = recipe_xml(
            method=written, style={**APA, "name": written, "category_number": written, "style_guide": written},
            yeasts=({"name": written, "laboratory": written, "product_id": written, "form": written,
                     "display_amount": written},),
            waters=({"name": written},), equipment={**KIT, "name": f"{written} - {written} - {written}"},
            rest=rest + "<PRIMARY_AGE>7</PRIMARY_AGE>")
        page = self.show(recipe)
        markup = Markup(page)
        self.assertNotIn("img", markup.tags)
        self.assertFalse([name for name, _ in markup.attributes if name.startswith("on")])
        self.assertIn(html.escape(hostile, quote=True), page)
        for label in ("Style", "Yeast", "Equipment", "Brewer"):
            self.assertIn(hostile, self.field(page, label))
        self.assertIn(hostile, self.water(page))
        self.assertEqual(self.field(page, "Brewer"), f"{hostile} assisted by {hostile}")
        self.assertEqual(self.plan(page)[1][1], ("Packaging", hostile, "Fri 6 Nov"))
        self.assertEqual(self.box_words(page, "h-notes").count(hostile), 2)


if __name__ == "__main__":
    unittest.main()
