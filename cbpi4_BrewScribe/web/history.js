// Past brews' words that depend on this device: start times in its time zone, and what changes when a brew is left
// out of the BeerSmith figures or counted again. The figures, which brews count and the For BeerSmith notes come
// worked out from BrewScribe's server (GET api/history). Each function takes an optional time zone, and the start
// time an optional locale and CraftBeerPi's clock setting, so they read the same everywhere they're tested.

import {stampText} from "./math.js";

const COUNTED = "counted";

export function startTime(startedAt) {
  const time = typeof startedAt === "string" ? Date.parse(startedAt) : NaN;
  return Number.isFinite(time) ? time : undefined;
}

// A start time with its date, in this device's locale and time zone, and its time to the minute as CraftBeerPi's clock
// setting writes it: "Nov 13, 2026, 2:07 PM", or "Nov 13, 2026, 14:07" in 24-hour form.
export function brewTime(startedAt, {timeZone, locale, clockFormat} = {}) {
  const time = startTime(startedAt);
  return time === undefined ? "Recorded start time unavailable"
    : stampText(time, clockFormat, {year: "numeric", month: "short", day: "numeric", hour: "numeric",
      minute: "2-digit", ...(timeZone ? {timeZone} : {})}, locale);
}

// "Jul 11" inside a sentence, with the year when asked for it.
export function shortDate(startedAt, {timeZone, withYear = false} = {}) {
  const time = startTime(startedAt);
  return time === undefined ? "" : new Intl.DateTimeFormat("en-US", {month: "short", day: "numeric",
    ...(withYear ? {year: "numeric"} : {}), ...(timeZone ? {timeZone} : {})}).format(time);
}

function year(startedAt, timeZone) {
  const time = startTime(startedAt);
  return time === undefined ? "" : new Intl.DateTimeFormat("en-US", {year: "numeric", ...(timeZone ? {timeZone} : {})})
    .format(time);
}

export function joinNames(names) {
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

export function countWords(count, singular, plural = `${singular}s`) {
  return `${count} ${count === 1 ? singular : plural}`;
}

// Newest first by recorded start; a brew with no start time goes last.
export function newestFirst(brews) {
  return [...brews].sort((a, b) => (startTime(b.started_at) ?? -Infinity) - (startTime(a.started_at) ?? -Infinity));
}

// "7 real brews and 2 on a simulator."
export function brewCounts(brews) {
  const simulators = brews.filter(brew => brew.simulator === true).length;
  const real = brews.length - simulators;
  if (!simulators) return `${countWords(real, "real brew")}.`;
  if (!real) return `${countWords(simulators, "brew")} on a simulator, and no real brews yet.`;
  return `${countWords(real, "real brew")} and ${simulators} on a simulator.`;
}

// The line under For BeerSmith: which brews the figures come from, or why there are none.
export function beerSmithIntro(history, {timeZone} = {}) {
  if (!history.beersmith) return "Working out…";
  const byId = new Map(history.brews.map(brew => [brew.day_id, brew]));
  const counted = history.beersmith.counted.map(id => byId.get(id)).filter(Boolean);
  if (!counted.length) {
    return history.brews.some(brew => brew.status === "left_out" && brew.simulator !== true)
      ? "Every real brew is left out, so there's nothing for BeerSmith. Count one again to use its figures."
      : "No real brews yet, so there's nothing for BeerSmith. Simulator brews aren't counted: CraftBeerPi's clock runs fast on a simulator.";
  }
  const newest = counted[0].started_at, oldest = counted.at(-1).started_at;
  const withYear = year(newest, timeZone) !== year(oldest, timeZone);
  const [first, last] = [oldest, newest].map(start => shortDate(start, {timeZone, withYear}));
  const range = first === last ? last : `${first} to ${last}`;
  const names = `${joinNames(counted.map(brew => brew.name))}${range ? ` (${range})` : ""}`;
  if (counted.length === 1) {
    return `Type the first two into your BeerSmith equipment profile. Each comes from your one real brew that isn't left out: ${names}. It's marked Yes below.`;
  }
  const which = counted.length >= history.window
    ? `${history.window} latest real brews` : `${counted.length} real brews`;
  return `Type the first two into your BeerSmith equipment profile. Each is the average of your ${which} that aren't left out: ${names}. They're marked Yes below.`;
}

// What the last column says about a brew.
export function statusText(brew, window) {
  return {
    counted: "Yes",
    left_out: brew.reason ? `No: left out, ${brew.reason}` : "No: left out",
    simulator: "No: simulator",
    older: `No: older than the ${window} counted`,
    pending: "Working out…",
  }[brew.status] || "";
}

// The line in the Leave out… form: what leaving this brew out does to the figures.
export function leaveOutEffect(history, dayId, {timeZone} = {}) {
  const next = history.brews.find(brew => brew.status === "older");
  if (next) {
    return `${next.name} (${shortDate(next.started_at, {timeZone})}) then joins the ${history.window} counted. Count it again sets it back.`;
  }
  const remaining = history.brews.filter(brew => brew.status === COUNTED && brew.day_id !== dayId).length;
  return remaining
    ? `The figures then come from ${countWords(remaining, "brew")}. Count it again sets it back.`
    : "Then no brew is counted. Count it again sets it back.";
}

// Said in the status line once a brew is left out or counted again, from the lists before and after.
export function countingChange(before, after, dayId, action) {
  const was = new Set((before?.brews || []).filter(brew => brew.status === COUNTED).map(brew => brew.day_id));
  const now = new Set(after.brews.filter(brew => brew.status === COUNTED).map(brew => brew.day_id));
  const names = new Map([...(before?.brews || []), ...after.brews].map(brew => [brew.day_id, brew.name]));
  const brew = after.brews.find(item => item.day_id === dayId);
  const name = names.get(dayId) || "The brew";
  const moved = (from, to) => [...from].filter(id => id !== dayId && !to.has(id)).map(id => names.get(id));
  const verb = (moving, singular, plural) => moving.length === 1 ? singular : plural;
  if (action === "leave_out") {
    const joined = moved(now, was);
    return `${name} is left out of the BeerSmith figures.${joined.length
      ? ` ${joinNames(joined)} now ${verb(joined, "counts", "count")}.` : ""}`;
  }
  if (brew?.status === COUNTED) {
    const dropped = moved(was, now);
    return `${name} counts in the BeerSmith figures again.${dropped.length
      ? ` ${joinNames(dropped)} no longer ${verb(dropped, "counts", "count")}.` : ""}`;
  }
  if (brew?.status === "older") {
    return `${name} is no longer left out. It's older than the ${after.window} counted, so the figures don't change.`;
  }
  if (brew?.status === "simulator") return `${name} is no longer left out. Simulator brews aren't counted.`;
  return `${name} is no longer left out.`;
}
