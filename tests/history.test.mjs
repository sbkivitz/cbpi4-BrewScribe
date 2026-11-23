import assert from "node:assert/strict";
import test from "node:test";
import {
  beerSmithIntro, brewCounts, brewTime, countingChange, leaveOutEffect, newestFirst, statusText,
} from "../cbpi4_BrewScribe/web/history.js";

const UTC = {timeZone: "UTC"};
const brew = (day_id, name, started_at, status = "counted", extra = {}) =>
  ({day_id, name, started_at, status, simulator: status === "simulator", reason: "", ...extra});

// Newest first, the way GET api/history lists them: two simulator brews, five counted, one left out, one older.
const brews = [
  brew("sim", "MySuperBrewDay", "2027-01-09T17:00:00Z", "simulator"),
  brew("citra", "Citra Pale Ale", "2027-01-02T17:00:00Z"),
  brew("okt", "Oktoberfest", "2026-12-26T17:00:00Z"),
  brew("brown", "Brown Ale", "2026-12-19T17:00:00Z"),
  brew("rye", "Rye IPA", "2026-12-12T17:00:00Z", "left_out", {reason: "stuck sparge"}),
  brew("kolsch", "Kölsch", "2026-12-05T17:00:00Z"),
  brew("red", "Irish Red", "2026-11-28T17:00:00Z"),
  brew("blonde", "Summer Blonde", "2026-11-21T17:00:00Z", "older"),
];
const counted = ["citra", "okt", "brown", "kolsch", "red"];
const history = (list = brews, ids = counted) => ({window: 5, brews: list, beersmith: {counted: ids, lines: []}});

test("start times read in the device's time zone and locale, and a missing one says so", () => {
  const twelve = {locale: "en-US", clockFormat: "12-hour"};
  assert.equal(brewTime("2026-11-13T22:07:09Z", {timeZone: "UTC", ...twelve}), "Nov 13, 2026, 10:07 PM");
  assert.equal(brewTime("2026-11-13T22:07:09Z", {timeZone: "America/Los_Angeles", ...twelve}),
    "Nov 13, 2026, 2:07 PM");
  for (const missing of [undefined, "", "not a time"]) {
    assert.equal(brewTime(missing), "Recorded start time unavailable");
  }
});

test("a start time's clock follows CraftBeerPi's clock setting, and its date keeps the locale's form", () => {
  const start = "2026-11-13T15:07:09Z";
  for (const [clockFormat, morning, afternoon] of [["12-hour", "7:07 AM", "3:07 PM"], ["24-hour", "07:07", "15:07"],
    [undefined, "07:07", "15:07"]]) {
    assert.equal(brewTime(start, {timeZone: "America/Los_Angeles", locale: "en-US", clockFormat}),
      `Nov 13, 2026, ${morning}`);
    assert.equal(brewTime(start, {timeZone: "UTC", locale: "en-GB", clockFormat}), `13 Nov 2026, ${afternoon}`);
  }
});

test("brews list newest first and a brew with no start time goes last", () => {
  const order = newestFirst([brew("a", "A", "2026-01-01T00:00:00Z"), brew("b", "B", undefined),
    brew("c", "C", "2026-06-01T00:00:00Z")]).map(item => item.day_id);
  assert.deepEqual(order, ["c", "a", "b"]);
});

test("the count of brews names simulator brews apart from real ones", () => {
  assert.equal(brewCounts(brews), "7 real brews and 1 on a simulator.");
  assert.equal(brewCounts([brews[1]]), "1 real brew.");
  assert.equal(brewCounts([brews[0], brews[0]]), "2 brews on a simulator, and no real brews yet.");
});

test("For BeerSmith names the brews its figures come from, with the year only when they span two", () => {
  assert.equal(beerSmithIntro(history(), UTC), "Type the first two into your BeerSmith equipment profile. Each is "
    + "the average of your 5 latest real brews that aren't left out: Citra Pale Ale, Oktoberfest, Brown Ale, Kölsch "
    + "and Irish Red (Nov 28, 2026 to Jan 2, 2027). They're marked Yes below.");
  assert.equal(beerSmithIntro(history(brews, ["citra", "okt"]), UTC), "Type the first two into your BeerSmith "
    + "equipment profile. Each is the average of your 2 real brews that aren't left out: Citra Pale Ale and "
    + "Oktoberfest (Dec 26, 2026 to Jan 2, 2027). They're marked Yes below.");
  assert.equal(beerSmithIntro(history(brews, ["okt"]), UTC), "Type the first two into your BeerSmith equipment "
    + "profile. Each comes from your one real brew that isn't left out: Oktoberfest (Dec 26). It's marked Yes below.");
  assert.equal(beerSmithIntro({...history(), beersmith: null}), "Working out…");
});

test("with nothing counted, For BeerSmith says whether brews are left out or there are only simulator brews", () => {
  assert.match(beerSmithIntro(history([brews[0]], [])), /^No real brews yet, so there's nothing for BeerSmith\. /);
  assert.equal(beerSmithIntro(history([brews[0], brews[4]], [])), "Every real brew is left out, so there's nothing "
    + "for BeerSmith. Count one again to use its figures.");
});

test("each brew's last column says whether it counts, and why not", () => {
  assert.deepEqual(brews.map(item => statusText(item, 5)), [
    "No: simulator", "Yes", "Yes", "Yes", "No: left out, stuck sparge", "Yes", "Yes", "No: older than the 5 counted"]);
  assert.equal(statusText({status: "left_out", reason: ""}, 5), "No: left out");
  assert.equal(statusText({status: "pending"}, 5), "Working out…");
});

test("the Leave out form says which brew takes the place, or how many are left", () => {
  assert.equal(leaveOutEffect(history(), "okt", UTC),
    "Summer Blonde (Nov 21) then joins the 5 counted. Count it again sets it back.");
  const noOlder = brews.filter(item => item.status !== "older");
  assert.equal(leaveOutEffect(history(noOlder), "okt"),
    "The figures then come from 4 brews. Count it again sets it back.");
  assert.equal(leaveOutEffect(history([brews[1]], ["citra"]), "citra"),
    "Then no brew is counted. Count it again sets it back.");
});

test("the status line says what leaving out or counting again changed", () => {
  const before = history();
  const withStatus = changes => brews.map(item => ({...item, ...(changes[item.day_id] || {})}));
  const leftOut = history(withStatus({okt: {status: "left_out"}, blonde: {status: "counted"}}));
  assert.equal(countingChange(before, leftOut, "okt", "leave_out"),
    "Oktoberfest is left out of the BeerSmith figures. Summer Blonde now counts.");
  assert.equal(countingChange(leftOut, before, "okt", "count_again"),
    "Oktoberfest counts in the BeerSmith figures again. Summer Blonde no longer counts.");
  const older = history(withStatus({rye: {status: "older"}}));
  assert.equal(countingChange(before, older, "rye", "count_again"),
    "Rye IPA is no longer left out. It's older than the 5 counted, so the figures don't change.");
  const simulator = history(withStatus({sim: {status: "simulator"}}));
  assert.equal(countingChange(before, simulator, "sim", "count_again"),
    "MySuperBrewDay is no longer left out. Simulator brews aren't counted.");
  const lastOne = history(withStatus({citra: {status: "left_out"}}), counted.slice(1));
  assert.equal(countingChange(before, lastOne, "citra", "leave_out"), "Citra Pale Ale is left out of the BeerSmith "
    + "figures.");
});
