import assert from "node:assert/strict";
import test from "node:test";
import {
  LINK_FOCUS, REMINDER_TARGETS, alarmQueue, alarmSocketURL, alarmUpdate, alarmsDisconnected, brewDayURL, canonicalUuid,
  craftBeerPiRoot, dismissNotice, emptyAlarms, hopTarget, reminderRecorded, reminderStillNeeded, reminderTarget, shout,
  stageLink,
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
  for (const own of ["", "#", "#ph", "#composer", "#history-heading", "#nowhere", "#mystage=boil", "#pastry", "#brewery"]) {
    assert.equal(stageLink(own, stages), null, own);
  }
});

test("#past opens Past brews, and #brew= one brew by its ID in any spelling, written as the server writes it", () => {
  const id = "9f2c41d0-1b2c-4d3e-8f40-5a6b7c8d9e0f";
  assert.deepEqual(stageLink("#past", stages), {past: true});
  for (const spelling of [id, id.toUpperCase(), id.replaceAll("-", ""), `{${id}}`, `urn:uuid:${id}`,
    `URN:UUID:${id.toUpperCase()}`, `%7B${id}%7D`, ` ${id} `]) {
    assert.deepEqual(stageLink(`#brew=${spelling}`, stages), {brew: id}, spelling);
  }
  assert.deepEqual(stageLink(`#brew=${id}&focus=ph`, stages), {brew: id});
  for (const malformed of ["", "today", id.slice(0, -1), `${id}0`, id.replace("9", "g"), `${id}-extra`, "{}"]) {
    assert.deepEqual(stageLink(`#brew=${malformed}`, stages), {brew: ""}, malformed);
  }
  assert.equal(canonicalUuid(null), "");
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
  const demo = "http://127.0.0.1:8000/";
  assert.equal(brewDayURL(craftBeerPiRoot("/demo-craftbeerpi/", demo), "/demo-craftbeerpi/", demo), "http://127.0.0.1:8000/demo-craftbeerpi/#/");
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
  state = alarmsDisconnected(state, 1700000000000);
  assert.equal(state.connected, false);
  assert.equal(state.lostAt, 1700000000000, "the line can say since when it can't see Brew Day");
  assert.equal(alarmsDisconnected(state, 1700000099999), state, "a second drop keeps the first time");
  assert.deepEqual(alarmQueue(state).map(item => item.id), ["p3"], "kept until a reconnect says otherwise");
  assert.equal(alarmUpdate(state, {topic: "connection/success"}).lostAt, null);
});

test("errors come first; errors and warnings are not repeated, and stay until dismissed; plain information is ignored", () => {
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

test("a warning OK'd in Brew Day goes from BrewScribe too, copies and all, even for a tab that was asleep", () => {
  const warning = (id, message = "Mash Temp has not reported.") =>
    ({topic: "notifiaction", id, type: "warning", title: "Sensor", message, action: []});
  const error = {topic: "notifiaction", id: "e1", type: "error", title: "ERROR", message: "Actor still on", action: []};
  const lines = state => alarmQueue(state).map(item => item.message);
  let state = feed(prompt("p1", "Hop Alert"), warning("w1"), warning("w2"), warning("w9", "HLT Temp has not reported."), error);
  assert.deepEqual(lines(state), ["Actor still on", "Mash Temp has not reported.", "HLT Temp has not reported.", ""]);
  // Brew Day's OK on w1: CraftBeerPi retires it and its copy, one message each, reason "seen".
  state = alarmUpdate(state, {topic: "notification_retired", id: "w1", reason: "seen"});
  assert.deepEqual(lines(state), ["Actor still on", "Mash Temp has not reported.", "HLT Temp has not reported.", ""],
    "its copy w2 is still showing until CraftBeerPi retires it too");
  state = alarmUpdate(state, {topic: "notification_retired", id: "w2", reason: "seen"});
  assert.deepEqual(lines(state), ["Actor still on", "HLT Temp has not reported.", ""]);
  assert.equal(alarmUpdate(state, {topic: "notification_retired", id: "unknown", reason: "seen"}), state);
  // The same words again after the OK are a new warning, shown again; an OK of an older copy doesn't take it down.
  state = alarmUpdate(state, warning("w3"));
  assert.deepEqual(lines(state), ["Actor still on", "HLT Temp has not reported.", "Mash Temp has not reported.", ""]);
  assert.equal(alarmUpdate(state, {topic: "notification_seen", data: ["w1", "w2"]}), state);
  // A tab asleep when the OK came: on reconnecting, CraftBeerPi lists every one seen since it started.
  state = alarmUpdate(state, {topic: "notification_seen", data: ["w1", "w2", "w9", "e1", "w3"]});
  assert.deepEqual(lines(state), [""], "only the hop alert, a question, is left: its buttons answer it");
  assert.equal(alarmUpdate(state, {topic: "notification_seen", data: []}), state);
  assert.equal(alarmUpdate(state, {topic: "notification_seen"}), state);
  // CraftBeerPi forgets copies more than 100 warnings ago, so an OK retires only the newer ones: the line still goes.
  state = feed(warning("m1"), warning("m2"), warning("m3"));
  assert.deepEqual(lines(state), ["Mash Temp has not reported."]);
  state = alarmUpdate(state, {topic: "notification_retired", id: "m2", reason: "seen"});
  assert.deepEqual(lines(state), ["Mash Temp has not reported."], "until m3, the newest copy, is retired too");
  assert.deepEqual(lines(alarmUpdate(state, {topic: "notification_retired", id: "m3", reason: "seen"})), []);
  assert.deepEqual(lines(alarmUpdate(state, {topic: "notification_seen", data: ["m2", "m3"]})), []);
});

// The recipe's steps as CraftBeerPi sends them on /ws, with each status in turn.
const steps = (...statuses) => ["Mash Out", "Batch Sparge", "Boil Step"].map((name, index) => ({name, status: statuses[index]}));
const ask = (id, title, type, message = "") => ({...prompt(id, title, message), type});

test("the most urgent first, as Brew Day's title bar orders them, and oldest first within each", () => {
  let state = feed({topic: "mash_profile_update", data: {basic: {}, steps: steps("A", "I", "I")}},
    ask("r1", "BrewScribe: Check mash pH before mash-out", "info"), ask("r2", "Check mash pH", "info"),
    {topic: "notifiaction", id: "w1", type: "warning", title: "Brew Steps", message: "Stop the step first.", action: []},
    {topic: "step_update", data: steps("D", "A", "I")},
    ask("r3", "BrewScribe: Check first runnings", "info"), ask("s1", "Batch Sparge", "info", "Start the runoff."),
    ask("h1", "Hop Alert", "warning", "Please add Hop 1"), ask("t1", "Timer 1", "warning", "The 10:00 timer has run out."),
    {topic: "notifiaction", id: "e1", type: "error", title: "ERROR", message: "Sensor has not reported.", action: []});
  assert.deepEqual(alarmQueue(state).map(item => item.key),
    ["error:e1", "prompt:t1", "prompt:s1", "prompt:h1", "warning:w1", "prompt:r1", "prompt:r2", "prompt:r3"]);
  state = alarmUpdate(state, {topic: "step_update", data: steps("D", "D", "I")});
  assert.deepEqual(alarmQueue(state).map(item => item.key).slice(-4), ["prompt:r1", "prompt:r2", "prompt:r3", "prompt:s1"],
    "the sparge's question is no longer what the brew waits on once the sparge is over");
});

test("the current step is the one Brew Day means: running, else stopped or failed, else the next not started", () => {
  const step = (...statuses) => alarmUpdate(emptyAlarms(), {topic: "step_update", data: steps(...statuses)}).step;
  assert.equal(step("D", "A", "I"), "Batch Sparge");
  assert.equal(step("D", "S", "I"), "Batch Sparge");
  assert.equal(step("E", "I", "I"), "Mash Out");
  assert.equal(step("D", "D", "I"), "Boil Step", "the boil held for the brewer");
  assert.equal(step("D", "D", "D"), "");
  const state = feed({topic: "step_update", data: steps("D", "A", "I")});
  assert.equal(alarmUpdate(state, {topic: "step_update", data: steps("D", "A", "I")}), state,
    "a timer's tick on the same step changes nothing, so the page doesn't redraw every second");
  assert.equal(alarmUpdate(state, {topic: "step_update", data: {}}), state);
});

test("the stage links of Sparge water's two reminders put the cursor in the HLT's level before or after the sparge", () => {
  assert.deepEqual(stageLink("#stage=sparge_water&focus=level-before", ["sparge_water"]),
    {stage: "sparge_water", known: true, focus: "level-before"});
  assert.deepEqual(stageLink("#stage=sparge_water&focus=level-after", ["sparge_water"]),
    {stage: "sparge_water", known: true, focus: "level-after"});
  assert.deepEqual(stageLink("#stage=sparge_water&focus=level", ["sparge_water"]),
    {stage: "sparge_water", known: true, focus: ""});
  for (const title of ["BrewScribe: HLT level before the sparge", "BrewScribe: HLT level after the sparge"]) {
    assert.ok(LINK_FOCUS.includes(reminderTarget(title).focus), title);
  }
});

test("Sparge water's two reminders open it at each level, and are recorded once the sparge water is saved", () => {
  const before = reminderTarget("BrewScribe: HLT level before the sparge");
  const after = reminderTarget("BrewScribe: HLT level after the sparge");
  assert.deepEqual(before, {stage: "sparge_water", focus: "level-before", kind: "volume"});
  assert.deepEqual(after, {stage: "sparge_water", focus: "level-after", kind: "volume"});
  const [item] = alarmQueue(feed(prompt("p3", "BrewScribe: HLT level before the sparge")));
  assert.deepEqual(item.target, before);
  const entry = (kind, at, extra = {}) => ({kind, occurred_at: at, data: {measurement_stage: "sparge_water", ...extra}});
  const ph = entry("ph", "2026-11-12T20:10:00Z"), water = entry("volume", "2026-11-12T20:40:00Z", {level_before: 10, level_after: 4.6});
  // A pH of the sparge water isn't the level either asks for; the sparge water answers both.
  assert.equal(reminderRecorded(before, [ph]), null);
  assert.equal(reminderRecorded(after, [ph, water]), water);
  assert.equal(reminderRecorded(before, [ph, water]), water);
  assert.deepEqual(reminderStillNeeded(after, []), [], "it asks for one reading");
});

test("reminders that ask for a BrewScribe reading know their stage; other prompts don't", () => {
  assert.deepEqual(reminderTarget("Check mash pH"), {stage: "mash_start", focus: "ph"});
  assert.deepEqual(reminderTarget("BrewScribe: Check mash pH before mash-out"), {stage: "mash_end", focus: "ph"});
  assert.deepEqual(reminderTarget("BrewScribe: Record before-boil readings"), {stage: "pre_boil"});
  assert.equal(reminderTarget("Hop Alert"), null);
  assert.equal(reminderTarget("toString"), null);
  // Every reminder's stage is one of the page's stage IDs, and a box it names is one a stage link may focus.
  for (const [title, target] of Object.entries(REMINDER_TARGETS)) {
    assert.ok(["mash_start", "mash_end", "strike_water", "sparge_water", "first_runnings", "last_runnings", "pre_boil",
      "post_boil", "transfer"].includes(target.stage), title);
    for (const box of [target.focus, ...(target.needs || [])].filter(Boolean)) assert.ok(LINK_FOCUS.includes(box), `${title}: ${box}`);
  }
  const [item] = alarmQueue(feed(prompt("p9", "BrewScribe: Check first runnings")));
  assert.deepEqual(item.target, {stage: "first_runnings"});
});

test("a hop alert's RECORD knows its recipe slot, from the kind the core sends with it or from an older core's words", () => {
  // A core that sends the slot as kind names only the addition in the words
  assert.deepEqual(hopTarget("Hop Alert", "Please add 1 Whirlfloc Tablet", "hop-3"), {stage: "boil", hop: "Hop_3_text"});
  assert.deepEqual(hopTarget("Hop Alert", "Please add the next hop addition", "hop-2"), {stage: "boil", hop: "Hop_2_text"});
  assert.equal(hopTarget("Hop Alert", "Please add 1 Whirlfloc Tablet"), null);
  assert.equal(hopTarget("Hop Alert", "Please add 1 Whirlfloc Tablet", "condenser_on"), null);
  // An older core put the slot in the words
  assert.deepEqual(hopTarget("Hop Alert", "Please add Hop 2"), {stage: "boil", hop: "Hop_2_text"});
  assert.deepEqual(hopTarget("Hop Alert", "Please add 1 oz Magnum (Bittering) (3)"), {stage: "boil", hop: "Hop_3_text"});
  assert.deepEqual(hopTarget("First Wort Hop Addition!", "Please add hops for first wort"), {stage: "pre_boil", hop: "First_Wort_text"});
  assert.equal(hopTarget("Hop Alert", "Please add the hops"), null);
  assert.equal(hopTarget("Rest timer", "Please add Hop 2"), null);
  const [item] = alarmQueue(feed(prompt("p1", "Hop Alert", "Please add Hop 1")));
  assert.deepEqual(item.target, {stage: "boil", hop: "Hop_1_text"});
  // The kind in CraftBeerPi's message reaches RECORD
  const [sent] = alarmQueue(feed({...prompt("p2", "Hop Alert", "Please add 1 Whirlfloc Tablet"), kind: "hop-3"}));
  assert.deepEqual(sent.target, {stage: "boil", hop: "Hop_3_text"});
});

test("a reminder whose reading this brew already has is shown as recorded, newest first", () => {
  const entry = (kind, stage, at, extra = {}) => ({kind, occurred_at: at, data: {measurement_stage: stage, ...extra}});
  const entries = [entry("ph", "mash_end", "2026-11-12T19:40:00Z"), entry("ph", "mash_end", "2026-11-12T19:52:00Z"),
    entry("volume", "mash_end", "2026-11-12T19:55:00Z"), entry("ph", "mash_start", "2026-11-12T18:00:00Z"),
    entry("addition", "boil", "2026-11-12T21:00:00Z", {recipe_hop_key: "step-7:Hop_1_text"})];
  assert.equal(reminderRecorded({stage: "mash_end", focus: "ph"}, entries), entries[1]);
  assert.equal(reminderRecorded({stage: "mash_end"}, entries), entries[2], "any reading, for a reminder that names none");
  assert.equal(reminderRecorded({stage: "first_runnings"}, entries), null);
  assert.equal(reminderRecorded({stage: "boil", hop: "Hop_1_text"}, entries), entries[4]);
  assert.equal(reminderRecorded({stage: "boil", hop: "Hop_11_text"}, entries), null);
  assert.equal(reminderRecorded(null, entries), null);
});

test("the last reminder asks for the kettle volume and the OG, and is recorded only once both are saved", () => {
  const target = reminderTarget("BrewScribe: Record final volume and OG");
  assert.deepEqual(target, {stage: "transfer", needs: ["volume", "gravity"]});
  assert.deepEqual(reminderTarget("BrewScribe: Review the finished brew"), target, "the same reminder as an older BrewScribe titles it");
  const entry = (kind, at, sequence, extra = {}) => ({kind, occurred_at: at, sequence, data: {measurement_stage: "transfer", ...extra}});
  const volume = entry("volume", "2026-11-12T22:57:00Z", 40);
  const entries = [entry("gravity", "2026-11-12T22:00:00Z", 30, {measurement_stage: "post_boil"}), volume];
  assert.deepEqual(reminderStillNeeded(target, []), ["volume", "gravity"], "volume first: it has to be read before the wort leaves");
  assert.deepEqual(reminderStillNeeded(target, entries), ["gravity"]);
  assert.equal(reminderRecorded(target, entries), null, "a volume alone isn't the reading it asks for");
  // Two gravities saved at the same moment: the one received last is the brew's
  const first = entry("gravity", "2026-11-12T22:59:00Z", 41), second = entry("gravity", "2026-11-12T22:59:00Z", 42);
  const waiting = {...entry("gravity", "2026-11-12T22:59:00Z", undefined), pending: true};
  assert.deepEqual(reminderStillNeeded(target, [...entries, second, first]), []);
  assert.deepEqual(reminderRecorded(target, [...entries, second, first]), [volume, second]);
  assert.deepEqual(reminderRecorded(target, [waiting, ...entries, second, first]), [volume, waiting], "then those waiting to send");
  assert.deepEqual(reminderStillNeeded({stage: "mash_end", focus: "ph"}, []), [], "a reminder that asks for one has no list");
});

test("alarm titles are in capitals, as Brew Day shows them, but pH stays pH", () => {
  assert.equal(shout("BrewScribe: Check mash pH before mash-out"), "BREWSCRIBE: CHECK MASH pH BEFORE MASH-OUT");
  assert.equal(shout("Hop Alert"), "HOP ALERT");
});
