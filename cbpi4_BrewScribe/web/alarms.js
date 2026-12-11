/* BrewScribe in its own browser tab beside Brew Day: links between the two tabs, stage links
   such as #stage=mash_end, and what Brew Day is waiting for, shown along BrewScribe's top so it isn't missed.
   BrewScribe only listens to CraftBeerPi here. It never answers a prompt and never sends anything on /ws. */

// Reminders that ask for a BrewScribe reading, by the title CraftBeerPi shows. "Check mash pH" is CraftBeerPi's own
// early-mash reminder (StepController); the others are BrewScribe's checkpoint reminders (native_reminders.py), which
// CraftBeerPi shows with "BrewScribe: " in front. A reminder that asks for several readings lists them in needs, in the
// order RECORD puts the cursor in them. focus is the box RECORD puts the cursor in, and kind, when it isn't focus, the
// entry that records what the reminder asks for: the sparge water's two reminders are both answered by its volume.
export const REMINDER_TARGETS = Object.freeze({
  "Check mash pH": Object.freeze({stage: "mash_start", focus: "ph"}),
  "BrewScribe: Check mash pH before mash-out": Object.freeze({stage: "mash_end", focus: "ph"}),
  "BrewScribe: Record strike water": Object.freeze({stage: "strike_water"}),
  "BrewScribe: HLT level before the sparge": Object.freeze({stage: "sparge_water", focus: "level-before", kind: "volume"}),
  "BrewScribe: Check first runnings": Object.freeze({stage: "first_runnings"}),
  "BrewScribe: Check last runnings": Object.freeze({stage: "last_runnings"}),
  "BrewScribe: HLT level after the sparge": Object.freeze({stage: "sparge_water", focus: "level-after", kind: "volume"}),
  "BrewScribe: Record before-boil readings": Object.freeze({stage: "pre_boil"}),
  "BrewScribe: Record after-boil readings": Object.freeze({stage: "post_boil"}),
  "BrewScribe: Record final volume and OG": Object.freeze({stage: "transfer", needs: Object.freeze(["volume", "gravity"])}),
  // The same reminder as an older BrewScribe titles it. CraftBeerPi keeps a reminder up until it's answered, so one
  // raised before an update can still be showing.
  "BrewScribe: Review the finished brew": Object.freeze({stage: "transfer", needs: Object.freeze(["volume", "gravity"])}),
});
// The fields a stage link may put the cursor in: the HLT's levels at Sparge water, before and after the sparge, too.
export const LINK_FOCUS = Object.freeze(["ph", "gravity", "volume", "level-before", "level-after", "note"]);
// Errors and warnings kept for the brewer to dismiss, as Brew Day keeps them.
const KEPT_NOTICES = 10;
// The copies of one warning a line remembers, as CraftBeerPi remembers the last 100 seen.
const REMEMBERED_COPIES = 100;

export function reminderTarget(title) {
  return Object.hasOwn(REMINDER_TARGETS, title) ? REMINDER_TARGETS[title] : null;
}
/* CraftBeerPi's boil asks for each hop by its slot, Hop_1 to Hop_6. A core that sends the slot with the alert as kind,
   "hop-3", names only the addition in the words: "Please add 1 Whirlfloc Tablet", or "Please add the next hop
   addition" when the recipe has no words for it. An older core put the slot in the words instead: "Please add Hop 2",
   or "Please add 1 oz Magnum (2)" when the recipe names it, so those are still read. First wort hops come as "First
   Wort Hop Addition!" (mashstep BoilStep). BrewScribe's recipe buttons are keyed by the same slots (recipe.js
   recipeAdditionPlan), so RECORD can open the stage at that hop's own button. */
export function hopTarget(title, message, kind) {
  if (title === "First Wort Hop Addition!") return {stage: "pre_boil", hop: "First_Wort_text"};
  const sent = /^hop-([1-9]\d*)$/.exec(String(kind ?? "").trim());
  if (sent) return {stage: "boil", hop: `Hop_${sent[1]}_text`};
  if (title !== "Hop Alert") return null;
  const slot = /^Please add (?:Hop (\d+)|.+ \((\d+)\))$/.exec(String(message ?? "").trim());
  return slot ? {stage: "boil", hop: `Hop_${slot[1] ?? slot[2]}_text`} : null;
}
const READINGS = Object.freeze(["volume", "gravity", "ph"]);
/* The newest of some entries: by time, and on a tie the one received last, saved entries by sequence and then those
   waiting to send, the order supersededEntries (storage.js) and the report use. The entries store is in entry ID
   order, so they're put in receipt order first. */
export function newestEntry(entries) {
  const byReceipt = (a, b) => !!a.pending - !!b.pending || (a.sequence ?? 0) - (b.sequence ?? 0);
  let newest = null;
  for (const entry of [...(entries || [])].sort(byReceipt)) {
    if (!newest || Date.parse(entry.occurred_at) >= Date.parse(newest.occurred_at)) newest = entry;
  }
  return newest;
}
function newestIn(stage, kind, entries) {
  return newestEntry((entries || []).filter(entry => entry?.kind === kind && entry?.data?.measurement_stage === stage));
}
/* The readings a reminder that asks for several still needs in its stage, in the order it asks for them: RECORD puts
   the cursor in the first. Empty for a reminder that asks for one. */
export function reminderStillNeeded(target, entries) {
  return (target?.needs || []).filter(kind => !newestIn(target.stage, kind, entries));
}
/* What this brew already has for a reminder, so the line can say "✓ pH 5.31 recorded" instead of offering RECORD
   again: the recipe's hop once recorded, or the newest reading of the kind the reminder asks for in its stage (any
   reading, when it names none). A reminder that asks for several readings has them only once each is saved there,
   and gets the newest of each, in the order it asks for them. BrewScribe still doesn't answer the prompt; that stays
   with Brew Day. */
export function reminderRecorded(target, entries) {
  if (!target) return null;
  if (target.needs) {
    const found = target.needs.map(kind => newestIn(target.stage, kind, entries));
    return found.every(Boolean) ? found : null;
  }
  let newest = null;
  for (const entry of entries || []) {
    const data = entry?.data || {};
    const matches = target.hop ? String(data.recipe_hop_key ?? data.recipe_addition_key ?? "").endsWith(`:${target.hop}`)
      : data.measurement_stage === target.stage &&
        (target.kind || target.focus ? entry.kind === (target.kind || target.focus) : READINGS.includes(entry.kind));
    if (matches && (!newest || Date.parse(entry.occurred_at) > Date.parse(newest.occurred_at))) newest = entry;
  }
  return newest;
}

/* The page's <meta name="brewscribe-craftbeerpi">: where CraftBeerPi serves /ws, relative to BrewScribe.
   Empty when BrewScribe runs on its own, with no Brew Day to link to or listen to. */
export function craftBeerPiRoot(content, base) {
  const value = String(content ?? "").trim();
  if (!value || value.includes("{{")) return null;
  try { return new URL(value, base); } catch { return null; }
}
/* Brew Day at its own "#/" address, on the page CraftBeerPi's "/" sends the browser on to (its index_url setting), as
   the server put it in <meta name="brewscribe-brew-day">. Linking to that page rather than to "/" lets the browser
   switch to an open Brew Day tab without reloading it, which would drop anything half-typed there. Without the
   setting, CraftBeerPi's "/" still gets there, by way of a reload. */
export function brewDayURL(root, page, base) {
  const value = String(page ?? "").trim();
  let url = null;
  if (value && !value.includes("{{")) {
    try { url = new URL(value, base); } catch { url = null; }
  }
  url ??= new URL(root);
  url.hash = "/";
  return url.href;
}
export function alarmSocketURL(root) {
  const url = new URL("ws", root);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.hash = "";
  return url.href;
}

/* "#stage=mash_end" opens that stage, "&focus=ph" also puts the cursor in pH, and "#now" just shows BrewScribe. "#past"
   opens Past brews, and "#brew=<day_id>" one brew: brew is its ID in lowercase canonical form, or "" when the link's ID
   isn't a UUID. Anything else after the # is the page's own (its skip and jump links), so it isn't a stage link: null. */
export function stageLink(hash, stageIds) {
  const text = String(hash ?? "").replace(/^#/, "");
  if (text === "now") return {now: true};
  if (text === "past") return {past: true};
  if (text.startsWith("brew=")) return {brew: canonicalUuid(new URLSearchParams(text).get("brew"))};
  if (!text.startsWith("stage=")) return null;
  const params = new URLSearchParams(text), stage = params.get("stage") ?? "", focus = params.get("focus") ?? "";
  return {stage, known: stageIds.includes(stage), focus: LINK_FOCUS.includes(focus) ? focus : ""};
}
/* A UUID however it's spelled (either case, with or without hyphens, braces or "urn:uuid:"), written as BrewScribe's
   server writes brew IDs: lowercase, with hyphens. "" for anything that isn't a UUID. */
export function canonicalUuid(value) {
  const hex = String(value ?? "").trim().toLowerCase().replace(/^urn:/, "").replace(/^uuid:/, "")
    .replace(/^\{|\}$/g, "").replaceAll("-", "");
  return /^[0-9a-f]{32}$/.test(hex)
    ? `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}` : "";
}

export function emptyAlarms() {
  return {connected: false, lostAt: null, step: "", prompts: [], notices: []};
}
// What was showing stays, marked as no longer live, with the time the link dropped (null if it never connected).
export function alarmsDisconnected(state, now = Date.now()) {
  return state.connected ? {...state, connected: false, lostAt: now} : state;
}
const text = value => String(value ?? "").trim();
// Titles in capitals, as Brew Day shows them, except pH, which is never PH.
export function shout(title) {
  return text(title).toUpperCase().replace(/\bPH\b/g, "pH");
}
// The current step as Brew Day reads it: the one running, else a stopped or failed one, else the next not started.
function currentStep(steps) {
  const first = statuses => steps.find(step => statuses.includes(step?.status));
  return text((first(["A"]) ?? first(["S", "E"]) ?? first(["I"]))?.name);
}

/* One message from CraftBeerPi's /ws, the same ones Brew Day's title bar is built from. A prompt (a notification
   with buttons) stays until CraftBeerPi retires it: answered in Brew Day, or no longer needed. Errors and warnings
   stay until dismissed here, or OK'd in Brew Day. The recipe's steps (sent as a page connects, and as they change) say
   which step is current. Anything else returns the same state, so callers can skip redrawing. */
export function alarmUpdate(state, message) {
  if (!message || typeof message !== "object") return state;
  const {topic} = message;
  if (topic === "connection/success") return state.connected ? state : {...state, connected: true, lostAt: null};
  if (topic === "step_update" || topic === "mash_profile_update") {
    const steps = topic === "step_update" ? message.data : message.data?.steps;
    if (!Array.isArray(steps)) return state;
    const step = currentStep(steps);
    return step === state.step ? state : {...state, step};
  }
  if (topic === "notification_seen") {
    return retireNotices(state, new Set((Array.isArray(message.data) ? message.data : []).map(String)));
  }
  if (topic === "notification_waiting" || topic === "notification_retired") {
    const keep = topic === "notification_waiting"
      ? new Set((Array.isArray(message.data) ? message.data : []).map(String))
      : null;
    const prompts = state.prompts.filter(prompt => keep ? keep.has(prompt.id) : prompt.id !== String(message.id ?? ""));
    const next = prompts.length === state.prompts.length ? state : {...state, prompts};
    return keep ? next : retireNotices(next, new Set([text(message.id)].filter(Boolean)));
  }
  // CraftBeerPi's own spelling of the topic.
  if (topic !== "notifiaction") return state;
  const id = text(message.id), title = text(message.title), body = text(message.message);
  const tone = text(message.type).toLowerCase();
  if (Array.isArray(message.action) && message.action.length) {
    if (!id || state.prompts.some(prompt => prompt.id === id)) return state;
    // A word the core tells this notification by, whatever its words say: "hop-3" for the boil's third hop.
    const kind = text(message.kind);
    return {...state, prompts: [...state.prompts, {id, title, message: body, type: tone, ...(kind ? {kind} : {})}]};
  }
  if (tone !== "error" && tone !== "warning") return state;
  // A repeat in the same words is shown once, as Brew Day shows it, but its id is kept: an OK there retires each copy.
  const same = state.notices.findIndex(notice => notice.tone === tone && notice.title === title && notice.message === body);
  if (same >= 0) {
    const notice = state.notices[same];
    if (!id || notice.ids.includes(id)) return state;
    const notices = [...state.notices];
    notices[same] = {...notice, ids: [...notice.ids, id].slice(-REMEMBERED_COPIES)};
    return {...state, notices};
  }
  const notice = {key: `${tone}:${id || `${title}\n${body}`}`, tone, title, message: body, ids: id ? [id] : []};
  return {...state, notices: [...state.notices, notice].slice(-KEPT_NOTICES)};
}
/* A warning or error OK'd in Brew Day goes here too. CraftBeerPi retires each copy in the same words by id, with
   notification_retired, and lists those seen since it started to a page that connects, with notification_seen, so a
   tab asleep when the OK came still drops them. Only a CraftBeerPi core that tells pages when a warning is OK'd sends
   these. One OK answers every copy, but CraftBeerPi forgets the oldest of a long-repeating warning, so the newest copy
   decides: a line goes once that is retired, and a copy that arrives after the OK keeps it showing. */
function retireNotices(state, retired) {
  if (!retired.size) return state;
  let changed = false;
  const notices = [];
  for (const notice of state.notices) {
    const ids = notice.ids.filter(id => !retired.has(id));
    if (ids.length === notice.ids.length) notices.push(notice);
    else {
      changed = true;
      if (!retired.has(notice.ids.at(-1))) notices.push({...notice, ids});
    }
  }
  return changed ? {...state, notices} : state;
}
export function dismissNotice(state, key) {
  const notices = state.notices.filter(notice => notice.key !== key);
  return notices.length === state.notices.length ? state : {...state, notices};
}

// CraftBeerPi's words for a Brew Day timer that has run out (TimersController._finish), as Brew Day's screen reads them.
const TIMER_RAN_OUT = /^The \d+(?::\d\d){1,2} timer has run out\.$/;
/* In Brew Day's title-bar order, the most urgent first, so both tabs show the same thing first and a hop alert never
   waits behind a reminder. Oldest first within each:
   CraftBeerPi's errors; a timer that has run out; what the brew waits on, a question sent as a warning or an error
   (a hop to add, Resume brew?, the hold before the boil) or the current step's own (the sparge's, a NotificationStep's);
   warnings without buttons; then everything else, which holds nothing up: BrewScribe's reminders, Check mash pH,
   Brewing Complete. A reminder that asks for a reading, or a hop alert, has a target: the stage RECORD opens. */
export function alarmQueue(state) {
  const rank = prompt => TIMER_RAN_OUT.test(prompt.message) ? 0
    : prompt.type === "warning" || prompt.type === "error" || (!!state.step && prompt.title === state.step) ? 1 : 2;
  const prompts = state.prompts.map((prompt, index) => ({rank: rank(prompt), index, item: {...prompt,
    key: `prompt:${prompt.id}`, tone: "prompt", target: reminderTarget(prompt.title) ?? hopTarget(prompt.title, prompt.message, prompt.kind)}}))
    .sort((a, b) => a.rank - b.rank || a.index - b.index);
  return [
    ...state.notices.filter(notice => notice.tone === "error"),
    ...prompts.filter(prompt => prompt.rank < 2).map(prompt => prompt.item),
    ...state.notices.filter(notice => notice.tone === "warning"),
    ...prompts.filter(prompt => prompt.rank === 2).map(prompt => prompt.item),
  ];
}
