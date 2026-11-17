"""The recipe file's details in the finished-brew report: the style with its ranges and the yeast in the header, the
brewed OG against the style's OG range in Targets, the water profile at the top of the Liquor box, and the equipment
profile's numbers and BeerSmith's measured values in About this record. Every recipe file here is made up inside the
test."""

import html
import json
import re
import unittest

from cbpi4_BrewScribe.beerxml import read_recipe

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
# Fields the report never reads: the brewer, notes, tasting, fermentation, ageing, carbonation and priming.
PRIVATE = ("<BREWER>Private brewer</BREWER><ASST_BREWER>Private assistant</ASST_BREWER><NOTES>Private notes</NOTES>"
           "<TASTE_NOTES>Private taste notes</TASTE_NOTES><TASTE_RATING>41.75</TASTE_RATING>"
           "<FERMENTATION_STAGES>3</FERMENTATION_STAGES><PRIMARY_AGE>17.25</PRIMARY_AGE><PRIMARY_TEMP>19.25</PRIMARY_TEMP>"
           "<AGE>33.25</AGE><AGE_TEMP>12.75</AGE_TEMP><CARBONATION>2.65</CARBONATION>"
           "<PRIMING_SUGAR_NAME>Private priming sugar</PRIMING_SUGAR_NAME>")
SPARSE_ABOUT_EQUIPMENT = (
    "eBrew 20 gallon 3V HERMS (Provisional 60%): mash tun 20.00 gal · lauter dead space 0.00 gal · boil-off 0.75 gal/hr "
    "· cooling shrinkage 4 % · trub and chiller loss 1.00 gal · top-up water 0.00 gal. BeerSmith works out a recipe's "
    "planned volumes from these.")
BEERSMITH = "These are the measured values saved in BeerSmith before this brew started, so they aren't this brew's."


def children(values):
    return "".join(f"<{key.upper()}>{value}</{key.upper()}>" for key, value in values.items() if value is not None)


def recipe_xml(name=RECIPE, style=APA, yeasts=(US05,), waters=(TAP,), equipment=KIT, measured=MEASURED,
               batch="10.50 gal", method="All Grain", private=""):
    """A BeerXML file for the test recipe, planning an OG of 1.049, with the details given. None or () leaves a detail
    out of the file, and so does a None value inside one. batch is BeerSmith's display batch size, which gives the
    recipe's volume unit."""
    parts = [f"<NAME>{name}</NAME><TYPE>{method}</TYPE><BATCH_SIZE>39.7465735</BATCH_SIZE>"
             f"<DISPLAY_BATCH_SIZE>{batch}</DISPLAY_BATCH_SIZE><BOIL_TIME>60</BOIL_TIME><EFFICIENCY>60</EFFICIENCY>"
             f"<EST_OG>1.049 SG</EST_OG>{private}"]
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


def brewed(og=None, brix=None, plato=None, celsius=False):
    """A short brew of the test recipe with a logged kettle, its OG read at Final volume / transfer as an SG, as
    (°Bx, the SG estimate) from a refractometer with no wort correction factor, or in °P."""
    brew = Brew()
    brew.recipe(("boil", "Boil", "BoilStep"))
    kettle = {"vessel": "Boil Kettle", "stage": "transfer"}
    if og is not None:
        brew.reading("gravity", og, 3000, **kettle)
    if brix is not None:
        brew.brix(brix[0], 3000, brix[1], **kettle)
    if plato is not None:
        brew.reading("gravity", plato, 3000, scale="plato", **kettle)
    brew.close(3600)
    brew.probe("probe-bk", "Boil Kettle", ramp(0, 3600, 60, lambda t: 20.0 if celsius else 68.0),
               unit="c" if celsius else "f")
    return brew


class RecipeDetailsTestCase(SheetTestCase):
    def show(self, recipe=None, brew=None, origin="snapshot"):
        return self.page(brewed() if brew is None else brew, recipe=recipe_xml() if recipe is None else recipe,
                         origin=origin)

    @staticmethod
    def fields(page):
        """The header's fields, in order: (layout class, label, the value's text)."""
        head = page[page.index('<header class="sheet-head">'):page.index("</header>")]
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


class RecipeFileReadingTests(unittest.TestCase):
    def test_the_style_yeasts_water_profiles_equipment_and_measured_values_are_read(self):
        recipe = read_recipe(recipe_xml(), [RECIPE])
        self.assertEqual(recipe["style"], {"name": "American Pale Ale", "code": "18B", "guide": "BJCP 2015", "ranges": {
            "og": (1.045, 1.06), "fg": (1.01, 1.015), "colour": (5.0, 10.0), "ibu": (30.0, 50.0), "abv": (4.5, 6.2),
            "carbonation": (2.3, 2.8)}})
        self.assertEqual(recipe["yeasts"], [{
            "name": "Safale American", "laboratory": "Fermentis", "product_id": "US-05", "form": "Dry",
            "amount_text": "2.0 pkg", "attenuation": 78.0, "min_c": 15.0, "max_c": 23.8888889}])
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

    def test_the_brewer_notes_tasting_fermentation_ageing_carbonation_and_priming_are_never_read(self):
        notes = {"notes": "Private notes"}
        data = recipe_xml(style={**APA, **notes}, yeasts=({**US05, **notes},), waters=({**TAP, **notes},),
                          equipment={**KIT, **notes}, private=PRIVATE)
        recipe = json.dumps(read_recipe(data, [RECIPE]))
        for value in ("Private", "41.75", "17.25", "19.25", "33.25", "12.75", "2.65"):
            self.assertNotIn(value, recipe)


class HeaderTests(RecipeDetailsTestCase):
    def test_the_header_gives_the_brews_fields_then_the_recipe_files(self):
        page = self.show()
        self.assertEqual([(cls, label) for cls, label, _ in self.fields(page)], [
            ("big", "Name"), ("", "Date"), ("", "Log open"), ("", "Length"), ("rec", "Recipe"), ("full", "Style"),
            ("pair", "Yeast"), ("pair", "Equipment")])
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
                  {"form": "DRY", "min_temperature": "20", "max_temperature": "18"})
        page = self.show(recipe_xml(yeasts=yeasts))
        self.assertEqual(self.field(page, "Yeast"), (
            "Safale American (Fermentis US-05) Dry · 2.0 pkg · 78 % attenuation · ferments 59–75 °F "
            "Wyeast 1318 London Ale III (Wyeast) Liquid · 1.0 pkg Fermentis S-04 75.5 % attenuation "
            "A yeast with no name Dry"))
        yeast = page[page.index('<span class="lab">Yeast</span>'):page.index('<span class="lab">Equipment</span>')]
        self.assertEqual(yeast.count('<span class="item">'), 4)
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
    def test_about_says_what_the_file_gave_then_lists_the_equipment_and_beersmiths_values(self):
        lines = self.about(self.show())
        self.assertEqual([label for label, _ in lines], [
            "Times", "Temperatures", "Recipe file", "Equipment", "BeerSmith", "Corrections", "Included", "Download"])
        about = dict(lines)
        self.assertEqual(about["Recipe file"], (
            "beer.xml, the BeerXML recipe file CraftBeerPi made this recipe from. BrewScribe kept a copy of it when the "
            "brew started. The targets, style, yeast, water profile, equipment profile and BeerSmith's measured values "
            "come from it."))
        self.assertEqual(about["Equipment"], SPARSE_ABOUT_EQUIPMENT)
        self.assertEqual(about["BeerSmith"], f"OG 1.051 · FG 1.012 · ABV 5.1 % · brewhouse efficiency 64 %. {BEERSMITH}")

    def test_a_sparse_file_shows_what_it_has_and_says_what_it_lacks(self):
        page = self.show(recipe_xml(style=PLACEHOLDER, yeasts=(), waters=(), measured=SPARSE_MEASURED),
                         brewed(og=1.062))
        self.assertEqual([text for _, _, text in self.fields(page)][4:], [
            "Test Recipe All grain", "Not named in the recipe", "Not in the recipe file",
            "eBrew 20 gallon 3V HERMS (Provisional 60%) its numbers are in About this record"])
        self.assertEqual(self.water(page), "Water Not in the recipe file")
        self.assertIsNone(self.og_line(page))
        about = dict(self.about(page))
        self.assertTrue(about["Recipe file"].endswith(
            "The targets, equipment profile and BeerSmith's measured values come from it."))
        self.assertEqual(about["Equipment"], SPARSE_ABOUT_EQUIPMENT)
        self.assertEqual(about["BeerSmith"], f"OG 1.046 · FG 1.010 · ABV 4.7 % · brewhouse efficiency 31.3 %. {BEERSMITH}")

    def test_beersmiths_values_come_only_from_the_kept_copy_and_only_those_that_make_sense(self):
        current = dict(self.about(self.show(origin="current")))
        self.assertNotIn("BeerSmith", current)
        self.assertEqual(current["Recipe file"], (
            "beer.xml, the BeerXML recipe file CraftBeerPi made this recipe from. BrewScribe kept no copy when this brew "
            "started, so this is the recipe file CraftBeerPi has now; its recipe has the same name. The targets, style, "
            "yeast, water profile and equipment profile come from it."))
        some = dict(self.about(self.show(recipe_xml(measured={"og": "1.000", "fg": "0", "actual_efficiency": "31.3 %"}))))
        self.assertEqual(some["BeerSmith"], f"brewhouse efficiency 31.3 %. {BEERSMITH}")
        none = dict(self.about(self.show(recipe_xml(measured={"og": "0.990", "fg": "-1", "abv": "0 %"}))))
        self.assertNotIn("BeerSmith", none)
        self.assertNotIn("BeerSmith's measured values", none["Recipe file"])

    def test_a_litre_and_celsius_brew_gives_litres_and_degrees_celsius(self):
        page = self.show(recipe_xml(batch="39.75 L"), brewed(celsius=True))
        self.assertTrue(self.field(page, "Yeast").endswith("ferments 15–24 °C"))
        self.assertTrue(self.water(page).startswith("Water Home tap water, 58.7 L Ca 38"))
        self.assertEqual(dict(self.about(page))["Equipment"], (
            "eBrew 20 gallon 3V HERMS (Provisional 60%): mash tun 75.71 L · lauter dead space 0.00 L · boil-off 2.84 L/hr "
            "· cooling shrinkage 4 % · trub and chiller loss 3.79 L · top-up water 0.00 L. BeerSmith works out a "
            "recipe's planned volumes from these."))

    def test_the_brewer_notes_tasting_fermentation_ageing_carbonation_and_priming_never_show(self):
        notes = {"notes": "Private notes"}
        page = words(self.show(recipe_xml(style={**APA, **notes}, yeasts=({**US05, **notes},),
                                          waters=({**TAP, **notes},), equipment={**KIT, **notes}, private=PRIVATE)))
        for value in ("Private", "41.75", "17.25", "19.25", "33.25", "12.75", "2.65"):
            self.assertNotIn(value, page)


class NoRecipeFileTests(RecipeDetailsTestCase):
    def test_with_no_recipe_file_for_the_brew_every_part_that_needs_one_says_so(self):
        for recipe, origin, why in (
            (recipe_xml(name="Another Recipe"), "snapshot",
             "None: the copy of beer.xml BrewScribe kept when the brew started is for another recipe."),
            (b"<RECIPES>", "snapshot", "None: the copy of beer.xml BrewScribe kept when the brew started couldn't be read."),
            (None, "snapshot",
             "None: BrewScribe kept no copy of beer.xml when this brew started, and CraftBeerPi has none now."),
            (recipe_xml(name="Another Recipe"), "current", "None: BrewScribe kept no copy of beer.xml when this brew "
                                                           "started, and CraftBeerPi's file is now for another recipe."),
        ):
            with self.subTest(why=why):
                page = self.page(kettle_brew(og=1.062), recipe=recipe, origin=origin)
                self.assertEqual([label for _, label, _ in self.fields(page)],
                                 ["Name", "Date", "Log open", "Length", "Recipe"])
                self.assertEqual(self.field(page, "Recipe"), (
                    "Test Recipe No recipe file for this brew, so its method, style, yeast and equipment aren't known."))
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
        recipe = recipe_xml(
            method=written, style={**APA, "name": written, "category_number": written, "style_guide": written},
            yeasts=({"name": written, "laboratory": written, "product_id": written, "form": written,
                     "display_amount": written},),
            waters=({"name": written},), equipment={**KIT, "name": f"{written} - {written} - {written}"})
        page = self.show(recipe)
        markup = Markup(page)
        self.assertNotIn("img", markup.tags)
        self.assertFalse([name for name, _ in markup.attributes if name.startswith("on")])
        self.assertIn(html.escape(hostile, quote=True), page)
        for label in ("Style", "Yeast", "Equipment"):
            self.assertIn(hostile, self.field(page, label))
        self.assertIn(hostile, self.water(page))


if __name__ == "__main__":
    unittest.main()
