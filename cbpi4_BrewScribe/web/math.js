export const waterAdditions = [
  {name: "Calcium chloride", unit: "g"},
  {name: "Gypsum", unit: "g"},
  {name: "Epsom salt", unit: "g"},
  {name: "Water", unit: "us_gal"},
  {name: "Baking soda", unit: "g"},
  {name: "Non-iodized salt", unit: "g"},
  {name: "Chalk", unit: "g"},
  {name: "Pickling lime", unit: "g"},
  {name: "Lactic acid", unit: "mL"},
  {name: "Phosphoric acid", unit: "mL"},
  {name: "Campden tablet", unit: "tablet"},
  {name: "Whirlfloc", unit: "tablet", aliases: ["Whirfloc"]},
];

export function additionPreset(name) {
  const normalized = name.trim().toLowerCase();
  return waterAdditions.find(item => [item.name, ...(item.aliases || [])].some(label => {
    const key = label.toLowerCase();
    return normalized === key || normalized.startsWith(key) && /[\s(,:;-]/.test(normalized[key.length] || "");
  }));
}

export function waterShortcutNames(stage, remembered = []) {
  if (["mash", "mash_start", "mash_end"].includes(stage)) {
    return [...new Set(["Lactic acid", "Phosphoric acid", ...remembered.filter(name =>
      ["Lactic acid", "Phosphoric acid"].includes(additionPreset(name)?.name))])];
  }
  return [...new Set([
    ...(stage === "strike_water" ? ["Campden tablet"] : []),
    ...(stage === "boil" ? ["Whirlfloc"] : []),
    ...remembered,
    "Calcium chloride", "Gypsum", "Lactic acid",
  ])];
}

export class QuantityError extends Error {}

export function parseQuantity(input, defaultUnit, {allowCustomUnit = false, example = "3 g or 2.5 mL", weightOnly = false} = {}) {
  const invalid = `Enter a positive quantity, for example ${example}.`;
  if (typeof input !== "string" || input.length > 128) throw new QuantityError(invalid);
  if (/^\s*\d+,\d/.test(input)) {
    throw new QuantityError("Use a decimal point, not a comma, and no thousands separator; for example 1.5 g or 1000 g. No quantity was changed.");
  }
  const match = input.match(/^\s*((?:\d+\s+)?\d+\s*\/\s*\d+|(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([\p{L}][\p{L} _./-]*|0[zZ])?\s*$/u);
  if (!match) throw new QuantityError(invalid);
  let amount;
  if (match[1].includes("/")) {
    const [top, bottom] = match[1].split("/");
    const parts = top.trim().split(/\s+/).map(Number);
    const numerator = parts.pop();
    amount = (parts[0] || 0) + numerator / Number(bottom);
  } else amount = Number(match[1]);
  if (!Number.isFinite(amount) || amount <= 0 || amount > Number.MAX_SAFE_INTEGER) throw new QuantityError(invalid);
  const enteredUnit = (match[2] || defaultUnit || "").trim();
  if (!enteredUnit || /^e$/i.test(enteredUnit)) throw new QuantityError(
    weightOnly ? "Include a weight unit: oz, g, lb or kg." : "Include a unit, for example g, mL, oz or US gal.");
  const aliases = {
    gram: "g", grams: "g", g: "g", kilogram: "kg", kilograms: "kg", kg: "kg",
    milligram: "mg", milligrams: "mg", mg: "mg", ounce: "oz", ounces: "oz", oz: "oz",
    pound: "lb", pounds: "lb", lbs: "lb", lb: "lb",
    ml: "mL", milliliter: "mL", milliliters: "mL", millilitre: "mL", millilitres: "mL",
    l: "l", liter: "l", liters: "l", litre: "l", litres: "l",
    "us gal": "us_gal", "us gallon": "us_gal", "us gallons": "us_gal", us_gal: "us_gal",
    teaspoon: "tsp", teaspoons: "tsp", tsp: "tsp",
    tablespoon: "tbsp", tablespoons: "tbsp", tbsp: "tbsp",
    tablets: "tablet", tablet: "tablet",
    "fl oz": "fl oz", "fluid ounce": "fl oz", "fluid ounces": "fl oz",
    cup: "cup", cups: "cup", "us qt": "us_qt", us_qt: "us_qt",
    packet: "packet", packets: "packet", drop: "drop", drops: "drop",
  };
  const key = enteredUnit.toLowerCase().replace(/\s+/g, " ");
  if (key === "0z") {
    throw new QuantityError(`“${enteredUnit}” looks like a unit typo. Use oz for ounces if that is what you measured. No quantity was changed.`);
  }
  const suggestions = {gm: "g", gms: "g", grm: "g", grms: "g", mls: "mL", "tsp.": "tsp"};
  if (!weightOnly && Object.hasOwn(suggestions, key)) {
    throw new QuantityError(`“${enteredUnit}” looks like a unit typo. Did you mean ${suggestions[key]}? Enter the measured unit explicitly. No quantity was changed.`);
  }
  if (["gg", "mml", "gm", "gms", "mls", "ll", "ozz", "grm", "grms", "gr", "ozs", "mlz", "tsp."].includes(key)) {
    throw new QuantityError(`“${enteredUnit}” looks like a unit typo. ${weightOnly ? "Use a weight unit: oz, g, lb or kg." : "Use g, mL, L or oz as appropriate."}`);
  }
  if (["gal", "gallon", "gallons"].includes(key)) {
    throw new QuantityError(`“${enteredUnit}” could mean US or Imperial gallons. Enter US gal for US gallons, or spell out a different measured unit and confirm it as custom. No unit was assumed.`);
  }
  if (weightOnly && !["oz", "g", "lb", "kg"].includes(aliases[key])) {
    throw new QuantityError("Hops need a weight unit: oz, g, lb or kg. Volume units such as mL, L and fluid ounces are not weights.");
  }
  if (!Object.hasOwn(aliases, key) && !allowCustomUnit) {
    const error = new QuantityError(`“${enteredUnit}” is not a recognized unit. Correct it or explicitly confirm this custom unit.`);
    error.customUnit = enteredUnit;
    throw error;
  }
  return {amount, unit: Object.hasOwn(aliases, key) ? aliases[key] : enteredUnit};
}

export function recipeQuantityText(recipe, key) {
  const fact = recipe?.reference_values?.[key];
  if (!fact || typeof fact.value !== "number" || !Number.isFinite(fact.value) || fact.value < 0 ||
      fact.unit !== (key === "grist" ? "kg" : "l")) return "";
  const label = unit => ({l: "L", ml: "mL", us_gal: "US gal", us_qt: "US qt"}[unit] || unit);
  const fallback = `${fact.value.toLocaleString(undefined, {maximumFractionDigits: 3})} ${label(fact.unit)}`;
  const source = recipe.reference_input;
  const raw = source?.[key] ?? (key === "grist" && !Object.hasOwn(source || {}, "grist") ? source?.grain_weight : null);
  if (!raw || typeof raw.unit !== "string" || !["number", "string"].includes(typeof raw.value) ||
      !String(raw.value).trim()) return fallback;
  const amount = Number(raw.value), inputUnit = raw.unit.trim().toLowerCase();
  const groups = fact.unit === "l" ? [
    ["l", 1, ["l", "liter", "liters", "litre", "litres"]], ["ml", .001, ["ml"]],
    ["us_gal", 3.785411784, ["us_gal", "us gal", "us gallon", "us gallons"]],
    ["us_qt", .946352946, ["us_qt", "us qt"]],
  ] : [
    ["kg", 1, ["kg", "kilogram", "kilograms"]], ["g", .001, ["g", "gram", "grams"]],
    ["lb", .45359237, ["lb", "lbs", "pound", "pounds"]], ["oz", .028349523125, ["oz", "ounce", "ounces"]],
  ];
  const match = groups.find(([, , aliases]) => aliases.includes(inputUnit));
  if (!match || !Number.isFinite(amount) || amount < 0 ||
      Math.abs(amount * match[1] - fact.value) > Math.max(1e-12, Math.abs(fact.value) * 1e-12)) return fallback;
  const stated = `${String(raw.value).trim()} ${label(match[0])}`;
  return match[0] === fact.unit ? stated
    : `${stated} (about ${fact.value.toLocaleString(undefined, {maximumSignificantDigits: 3})} ${label(fact.unit)})`;
}

export function quantityHasUnit(input) {
  return /[\p{L}]/u.test(input.replace(/[eE][+-]?\d+/g, ""));
}

function finite(value, label, minimum = 0) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < minimum) {
    throw new Error(`${label} must be a finite number of at least ${minimum}.`);
  }
  return value;
}

export function refractometerEstimate(data) {
  const brix = finite(data.value, "Brix");
  if (brix > 40) throw new Error("This SG estimate supports 0 to 40 Brix; keep higher readings as raw data.");
  const factor = data.wort_correction_factor ?? null;
  if (factor !== null && finite(factor, "Wort correction factor") === 0) {
    throw new Error("Wort correction factor must be greater than zero.");
  }
  const corrected = factor === null ? brix : brix / factor;
  finite(corrected, "Wort-corrected Brix");
  if (corrected > 40) throw new Error("Wort-corrected Brix must be between 0 and 40.");
  const compensation = data.temperature_compensation ?? "unknown";
  const confirmed = data.atc_range_confirmed ?? false;
  if (!["unknown", "yes", "no"].includes(compensation) || typeof confirmed !== "boolean") {
    throw new Error("Confirm the refractometer temperature-compensation setting.");
  }
  const celsius = value => {
    if (!["c", "f"].includes(data.temperature_unit)) throw new Error("Temperatures need Celsius or Fahrenheit.");
    finite(value, "Temperature", data.temperature_unit === "c" ? -273.15 : -459.67);
    return data.temperature_unit === "c" ? value : (value - 32) * 5 / 9;
  };
  const sample = data.temperature === undefined ? null : celsius(data.temperature);
  const calibration = data.calibration_temperature === undefined ? null : celsius(data.calibration_temperature);
  const warnings = [];
  if (factor === null) warnings.push("No measured wort correction factor supplied: this is an uncorrected sugar-solution SG estimate.");
  let status;
  if (compensation === "yes" && confirmed) status = "atc_confirmed";
  else if (sample !== null && calibration !== null && Math.abs(sample - calibration) <= 0.1) status = "at_calibration_temperature";
  else if (sample !== null && calibration !== null) {
    status = "needs_instrument_correction";
    warnings.push("Sample/prism temperature differs from calibration temperature. Cool to calibration temperature or use the meter's correction guidance; no generic adjustment was applied.");
  } else {
    status = "needs_temperature";
    warnings.push("Confirm automatic temperature compensation and its rated conditions, or enter equalized sample/prism and calibration temperatures.");
  }
  return {
    method: "unfermented_brix_to_sg_v1",
    estimated_sg: 1 + corrected / (258.6 - (corrected / 258.2) * 227.1),
    corrected_brix: corrected, wort_correction_factor: factor,
    temperature_status: status,
    suitable_for_advice: factor !== null && ["atc_confirmed", "at_calibration_temperature"].includes(status),
    warnings,
  };
}

/* Halves round to even, as Python's round() does, so the page's points from the plan match the report's, even on an
   exact half. */
export function roundHalfEven(value) {
  const floor = Math.floor(value), rest = value - floor;
  return rest > .5 ? floor + 1 : rest < .5 ? floor : floor % 2 === 0 ? floor : floor + 1;
}
/* A gravity to 3 decimals, as Python's "{:.3f}" prints it. toFixed rounds the exact binary value too, but an exact
   half up rather than to even. The only exact halves at 3 decimals are odd multiples of 1/16, such as 1.0625. */
export function fixed3(value) {
  if (Number.isInteger(value * 16) && !Number.isInteger(value * 8)) {
    return (roundHalfEven(value * 1000) / 1000).toFixed(3);
  }
  return value.toFixed(3);
}
// A gravity reading's data as SG: as read, or worked out from Brix with the reading's own refractometer setup, which
// is rough. Undefined for °P and for Brix from a hydrometer, which the report shows as read.
export function readingSg(data) {
  if (!data) return undefined;
  if (data.scale === "sg") {
    const sg = Number(data.value);
    return Number.isFinite(sg) ? {sg, rough: false} : undefined;
  }
  if (data.scale !== "brix" || data.instrument !== "refractometer") return undefined;
  try { return {sg: refractometerEstimate(data).estimated_sg, rough: true}; } catch { return undefined; }
}
// The OG as the report prints it: "1.053", or "≈1.062" from Brix.
export function ogText(reading) {
  return `${reading.rough ? "≈" : ""}${fixed3(reading.sg)}`;
}
// The fewest decimals a pH reading is written with: 5.40, as the report prints it and Brew Day's pH box shows it. The
// server writes Brew Day's answers with the same number (READINGS in reminder_readings.py).
export const PH_DECIMALS = 2;
/* A reading's number for the brewer to read: as saved, with zeros added up to `decimals` places but never rounded, so
   5.4 is "5.40" and 5.425 stays "5.425". A number written with an exponent, such as 1e-7, stays as it is. */
export function readingNumber(value, decimals) {
  const text = String(value), [whole, fraction = ""] = text.split(".");
  return !Number.isFinite(value) || text.includes("e") || fraction.length >= decimals
    ? text : `${whole}.${fraction.padEnd(decimals, "0")}`;
}
/* The mash pH a brew aims for, shown beside the pH box as "recipe target 5.2": the recipe file's mash pH, from the
   brew's plan, else the mash_ph_target of CraftBeerPi's recipe, else undefined. The server gives Brew Day's pH box and
   the report the same one, by the same rule (mash_ph_target in recipe_reference.py). */
export function mashPhTarget(filePh, recipe) {
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const reference = recipe?.reference_values?.mash_ph_target;
  return finite(filePh) ? filePh : finite(reference) ? reference : undefined;
}
/* A gravity reading against the planned OG, in the report's words, with the plan named: "4 points over the planned
   1.049", or "≈1.050 SG, about 1 point over the planned 1.049" from Brix. Points come from the unrounded SG, as the
   report's do. Empty for °P, Brix from a hydrometer, or with no planned OG. */
export function ogAgainstPlan(data, planned) {
  const reading = readingSg(data);
  if (typeof planned !== "number" || !Number.isFinite(planned) || !reading) return "";
  const points = roundHalfEven((reading.sg - planned) * 1000), about = reading.rough ? "about " : "";
  const plan = `the planned ${fixed3(planned)}`;
  const words = points === 0 ? `${about}the same as ${plan}`
    : `${about}${Math.abs(points)} point${Math.abs(points) === 1 ? "" : "s"} ${points > 0 ? "over" : "under"} ${plan}`;
  return reading.rough ? `${ogText(reading)} SG, ${words}` : words;
}

export function sameVessel(previous, current) {
  if (previous.vessel_id || current.vessel_id) {
    return Boolean(previous.vessel_id && current.vessel_id && previous.vessel_id === current.vessel_id);
  }
  return previous.vessel === current.vessel;
}

// The stage whose volume is the water that went from the HLT into the mash tun: never what a vessel held.
export const SPARGE_WATER = "sparge_water";
// How many decimals a number was typed with: 2 for "10.25", 0 for "10" and "1e1".
export function decimalPlaces(value) {
  const [whole, exponent = "0"] = String(value).toLowerCase().split("e");
  return Math.max(0, (whole.split(".")[1]?.length || 0) - Number(exponent));
}
/* The sparge water from the HLT's levels as typed: the level before the sparge less the level after, rounded to the
   most decimals either was typed with, so "10.0" and "4.6" give 5.4, and "10.25" and "4.6" give 5.65. Rounding only
   removes the computer's arithmetic noise: the difference of two typed numbers has no more decimals than they have.
   Null unless both are numbers, neither is negative, and the level after is lower than the level before. */
export function spargeWater(before, after) {
  const typed = [before, after].map(text => String(text ?? "").trim());
  if (typed.some(text => !text)) return null;
  const [high, low] = typed.map(Number);
  if (![high, low].every(number => Number.isFinite(number) && number >= 0) || low >= high) return null;
  const places = Math.min(15, Math.max(...typed.map(decimalPlaces)));
  return {value: Number((high - low).toFixed(places)), places};
}

export function flowEstimate(previous, current) {
  if (!previous.source_clock || !current.source_clock ||
      previous.source_clock.clock_id !== current.source_clock.clock_id) {
    throw new Error("Flow needs two readings from the same running browser session.");
  }
  if (![previous.source_clock.monotonic_ms, current.source_clock.monotonic_ms]
    .every(value => Number.isSafeInteger(value) && value >= 0)) {
    throw new Error("Capture times must be nonnegative safe integer milliseconds.");
  }
  if (!["us_gal", "l"].includes(current.data.unit)) throw new Error("Use US gallons or liters.");
  if (!sameVessel(previous.data, current.data) || previous.data.unit !== current.data.unit ||
      (previous.data.basis || "observed") !== (current.data.basis || "observed")) {
    throw new Error("Flow needs the same vessel, unit, and temperature basis.");
  }
  const elapsed = current.source_clock.monotonic_ms - previous.source_clock.monotonic_ms;
  if (!Number.isSafeInteger(elapsed) || elapsed <= 0) throw new Error("The elapsed interval must be positive.");
  const delta = finite(current.data.value, "Volume") - finite(previous.data.value, "Volume");
  return finite(delta / (elapsed / 60000), "Flow", -Infinity);
}

export function flowTrend(entries, vessel, unit, basis = "observed") {
  if (!["us_gal", "l"].includes(unit)) throw new Error("Use US gallons or liters.");
  // A Sparge water volume is what went from the HLT into the mash tun, not what the HLT held, so it's left out.
  const readings = entries.filter(entry => entry.kind === "volume" && entry.data &&
    entry.data.measurement_stage !== SPARGE_WATER && sameVessel(entry.data, vessel) && entry.data.unit === unit &&
    (entry.data.basis || "observed") === basis);
  const blocks = [], warnings = new Set();
  let block;
  for (const entry of readings) {
    const clock = entry.source_clock || entry.timing?.source_clock;
    if (!clock || typeof clock.clock_id !== "string" || !clock.clock_id ||
        !Number.isSafeInteger(clock.monotonic_ms) || clock.monotonic_ms < 0) {
      warnings.add("Some volume readings lack usable elapsed-time information; the line does not cross those gaps.");
      blocks.push({readings: [{...entry, source_clock: undefined}]});
      block = undefined;
      continue;
    }
    if (!block || block.clockId !== clock.clock_id) {
      block = {clockId: clock.clock_id, readings: []};
      blocks.push(block);
    }
    block.readings.push({...entry, source_clock: clock});
  }
  const segments = [], intervals = [];
  const ordered = blocks.flatMap(part => part.clockId
    ? part.readings.slice().sort((a, b) => a.source_clock.monotonic_ms - b.source_clock.monotonic_ms)
    : part.readings);
  let segment = [];
  for (let position = 1; position < ordered.length; position++) {
    const previous = ordered[position - 1], current = ordered[position];
    try {
      const point = {
        index: position - 1, minutes: null,
        from_volume: previous.data.value, to_volume: current.data.value,
        change: finite(current.data.value, "Volume") - finite(previous.data.value, "Volume"),
        entry_ids: [previous.entry_id, current.entry_id],
      };
      let rate;
      try {
        rate = flowEstimate(previous, current);
        point.minutes = (current.source_clock.monotonic_ms - previous.source_clock.monotonic_ms) / 60000;
      } catch (error) {
        point.no_rate_reason = !previous.source_clock || !current.source_clock ||
          previous.source_clock.clock_id !== current.source_clock.clock_id
          ? "Elapsed time unknown across browser reloads or devices, or without capture times. Compared in receipt order; no per-minute rate is shown."
          : `Elapsed time unknown: ${error.message} No per-minute rate is shown.`;
      }
      point.no_rate_reason ||= previous.data.measurement_stage !== current.data.measurement_stage
        ? "Different brew-day stages; these spot checks do not establish a runoff or pump rate."
        : point.minutes < 1 ? "Less than one minute between spot checks; no per-minute rate is shown for this interval."
          : "";
      if (point.no_rate_reason) {
        if (segment.length) segments.push(segment);
        segment = [];
        warnings.add(`Interval ${point.index + 1} (${point.from_volume} to ${point.to_volume} ${unit === "l" ? "L" : "US gal"}): ${point.no_rate_reason}`);
      } else {
        point.rate = rate;
        segment.push(point);
      }
      intervals.push(point);
    } catch (error) {
      warnings.add(`A volume interval was not plotted: ${error.message}`);
      if (segment.length) segments.push(segment);
      segment = [];
    }
  }
  if (segment.length) segments.push(segment);
  return {segments, intervals, warnings: [...warnings], reading_count: readings.length};
}

export function sampleTemperatureWarning(temperature, unit) {
  if (!["f", "c"].includes(unit)) throw new Error("Choose Fahrenheit or Celsius.");
  finite(temperature, "Sample temperature", unit === "c" ? -273.15 : -459.67);
  const celsius = unit === "c" ? temperature : (temperature - 32) * 5 / 9;
  return celsius < 10 || celsius > 35
    ? `${temperature} ${unit.toUpperCase()} is outside the usual cooled-sample range (50-95 F / 10-35 C). Check the unit and your instrument's instructions. Confirm the actual temperature or correct it; no conversion is made.`
    : "";
}

export function gravityScaleWarning(raw, scale) {
  const value = Number(raw);
  return scale === "brix" && /^1\.\d{3,}$/.test(raw) && value >= 1.001 && value <= 1.15
    ? `${raw} looks like a Specific Gravity reading, but Brix is selected. Choose the measured scale, or confirm this exact value as Brix. No conversion is made.`
    : "";
}

export function gravityScales(value, scale) {
  if (!["sg", "brix", "plato"].includes(scale) || typeof value !== "number" || !Number.isFinite(value)) {
    throw new RangeError("Choose SG, Brix or Plato and enter a finite number.");
  }
  const coefficient = 227.1 / 258.2;
  const extract = scale === "sg" ? 258.6 * (value - 1) / (1 + coefficient * (value - 1)) : value;
  if (extract < -1e-10 || extract > 40 + 1e-10 || scale === "sg" && value < 1) {
    throw new RangeError("Linked scale conversion supports unfermented readings from 0 to 40 °Bx/°P. Other valid readings can still be saved in their entered scale.");
  }
  const amount = Math.max(0, Math.min(40, extract));
  return {
    sg: scale === "sg" ? value : 1 + amount / (258.6 - coefficient * amount),
    brix: amount,
    plato: amount,
  };
}

/* Times of day as people read them, following CraftBeerPi's clock setting, CLOCK_FORMAT. time_of_day.py has the same
   two rules for the report, and a test runs both on the same moments. Only the times people read follow it: saved
   data, the API's stamps, file names and durations never do. The setting is read as CraftBeerPi reads it. The 24-hour
   form and the AM and PM words whatever the browser's language are BrewScribe's own choices, kept here and in
   time_of_day.py so they're easy to change. */
export const TWELVE_HOUR = "12-hour", TWENTY_FOUR_HOUR = "24-hour";
// With no clock setting, as on a CraftBeerPi that doesn't have one, or with any other value.
export const DEFAULT_CLOCK_FORMAT = TWENTY_FOUR_HOUR;

// CraftBeerPi's CLOCK_FORMAT value as "12-hour" or "24-hour", as CraftBeerPi reads it: 12-hour only for exactly
// "12-hour", and 24-hour for anything else, "12-HOUR" or " 12-hour" too.
export function readClockFormat(setting) {
  return setting === TWELVE_HOUR ? TWELVE_HOUR : DEFAULT_CLOCK_FORMAT;
}

// A time of day from its hour (0 to 23), minute and second: "11:15 PM" and "7:00 AM" in 12-hour form, "23:15" and
// "07:00" in 24-hour form, and with seconds "11:15:40 PM" and "23:15:40".
export function clockText(hour, minute, second, clockFormat, withSeconds = false) {
  const two = number => String(number).padStart(2, "0");
  const rest = withSeconds ? `${two(minute)}:${two(second)}` : two(minute);
  return readClockFormat(clockFormat) === TWELVE_HOUR
    ? `${hour % 12 || 12}:${rest} ${hour < 12 ? "AM" : "PM"}` : `${two(hour)}:${rest}`;
}

// A Date, milliseconds or an ISO stamp as a Date; null and undefined give an invalid Date, not 1970.
function asDate(instant) {
  return new Date(instant ?? NaN);
}

// An instant's hour, minute and second in a time zone, this device's when none is given.
function clockParts(time, timeZone) {
  if (!timeZone) return {hour: time.getHours(), minute: time.getMinutes(), second: time.getSeconds()};
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", {timeZone, hourCycle: "h23", hour: "2-digit",
    minute: "2-digit", second: "2-digit"}).formatToParts(time).map(part => [part.type, Number(part.value)]));
  return {hour: parts.hour % 24, minute: parts.minute, second: parts.second};
}

// An instant's time of day: "2:41 PM", or "14:41" in 24-hour form; "" when it isn't a time.
export function timeOfDay(instant, clockFormat, {timeZone, seconds = false} = {}) {
  const time = asDate(instant);
  if (!Number.isFinite(time.getTime())) return "";
  const {hour, minute, second} = clockParts(time, timeZone);
  return clockText(hour, minute, second, clockFormat, seconds);
}

/* A stamp whose date, weekday and time zone keep the browser's own form, from Intl.DateTimeFormat's locale and options
   (timeZone among them), and whose time of day is clockText's: "11/22/26, 2:41 PM", or "11/22/26, 14:41" in 24-hour
   form, in American English. "" when the instant isn't a time. */
export function stampText(instant, clockFormat, options = {}, locale = undefined) {
  const time = asDate(instant);
  if (!Number.isFinite(time.getTime())) return "";
  const parts = new Intl.DateTimeFormat(locale, options).formatToParts(time);
  const clock = part => ["hour", "minute", "second", "dayPeriod"].includes(part.type);
  const first = parts.findIndex(clock), last = parts.findLastIndex(clock);
  const words = list => list.map(part => part.value).join("");
  if (first < 0) return words(parts);
  const {hour, minute, second} = clockParts(time, options.timeZone);
  const shown = clockText(hour, minute, second, clockFormat, parts.some(part => part.type === "second"));
  return `${words(parts.slice(0, first))}${shown}${words(parts.slice(last + 1))}`;
}

export function formatDuration(minutes) {
  if (!Number.isFinite(minutes) || minutes < 0) return "an unknown interval";
  if (minutes > 0 && minutes * 60 < 1) return "less than 1 second";
  const seconds = Math.min(minutes < 1 ? 59 : Infinity, Math.round(minutes * 60));
  const hours = Math.floor(seconds / 3600), mins = Math.floor(seconds % 3600 / 60), secs = seconds % 60;
  const text = hours ? `${hours} hr ${mins} min ${secs} sec`
    : mins ? `${mins} min ${secs} sec` : `${secs} sec`;
  return Number.isInteger(minutes * 60) ? text : `about ${text}`;
}

export function dilutionWater(volume, sg, target, unit) {
  if (!["us_gal", "l"].includes(unit)) throw new Error("Use US gallons or liters.");
  finite(volume, "Volume");
  if (volume === 0 || sg <= 1 || sg > 1.5 || target <= 1 || target > sg) {
    throw new Error("Use a positive volume and SG values above 1.000, with the target no higher than the reading.");
  }
  finite(sg, "SG", 1);
  finite(target, "Target SG", 1);
  return finite(volume * (sg - target) / (target - 1), "Calculated water");
}
