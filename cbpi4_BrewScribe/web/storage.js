import {equipmentRoles} from "./vessels.js";

import {availableRecipe, recipeIdentity} from "./recipe.js";
import {TWELVE_HOUR, TWENTY_FOUR_HOUR, waterAdditions} from "./math.js";

export function uuid() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = [...bytes].map(value => value.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function requestResult(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function transact(db, stores, mode, action) {
  const tx = db.transaction(stores, mode);
  const completion = new Promise((resolve, reject) => {
    tx.oncomplete = resolve;
    tx.onabort = () => reject(tx.error || new Error("Local storage transaction was aborted."));
    tx.onerror = event => reject(event.target.error || tx.error || new Error("Local storage write failed."));
  });
  // The action's request error is handled below; also observe transaction errors immediately.
  completion.catch(() => {});
  try {
    const result = await action(tx);
    await completion;
    return result;
  } catch (error) {
    try { tx.abort(); } catch (abortError) {
      if (abortError.name !== "InvalidStateError") throw abortError;
    }
    throw error;
  }
}

export function openDatabase(name = "brewscribe") {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(name, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      db.createObjectStore("days", {keyPath: "day_id"});
      db.createObjectStore("entries", {keyPath: "entry_id"});
      db.createObjectStore("commands", {keyPath: "seq", autoIncrement: true});
      db.createObjectStore("settings", {keyPath: "id"});
    };
    request.onsuccess = () => {
      request.result.onversionchange = () => request.result.close();
      resolve(request.result);
    };
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error("Close older BrewScribe tabs so local storage can open."));
  });
}

export async function localState(db) {
  return transact(db, ["days", "entries", "commands", "settings"], "readonly", async tx => ({
    days: await requestResult(tx.objectStore("days").getAll()),
    entries: await requestResult(tx.objectStore("entries").getAll()),
    commands: await requestResult(tx.objectStore("commands").getAll()),
    selected: (await requestResult(tx.objectStore("settings").get("selected")))?.value,
    lastFinished: (await requestResult(tx.objectStore("settings").get("last-finished")))?.value,
    vessels: (await requestResult(tx.objectStore("settings").get("vessels")))?.value,
    recipe: (await requestResult(tx.objectStore("settings").get("recipe")))?.value,
    vesselChoices: (await requestResult(tx.objectStore("settings").get("vessel-choices")))?.value || {},
    equipmentRoles: (await requestResult(tx.objectStore("settings").get("equipment-roles")))?.value ?? {},
    instrumentSetup: (await requestResult(tx.objectStore("settings").get("refractometer-setup")))?.value || null,
    preferredTemperatureUnit: (await requestResult(tx.objectStore("settings").get("preferred-temperature-unit")))?.value || "f",
    hostTemperatureUnit: (await requestResult(tx.objectStore("settings").get("host-temperature-unit")))?.value,
    hostClockFormat: (await requestResult(tx.objectStore("settings").get("host-clock-format")))?.value,
    preferredVolumeUnit: (await requestResult(tx.objectStore("settings").get("preferred-volume-unit")))?.value || "us_gal",
    preferredGravity: (await requestResult(tx.objectStore("settings").get("preferred-gravity")))?.value || {instrument: "refractometer", scale: "brix"},
    ingredientShortcuts: (await requestResult(tx.objectStore("settings").get("ingredient-shortcuts")))?.value || [],
    selectedContexts: (await requestResult(tx.objectStore("settings").get("selected-contexts")))?.value || {},
    recipeLinks: Object.fromEntries((await requestResult(tx.objectStore("settings").getAll()))
      .filter(item => item.id.startsWith("recipe-link:")).map(item => [item.id.slice(12), item.value])),
    prompts: Object.fromEntries((await requestResult(tx.objectStore("settings").getAll()))
      .filter(item => item.id.startsWith("prompts:")).map(item => [item.id.slice(8), item.value])),
    recipePlans: Object.fromEntries((await requestResult(tx.objectStore("settings").getAll()))
      .filter(item => item.id.startsWith("recipe-plan:")).map(item => [item.id.slice(12), item.value])),
    keptLevels: Object.fromEntries((await requestResult(tx.objectStore("settings").getAll()))
      .filter(item => item.id.startsWith("kept-level:")).map(item => [item.id.slice(11), item.value])),
    keptLogs: Object.fromEntries((await requestResult(tx.objectStore("settings").getAll()))
      .filter(item => item.id.startsWith("kept-log:")).map(item => [item.id.slice(9), item.value])),
  }));
}

/* The brewer's answer, on this browser, to "another brew has begun in this log": keep using it for the brew whose first
   running step is this entry. A later brew in the same log is asked about again. */
export async function keepLog(db, dayId, startedEntryId) {
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: `kept-log:${dayId}`, value: startedEntryId}));
}

/* The HLT's level before the sparge that BrewScribe's server keeps for a brew until the level after, as the server last
   gave it, or null once it's gone. It isn't an entry, so it's kept beside them. */
export async function keepLevel(db, dayId, level) {
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: `kept-level:${dayId}`, value: level}));
}

export async function sourceId(db) {
  return transact(db, ["settings"], "readwrite", async tx => {
    const store = tx.objectStore("settings");
    const existing = await requestResult(store.get("source"));
    if (existing) return existing.value;
    const value = uuid();
    store.put({id: "source", value});
    return value;
  });
}

export async function selectDay(db, dayId) {
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "selected", value: dayId}));
}

export async function initializeBrewDayNavigation(db) {
  return transact(db, ["days", "settings"], "readwrite", async tx => {
    const settings = tx.objectStore("settings");
    if (await requestResult(settings.get("brewday-start-view"))) return;
    const selected = (await requestResult(settings.get("selected")))?.value;
    const day = selected ? await requestResult(tx.objectStore("days").get(selected)) : undefined;
    if (day?.status === "finished") {
      settings.put({id: "selected", value: ""});
      settings.put({id: "last-finished", value: day.day_id});
    }
    settings.put({id: "brewday-start-view", value: true});
  });
}

export async function rememberContext(db, dayId, context) {
  if (typeof dayId !== "string" || !dayId || !context ||
      typeof context.stage_id !== "string" || typeof context.prompt_id !== "string") {
    throw new Error("A remembered context needs a log, stage and optional recipe reminder ID.");
  }
  return transact(db, ["settings"], "readwrite", async tx => {
    const store = tx.objectStore("settings");
    const previous = (await requestResult(store.get("selected-contexts")))?.value || {};
    const old = previous[dayId] || {};
    store.put({id: "selected-contexts", value: {...previous, [dayId]: {
      stage_id: context.stage_id, prompt_id: context.prompt_id,
      recipe_link_id: context.recipe_link_id ?? old.recipe_link_id ?? "",
      recipe_step_id: context.recipe_step_id ?? "",
      follow_recipe: context.follow_recipe ?? old.follow_recipe ?? false,
      // RECORD or a Brew Day stage link: follow the recipe again once CraftBeerPi's current step isn't this one.
      // Any other choice of worksheet drops it.
      ...(typeof context.follow_after_step === "string" ? {follow_after_step: context.follow_after_step} : {}),
      stage_links: {...old.stage_links, ...(context.stage_id ? {[context.stage_id]: context.prompt_id} : {})},
    }}});
  });
}

export async function savePreferredTemperatureUnit(db, value) {
  if (!["f", "c"].includes(value)) throw new Error("Choose Fahrenheit or Celsius for fresh stage samples.");
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "preferred-temperature-unit", value}));
}

export async function cacheTemperatureUnit(db, value) {
  if (!["f", "c"].includes(value)) throw new Error("CraftBeerPi did not supply a valid temperature unit.");
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "host-temperature-unit", value}));
}

// CraftBeerPi's clock setting as it was last read, so times of day keep their form offline and after a reload.
export async function cacheClockFormat(db, value) {
  if (![TWELVE_HOUR, TWENTY_FOUR_HOUR].includes(value)) throw new Error("CraftBeerPi did not supply a valid clock setting.");
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "host-clock-format", value}));
}

export async function savePreferredVolumeUnit(db, value) {
  if (!["us_gal", "l"].includes(value)) throw new Error("Choose US gallons or liters.");
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "preferred-volume-unit", value}));
}

export async function savePreferredGravity(db, value) {
  if (!value || !["refractometer", "hydrometer"].includes(value.instrument) ||
      !["brix", "sg", "plato"].includes(value.scale)) {
    throw new Error("Choose a gravity instrument and its measured scale: SG, Brix or Plato.");
  }
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "preferred-gravity", value: {instrument: value.instrument, scale: value.scale}}));
}

export async function rememberIngredientShortcut(db, name) {
  if (!waterAdditions.some(preset => preset.name === name)) {
    throw new Error("Choose a known ingredient shortcut to remember on this browser.");
  }
  return transact(db, ["settings"], "readwrite", async tx => {
    const settings = tx.objectStore("settings");
    const previous = (await requestResult(settings.get("ingredient-shortcuts")))?.value || [];
    settings.put({id: "ingredient-shortcuts", value: [...new Set([...previous, name])]});
  });
}

export async function resetIngredientShortcuts(db) {
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "ingredient-shortcuts", value: []}));
}

export function vesselChoiceKey(dayId, context) {
  return JSON.stringify([dayId, context]);
}

export async function rememberVessel(db, dayId, context, vesselId, stage = "") {
  if (![dayId, context].every(value => typeof value === "string" && value) || typeof vesselId !== "string") {
    throw new Error("A vessel choice requires a log, context, and configured vessel ID.");
  }
  return transact(db, ["settings"], "readwrite", async tx => {
    const settings = tx.objectStore("settings");
    const vessels = (await requestResult(settings.get("vessels")))?.value || [];
    if (vesselId && !vessels.some(vessel => vessel.id === vesselId)) {
      throw new Error("Choose one of CraftBeerPi's configured vessels.");
    }
    const existing = (await requestResult(settings.get("vessel-choices")))?.value || {};
    settings.put({id: "vessel-choices", value: {...existing, [vesselChoiceKey(dayId, context)]: vesselId,
      ...(stage ? {[vesselChoiceKey(dayId, `stage:${stage}`)]: vesselId} : {})}});
  });
}

export async function saveEquipmentRoles(db, roles) {
  if (!roles || typeof roles !== "object" || Array.isArray(roles) ||
      Object.entries(roles).some(([key, id]) => !equipmentRoles.some(role => role.id === key) ||
        typeof id !== "string" || !id.trim() || id.length > 128)) {
    throw new Error("Equipment roles need known roles and configured vessel IDs, not names.");
  }
  const captured = {...roles};
  return transact(db, ["settings"], "readwrite", async tx => {
    const settings = tx.objectStore("settings");
    const vessels = (await requestResult(settings.get("vessels")))?.value || [];
    const previous = (await requestResult(settings.get("equipment-roles")))?.value || {};
    for (const [role, id] of Object.entries(captured)) {
      if (!vessels.some(vessel => vessel.id === id) && previous[role] !== id) {
        throw new Error("Choose a configured vessel for each equipment role. Existing unavailable roles may be kept or explicitly cleared.");
      }
    }
    settings.put({id: "equipment-roles", value: captured});
  });
}

export async function saveInstrumentSetup(db, setup) {
  if (setup !== null) {
    const hasUnit = !!setup?.calibration_temperature_unit;
    if (!setup || !["unknown", "yes", "no"].includes(setup.temperature_compensation) ||
        (hasUnit && !["f", "c"].includes(setup.calibration_temperature_unit)) ||
        (setup.wort_correction_factor !== undefined &&
          (!Number.isFinite(setup.wort_correction_factor) || setup.wort_correction_factor <= 0)) ||
        (setup.calibration_temperature !== undefined &&
          (!hasUnit || !Number.isFinite(setup.calibration_temperature) ||
            setup.calibration_temperature < (setup.calibration_temperature_unit === "c" ? -273.15 : -459.67)))) {
      throw new Error("Use a positive measured wort factor, valid ATC capability, and a valid calibration temperature and unit.");
    }
    setup = {
      temperature_compensation: setup.temperature_compensation,
      ...(hasUnit ? {calibration_temperature_unit: setup.calibration_temperature_unit} : {}),
      ...(setup.wort_correction_factor !== undefined ? {wort_correction_factor: setup.wort_correction_factor} : {}),
      ...(setup.calibration_temperature !== undefined ? {calibration_temperature: setup.calibration_temperature} : {}),
    };
  }
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "refractometer-setup", value: setup}));
}

export async function cacheVessels(db, vessels) {
  if (!Array.isArray(vessels)) throw new Error("CraftBeerPi did not return a vessel list.");
  const seen = new Set();
  const values = vessels.map(vessel => {
    if (!vessel || !["id", "name"].every(field =>
      typeof vessel[field] === "string" && vessel[field].trim() && vessel[field].length <= 128) ||
      seen.has(vessel.id)) {
      throw new Error("CraftBeerPi returned an invalid vessel ID or name. The previous list is retained.");
    }
    seen.add(vessel.id);
    return {id: vessel.id, name: vessel.name};
  });
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "vessels", value: values}));
}

export async function cacheRecipe(db, recipe) {
  if (!recipe || typeof recipe.name !== "string" || !Array.isArray(recipe.steps) ||
      !recipe.steps.every(step => step && typeof step.id === "string" && typeof step.name === "string" &&
        ["I", "A", "S", "D", "E"].includes(step.status))) {
    throw new Error("CraftBeerPi returned an invalid recipe. The previous recipe is retained.");
  }
  return transact(db, ["settings"], "readwrite", tx =>
    tx.objectStore("settings").put({id: "recipe", value: recipe}));
}

async function putPrompts(tx, dayId, prompts) {
  if (!Array.isArray(prompts) || !prompts.every(prompt =>
    prompt && typeof prompt.prompt_id === "string" && typeof prompt.message === "string" &&
    ["pending", "dismissed"].includes(prompt.status) && ["step", "recipe_complete"].includes(prompt.kind) &&
    (prompt.recorded_entries === undefined || (Array.isArray(prompt.recorded_entries) &&
      prompt.recorded_entries.every(id => typeof id === "string" && id))) &&
    Array.isArray(prompt.actions) && prompt.actions.every(action =>
      ["volume", "gravity", "ph", "addition", "note", "close"].includes(action)) &&
    (prompt.followup_stages === undefined || (Array.isArray(prompt.followup_stages) &&
      prompt.followup_stages.every(stage => ["sparge_water", "first_runnings", "last_runnings"].includes(stage)))))) {
    throw new Error("The server returned invalid recipe checkpoints. Saved reminders are retained.");
  }
  const settings = tx.objectStore("settings"), id = `prompts:${dayId}`;
  const previous = (await requestResult(settings.get(id)))?.value || [];
  const merged = new Map(previous.map(prompt => [prompt.prompt_id, prompt]));
  for (const prompt of prompts) {
    const old = merged.get(prompt.prompt_id);
    merged.set(prompt.prompt_id, {...prompt, status: old?.status === "dismissed" ? "dismissed" : prompt.status,
      recorded_entries: [...new Set([...(old?.recorded_entries || []), ...(prompt.recorded_entries || [])])]});
  }
  settings.put({id, value: [...merged.values()]});
}

export async function dismissPrompt(db, dayId, promptId) {
  return transact(db, ["settings", "commands"], "readwrite", async tx => {
    const settings = tx.objectStore("settings"), id = `prompts:${dayId}`;
    const saved = await requestResult(settings.get(id));
    const prompt = saved?.value.find(item => item.prompt_id === promptId);
    if (!prompt) throw new Error("This recipe checkpoint is not saved on this device.");
    if (prompt.status === "dismissed") return;
    settings.put({id, value: saved.value.map(item =>
      item.prompt_id === promptId ? {...item, status: "dismissed"} : item)});
    tx.objectStore("commands").add({kind: "prompts", dayId, payload: {prompt_id: promptId}});
  });
}

function recipeLinkPayload(payload) {
  if (!payload || typeof payload.entry_id !== "string" || !payload.entry_id ||
      payload.entry_id.length > 128 || (payload.recipe !== null && !availableRecipe(payload.recipe))) {
    throw new Error("Recipe confirmation needs its retry ID and an available brewing recipe.");
  }
  return structuredClone({entry_id: payload.entry_id, recipe: payload.recipe});
}

function queueRecipeLink(tx, dayId, payload) {
  tx.objectStore("settings").put({id: `recipe-link:${dayId}`, value: {...payload, pending: true}});
  tx.objectStore("commands").add({kind: "recipe-link", dayId, payload});
}

export async function confirmRecipeLink(db, dayId, payload) {
  const captured = recipeLinkPayload(payload);
  return transact(db, ["days", "commands", "settings"], "readwrite", async tx => {
    const day = await requestResult(tx.objectStore("days").get(dayId));
    if (!day || day.status === "finished") throw new Error("Select an open brew day before confirming its recipe.");
    queueRecipeLink(tx, dayId, captured);
  });
}

export async function startDay(db, payload, recipeLink) {
  const capturedLink = recipeLink === undefined ? undefined : recipeLinkPayload(recipeLink);
  return transact(db, ["days", "commands", "settings"], "readwrite", async tx => {
    const days = tx.objectStore("days");
    const existing = await requestResult(days.getAll());
    if (existing.some(day => day.status !== "finished")) {
      throw new Error("A log is already open on this device. Select it rather than starting another.");
    }
    days.put({...payload, name: payload.name || "Brew day", status: "active"});
    tx.objectStore("commands").add({kind: "start", dayId: payload.day_id, payload});
    tx.objectStore("settings").put({id: "selected", value: payload.day_id});
    if (capturedLink) queueRecipeLink(tx, payload.day_id, capturedLink);
  });
}

export async function addEntry(db, dayId, entry) {
  return addEntries(db, dayId, [entry]);
}

export async function addEntries(db, dayId, entries) {
  if (!Array.isArray(entries) || !entries.length) throw new Error("Enter at least one actual reading before saving.");
  const captured = structuredClone(entries);
  return transact(db, ["days", "entries", "commands"], "readwrite", async tx => {
    const day = await requestResult(tx.objectStore("days").get(dayId));
    if (!day || day.status === "finished") throw new Error("Select an open brew log before recording.");
    for (const entry of captured) tx.objectStore("entries").add({...entry, day_id: dayId, pending: true});
    tx.objectStore("commands").add({kind: "entries", dayId, payload: {entries: captured}});
  });
}

/* Entries taken back by a later entry, as the server counts them (store.superseded_entries): a correction names the
   entry it replaces, and Undo or Withdraw adds a "withdrawal" naming what it takes back. The log keeps them all.
   Map of entry ID → {how: "replaced" | "withdrawn", by: the later entry}. */
export function supersededEntries(entries) {
  const gone = new Map();
  const ordered = [...entries].sort((a, b) => !!a.pending - !!b.pending || (a.sequence ?? 0) - (b.sequence ?? 0));
  for (const entry of ordered) {
    const targets = entry.kind === "withdrawal" ? entry.data?.withdraws || []
      : entry.data?.replaces ? [entry.data.replaces] : [];
    for (const id of targets) {
      if (!gone.has(id)) gone.set(id, {how: entry.kind === "withdrawal" ? "withdrawn" : "replaced", by: entry});
    }
  }
  return gone;
}

export async function changeDay(db, dayId, kind) {
  return transact(db, ["days", "commands", "settings"], "readwrite", async tx => {
    const days = tx.objectStore("days");
    const day = await requestResult(days.get(dayId));
    if (!day || day.status === "finished") throw new Error("This log is already closed or missing.");
    days.put({...day, status: kind === "finish" ? "finished" : "active"});
    tx.objectStore("commands").add({kind, dayId, payload: {}});
    if (kind === "finish") {
      tx.objectStore("settings").put({id: "selected", value: ""});
      tx.objectStore("settings").put({id: "last-finished", value: dayId});
    }
  });
}

function canonicalContent(value) {
  if (Array.isArray(value)) return value.map(canonicalContent);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).filter(key => value[key] !== undefined)
      .sort().map(key => [key, canonicalContent(value[key])]));
  }
  return value;
}

function sameSubmittedEntry(expected, actual, dayId) {
  const expectedTime = typeof expected.occurred_at === "string" ? Date.parse(expected.occurred_at) : NaN;
  const actualTime = typeof actual.occurred_at === "string" ? Date.parse(actual.occurred_at) : NaN;
  return expected.kind === actual.kind && expected.source_id === actual.source_id &&
    Number.isFinite(expectedTime) && expectedTime === actualTime &&
    (actual.day_id === undefined || actual.day_id === dayId) &&
    Number.isSafeInteger(actual.sequence) && actual.sequence > 0 &&
    (expected.source_clock === undefined ||
      JSON.stringify(canonicalContent(expected.source_clock)) ===
      JSON.stringify(canonicalContent(actual.timing?.source_clock))) &&
    JSON.stringify(canonicalContent(expected.data)) === JSON.stringify(canonicalContent(actual.data));
}

function assertAcknowledgement(command, response) {
  if (command.kind === "recipe-link" && (
    response.recipe_link?.entry_id !== command.payload.entry_id ||
    !Number.isSafeInteger(response.recipe_link.sequence) || response.recipe_link.sequence <= 0 ||
    (response.recipe_link.recipe === null) !== (command.payload.recipe === null) ||
    recipeIdentity(response.recipe_link.recipe) !== recipeIdentity(command.payload.recipe)
  )) {
    throw new Error("The server did not acknowledge this exact recipe confirmation. The local queue is retained.");
  }
  if (command.kind === "prompts" && (
    response.prompt?.prompt_id !== command.payload.prompt_id || response.prompt?.status !== "dismissed"
  )) {
    throw new Error("The server did not acknowledge the exact recipe checkpoint. The local queue is retained.");
  }
  if (command.kind === "entries") {
    const expected = command.payload.entries.map(entry => entry.entry_id).sort();
    const returned = Array.isArray(response.entries) ? response.entries : [];
    const actual = returned.map(entry => entry?.entry_id).sort();
    const originals = new Map(command.payload.entries.map(entry => [entry.entry_id, entry]));
    if (JSON.stringify(expected) !== JSON.stringify(actual) ||
        response.day && response.day.day_id !== command.dayId ||
        !returned.every(entry => sameSubmittedEntry(originals.get(entry.entry_id), entry, command.dayId))) {
      throw new Error("The server did not acknowledge the exact saved entries. The local queue is retained.");
    }
  } else if (response.day?.day_id !== command.dayId) {
    throw new Error("The server acknowledged a different brew log. The local queue is retained.");
  }
}

async function putRemoteDay(tx, remote) {
  const commands = await requestResult(tx.objectStore("commands").getAll());
  const pendingClose = commands.some(command => command.dayId === remote.day_id && command.kind === "finish");
  tx.objectStore("days").put({...remote, status: pendingClose ? "finished" : remote.status});
}

export async function acknowledge(db, command, response) {
  assertAcknowledgement(command, response);
  return transact(db, ["commands", "days", "entries", "settings"], "readwrite", async tx => {
    tx.objectStore("commands").delete(command.seq);
    if (response.day) await putRemoteDay(tx, response.day);
    if (command.kind === "recipe-link") {
      const later = (await requestResult(tx.objectStore("commands").getAll()))
        .some(item => item.dayId === command.dayId && item.kind === "recipe-link" && item.seq > command.seq);
      if (!later) {
        const id = `recipe-link:${command.dayId}`;
        const previous = (await requestResult(tx.objectStore("settings").get(id)))?.value;
        if (!previous?.sequence || response.recipe_link.sequence >= previous.sequence) {
          tx.objectStore("settings").put({id, value: {...response.recipe_link, pending: false}});
        }
      }
    }
    for (const entry of response.entries || []) {
      tx.objectStore("entries").put({...entry, day_id: command.dayId, pending: false});
    }
  });
}

export async function mergeSnapshot(db, snapshot) {
  return transact(db, ["days", "entries", "commands", "settings"], "readwrite", async tx => {
    await putRemoteDay(tx, snapshot.day);
    if (snapshot.recipe_prompts !== undefined) await putPrompts(tx, snapshot.day.day_id, snapshot.recipe_prompts);
    // The brew's plan from its recipe file (its planned OG, top-up water and yeasts), kept so it shows offline too.
    if (snapshot.recipe_plan !== undefined) {
      tx.objectStore("settings").put({id: `recipe-plan:${snapshot.day.day_id}`, value: snapshot.recipe_plan});
    }
    // The HLT's level before the sparge that the server keeps for the brew, from either screen.
    if (snapshot.kept_level !== undefined) {
      tx.objectStore("settings").put({id: `kept-level:${snapshot.day.day_id}`, value: snapshot.kept_level});
    }
    if (snapshot.recipe_link !== undefined) {
      const pending = (await requestResult(tx.objectStore("commands").getAll()))
        .some(command => command.dayId === snapshot.day.day_id && command.kind === "recipe-link");
      if (!pending) {
        const id = `recipe-link:${snapshot.day.day_id}`;
        const previous = (await requestResult(tx.objectStore("settings").get(id)))?.value;
        if (!previous?.sequence || (snapshot.recipe_link?.sequence || 0) >= previous.sequence) {
          tx.objectStore("settings").put({
            id, value: snapshot.recipe_link ? {...snapshot.recipe_link, pending: false} : null,
          });
        }
      }
    }
    for (const entry of snapshot.entries || []) {
      const existing = await requestResult(tx.objectStore("entries").get(entry.entry_id));
      if (!existing?.pending) {
        tx.objectStore("entries").put({...entry, day_id: snapshot.day.day_id, pending: false});
      }
    }
  });
}
