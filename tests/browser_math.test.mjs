import assert from "node:assert/strict";
import test from "node:test";
import {flowEstimate, flowTrend, dilutionWater, refractometerEstimate, gravityScales, parseQuantity, waterAdditions, additionPreset, waterShortcutNames, sampleTemperatureWarning, gravityScaleWarning, formatDuration, recipeQuantityText, fixed3, ogAgainstPlan, readingSg, roundHalfEven, stampText, timeOfDay, spargeWater, decimalPlaces} from "../cbpi4_BrewScribe/web/math.js";

test("an instant's time of day is in the time zone asked for, as the clock setting writes it", () => {
  const instant = "2026-11-22T22:41:07.250Z";
  assert.equal(timeOfDay(instant, "12-hour", {timeZone: "America/Los_Angeles"}), "2:41 PM");
  assert.equal(timeOfDay(instant, "24-hour", {timeZone: "America/Los_Angeles"}), "14:41");
  assert.equal(timeOfDay(instant, "12-hour", {timeZone: "Asia/Kolkata", seconds: true}), "4:11:07 AM");
  assert.equal(timeOfDay(Date.parse("2026-11-22T00:05:00Z"), "24-hour", {timeZone: "UTC"}), "00:05");
  assert.equal(timeOfDay(new Date("2026-11-22T00:05:00Z"), "12-hour", {timeZone: "UTC"}), "12:05 AM");
  // With no setting, or any value but exactly "12-hour", as CraftBeerPi reads it, times are 24-hour; something that
  // isn't a time gives none.
  assert.equal(timeOfDay(instant, undefined, {timeZone: "UTC"}), "22:41");
  assert.equal(timeOfDay(instant, "13-hour", {timeZone: "UTC"}), "22:41");
  assert.equal(timeOfDay(instant, "12-HOUR", {timeZone: "UTC"}), "22:41");
  for (const missing of [undefined, null, "", "not a time", NaN]) assert.equal(timeOfDay(missing, "12-hour"), "");
});

test("a stamp's date keeps the locale's own form and only its time of day follows the clock setting", () => {
  const instant = "2026-11-22T22:41:07Z", zone = {timeZone: "America/Los_Angeles"};
  const short = {dateStyle: "short", timeStyle: "short", ...zone};
  assert.equal(stampText(instant, "12-hour", short, "en-US"), "11/22/26, 2:41 PM");
  assert.equal(stampText(instant, "24-hour", short, "en-US"), "11/22/26, 14:41");
  assert.equal(stampText(instant, "12-hour", short, "en-GB"), "22/11/2026, 2:41 PM");
  assert.equal(stampText(instant, "24-hour", short, "en-GB"), "22/11/2026, 14:41");
  // The weekday and the time zone stay as the locale writes them, and seconds are kept when asked for.
  const full = {weekday: "short", hour: "numeric", minute: "2-digit", second: "2-digit", timeZoneName: "short", ...zone};
  assert.equal(stampText(instant, "12-hour", full, "en-US"), "Sun, 2:41:07 PM PST");
  assert.equal(stampText(instant, "24-hour", full, "en-US"), "Sun, 14:41:07 PST");
  // A locale that puts its AM and PM before the hour still gets them after it, in English.
  assert.equal(stampText(instant, "12-hour", short, "ko-KR"), "26. 11. 22. 2:41 PM");
  assert.equal(stampText(instant, "12-hour", {dateStyle: "short", ...zone}, "en-US"), "11/22/26");
  assert.equal(stampText("not a time", "12-hour", short, "en-US"), "");
});

test("linked SG, Brix and Plato use one invertible uncorrected reference basis", () => {
  assert.deepEqual(gravityScales(0, "brix"), {sg: 1, brix: 0, plato: 0});
  assert.ok(Math.abs(gravityScales(13.2, "brix").sg - 1.0534434743338852) < 1e-12);
  for (const brix of [0, .1, 5, 12, 13.237, 25, 40]) {
    const result = gravityScales(brix, "brix");
    assert.ok(Math.abs(gravityScales(result.sg, "sg").brix - brix) < 1e-10);
    assert.deepEqual(gravityScales(brix, "plato"), result);
  }
  for (const [number, scale] of [[-1,"brix"], [41,"plato"], [.99,"sg"], [1.5,"sg"],
    [NaN,"sg"], [Infinity,"brix"], [12,"unknown"], ["12","brix"]]) {
    assert.throws(() => gravityScales(number, scale), RangeError);
  }
});

test("strike water exposes Campden and remembered ingredients stay in primary shortcuts", () => {
  assert.equal(waterShortcutNames("strike_water")[0], "Campden tablet");
  assert.equal(waterShortcutNames("boil")[0], "Whirlfloc");
  assert.equal(additionPreset("Whirlfloc Tablet").unit, "tablet");
  assert.equal(additionPreset("Whirfloc").unit, "tablet");
  assert.ok(!waterShortcutNames("strike_water").includes("Water"));
  assert.ok(waterShortcutNames("strike_water", ["Water"]).includes("Water"));
  assert.ok(!waterShortcutNames("mash").includes("Campden tablet"));
  const remembered = ["Phosphoric acid", "Epsom salt", "Phosphoric acid"];
  const original = [...remembered];
  for (const stage of ["", "strike_water", "mash", "pre_boil", "boil"]) {
    const primary = waterShortcutNames(stage, remembered);
    assert.ok(primary.includes("Phosphoric acid"));
    assert.equal(primary.includes("Epsom salt"), stage !== "mash");
    assert.equal(new Set(primary).size, primary.length);
    assert.ok(primary.every(name => waterAdditions.some(preset => preset.name === name)));
  }
  assert.deepEqual(remembered, original);
  assert.deepEqual(waterShortcutNames("mash", ["Gypsum", "Calcium chloride", "Campden tablet"]),
    ["Lactic acid", "Phosphoric acid"]);
});

test("close unit misses suggest corrections without saving them as custom units", () => {
  for (const [raw, suggestion] of [["3 gm", "g"], ["3 gms", "g"], ["3 grm", "g"], ["2 mls", "mL"], ["1 tsp.", "tsp"]]) {
    for (const allowCustomUnit of [false, true]) {
      assert.throws(() => parseQuantity(raw, "g", {allowCustomUnit}),
        error => error.message.includes(`Did you mean ${suggestion}?`) &&
          error.message.includes("No quantity was changed") && !error.customUnit);
    }
  }
  for (const raw of ["1,5 g", "1,000 g", "2,5 mL"]) {
    assert.throws(() => parseQuantity(raw, "g", {allowCustomUnit: true}), /decimal point.*no thousands separator/);
  }
  assert.deepEqual(parseQuantity("1.5 g"), {amount: 1.5, unit: "g"});
  assert.deepEqual(parseQuantity("2 scoops", undefined, {allowCustomUnit: true}), {amount: 2, unit: "scoops"});
});

test("hop typo and volume guidance never recommend a nonweight", () => {
  for (const raw of ["1 ozz", "1 mlz"]) {
    assert.throws(() => parseQuantity(raw, "oz", {weightOnly: true}), /typo.*weight unit: oz, g, lb or kg/);
  }
  for (const raw of ["1 mL", "1 L", "1 fl oz", "1 scoops"]) {
    assert.throws(() => parseQuantity(raw, "oz", {weightOnly: true, allowCustomUnit: true}), /weight unit.*Volume units/);
  }
  for (const unit of ["oz", "g", "lb", "kg"]) assert.equal(parseQuantity(`1 ${unit}`, "oz", {weightOnly: true}).unit, unit);
});

test("ambiguous gallon abbreviations cannot silently use a default or custom-unit bypass", () => {
  for (const unit of ["gal", "gallon", "gallons"]) for (const allowCustomUnit of [false, true]) {
    assert.throws(() => parseQuantity(`7.25 ${unit}`, "us_gal", {allowCustomUnit}), /US or Imperial.*No unit was assumed/);
  }
  assert.deepEqual(parseQuantity("7.25 US gal", "l"), {amount: 7.25, unit: "us_gal"});
  assert.deepEqual(parseQuantity("7.25 Imperial gal", "us_gal", {allowCustomUnit: true}), {amount: 7.25, unit: "Imperial gal"});
});

test("planned quantities show the recipe's stated units without rewriting normalized snapshots", () => {
  const recipe = {reference_values: {mash_water: {value: 7.5 * 3.785411784, unit: "l"}, grist: {value: 18 * .45359237, unit: "kg"}},
    reference_input: {mash_water: {value: 7.5, unit: "us_gal"}, grain_weight: {value: "18", unit: "lbs "}}};
  const original = structuredClone(recipe);
  assert.equal(recipeQuantityText(recipe, "mash_water"), "7.5 US gal (about 28.4 L)");
  assert.equal(recipeQuantityText(recipe, "grist"), "18 lb (about 8.16 kg)");
  assert.deepEqual(recipe, original);
  for (const value of [null, true, "", "wrong", 8]) {
    recipe.reference_input.mash_water.value = value;
    assert.equal(recipeQuantityText(recipe, "mash_water"), "28.391 L");
  }
  recipe.reference_input.mash_water = {value: 7.5, unit: "gal"};
  assert.equal(recipeQuantityText(recipe, "mash_water"), "28.391 L");
  recipe.reference_values.mash_water = {value: 0, unit: "l"};
  recipe.reference_input.mash_water = {value: "0", unit: "L"};
  assert.equal(recipeQuantityText(recipe, "mash_water"), "0 L");
  assert.equal(recipeQuantityText({}, "grist"), "");
});

test("quantity errors keep hop examples about weight and never repair 0z", () => {
  for (const raw of ["1 0z", "1/2 0z", "1 0Z"]) {
    for (const allowCustomUnit of [false, true]) {
      assert.throws(() => parseQuantity(raw, "oz", {allowCustomUnit, example: "1 oz or 28 g"}), /0[zZ].*typo.*oz/);
    }
  }
  assert.throws(() => parseQuantity("oops", "oz", {example: "1 oz or 28 g"}), /1 oz or 28 g/);
  assert.throws(() => parseQuantity("0", "oz", {example: "1 oz or 28 g"}), /1 oz or 28 g/);
  assert.deepEqual(parseQuantity("1 oz", "oz"), {amount: 1, unit: "oz"});
});

test("addition quantities parse attached, spaced and named units without converting amounts", () => {
  for (const [text, amount, unit] of [
    ["3g", 3, "g"], [" 2.5 mL ", 2.5, "mL"], [".75 grams", .75, "g"],
    ["1.25 OZ", 1.25, "oz"], ["2 lbs", 2, "lb"], ["3 US gallons", 3, "us_gal"],
    ["0.25 L", .25, "l"], ["1e3 mg", 1000, "mg"], ["2 fl oz", 2, "fl oz"],
    ["1/2 tablet", .5, "tablet"], ["1 1/2 tsp", 1.5, "tsp"],
  ]) assert.deepEqual(parseQuantity(text), {amount, unit}, text);
});
test("custom units require deliberate confirmation and obvious typos stay blocked", () => {
  for (const raw of ["2 scoops", "1 sachet"]) {
    assert.throws(() => parseQuantity(raw), /explicitly confirm/);
    assert.ok(parseQuantity(raw, undefined, {allowCustomUnit: true}).amount > 0);
  }
  for (const raw of ["3 gg", "2 mml", "1 ozz", "4 grm", "4 grms", "4 gr", "1 ozs", "2 mlz"]) {
    assert.throws(() => parseQuantity(raw), /typo/);
    assert.throws(() => parseQuantity(raw, undefined, {allowCustomUnit: true}), /typo/);
  }
});
test("SG-shaped Brix needs an exact-value scale check without guessing or converting", () => {
  for (const raw of ["1.001", "1.050", "1.052", "1.150", "1.0500"]) {
    assert.match(gravityScaleWarning(raw, "brix"), /Specific Gravity.*Brix.*No conversion/);
    assert.equal(gravityScaleWarning(raw, "sg"), "");
  }
  for (const raw of ["0", "1", "1.05", "1.000", "1.151", "12.5", "15.000"]) {
    assert.equal(gravityScaleWarning(raw, "brix"), "");
  }
});
test("elapsed duration labels round only their display and keep subsecond intervals honest", () => {
  for (const [seconds, text] of [[0,"0 sec"], [.1,"less than 1 second"], [2.134,"about 2 sec"],
    [59.55,"about 59 sec"], [59.999,"about 59 sec"], [60,"1 min 0 sec"], [67.335,"about 1 min 7 sec"], [73.421,"about 1 min 13 sec"],
    [285.875,"about 4 min 46 sec"], [3661,"1 hr 1 min 1 sec"]]) {
    assert.equal(formatDuration(seconds/60),text);
  }
  assert.equal(formatDuration(-1),"an unknown interval");
});
test("bare quantities use only the supplied displayed default and explicit units override it", () => {
  assert.deepEqual(parseQuantity("2.5", "mL"), {amount: 2.5, unit: "mL"});
  assert.deepEqual(parseQuantity("2", "oz"), {amount: 2, unit: "oz"});
  assert.deepEqual(parseQuantity("2 g", "mL"), {amount: 2, unit: "g"});
  assert.throws(() => parseQuantity("2"));
});
test("quantity parser rejects incomplete, nonpositive, ambiguous and nonfinite numbers", () => {
  for (const text of ["", "g", "0 g", "-2 g", "1/0 tsp", "NaN g", "Infinity g", "1e309 g",
    "1e", "2.", "2. mL", "2.e2 g", "1,000 g", "2,5 mL", "3 g 4 mL", "2 + 3 g", "9007199254740993 g"]) {
    assert.throws(() => parseQuantity(text, "g"), undefined, text);
  }
});
test("water ingredient shortcuts contain no amounts, guessed strengths or automatic doses", () => {
  for (const name of ["Calcium chloride", "Gypsum", "Epsom salt", "Water", "Baking soda",
    "Non-iodized salt", "Chalk", "Pickling lime", "Lactic acid", "Phosphoric acid", "Campden tablet"]) {
    const preset = waterAdditions.find(item => item.name === name);
    assert.ok(preset, name);
    assert.deepEqual(Object.keys(preset).sort(), ["name", "unit"]);
  }
  assert.equal(waterAdditions.find(item => item.name === "Lactic acid").unit, "mL");
  assert.equal(waterAdditions.find(item => item.name === "Gypsum").unit, "g");
});

const reading = (value, ms, clock = "same-session") => ({
  source_clock: {clock_id: clock, monotonic_ms: ms},
  data: {vessel: "BK", value, unit: "us_gal"},
});
test("flow uses monotonic elapsed time, not the Pi wall clock", () => {
  const first = {...reading(5, 60000), occurred_at: "2026-10-27T18:00:00Z"};
  const second = {...reading(6.5, 120000), occurred_at: "1970-01-01T00:01:00Z"};
  assert.equal(flowEstimate(first, second), 1.5);
});
test("flow refuses a reboot or page reload boundary", () => {
  assert.throws(() => flowEstimate(reading(5, 1000), reading(6, 2000, "new-session")));
});
test("flow refuses different vessels and units", () => {
  assert.throws(() => flowEstimate(reading(5, 1000), {
    ...reading(6, 2000), data: {vessel: "HLT", value: 6, unit: "l"},
  }));
});
test("configured vessel IDs distinguish duplicate names and survive renames", () => {
  const first = reading(5, 60000), second = reading(6, 120000);
  first.data.vessel_id = "one";
  second.data.vessel_id = "one";
  second.data.vessel = "Renamed kettle";
  assert.equal(flowEstimate(first, second), 1);
  second.data.vessel = first.data.vessel;
  second.data.vessel_id = "two";
  assert.throws(() => flowEstimate(first, second));
  delete second.data.vessel_id;
  assert.throws(() => flowEstimate(first, second));
});
test("zero and backwards elapsed intervals are not flow estimates", () => {
  assert.throws(() => flowEstimate(reading(5, 1000), reading(6, 1000)));
  assert.throws(() => flowEstimate(reading(5, 2000), reading(6, 1000)));
});
test("flow refuses invalid capture metadata", () => {
  for (const ms of ["2000", -1, Infinity, Number.MAX_SAFE_INTEGER + 1]) {
    assert.throws(() => flowEstimate(reading(5, 1000), reading(6, ms)));
  }
});
const volume = (id, value, ms, clock = "same-session") => ({
  ...reading(value, ms, clock), entry_id: id, kind: "volume",
});
test("flow trend keeps every interval and ignores incorrect wall-clock dates", () => {
  const entries = [
    {...volume("a", 5, 0), occurred_at: "2026-10-29T20:00:00Z"},
    {...volume("b", 6, 60000), occurred_at: "1970-01-01T00:00:00Z"},
    {...volume("c", 10, 180000), occurred_at: "2026-10-29T20:00:00Z"},
  ];
  const original = structuredClone(entries);
  const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.deepEqual(trend.segments[0].map(point => point.rate), [1, 2]);
  assert.deepEqual(trend.segments[0].map(point => point.minutes), [1, 2]);
  assert.deepEqual(trend.segments[0].map(point => point.entry_ids), [["a", "b"], ["b", "c"]]);
  assert.equal(trend.reading_count, 3);
  assert.deepEqual(trend.warnings, []);
  assert.deepEqual(entries, original);
});
test("flow trend filters vessels, units and temperature bases without joining different IDs", () => {
  const entries = [volume("a", 5, 0), volume("b", 6, 60000), volume("c", 10, 120000)];
  entries[0].data.vessel_id = entries[1].data.vessel_id = "one";
  entries[1].data.vessel = "Renamed";
  entries[2].data.vessel_id = "two";
  entries.push({...volume("liters", 99, 180000), data: {...entries[1].data, unit: "l", value: 99}});
  entries.push({...volume("reference", 99, 240000), data: {...entries[1].data, basis: "reference", value: 99}});
  const trend = flowTrend(entries, {vessel_id: "one", vessel: "Renamed"}, "us_gal");
  assert.equal(trend.reading_count, 2);
  assert.deepEqual(trend.segments.flat().map(point => point.rate), [1]);
});
test("flow trend uses saved timing after acknowledgement and does not lose history after reload", () => {
  const local = [volume("a", 5, 0), volume("b", 6, 60000), volume("c", 7, 120000)];
  const saved = local.map(({source_clock, ...entry}) => ({...entry, timing: {source_clock}}));
  assert.deepEqual(flowTrend(saved, {vessel: "BK"}, "us_gal"), flowTrend(local, {vessel: "BK"}, "us_gal"));
});
test("flow trend leaves separate sessions disconnected", () => {
  const entries = [
    volume("a", 5, 0), volume("b", 6, 60000),
    volume("c", 20, 0, "new-session"), volume("d", 24, 120000, "new-session"),
  ];
  const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.equal(trend.segments.length, 2);
  assert.deepEqual(trend.segments.map(segment => segment[0].rate), [1, 2]);
  assert.ok(trend.segments[1][0].index > trend.segments[0][0].index + 1);
  const bridge = trend.intervals[1];
  assert.deepEqual(bridge.entry_ids, ["b", "c"]);
  assert.equal(bridge.change, 14);
  assert.equal(bridge.minutes, null);
  assert.ok(!Object.hasOwn(bridge, "rate"));
  assert.match(bridge.no_rate_reason, /Elapsed time unknown.*receipt order/);
});
test("plain volume comparisons retain missing timing without bridging rates across another browser", () => {
  const entries = [
    volume("a", 26, 100000), volume("b", 23, 1000, "another-browser"),
    volume("c", 21, 200000), {...volume("d", 20, 250000), source_clock: undefined},
  ];
  const before = structuredClone(entries), trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.deepEqual(trend.intervals.map(p => p.entry_ids), [["a", "b"], ["b", "c"], ["c", "d"]]);
  assert.deepEqual(trend.intervals.map(p => p.change), [-3, -2, -1]);
  assert.ok(trend.intervals.every(p => p.minutes === null && !Object.hasOwn(p, "rate")));
  assert.deepEqual(trend.segments, []);
  assert.deepEqual(entries, before);
});
test("flow trend breaks on missing timing and never divides by a zero interval", () => {
  const entries = [
    volume("a", 5, 0), volume("b", 6, 60000),
    {...volume("missing", 7, 120000), source_clock: undefined},
    volume("c", 8, 180000), volume("d", 9, 180000), volume("e", 10, 240000),
  ];
  const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.equal(trend.segments.length, 2);
  assert.ok(trend.segments.flat().every(point => Number.isFinite(point.rate) && point.minutes > 0));
  assert.ok(trend.warnings.some(warning => warning.includes("elapsed-time information")));
  assert.ok(trend.warnings.some(warning => warning.includes("elapsed interval must be positive")));
});
test("flow trend preserves zero and negative rates and capture order for late receipts", () => {
  const entries = [volume("late", 5, 120000), volume("first", 6, 0), volume("middle", 6, 60000)];
  const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.deepEqual(trend.segments[0].map(point => point.rate), [0, -1]);
  assert.deepEqual(trend.segments[0].map(point => point.entry_ids), [["first", "middle"], ["middle", "late"]]);
});
test("flow trend does not invent an interval from one reading or invalid volumes", () => {
  assert.deepEqual(flowTrend([volume("a", 5, 0)], {vessel: "BK"}, "us_gal").segments, []);
  const trend = flowTrend([volume("a", 5, 0), volume("b", NaN, 60000)], {vessel: "BK"}, "us_gal");
  assert.deepEqual(trend.segments, []);
  assert.ok(trend.warnings.some(warning => warning.includes("Volume")));
});
test("short and cross-stage volume checks retain actual change without an apparent runoff rate", () => {
  for (const [milliseconds, stages] of [[2134, ["post_boil", "transfer"]], [2134, ["boil", "boil"]], [120000, ["pre_boil", "post_boil"]]]) {
    const entries = [volume("first", 21.125, 0), volume("last", 20.5, milliseconds)];
    entries.forEach((entry, i) => { entry.data.measurement_stage = stages[i]; });
    const original = structuredClone(entries);
    const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
    assert.deepEqual(trend.segments, []);
    assert.equal(trend.intervals[0].change, -.625);
    assert.equal(trend.intervals[0].minutes, milliseconds / 60000);
    assert.ok(!Object.hasOwn(trend.intervals[0], "rate"));
    assert.deepEqual(entries, original);
  }
});
test("a skipped stage interval breaks the line and does not hide subsequent real intervals", () => {
  const entries = [volume("a", 5, 0), volume("b", 6, 60000), volume("c", 4, 120000), volume("d", 3, 180000)];
  entries.forEach((entry, i) => { entry.data.measurement_stage = i < 2 ? "pre_boil" : "boil"; });
  const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.deepEqual(trend.segments.map(s => s.map(p => p.rate)), [[1], [-1]]);
  assert.equal(trend.intervals.length, 3);
});
test("the sparge water is never taken for the HLT's total in its volume changes", () => {
  const entries = [volume("fill", 15, 0), volume("sparge", 5.4, 60000), volume("left", 4.6, 120000)];
  entries[0].data.measurement_stage = "strike_water";
  entries[1].data = {...entries[1].data, measurement_stage: "sparge_water", level_before: 10, level_after: 4.6};
  const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.equal(trend.reading_count, 2);
  assert.deepEqual(trend.intervals.map(point => point.entry_ids), [["fill", "left"]]);
});
test("the sparge water is the level before less the level after, to the most decimals typed", () => {
  for (const [before, after, value, places] of [
    ["10.0", "4.6", 5.4, 1], ["10", "4.6", 5.4, 1], ["10.25", "4.6", 5.65, 2], ["10.04", "4.6", 5.44, 2],
    ["0.3", "0.1", .2, 1], ["12", "4", 8, 0], [" 9.50 ", "4.6", 4.9, 2], ["1e1", "4", 6, 0], ["5", "0", 5, 0],
  ]) assert.deepEqual(spargeWater(before, after), {value, places}, `${before} − ${after}`);
  for (const [before, after] of [["", "4.6"], ["10", ""], [undefined, "4"], ["4.6", "4.6"], ["4", "10"], ["-1", "-2"],
    ["10", "-1"], ["ten", "4"], ["Infinity", "4"]]) {
    assert.equal(spargeWater(before, after), null, `${before} − ${after}`);
  }
  assert.deepEqual(["10.25", "10", "1e1", "1.5e-2", 4.6].map(decimalPlaces), [2, 0, 0, 3, 1]);
});
test("short-interval warnings identify their readings beside a later valid rate", () => {
  const entries = [volume("a", 20, 0), volume("b", 19, 1000), volume("c", 18, 66000)];
  const original = structuredClone(entries);
  const trend = flowTrend(entries, {vessel: "BK"}, "us_gal");
  assert.equal(trend.segments.flat().length, 1);
  assert.equal(trend.segments[0][0].rate, -1 / (65 / 60));
  assert.match(trend.warnings[0], /^Interval 1 \(20 to 19 US gal\):/);
  assert.match(trend.warnings[0], /no per-minute rate is shown for this interval/);
  assert.ok(!Object.hasOwn(trend.intervals[0], "rate"));
  assert.deepEqual(entries, original);
});
test("sample-temperature warnings catch F/C slips without converting or rejecting actual samples", () => {
  for (const [temperature, unit] of [[23, "f"], [64, "c"], [9.9, "c"], [96, "f"]]) {
    assert.match(sampleTemperatureWarning(temperature, unit), new RegExp(`${temperature} ${unit.toUpperCase()}`));
  }
  for (const [temperature, unit] of [[20, "c"], [72, "f"], [10, "c"], [35, "c"], [95, "f"]]) {
    assert.equal(sampleTemperatureWarning(temperature, unit), "");
  }
  assert.throws(() => sampleTemperatureWarning(-274, "c"));
  assert.throws(() => sampleTemperatureWarning(20, "kelvin"));
});
test("dilution matches the server calculation and never records an addition", () => {
  assert.ok(Math.abs(dilutionWater(5, 1.060, 1.050, "us_gal") - 1) < 1e-12);
  assert.equal(dilutionWater(20, 1.050, 1.050, "l"), 0);
});
test("impossible and nonfinite dilution inputs are rejected", () => {
  for (const args of [
    [0, 1.060, 1.050, "l"], [5, 1.060, 1, "l"],
    [5, 1.050, 1.060, "l"], [5, NaN, 1.050, "l"], [5, 1.060, NaN, "l"],
    [Infinity, 1.060, 1.050, "l"], [5, 1.060, 1.050, "gal"],
  ]) assert.throws(() => dilutionWater(...args));
});
test("Brix conversion keeps unknown temperature and wort factor explicitly uncorrected", () => {
  const raw = {value: 12}, estimate = refractometerEstimate(raw);
  assert.ok(Math.abs(estimate.estimated_sg - 1.0483782421572725) < 1e-12);
  assert.equal(estimate.wort_correction_factor, null);
  assert.equal(estimate.suitable_for_advice, false);
  assert.equal(estimate.warnings.length, 2);
  assert.deepEqual(raw, {value: 12});
});
test("Brix conversion agrees with Python and divides by the stated wort factor", () => {
  const estimate = refractometerEstimate({
    value: 12, wort_correction_factor: 1.04,
    temperature_compensation: "yes", atc_range_confirmed: true,
  });
  assert.ok(Math.abs(estimate.estimated_sg - 1.046441535179445) < 1e-12);
  assert.equal(estimate.suitable_for_advice, true);
});
test("a saved OG is set against the planned OG in the report's words", () => {
  const sg = value => ({value, scale: "sg", instrument: "hydrometer"});
  const brix = value => ({value, scale: "brix", instrument: "refractometer"});
  assert.equal(ogAgainstPlan(sg(1.053), 1.049), "4 points over the planned 1.049");
  assert.equal(ogAgainstPlan(sg(1.048), 1.049), "1 point under the planned 1.049");
  assert.equal(ogAgainstPlan(sg(1.049), 1.049), "the same as the planned 1.049");
  // Worked out from Brix, as the report works it out (the same SG as calculations.py gives), so it's rough
  assert.equal(readingSg(brix(12.4)).sg, 1.0500618564954323);
  assert.equal(readingSg(brix(15.3)).sg, 1.0624125831866809);
  assert.equal(ogAgainstPlan(brix(12.4), 1.049), "≈1.050 SG, about 1 point over the planned 1.049");
  assert.equal(ogAgainstPlan(brix(15.3), 1.022), "≈1.062 SG, about 40 points over the planned 1.022");
  for (const data of [{value: 12.5, scale: "plato"}, {value: 15.3, scale: "brix", instrument: "hydrometer"}]) {
    assert.equal(readingSg(data), undefined);
    assert.equal(ogAgainstPlan(data, 1.049), "", "°P and Brix from a hydrometer are shown as read");
  }
  assert.equal(ogAgainstPlan(sg(1.053), undefined), "", "no comparison without a planned OG");
});
test("an exact half rounds to even, as the report's Python does", () => {
  assert.deepEqual([62.5, 63.5, 64.5, -2.5, 4.4999, 4.5001].map(roundHalfEven), [62, 64, 64, -2, 4, 5]);
  // As Python's "{:.3f}" prints them: 1.0625 and 1.1875 are exact halves; 1.0635 is stored a little under one
  assert.deepEqual([1.0625, 1.1875, 1.0635, 1.0505, 1.049, 1.05].map(fixed3),
    ["1.062", "1.188", "1.063", "1.050", "1.049", "1.050"]);
  assert.equal(ogAgainstPlan({value: 1.0625, scale: "sg"}, 1.000), "62 points over the planned 1.000");
  assert.equal(ogAgainstPlan({value: 1.0635, scale: "sg"}, 1.000), "63 points over the planned 1.000");
});
test("refractometer temperature checks do not invent a hot-sample correction", () => {
  const data = {value: 12, wort_correction_factor: 1.04, temperature_compensation: "no",
    temperature: 68, calibration_temperature: 68, temperature_unit: "f"};
  const cold = refractometerEstimate(data), hot = refractometerEstimate({...data, temperature: 140});
  assert.equal(cold.suitable_for_advice, true);
  assert.equal(hot.suitable_for_advice, false);
  assert.equal(hot.temperature_status, "needs_instrument_correction");
  assert.equal(cold.estimated_sg, hot.estimated_sg);
  assert.equal(refractometerEstimate({...data, temperature: 20,
    calibration_temperature: 20, temperature_unit: "c"}).estimated_sg, cold.estimated_sg);
});
test("Brix conversion refuses invalid and extrapolated inputs", () => {
  for (const data of [{value: NaN}, {value: 41}, {value: -1}, {value: 12, wort_correction_factor: 0},
    {value: 12, wort_correction_factor: 0.1}, {value: 12, wort_correction_factor: Infinity},
    {value: 12, temperature: -274, temperature_unit: "c"}, {value: 12, atc_range_confirmed: "yes"}]) {
    assert.throws(() => refractometerEstimate(data));
  }
});
