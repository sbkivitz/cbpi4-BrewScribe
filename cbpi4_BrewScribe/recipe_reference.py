"""Explicit planned recipe quantities, not inferred measurements or dosing."""

import math


_FIELDS = {
    "mash_water", "sparge_water", "grist", "grain_weight",
    "water_ions_ppm", "ions_ppm", "chloride_ppm", "sulfate_ppm", "mash_ph_target",
    "water_grist_ratio", "chloride_sulfate_ratio",
}
_IONS = ("chloride", "sulfate", "calcium", "magnesium", "sodium", "bicarbonate")
_VOLUMES = {
    "l": 1.0, "liter": 1.0, "liters": 1.0, "litre": 1.0, "litres": 1.0,
    "ml": .001, "us_gal": 3.785411784, "us gal": 3.785411784,
    "us gallon": 3.785411784, "us gallons": 3.785411784,
    "us_qt": .946352946, "us qt": .946352946,
}
_MASSES = {
    "kg": 1.0, "kilogram": 1.0, "kilograms": 1.0,
    "g": .001, "gram": .001, "grams": .001,
    "lb": .45359237, "lbs": .45359237, "pound": .45359237, "pounds": .45359237,
    "oz": .028349523125, "ounce": .028349523125, "ounces": .028349523125,
}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("must be a finite nonnegative number")
    try:
        number = float(value)
    except (ValueError, OverflowError) as error:
        raise ValueError("must be a finite nonnegative number") from error
    if not math.isfinite(number) or number < 0:
        raise ValueError("must be a finite nonnegative number")
    return number


def recipe_reference(raw):
    """Return normalized facts plus only the supplied reference input.

    CraftBeerPi retains arbitrary basic metadata. The explicit
    basic.brewing_reference extension is preferred; direct named basic
    fields are accepted for recipe producers with the same unit contract.
    """
    basic = raw.get("basic", {})
    if "brewing_reference" in basic:
        source = basic["brewing_reference"]
        if not isinstance(source, dict):
            return {"warnings": ["Recipe brewing_reference must be an object; its values were not inferred."]}, {
                "brewing_reference": source,
            }
    else:
        source = basic
    supplied = {key: value for key, value in source.items() if key in _FIELDS}
    if not supplied:
        return {}, {}
    facts, warnings = {}, []

    def quantity(key, units, canonical, alias=None):
        actual = key if key in supplied else alias
        if actual is None or actual not in supplied:
            return None
        data = supplied[actual]
        try:
            if not isinstance(data, dict) or not isinstance(data.get("unit"), str):
                raise ValueError("needs an explicit amount and unit")
            value = _number(data.get("value"))
            unit = data["unit"].strip().casefold()
            if unit not in units:
                raise ValueError("uses an unsupported or ambiguous unit")
            normalized = value * units[unit]
            if not math.isfinite(normalized):
                raise ValueError("is too large to represent")
        except ValueError as error:
            warnings.append(f"Recipe {actual.replace('_', ' ')} {error}; no value was guessed.")
            return None
        facts[key] = {"value": normalized, "unit": canonical}
        return normalized

    mash_water = quantity("mash_water", _VOLUMES, "l")
    quantity("sparge_water", _VOLUMES, "l")
    grist = quantity("grist", _MASSES, "kg", "grain_weight")
    if "grist" in supplied and "grain_weight" in supplied:
        warnings.append("Recipe supplies both grist and grain weight; the explicit grist field is used.")
    if mash_water is not None and grist is not None:
        if mash_water > 0 and grist > 0:
            ratio = mash_water / grist
            us_ratio = ratio * .45359237 / .946352946
            if math.isfinite(ratio) and math.isfinite(us_ratio):
                facts["water_grist_ratio"] = {"l_per_kg": ratio, "us_qt_per_lb": us_ratio}
            else:
                warnings.append("Recipe water/grist ratio is too large to represent.")
        else:
            warnings.append("Recipe water/grist ratio needs positive mash-water volume and grist weight.")
    if "water_grist_ratio" in supplied:
        ratio = supplied["water_grist_ratio"]
        try:
            if not isinstance(ratio, dict) or not isinstance(ratio.get("unit"), str):
                raise ValueError("needs an explicit value and L/kg or US qt/lb unit")
            value = _number(ratio.get("value"))
            unit = ratio["unit"].strip().casefold()
            if value <= 0 or unit not in {"l/kg", "l_per_kg", "us qt/lb", "us_qt/lb", "us_qt_per_lb"}:
                raise ValueError("needs a positive value in L/kg or US qt/lb")
            metric = value if unit in {"l/kg", "l_per_kg"} else value * .946352946 / .45359237
            customary = metric * .45359237 / .946352946
            if not math.isfinite(metric) or not math.isfinite(customary):
                raise ValueError("is too large to represent")
        except ValueError as error:
            warnings.append(f"Recipe water/grist ratio {error}; no ratio was guessed.")
        else:
            calculated = facts.get("water_grist_ratio")
            if calculated is None:
                facts["water_grist_ratio"] = {"l_per_kg": metric, "us_qt_per_lb": customary}
            elif not math.isclose(calculated["l_per_kg"], metric, rel_tol=1e-6):
                warnings.append("The supplied recipe water/grist ratio differs from its listed mash-water/grist quantities; the displayed ratio uses those explicit quantities.")

    ion_source = supplied.get("water_ions_ppm", supplied.get("ions_ppm", {}))
    ions = {}
    if not isinstance(ion_source, dict):
        warnings.append("Recipe water ions ppm must be an object; concentrations were not inferred.")
        ion_source = {}
    for ion in _IONS:
        direct = f"{ion}_ppm"
        if ion not in ion_source and direct not in supplied:
            continue
        try:
            value = _number(ion_source[ion] if ion in ion_source else supplied[direct])
            if ion in ion_source and direct in supplied and value != _number(supplied[direct]):
                warnings.append(f"Conflicting recipe {ion} concentrations are supplied; no concentration was chosen.")
                continue
            ions[ion] = value
        except ValueError as error:
            warnings.append(f"Recipe {ion} concentration {error}; no concentration was guessed.")
    if ions:
        facts["ions_ppm"] = ions
    if "chloride" in ions and "sulfate" in ions:
        if ions["sulfate"] > 0:
            ratio = ions["chloride"] / ions["sulfate"]
            if math.isfinite(ratio):
                facts["chloride_sulfate_ratio"] = ratio
            else:
                warnings.append("Recipe chloride:sulfate ratio is too large to represent.")
        else:
            warnings.append("Recipe sulfate is 0 ppm; a finite chloride:sulfate ratio is unavailable.")
    if "chloride_sulfate_ratio" in supplied:
        try:
            value = supplied["chloride_sulfate_ratio"]
            if isinstance(value, str) and ":" in value:
                left, right = value.split(":")
                denominator = _number(right)
                if denominator <= 0:
                    raise ValueError("needs a positive sulfate denominator")
                ratio = _number(left) / denominator
            else:
                ratio = _number(value)
            if not math.isfinite(ratio):
                raise ValueError("is too large to represent")
        except ValueError as error:
            warnings.append(f"Recipe chloride:sulfate ratio {error}; no ratio was guessed.")
        else:
            calculated = facts.get("chloride_sulfate_ratio")
            if calculated is not None:
                if not math.isclose(calculated, ratio, rel_tol=1e-6):
                    warnings.append("The supplied recipe chloride:sulfate ratio differs from its listed ion concentrations; the displayed ratio uses those explicit concentrations.")
            elif ions.get("sulfate") == 0:
                warnings.append("A supplied recipe chloride:sulfate ratio cannot override its reported 0 ppm sulfate.")
            else:
                facts["chloride_sulfate_ratio"] = ratio
                warnings.append("The recipe supplies a chloride:sulfate ratio without both absolute ion concentrations; ratio alone does not establish a water profile.")
    if "mash_ph_target" in supplied:
        try:
            ph = _number(supplied["mash_ph_target"])
            if ph > 14:
                raise ValueError("must be between 0 and 14")
            facts["mash_ph_target"] = ph
        except ValueError as error:
            warnings.append(f"Recipe mash pH target {error}; no target was guessed.")
    if warnings:
        facts["warnings"] = warnings
    return facts, supplied


def mash_ph_target(recipe):
    """The mash pH a brew aims for: the mash_ph_target of CraftBeerPi's recipe (its reference_values), else None.
    BrewScribe's page shows it beside its pH box, Brew Day's pH box starts from it, and the report prints it as the
    planned mash pH. A recipe file's MASH/PH never counts: BeerSmith writes there its mash profile's pH, not the
    brewer's target. mashPhTarget in web/math.js is the page's copy."""
    values = recipe.get("reference_values") if isinstance(recipe, dict) else None
    value = values.get("mash_ph_target") if isinstance(values, dict) else None
    return value if _finite(value) else None


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
