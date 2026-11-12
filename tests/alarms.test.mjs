import assert from "node:assert/strict";
import test from "node:test";
import {
  alarmQueue, alarmSocketURL, alarmUpdate, alarmsDisconnected, brewDayURL, craftBeerPiRoot, dismissNotice, emptyAlarms,
  reminderTarget, stageLink,
} from "../cbpi4_BrewScribe/web/alarms.js";

const stages = ["strike_water", "mash_start", "mash_end", "boil"];
const prompt = (id, title, message = "") => ({topic: "notifiaction", id, type: "info", title, message, action: [{id: "a", label: "OK"}]});
const feed = (...messages) => messages.reduce(alarmUpdate, emptyAlarms());

test("stage links open a known stage, can put the cursor in a reading, and leave the page's own # links alone", () => {
  assert.deepEqual(stageLink("#stage=mash_end&focus=ph", stages), {stage: "mash_end", known: true, focus: "ph"});
  assert.deepEqual(stageLink("#stage=mash_end&focus=gravity_slider", stages), {stage: "mash_end", known: true, focus: ""});
  assert.deepEqual(stageLink("#stage=whirlpool", stages), {stage: "whirlpool", known: false, focus: ""});
  assert.deepEqual(stageLink("#stage=", stages), {stage: "", known: false, focus: ""});
  assert.deepEqual(stageLink("#now", stages), {now: true});
  for (const own of ["", "#", "#ph", "#composer", "#history-heading", "#nowhere", "#mystage=boil"]) {
    assert.equal(stageLink(own, stages), null, own);
  }
});

test("Brew Day and /ws are found from the server's hints, and BrewScribe on its own has neither", () => {
  const base = "http://pi.local:8000/brewscribe/", root = craftBeerPiRoot("../", base);
  // Brew Day's own page (CraftBeerPi's index_url), so an open Brew Day tab is switched to rather than reloaded.
  assert.equal(brewDayURL(root, "../cbpi_ui/static/index.html", base), "http://pi.local:8000/cbpi_ui/static/index.html#/");
  for (const unknown of ["", " ", "{{brew_day_page}}", undefined]) {
    assert.equal(brewDayURL(root, unknown, base), "http://pi.local:8000/#/", String(unknown));
  }
  assert.equal(alarmSocketURL(root), "ws://pi.local:8000/ws");
  assert.equal(alarmSocketURL(craftBeerPiRoot("../", "https://pi.local/brewscribe/")), "wss://pi.local/ws");
  const demo = "http://127.0.0.1:8100/";
  assert.equal(brewDayURL(craftBeerPiRoot("/demo-craftbeerpi/", demo), "/demo-craftbeerpi/", demo), "http://127.0.0.1:8100/demo-craftbeerpi/#/");
  for (const alone of ["", "  ", "{{craftbeerpi_root}}", undefined]) {
    assert.equal(craftBeerPiRoot(alone, demo), null, String(alone));
  }
});

test("a prompt stays until CraftBeerPi retires it or no longer lists it as waiting", () => {
  let state = feed({topic: "connection/success"}, prompt("p1", "Hop Alert", "Please add Hop 1"), prompt("p1", "Hop Alert"),
    prompt("p2", "BrewScribe: Check mash pH before mash-out"), prompt("p3", "Check mash pH"));
  assert.equal(state.connected, true);
  assert.deepEqual(alarmQueue(state).map(item => item.id), ["p1", "p2", "p3"]);
  assert.equal(alarmUpdate(state, {topic: "sensorupdate", data: []}), state);
  state = alarmUpdate(state, {topic: "notification_retired", id: "p1", reason: "answered"});
  assert.deepEqual(alarmQueue(state).map(item => item.id), ["p2", "p3"]);
  state = alarmUpdate(state, {topic: "notification_waiting", data: ["p3", "unknown"]});
  assert.deepEqual(alarmQueue(state).map(item => item.id), ["p3"]);
  state = alarmsDisconnected(state);
  assert.equal(state.connected, false);
  assert.deepEqual(alarmQueue(state).map(item => item.id), ["p3"], "kept until a reconnect says otherwise");
});

test("errors and warnings come first, are not repeated, and stay until dismissed; plain information is ignored", () => {
  const warning = {topic: "notifiaction", id: "w1", type: "warning", title: "WARNING", message: "Sensor slow", action: []};
  let state = feed(prompt("p1", "Hop Alert"), warning, {...warning, id: "w2"},
    {topic: "notifiaction", id: "e1", type: "error", title: "ERROR", message: "Actor still on", action: []},
    {topic: "notifiaction", id: "i1", type: "info", title: "Step", message: "Mash started", action: []},
    {topic: "notifiaction", id: "s1", type: "success", title: "Saved", message: "", action: []});
  assert.deepEqual(alarmQueue(state).map(item => item.tone), ["error", "warning", "prompt"]);
  const error = alarmQueue(state)[0];
  state = dismissNotice(state, error.key);
  assert.deepEqual(alarmQueue(state).map(item => item.tone), ["warning", "prompt"]);
  assert.equal(dismissNotice(state, error.key), state);
});

test("reminders that ask for a BrewScribe reading know their stage; other prompts don't", () => {
  assert.deepEqual(reminderTarget("Check mash pH"), {stage: "mash_start", focus: "ph"});
  assert.deepEqual(reminderTarget("BrewScribe: Check mash pH before mash-out"), {stage: "mash_end", focus: "ph"});
  assert.deepEqual(reminderTarget("BrewScribe: Record before-boil readings"), {stage: "pre_boil"});
  assert.equal(reminderTarget("Hop Alert"), null);
  assert.equal(reminderTarget("toString"), null);
  const [item] = alarmQueue(feed(prompt("p9", "BrewScribe: Check first runnings")));
  assert.deepEqual(item.target, {stage: "first_runnings"});
});
