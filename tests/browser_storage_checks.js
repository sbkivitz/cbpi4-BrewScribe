import * as storage from "/storage.js";

const check = (condition, message) => { if (!condition) throw new Error(message); };
const name = `brewscribe-test-${storage.uuid()}`;
const result = document.getElementById("result");
const db = await storage.openDatabase(name);
const other = await storage.openDatabase(name);
try {
  const ids = await Promise.all([storage.sourceId(db), storage.sourceId(other)]);
  check(ids[0] === ids[1], "Concurrent tabs created different source IDs");
  const vessels = [{id: "real-kettle-id", name: "Configured kettle"}];
  await storage.cacheVessels(db, vessels);
  check((await storage.localState(other)).vessels[0].id === vessels[0].id,
    "Configured vessels were not shared with another tab");
  for (const invalid of [null, [{}], [...vessels, ...vessels]]) {
    try {
      await storage.cacheVessels(db, invalid);
      throw new Error("Invalid vessel list was accepted");
    } catch (error) {
      check(error.message.includes("vessel"), `Wrong vessel error: ${error.message}`);
    }
    check((await storage.localState(db)).vessels[0].id === vessels[0].id,
      "An invalid vessel refresh replaced the offline list");
  }
  const starts = [0, 1].map(() => ({
    day_id: storage.uuid(), name: "Atomic start", started_at: new Date().toISOString(),
  }));
  const outcomes = await Promise.allSettled(starts.map((payload, index) =>
    storage.startDay(index ? other : db, payload)));
  check(outcomes.filter(item => item.status === "fulfilled").length === 1,
    "Concurrent starts were not serialized");
  let state = await storage.localState(db);
  const day = state.days[0], start = state.commands[0];
  const beforeRoles = JSON.stringify({commands: state.commands, entries: state.entries, source: ids[0]});
  await Promise.all([
    storage.rememberIngredientShortcut(db, "Phosphoric acid"),
    storage.rememberIngredientShortcut(other, "Epsom salt"),
  ]);
  await storage.rememberIngredientShortcut(other, "Phosphoric acid");
  state = await storage.localState(db);
  check(state.ingredientShortcuts.length === 2 &&
    state.ingredientShortcuts.includes("Phosphoric acid") && state.ingredientShortcuts.includes("Epsom salt"),
    "Concurrent remembered ingredients were overwritten or duplicated");
  for (const invalid of ["Unknown ingredient", "phosphoric acid", {name: "Phosphoric acid"}, null]) {
    try { await storage.rememberIngredientShortcut(db, invalid); throw new Error("Invalid shortcut accepted"); }
    catch (error) { check(error.message.includes("known ingredient shortcut"), "Wrong shortcut validation"); }
  }
  await storage.resetIngredientShortcuts(db);
  check(!(await storage.localState(other)).ingredientShortcuts.length &&
    JSON.stringify({commands: (await storage.localState(db)).commands,
      entries: (await storage.localState(db)).entries, source: await storage.sourceId(db)}) === beforeRoles,
    "Remembering/resetting shortcuts changed entries, pending commands or source identity");
  const roles = {hlt: vessels[0].id, mash: vessels[0].id, boil: vessels[0].id};
  await storage.saveEquipmentRoles(db, roles);
  roles.hlt = "mutated";
  check((await storage.localState(other)).equipmentRoles.hlt === vessels[0].id,
    "Equipment roles were not copied or shared across tabs");
  for (const invalid of [null, [], {unknown: vessels[0].id}, {hlt: "missing"}, {hlt: ""}, {boil: ["wrong"]}]) {
    try { await storage.saveEquipmentRoles(db, invalid); throw new Error("Invalid equipment role accepted"); }
    catch (error) { check(/role|configured vessel/i.test(error.message), "Wrong equipment-role validation"); }
  }
  await storage.cacheVessels(db, []);
  await storage.saveEquipmentRoles(db, {hlt: vessels[0].id});
  check((await storage.localState(db)).equipmentRoles.hlt === vessels[0].id,
    "An unavailable role was silently cleared/rebound while retaining saved setup");
  await storage.cacheVessels(db, vessels);
  state = await storage.localState(db);
  check(JSON.stringify({commands: state.commands, entries: state.entries, source: await storage.sourceId(db)}) === beforeRoles,
    "Equipment setup rewrote entries, source identity or queued commands");
  await Promise.all([
    storage.rememberContext(db, day.day_id, {stage_id: "boil", prompt_id: "prompt-one"}),
    storage.rememberContext(other, "another-log", {stage_id: "strike_water", prompt_id: ""}),
  ]);
  await storage.rememberContext(db, day.day_id, {stage_id: "mash_end", prompt_id: ""});
  await storage.savePreferredTemperatureUnit(db, "c");
  const preferenceQueue = (await storage.localState(db)).commands;
  for (const scale of ["brix", "plato"]) {
    await storage.savePreferredGravity(db, {instrument: "hydrometer", scale});
    check((await storage.localState(other)).preferredGravity.scale === scale,
      `The ${scale} gravity preference was not shared across tabs`);
  }
  await storage.savePreferredVolumeUnit(db, "l");
  await storage.savePreferredGravity(db, {instrument: "hydrometer", scale: "sg"});
  state = await storage.localState(other);
  check(state.selectedContexts[day.day_id].stage_id === "mash_end" &&
    state.selectedContexts[day.day_id].stage_links.boil === "prompt-one" &&
    state.selectedContexts["another-log"].stage_id === "strike_water" &&
    state.preferredTemperatureUnit === "c" && state.preferredVolumeUnit === "l" &&
    state.preferredGravity.instrument === "hydrometer" && state.preferredGravity.scale === "sg" &&
    JSON.stringify(state.commands) === JSON.stringify(preferenceQueue),
    "Per-log contexts/stage links or explicit browser preference overwrote another setting");
  try { await storage.savePreferredTemperatureUnit(db, "kelvin"); throw new Error("Invalid preference accepted"); }
  catch (error) { check(error.message.includes("Fahrenheit"), "Wrong preference validation"); }
  try { await storage.savePreferredVolumeUnit(db, "liters"); throw new Error("Invalid volume preference accepted"); }
  catch (error) { check(error.message.includes("US gallons"), "Wrong volume preference validation"); }
  for (const invalid of [null, {instrument: "hydrometer", scale: "unknown"}, {instrument: "guessed", scale: "sg"}]) {
    try { await storage.savePreferredGravity(db, invalid); throw new Error("Invalid gravity preference accepted"); }
    catch (error) { check(error.message.includes("gravity instrument"), "Wrong gravity preference validation"); }
  }
  check((await storage.localState(db)).preferredGravity.instrument === "hydrometer" &&
    JSON.stringify((await storage.localState(db)).commands) === JSON.stringify(preferenceQueue),
    "Gravity preferences changed queued entries or were overwritten by invalid settings");
  await Promise.all([
    storage.rememberVessel(db, day.day_id, "manual:mash_start", vessels[0].id),
    storage.rememberVessel(other, day.day_id, "manual:mash_end", vessels[0].id),
  ]);
  state = await storage.localState(db);
  check(state.vesselChoices[storage.vesselChoiceKey(day.day_id, "manual:mash_start")] === vessels[0].id &&
    state.vesselChoices[storage.vesselChoiceKey(day.day_id, "manual:mash_end")] === vessels[0].id,
    "Concurrent context-specific vessel choices overwrote each other");
  try {
    await storage.rememberVessel(db, day.day_id, "manual:mash_start", "removed-id");
    throw new Error("An unconfigured vessel choice was accepted");
  } catch (error) {
    check(error.message.includes("configured vessels"), "Wrong unconfigured vessel choice failure");
  }
  const setup = {wort_correction_factor: 1.04, temperature_compensation: "yes",
    calibration_temperature: 20, calibration_temperature_unit: "c", atc_range_confirmed: true};
  await storage.saveInstrumentSetup(db, setup);
  setup.wort_correction_factor = 1.08;
  state = await storage.localState(other);
  check(state.instrumentSetup.wort_correction_factor === 1.04 &&
    !Object.hasOwn(state.instrumentSetup, "atc_range_confirmed"),
    "Instrument settings were not copied by value or persisted a per-reading ATC assertion");
  for (const invalid of [{...setup, wort_correction_factor: 0}, {...setup, calibration_temperature: -274},
    {...setup, calibration_temperature_unit: "kelvin"}, {...setup, temperature_compensation: "assumed"}]) {
    try {
      await storage.saveInstrumentSetup(db, invalid);
      throw new Error("Invalid instrument settings were accepted");
    } catch (error) {
      check(error.message.includes("wort factor"), "Wrong invalid instrument settings failure");
    }
    check((await storage.localState(db)).instrumentSetup.wort_correction_factor === 1.04,
      "Invalid settings replaced the saved setup");
  }
  const prompt = {prompt_id: storage.uuid(), kind: "step", message: "Measure mash pH",
    actions: ["ph"], status: "pending", step_id: "mash", step_name: "Mash", phase: "A",
    followup_stages: ["sparge_water", "first_runnings", "last_runnings"]};
  await storage.mergeSnapshot(db, {day, entries: [], recipe_prompts: [prompt]});
  await storage.mergeSnapshot(db, {day, entries: [], recipe_prompts: [{...prompt, recorded_entries: ["actual-one"]}]});
  await storage.mergeSnapshot(db, {day, entries: [], recipe_prompts: [prompt]});
  check((await storage.localState(db)).prompts[day.day_id][0].recorded_entries[0] === "actual-one",
    "An old-client prompt snapshot removed actual response receipts");
  await storage.dismissPrompt(db, day.day_id, prompt.prompt_id);
  await storage.mergeSnapshot(db, {day, entries: [], recipe_prompts: [prompt]});
  state = await storage.localState(db);
  check(state.prompts[day.day_id][0].status === "dismissed", "A stale snapshot restored an offline-dismissed reminder");
  for (const invalid of [{first_runnings: true}, ["invented"], ["first_runnings", null]]) {
    try {
      await storage.mergeSnapshot(db, {day, entries: [], recipe_prompts: [{...prompt, followup_stages: invalid}]});
      throw new Error("Invalid collection reminders were accepted");
    } catch (error) {
      check(error.message.includes("invalid recipe checkpoints"), "Wrong invalid collection-reminder failure");
    }
  }
  state = await storage.localState(db);
  check(state.prompts[day.day_id][0].followup_stages.join(",") === "sparge_water,first_runnings,last_runnings",
    "Invalid collection reminders replaced the last good checkpoints");
  const dismissal = state.commands.find(command => command.kind === "prompts");
  try {
    await storage.acknowledge(db, dismissal, {day, prompt: {...prompt, prompt_id: storage.uuid(), status: "dismissed"}});
    throw new Error("Wrong checkpoint acknowledgement was accepted");
  } catch (error) {
    check(error.message.includes("exact recipe checkpoint"), "Wrong checkpoint acknowledgement failure");
  }
  await storage.acknowledge(db, dismissal, {day, prompt: {...prompt, status: "dismissed"}});
  await storage.cacheRecipe(db, {name: "Saved recipe", steps: [{id: "mash", name: "Mash", status: "A"}]});
  const entry = {
    entry_id: storage.uuid(), kind: "note", source_id: ids[0],
    occurred_at: new Date().toISOString(), data: {text: "Original pending data"},
    source_clock: {clock_id: storage.uuid(), monotonic_ms: 1000},
  };
  await storage.addEntry(db, day.day_id, entry);
  try {
    await storage.addEntry(db, day.day_id, entry);
    throw new Error("Duplicate local entry unexpectedly succeeded");
  } catch (error) {
    check(error.name === "ConstraintError", `Wrong duplicate failure: ${error.message}`);
  }
  state = await storage.localState(db);
  check(state.commands.length === 2, "An aborted entry write leaked a command");
  const originalPut = IDBObjectStore.prototype.put;
  try {
    IDBObjectStore.prototype.put = function(value, ...rest) {
      if (this.name === "settings" && value.id === "last-finished") {
        throw new DOMException("Private finish-state write failure", "QuotaExceededError");
      }
      return originalPut.call(this, value, ...rest);
    };
    try {
      await storage.changeDay(db, day.day_id, "finish");
      throw new Error("Failed finish-state transaction unexpectedly committed");
    } catch (error) {
      check(error.message.includes("Private finish-state write failure"), "Wrong finish-state transaction failure");
    }
  } finally { IDBObjectStore.prototype.put = originalPut; }
  state = await storage.localState(db);
  check(state.days[0].status === "active" && state.commands.length === 2 &&
    state.selected === day.day_id && !state.lastFinished,
    "A failed finish-state write partially finished, queued or deselected the day");
  await storage.changeDay(db, day.day_id, "finish");
  state = await storage.localState(db);
  check(state.selected === "" && state.lastFinished === day.day_id,
    "Finish did not atomically leave the previous log and retain its summary destination");
  await storage.acknowledge(db, start, {day: {...day, status: "active"}});
  await storage.mergeSnapshot(db, {
    day: {...day, status: "active"},
    entries: [{...entry, data: {text: "Conflicting remote text"}, sequence: 3}],
  });
  state = await storage.localState(db);
  check(state.days[0].status === "finished", "A stale response reopened a locally closed day");
  check(state.entries[0].data.text === entry.data.text, "Remote refresh overwrote pending local data");
  const upload = state.commands.find(item => item.kind === "entries");
  try {
    await storage.acknowledge(db, upload, {entries: []});
    throw new Error("Missing acknowledgement was accepted");
  } catch (error) {
    check(error.message.includes("exact saved entries"), "Wrong acknowledgement failure");
  }
  const acknowledged = {entries: [{...entry, sequence: 3, timing: {source_clock: entry.source_clock}}]};
  for (const changed of [
    null,
    {...acknowledged.entries[0], data: {text: "Changed server payload"}},
    {...acknowledged.entries[0], kind: "addition"},
    {...acknowledged.entries[0], source_id: "another-source"},
    {...acknowledged.entries[0], occurred_at: new Date(Date.parse(entry.occurred_at) + 1000).toISOString()},
    {...acknowledged.entries[0], day_id: storage.uuid()},
    {...acknowledged.entries[0], sequence: 0},
    {...acknowledged.entries[0], sequence: undefined},
    {...acknowledged.entries[0], timing: {source_clock: {clock_id: storage.uuid(), monotonic_ms: 1}}},
  ]) {
    let rejected = false;
    try { await storage.acknowledge(db, upload, {entries: [changed]}); }
    catch (error) { rejected = error.message.includes("exact saved entries"); }
    check(rejected, "Matching IDs accepted altered original content or an invalid receipt");
    const retained = await storage.localState(db);
    check(retained.commands.some(command => command.seq === upload.seq) &&
      retained.entries[0].data.text === entry.data.text && retained.entries[0].pending,
      "Rejected acknowledgement changed original data or discarded retry evidence");
  }
  acknowledged.entries[0].occurred_at = entry.occurred_at.replace(/Z$/, "+00:00");
  acknowledged.entries[0].received_at = new Date().toISOString();
  await storage.acknowledge(db, upload, acknowledged);
  await storage.acknowledge(db, upload, acknowledged);
  state = await storage.localState(db);
  check(state.commands.length === 1 && state.entries.length === 1,
    "Duplicate acknowledgements lost data or duplicated entries");
  await storage.acknowledge(db, state.commands[0], {day: {...day, status: "finished"}});
  state = await storage.localState(db);
  check(state.commands.length === 0, "The acknowledged queue was not cleared");
  db.close();
  other.close();
  const reopened = await storage.openDatabase(name);
  const persisted = await storage.localState(reopened);
  try {
    await storage.saveInstrumentSetup(reopened, null);
    check((await storage.localState(reopened)).instrumentSetup === null, "Clearing instrument setup did not persist");
  } finally { reopened.close(); }
  check(persisted.entries[0].entry_id === entry.entry_id, "Entries did not survive reopening");
  check(persisted.selected === "" && persisted.lastFinished === day.day_id,
    "Reload selected the previous day instead of preserving the new-day start state");
  const legacyView = await storage.openDatabase(`${name}-legacy-navigation`);
  try {
    await storage.mergeSnapshot(legacyView, {day: {...day, status: "finished"}, entries: []});
    await storage.selectDay(legacyView, day.day_id);
    await storage.initializeBrewDayNavigation(legacyView);
    let navigation = await storage.localState(legacyView);
    check(navigation.selected === "" && navigation.lastFinished === day.day_id &&
      navigation.days[0].status === "finished" && navigation.commands.length === 0,
      "Upgrading the old finished-day selection did not offer Start without changing the saved log");
    await storage.selectDay(legacyView, day.day_id);
    await storage.initializeBrewDayNavigation(legacyView);
    navigation = await storage.localState(legacyView);
    check(navigation.selected === day.day_id,
      "One-time navigation upgrade erased a later deliberate historical review");
  } finally { legacyView.close(); }
  check(persisted.selectedContexts[day.day_id].stage_id === "mash_end" &&
    persisted.preferredTemperatureUnit === "c" && persisted.preferredVolumeUnit === "l", "Context or unit preference did not survive reopening");
  check(persisted.vessels[0].id === vessels[0].id, "Vessels did not survive offline reopening");
  check(persisted.equipmentRoles.hlt === vessels[0].id, "Equipment roles did not survive offline reopening");
  check(persisted.vesselChoices[storage.vesselChoiceKey(day.day_id, "manual:mash_start")] === vessels[0].id,
    "Explicit context-specific vessel choices did not survive reopening");
  check(persisted.instrumentSetup.wort_correction_factor === 1.04 &&
    persisted.instrumentSetup.calibration_temperature === 20 &&
    persisted.instrumentSetup.calibration_temperature_unit === "c",
    "Instrument setup did not survive reopening with its original units");
  check(persisted.recipe.name === "Saved recipe" && persisted.prompts[day.day_id][0].status === "dismissed",
    "Recipe and checkpoint state did not survive reopening");
  check(persisted.prompts[day.day_id][0].followup_stages.join(",") === "sparge_water,first_runnings,last_runnings",
    "Collection reminder stages did not survive offline reopening");
  const batchName = `${name}-batch`, batch = await storage.openDatabase(batchName);
  try {
    const batchDay = {day_id: storage.uuid(), name: "Atomic worksheet", started_at: new Date().toISOString()};
    await storage.startDay(batch, batchDay);
    const clock = storage.uuid();
    const bundle = [
      {kind: "volume", data: {value: 20.123456, unit: "us_gal"}},
      {kind: "gravity", data: {value: 12.5, scale: "brix", temperature: 68, temperature_unit: "f"}},
      {kind: "ph", data: {value: 5.35, temperature: 22, temperature_unit: "c"}},
    ].map((item, index) => ({...item, entry_id: storage.uuid(), source_id: ids[0],
      occurred_at: new Date().toISOString(),
      source_clock: {clock_id: clock, monotonic_ms: 1000 + index},
      data: {...item.data, vessel_id: vessels[0].id, vessel: vessels[0].name, measurement_stage: "first_runnings"}}));
    const original = JSON.stringify(bundle);
    await storage.addEntries(batch, batchDay.day_id, bundle);
    let batchState = await storage.localState(batch);
    const command = batchState.commands.find(item => item.kind === "entries");
    check(batchState.entries.length === 3 && batchState.entries.every(item => item.pending) &&
      batchState.commands.length === 2 && JSON.stringify(command.payload.entries) === original &&
      new Set(bundle.map(item => item.entry_id)).size === 3,
      "Worksheet siblings did not share one retry command with distinct IDs and original snapshots");
    try {
      await storage.addEntries(batch, batchDay.day_id, [{...bundle[0], entry_id: storage.uuid()}, bundle[1]]);
      throw new Error("A conflicting sibling did not abort its bundle");
    } catch (error) {
      check(error.name === "ConstraintError", "Wrong atomic sibling-conflict failure");
    }
    batchState = await storage.localState(batch);
    check(batchState.entries.length === 3 && batchState.commands.length === 2,
      "A failed sibling transaction leaked a record or retry command");
    for (const entries of [bundle.slice(0, 2), [bundle[0], bundle[0], bundle[2]],
      [bundle[0], bundle[1], {...bundle[2], entry_id: storage.uuid()}]]) {
      try {
        await storage.acknowledge(batch, command, {entries});
        throw new Error("An incomplete/duplicate/wrong-sibling acknowledgement was accepted");
      } catch (error) {
        check(error.message.includes("exact saved entries"), "Wrong mixed-batch acknowledgement failure");
      }
      batchState = await storage.localState(batch);
      check(batchState.entries.every(item => item.pending) && batchState.commands.length === 2,
        "A partial acknowledgement dropped a sibling or removed its retry command");
    }
    const response = {entries: bundle.map((item, index) => ({...item, sequence: index + 1,
      timing: {source_clock: item.source_clock}}))};
    await storage.acknowledge(batch, command, response);
    await storage.acknowledge(batch, command, response);
    batchState = await storage.localState(batch);
    check(batchState.entries.length === 3 && batchState.entries.every(item => !item.pending) &&
      batchState.commands.length === 1 &&
      batchState.entries.every(item => original.includes(item.entry_id)),
      "Repeated mixed-batch acknowledgement duplicated or lost a sibling");
    await storage.changeDay(batch, batchDay.day_id, "finish");
    try {
      await storage.addEntries(batch, batchDay.day_id, [{...bundle[0], entry_id: storage.uuid()}]);
      throw new Error("A closed day accepted a worksheet bundle");
    } catch (error) { check(error.message.includes("open brew log"), "Wrong closed-bundle failure"); }
  } finally {
    batch.close();
    await new Promise((resolve, reject) => {
      const request = indexedDB.deleteDatabase(batchName);
      request.onsuccess = resolve;
      request.onerror = () => reject(request.error);
    });
  }
  const linkedName = `brewscribe-test-links-${storage.uuid()}`, linked = await storage.openDatabase(linkedName);
  try {
    const planned = {name: "Confirmed fixture", steps: [
      {id: "mash", name: "Mash", status: "I", type: "MashStep", props: {Kettle: vessels[0].id}},
    ]};
    const payload = {day_id: storage.uuid(), name: "Once confirmed", started_at: new Date().toISOString()};
    try { await storage.startDay(linked, payload, {recipe: planned}); throw new Error("Missing retry ID accepted"); }
    catch (error) { check(error.message.includes("retry ID"), "Wrong atomic confirmation validation"); }
    check(!(await storage.localState(linked)).days.length, "Invalid confirmation leaked a started day");
    const confirmation = {entry_id: storage.uuid(), recipe: planned};
    await storage.startDay(linked, payload, confirmation);
    let captured = await storage.localState(linked);
    check(captured.commands.map(command => command.kind).join() === "start,recipe-link" &&
      captured.recipeLinks[payload.day_id].entry_id === confirmation.entry_id &&
      captured.recipeLinks[payload.day_id].pending, "Start and confirmation were not one ordered local transaction");
    await storage.mergeSnapshot(linked, {day: {...payload, status: "open"}, recipe_link: null});
    check((await storage.localState(linked)).recipeLinks[payload.day_id].entry_id === confirmation.entry_id,
      "An old remote snapshot erased a pending confirmation");
    const command = captured.commands[1], receipt = {...confirmation, sequence: 10, confirmed_at: payload.started_at};
    for (const bad of [{...receipt, entry_id: storage.uuid()}, {...receipt, recipe: null},
      {...receipt, recipe: {...planned, name: "Another definition"}}, {...receipt, sequence: undefined}]) {
      try { await storage.acknowledge(linked, command, {day: {...payload, status: "open"}, recipe_link: bad}); throw new Error("Wrong confirmation ack accepted"); }
      catch (error) { check(error.message.includes("exact recipe confirmation"), "Wrong confirmation acknowledgement failure"); }
      check((await storage.localState(linked)).commands.length === 2, "Bad confirmation ack dropped its command");
    }
    const removal = {entry_id: storage.uuid(), recipe: null};
    await storage.confirmRecipeLink(linked, payload.day_id, removal);
    await storage.acknowledge(linked, command, {day: {...payload, status: "open"}, recipe_link: receipt});
    captured = await storage.localState(linked);
    check(captured.recipeLinks[payload.day_id].entry_id === removal.entry_id &&
      captured.recipeLinks[payload.day_id].pending, "Old confirmation ack overwrote a newer pending removal");
    await storage.acknowledge(linked, captured.commands.at(-1), {
      day: {...payload, status: "open"}, recipe_link: {...removal, sequence: 11, confirmed_at: payload.started_at},
    });
    await storage.mergeSnapshot(linked, {day: {...payload, status: "open"}, recipe_link: receipt});
    await storage.acknowledge(linked, command, {day: {...payload, status: "open"}, recipe_link: receipt});
    check((await storage.localState(linked)).recipeLinks[payload.day_id].entry_id === removal.entry_id,
      "An older snapshot or duplicate confirmation ack restored a stopped recipe link");
    await storage.changeDay(linked, payload.day_id, "finish");
    try { await storage.confirmRecipeLink(linked, payload.day_id, confirmation); throw new Error("Closed recipe link accepted"); }
    catch (error) { check(error.message.includes("open brew day"), "Wrong closed-day recipe guard"); }
  } finally {
    linked.close();
    await new Promise((resolve, reject) => {
      const request = indexedDB.deleteDatabase(linkedName);
      request.onsuccess = resolve; request.onerror = () => reject(request.error);
    });
  }
  result.textContent = "PASS: offline storage, stage choices, browser preferences, atomic bundles, exact acknowledgements, once-confirm recipe queue ordering, pending/snapshot races, stop-following receipts, and persistent reopening.";
  result.dataset.passed = "true";
} catch (error) {
  result.textContent = `FAIL: ${error.stack || error.message}`;
  result.dataset.passed = "false";
  throw error;
} finally {
  db.close();
  other.close();
  await new Promise((resolve, reject) => {
    const request = indexedDB.deleteDatabase(name);
    request.onsuccess = resolve;
    request.onerror = () => reject(request.error);
  });
}
