import {
  openDatabase, localState, sourceId, selectDay, startDay, addEntries, changeDay, initializeBrewDayNavigation,
  acknowledge, mergeSnapshot, cacheVessels, cacheRecipe, dismissPrompt, uuid,
  rememberVessel, vesselChoiceKey, saveInstrumentSetup, rememberContext, cacheTemperatureUnit, cacheClockFormat, savePreferredVolumeUnit, savePreferredGravity, saveEquipmentRoles,
  confirmRecipeLink, keepLevel, keepLog,
  rememberIngredientShortcut, resetIngredientShortcuts, supersededEntries,
} from "./storage.js";
import {availableRecipe, brewAgain, recipeIdentity, currentRecipeContext, stageRecipePrompt, worksheetNavigation, recipeHopsForStage, recipeFiningsForStage, recipeStepPhase} from "./recipe.js";
import {equipmentRoles, defaultVessel, recipeVessel, vesselOptionLabel} from "./vessels.js";
import {flowTrend, dilutionWater, refractometerEstimate, gravityScales, parseQuantity, quantityHasUnit, QuantityError, waterAdditions, additionPreset, waterShortcutNames, sampleTemperatureWarning, gravityScaleWarning, formatDuration, recipeQuantityText, fixed3, ogAgainstPlan, ogText, readingSg, readingNumber, PH_DECIMALS, mashPhTarget, DEFAULT_CLOCK_FORMAT, readClockFormat, stampText, timeOfDay, decimalPlaces, spargeWater, SPARGE_WATER} from "./math.js";
import {alarmQueue, alarmSocketURL, alarmUpdate, alarmsDisconnected, brewDayURL, craftBeerPiRoot, dismissNotice, emptyAlarms, newestEntry, reminderRecorded, reminderStillNeeded, shout, stageLink} from "./alarms.js";
import {beerSmithIntro, brewCounts, brewTime, countWords, countingChange, leaveOutEffect, newestFirst, statusText} from "./history.js";

const $ = id => document.getElementById(id);
const base = new URL("./", import.meta.url);
// Where CraftBeerPi serves /ws, and Brew Day unless the page names it; null when BrewScribe runs on its own.
const craftBeerPi = craftBeerPiRoot(document.querySelector('meta[name="brewscribe-craftbeerpi"]')?.content, base);
const clockId = uuid();
let db, device, selected, syncPromise;
let browsingBrewDays = false;
/* Past brews: the server's list with each brew's figures (GET api/history), why it couldn't be had ("offline" when
   BrewScribe's server can't be reached), the finished brews it was asked for, and the open Leave out… form with its
   typed reason and the entry ID that saving it uses, kept so a retry can't leave a brew out twice. */
let pastBrews = null, pastBrewsProblem = "", pastBrewsFor = "", pastBrewsLoading = false, pastBrewsSaving = false;
let pastBrewDays = [], leaveOutOpen = "", leaveOutReason = "", leaveOutEntry = "";
let temperatureCapture, temperatureCaptureFor = "", temperatureCaptureError = "";
const offlineMessage = "BrewScribe server: offline or interrupted. Sending will retry automatically.";
let connectionUnavailable = navigator.onLine === false, waterUnitDefault = "g";
let connection = connectionUnavailable ? offlineMessage : "BrewScribe server: not connected yet.";
let quantityGuard = "", presetOnlyName = "", restoredDay, contextWarning = "", preferredTemperatureUnit = "";
let temperatureSettingError = "";
/* CraftBeerPi's clock setting, which every time of day on this page follows: as last read from BrewScribe's server
   (GET api/settings, at each sync) and kept on this device, so it holds offline. 24-hour until one has been read. */
let clockFormat = DEFAULT_CLOCK_FORMAT;
let nativeReminder, nativeReminderError = "";
// What Brew Day is waiting for, from CraftBeerPi's /ws; and this brew's entries, to tell what's already recorded.
let alarms = emptyAlarms(), alarmSocket, alarmTimer, alarmTries = 0, alarmChecked = false, alarmListOpen = false;
let openBrewEntries = [];
const announcedAlarms = new Set();
let recordedRecipeAdditions = new Set();
let quantityOriginUnit = "";
let quantityExplicitUnits = {};
let preferredVolumeUnit = "us_gal";
let preferredGravity = {instrument: "refractometer", scale: "brix"};
let vessels = [], vesselsRefreshed = false, vesselError = "";
let recipeRefreshed = false, recipeError = "", recordingPrompt, manualStage;
let gravityPreview, instrumentSetup, canRecord = false, saving = false;
let gravityOrigin;
let volumeReadings = [];
let lastDayView, errorSource, savingSetup = false;
let recipePrompts = [];
let mashVessel, additionTargetSignature;
// The vessel list stays closed while the stage settles the vessel; Change opens it beside Total volume or on additions
// until the stage changes.
let vesselListOpen = false, vesselListHome = "volume", vesselListContext = "";
let equipmentSetupDirty = false;
let activeRecipeLink, recipeForFollowing, followingStep, contextRecipeLinkId = "";
// Each open brew's plan from its recipe file, as the server last sent it: {og, top_up, boil_litres, sparge_litres,
// yeasts} or null, by brew.
let recipePlans = {};
/* The HLT's level before the sparge that BrewScribe's server keeps for each brew until the level after, given here or in
   Brew Day, as the server last sent it: {entry_id, value, unit, vessel, vessel_id, source_id, given_at} or null. */
let keptLevels = {};
// The open brew's kept level, for its reminders.
let openKeptLevel = null;
/* Another brew begun in the selected log after its recipe ran to the end there (brewAgain), while the brewer hasn't
   said to keep using the log for it: {dayId, finished, started, name}, name being the new log's, or null. */
let newBrew = null;
/* The brew log (renderBrewLog): the log it last drew, the rows opened in it, and how many entries have come in below
   while the brewer reads further up. */
let logDay = "";
const openLogRows = new Set();
let logNewer = 0;
/* Counts stage choices (and pauses or unlinks of recipe following), each counted as its storage write starts. A redraw
   notes it as its storage read starts, and the browser applies the two in that order, so a redraw that read before a
   choice knows its copy is old and leaves the stage alone. Otherwise a refresh landing between a choice and its write
   would put the page back on CraftBeerPi's step and hold it there. */
let contextGeneration = 0;
let expectedHops = [], expectedFinings = [], expectedHopContext = "";
let reportView = {key: "", dayId: "", loaded: false, blocked: false, offline: false};
let reportTimer;
let reportResizeObserver;
let followingRecipe = false, recipeFollowNotice = "", followResumesAtNextStep = false;
// Set when following the recipe opens another stage, so the page can bring that stage into view once it's drawn.
let followMoved = false;
let waterReturnContext;
// The part of the sticky top that scrolls away on a phone or narrower window (see updateNavigationHeight).
let topScrollAway = 0;
// What Clear last emptied, for Undo clear (see offerUndoClear).
let clearedReadings, clearedTimer;
/* How Sparge water asks for its volume: "levels", the HLT's levels before and after the sparge, or "typed", the volume
   typed as it is. It's kept with the stage's unsaved fields. */
let spargeMode = "levels";
/* Whether a level box at Sparge water has been left (its change) since the levels were last fine. A level after that
   isn't lower is said only then, never while it's still being typed, and it goes as soon as the levels are put right. */
let levelsLeft = false;
const activeReadingPointers = new Set();
const renderKeys = new Map();
const readingControls = new Map();
const saveReceipts = new Map();
const drafts = new Map();
const stageContexts = new Map();
const sequenceRows = new Map();
const gravityEquivalentIds = ["gravity-equivalent-1", "gravity-equivalent-2"];
// The HLT's levels before and after the sparge, which Sparge water works its volume out from.
const levelIds = ["level-before", "level-after"];
const readingFields = ["volume", ...levelIds, "gravity", ...gravityEquivalentIds, "ph", "gravity-temperature", "ph-temperature"];
const draftFields = [...readingFields, "note", "amount", "addition-name", "hop-name", "hop-amount", "alpha-acid"];
const draftPreferences = ["instrument", "scale", "volume-unit", "gravity-temperature-unit", "ph-temperature-unit"];
const kindNames = {ph: "pH", volume: "volume", gravity: "gravity", addition: "addition", note: "note"};
const activityNames = {lifecycle: "Brew log", step: "Recipe", equipment: "Equipment",
  volume: "Volume", gravity: "Gravity", ph: "pH", addition: "Addition", note: "Note", withdrawal: "Withdrawn",
  history: "Past brews"};
// How long Undo is offered after a save or a Clear.
const UNDO_MS = 10000;
const lifecycleLabels = {
  started: "Brew log started", finished: "Brew log closed", resumed: "Brew log resumed",
  interruption_detected: "Brew log interrupted", interrupted: "Brew log interrupted",
};
const stepStates = {I: "not started", A: "active", S: "stopped", D: "done", E: "error"};
const manualCheckpoints = [
  {id: "strike_water", name: "HLT water prep", guidance: "Initial water treatments go in the HLT. Record only what you added; shortcuts never choose a dose."},
  {id: "mash_start", name: "Early mash", guidance: "Check mash pH about 15 minutes after mixing grain and water, not immediately at dough-in."},
  {id: "mash_end", name: "End of mash", guidance: "Check mash pH again before mash-out or transfer."},
  {id: "sparge_water", name: "Sparge water",
    guidance: "Read the HLT's level before the sparge starts and again when it ends. BrewScribe saves the difference as the sparge water."},
  {id: "first_runnings", name: "First runnings",
    guidance: "Once wort is flowing into the boil kettle, take a separate sample of the incoming stream before it mixes with collected wort."},
  {id: "last_runnings", name: "Last runnings",
    guidance: "Check the incoming stream before finishing collection, while you can still decide whether to continue. Do not substitute mixed-kettle pH."},
  {id: "pre_boil", name: "Before boil"},
  {id: "boil", name: "Boil"},
  {id: "post_boil", name: "After boil"},
  {id: "transfer", name: "Final volume / transfer"},
];

function contextId() {
  return recordingPrompt
    ? `recipe:${recordingPrompt.prompt_id}:${recordingPrompt.measurement_stage || ""}`
    : manualStage ? `manual:${manualStage.id}`
      : followingStep ? `recipe-step:${activeRecipeLink?.entry_id}:${followingStep.id}` : "general";
}
/* The worksheet a draft and its Save receipt belong to: one per stage, however it was reached (following the
   recipe, a reminder, Previous/Next or the list), so After boil never has two. A recipe step without a stage, and a
   general entry, are each their own. */
function worksheetKey() {
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  return vesselChoiceKey(selected, stage ? `stage:${stage}` : contextId());
}
function setText(id, content) {
  if ($(id).textContent !== content) $(id).textContent = content;
}
function defaultBrewName(recipe, when = new Date()) {
  return `${recipe?.name?.trim() || "Brew"} · ${new Intl.DateTimeFormat(undefined, {month: "short", day: "numeric"}).format(when)}`;
}
function startRecipe(loaded) {
  return $("start-use-recipe").checked && availableRecipe(loaded) ? loaded : undefined;
}
function renderBrewNameDefault(loaded) {
  setText("brew-name-default", `Leave it blank to call it "${defaultBrewName(startRecipe(loaded))}".`);
}
function renderTemperatureCapture(day) {
  const active = day && day.status !== "finished" ? day.day_id : "";
  const visible = !browsingBrewDays && day?.status !== "finished";
  $("temperature-capture").hidden = !visible;
  if (!visible) return;
  const current = temperatureCapture && temperatureCaptureFor === active && !connectionUnavailable;
  const sources = current ? temperatureCapture.sources : [];
  const warnings = current ? temperatureCapture.warnings : [];
  const lost = sources.filter(source => source.available && !source.starting_interval_retained);
  // Readings CraftBeerPi has already deleted can't come back and need nothing from the brewer now, so a lost start on
  // its own is said plainly, not in amber. Anything else wrong as well keeps the warning.
  const startLostOnly = !!current && temperatureCapture.state === "warning" && lost.length > 0 &&
    warnings.length === lost.length && sources.every(source => source.available && source.unit !== "unknown");
  const state = !current ? "unknown" : startLostOnly ? "start-lost" : temperatureCapture.state;
  const lostFor = lost.length === sources.length ? ""
    : ` for ${new Intl.ListFormat("en", {type: "conjunction"}).format(lost.map(source => source.label))}`;
  const messages = {
    not_configured: "No temperature capture configured. Manual readings and additions still save.",
    unavailable: "Temperature logs are unavailable. This brew may have no archived temperatures.",
    "start-lost": `Temperatures from the start of this brew are gone${lostFor}: CraftBeerPi has already deleted its oldest log files. Finish still saves the rest, with all your entries.`,
    warning: "Some temperature logs need a look: see Source details. Your entries are safe.",
    waiting: "Temperature logs found. No new readings logged for this brew yet.",
    available: active ? "New temperature readings are being logged for this brew. Finish saves them with it."
      : "Temperature logs are available for the next brew.",
    unknown: connectionUnavailable ? "Offline: temperature-log sources cannot be verified. Local entries are kept."
      : temperatureCaptureError || "Temperature-log sources have not been checked.",
  };
  $("temperature-capture").dataset.state = state;
  setText("temperature-capture-state", messages[state]);
  // One line per probe, saying everything known about it.
  paint("temperature-capture-sources", sources, list => {
    for (const source of sources) {
      const item = document.createElement("li");
      item.textContent = [
        source.label,
        {c: "°C", f: "°F"}[source.unit] || "unit not known",
        source.available ? "log file found" : "no log file found",
        ...(source.available && !source.starting_interval_retained ? ["start of this brew already deleted"] : []),
      ].join(" · ");
      list.append(item);
    }
  });
  // A lost start is already on its probe's line; any other warning is listed as the server words it.
  const otherWarnings = startLostOnly ? [] : warnings;
  paint("temperature-capture-warnings", otherWarnings, list => {
    for (const warning of otherWarnings) {
      const item = document.createElement("li");
      item.textContent = warning;
      list.append(item);
    }
  });
}
function paint(id, signature, build) {
  const key = JSON.stringify(signature);
  if (renderKeys.get(id) === key) return;
  renderKeys.set(id, key);
  $(id).replaceChildren();
  build($(id));
}
function stageName(id) {
  return id === "mash" ? "During mash (earlier entry)"
    : manualCheckpoints.find(stage => stage.id === id)?.name || id;
}
function isRunnings() {
  return ["first_runnings", "last_runnings"].includes(recordingPrompt?.measurement_stage || manualStage?.id);
}
function isMash() {
  return ["mash_start", "mash_end", "mash"].includes(recordingPrompt?.measurement_stage || manualStage?.id);
}
function atSpargeWater() {
  return (recordingPrompt?.measurement_stage || manualStage?.id) === SPARGE_WATER;
}
// Sparge water worked out from the HLT's levels, rather than typed as a volume.
function usingLevels() {
  return atSpargeWater() && spargeMode === "levels";
}
// The box a volume goes in: the HLT's level before the sparge at Sparge water, else the volume's own.
function readingBox(id) {
  return id === "volume" && usingLevels() ? "level-before" : id;
}
// A level the server says it keeps, or null for anything that isn't one.
function validKeptLevel(level) {
  return level && typeof level.value === "number" && Number.isFinite(level.value) && ["us_gal", "l"].includes(level.unit) &&
    typeof level.given_at === "string" ? level : null;
}
// The HLT's level before the sparge that BrewScribe's server keeps for this open brew, given here or in Brew Day, or null.
function keptLevel() {
  return canRecord ? validKeptLevel(keptLevels[selected]) : null;
}
// Whether the Before box shows the kept level, untouched: it's BrewScribe's, not something typed in this tab.
function keptLevelShown() {
  const box = $("level-before");
  return box.dataset.kept !== undefined && box.value === box.dataset.kept;
}
// What's typed in a box in this tab: the Before box showing the kept level holds nothing typed, nor the SG box holding
// "1.0" alone (sgStartOnly).
function typedValue(id) {
  return (id === "level-before" && keptLevelShown()) || sgStartOnly($(id)) ? "" : $(id).value;
}
/* An SG always starts "1.0", so the SG box, empty with no gravity typed in any scale, gets "1.0" as the cursor goes in,
   and the brewer types the rest: "40" for 1.040. "1.0" alone in the SG box is no reading however it got there (given,
   deleted back to or typed), and the cursor leaving empties it; "1.000" typed in full is a reading. The browser does
   the typing, selections included. BrewScribe steps in only where a number box can't do what's meant: the beforeinput
   and input listeners on the gravity boxes, below. */
const SG_START = "1.0";
// The SG box and the digit just put after its "1.0": a point typed next is the point of a figure typed in full.
let sgPoint;
const gravityBoxes = () => [$("gravity"), ...gravityEquivalentIds.map(id => $(id))];
function isSgBox(input) {
  if (input?.id === "gravity") return $("scale").value === "sg";
  return gravityEquivalentIds.includes(input?.id) && input.dataset.scale === "sg";
}
function sgBox() {
  return gravityBoxes().find(isSgBox);
}
function sgStartOnly(input) {
  return !!input && input.value === SG_START && isSgBox(input);
}
// Gives the SG box its "1.0" while the cursor is in it and no gravity is typed in any scale.
function startSg(input) {
  if (!isSgBox(input) || document.activeElement !== input || !canRecord || saving ||
      gravityBoxes().some(box => box.value || box.validity.badInput)) return;
  input.value = SG_START;
  // A click, tap or Tab can leave the cursor before the "1.0", or select it: putting it in again puts the cursor after.
  const toEnd = () => {
    if (sgStartOnly(input) && document.activeElement === input) { input.value = ""; input.value = SG_START; }
  };
  setTimeout(toEnd);
  input.addEventListener("click", toEnd, {once: true});
  syncGravityScales();
}
/* The kept level in the Before box at Sparge water while nothing is typed there, and gone from it once nothing is kept.
   It shows only in its own unit, as BrewScribe never converts a level: in another one the line under the levels says
   how to use it. A new kept level replaces the one shown, but none is put in a box the brewer has emptied while the
   cursor is still there. Called as the page is drawn and when the unit changes, never as a box is typed in. */
function showKeptLevel() {
  const box = $("level-before"), kept = atSpargeWater() ? keptLevel() : null, shown = keptLevelShown();
  const fits = !!kept && kept.unit === $("volume-unit").value;
  if (shown) {
    if (fits && Number(box.value) === kept.value) return;
    box.value = "";
  }
  delete box.dataset.kept;
  if (!fits || box.value || box.validity.badInput || !shown && document.activeElement === box) return;
  box.value = box.dataset.kept = String(kept.value);
  // In the box's own unit, so it never reads as a number typed before the unit changed.
  const control = readingControls.get("level-before");
  control.unit = control.originUnit = readingRange("level-before").label;
  control.unitChanged = false;
}
function waterTreatmentPhase() {
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  if (stage === "strike_water") return "strike_water";
  const type = followingStep?.type || recipeForFollowing?.steps?.find(step => step.id === recordingPrompt?.step_id)?.type;
  return isMash() || type === "MashInStep" ? "mash" : "";
}

function updatePhaseLayout() {
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  const phase = waterTreatmentPhase();
  const hopPhase = stage === "boil" || expectedHops.length > 0;
  $("phase-recipe-plans").hidden = !expectedHops.length && !expectedFinings.length;
  const primary = $(hopPhase ? "hops-area" : "additions-area");
  const secondary = $(hopPhase ? "additions-area" : "hops-area");
  const primaryHost = $(phase && !hopPhase ? "phase-water-shortcuts" : "phase-additions-slot");
  if (primary.parentElement !== primaryHost) {
    const focused = document.activeElement;
    primaryHost.append(primary);
    $("secondary-entries").prepend(secondary);
    if (primary.contains(focused) || secondary.contains(focused)) focused.focus({preventScroll: true});
  }
  $("phase-recording").dataset.additionsOpen = String(primary.open);
  if (!$("additions-area").open && document.body.dataset.editingForm === "addition-form") {
    delete document.body.dataset.editingForm;
  }
  const desktop = matchMedia("(min-width: 1001px)").matches;
  // On a phone or narrower window the mash's acid form follows the readings and the note, as it does on a monitor:
  // pH first, then the acid actually added. The notices stay under the stage title.
  const waterAfterReadings = !desktop && phase === "mash";
  const support = (phase === "mash"
    ? ["phase-water-shortcuts", "stage-guidance", "ph-reminder-status", "retry-reminder"]
    : ["stage-guidance", "ph-reminder-status", "retry-reminder", "phase-water-shortcuts"])
    .filter(id => !waterAfterReadings || id !== "phase-water-shortcuts").map($);
  const historyHost = desktop ? $("composer").querySelector(".section-heading") : $("stage-navigation");
  if ($("jump-history").parentElement !== historyHost) historyHost.append($("jump-history"));
  const target = $(desktop ? phase === "strike_water" ? "step-support" : "phase-additions-slot" : "stage-navigation");
  if (support.some(node => node.parentElement !== target) ||
      waterAfterReadings && $("phase-water-shortcuts").parentElement !== $("phase-additions-slot") ||
      desktop && (phase === "strike_water"
      ? target.firstElementChild !== support[0] : target.lastElementChild !== support.at(-1))) {
    const focused = document.activeElement;
    if (desktop && phase === "strike_water") target.prepend(...support);
    else if (desktop) target.append(...support);
    else for (const node of support) target.insertBefore(node, target.querySelector(".reading-jumps"));
    if (waterAfterReadings) $("phase-additions-slot").append($("phase-water-shortcuts"));
    if ([...support, $("phase-water-shortcuts")].some(node => node.contains(focused))) focused.focus({preventScroll: true});
  }
  // On a phone the reading shortcuts come right after what's said about the stage, before its notices.
  if (!desktop) {
    const jumps = $("stage-navigation").querySelector(".reading-jumps");
    if ($("other-drafts").nextElementSibling !== jumps) $("other-drafts").after(jumps);
  }
  const host = phase ? $("phase-water-shortcuts") : $("addition-shortcuts");
  if ($("water-presets").parentElement !== host) host.append($("water-presets"));
  if (phase && !hopPhase && $("water-presets").nextElementSibling !== primary) {
    primary.before($("water-presets"));
  }
  $("phase-water-shortcuts").hidden = !phase;
  setText("water-shortcuts-description", phase === "mash"
    ? "Mash pH first, then acid actually added."
    : "Initial water treatments — HLT, not the mash.");
  $("open-water-preparation").hidden = phase !== "mash" || !canRecord;
  $("open-water-preparation").disabled = saving;
  setText("additions-heading", phase === "strike_water" ? "Initial HLT water treatment"
    : phase === "mash" ? "Mash pH adjustment" : "Treatments & additions");
  // Following's state and its button sit in the top bar on a monitor, and under the stage title on a phone.
  const followHost = desktop ? $("stage-now") : $("stage-navigation");
  if ($("follow-control").parentElement !== followHost) {
    const focused = document.activeElement;
    if (desktop) followHost.append($("follow-control"));
    else $("stage-position").after($("follow-control"));
    if ($("follow-control").contains(focused)) focused.focus({preventScroll: true});
  }
  // HLT treatments from another stage: a way back to that stage beside the HLT form's quantity, wherever you are.
  if (phase !== "strike_water" || waterReturnContext?.dayId !== selected) waterReturnContext = undefined;
  $("water-return").hidden = !waterReturnContext || !canRecord;
  $("water-return").disabled = saving;
  setText("water-return", waterReturnContext ? `Back to ${waterReturnContext.place}` : "");
  setText("jump-addition", hopPhase ? "Hops" : "Additions");
  $("jump-addition").href = hopPhase ? "#hop-name" : "#addition-name";
  const order = phase === "mash" ? ["ph", "volume", "gravity"] : ["volume", "gravity", "ph"];
  const groups = $("volume-group").parentElement;
  if ([...groups.children].map(node => node.id).join() !== order.map(id => `${id}-group`).join()) {
    for (const id of order) groups.append($(`${id}-group`));
  }
}

function renderIngredientShortcuts(state) {
  const primary = waterShortcutNames(waterTreatmentPhase() || recordingPrompt?.measurement_stage || manualStage?.id, state.ingredientShortcuts);
  const extra = waterAdditions.filter(preset => !primary.includes(preset.name)).map(preset => preset.name);
  for (const [id, names, fromMore] of [["water-presets", primary, false], ["extra-presets", extra, true]]) {
    paint(id, names, container => {
      for (const name of names) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary";
        button.textContent = name === "Water" ? "Extra water" : name;
        button.addEventListener("click", () => run(async () => {
          const target = worksheetKey();
          setWaterIngredient(name);
          presetOnlyName = name;
          $("additions-area").open = true;
          stashDraft(false);
          if (fromMore) {
            await rememberIngredientShortcut(db, name);
            await render();
            if (worksheetKey() !== target) return;
            $("more-ingredients").open = false;
            setText("ingredient-shortcut-status", waterTreatmentPhase() === "mash" &&
              !waterShortcutNames("mash", [name]).includes(name)
              ? `${name} is remembered for HLT water preparation. This entry still targets the vessel shown above.`
              : `${name} is remembered on this browser. No amount or bottle strength was remembered.`);
          }

          updateDraftNotice();
          focusReading($("amount"), waterTreatmentPhase() ? "nearest" : "center");
        }, $("addition-form")));
        container.append(button);
      }
    });
  }
  $("reset-ingredient-shortcuts").hidden = !state.ingredientShortcuts.length;
}

function renderRecipeChoices(items, prefix, kind, form) {
  const hops = kind === "hops";
  $(`${prefix}-plan`).hidden = !items.length;
  setText(`${prefix}-source`, items.some(item => !item.error)
    ? `Record recipe ${hops ? "hops" : "fining"} — one click` : `Recipe ${hops ? "hop" : "fining"} instruction`);
  const instructions = [...new Set(items.map(item => item.instruction).filter(Boolean))];
  setText(`${prefix}-instruction`, instructions.join(" "));
  $(`${prefix}-instruction`).hidden = !instructions.length;
  setText(`${prefix}-status`, hops
    ? "Record after adding. Use Hops → Other for another amount or packet details."
    : "Tablets, not hops. Record after adding, or use Treatments & additions for a different dose.");
  paint(`${prefix}-choices`, [items, [...recordedRecipeAdditions], canRecord, saving], container => {
    for (const item of items) {
      if (item.error) {
        const note = document.createElement("p");
        note.className = "muted";
        note.textContent = `${item.text} — ${item.error}`;
        container.append(note);
        continue;
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.dataset.recipeKey = item.key;
      const repeated = items.filter(other => other.name === item.name &&
        other.quantity_input === item.quantity_input).length > 1;
      const slot = item.key.split(":").at(-1).replace(/^Hop_(\d+)_text$/, hops ? "Hop $1" : "Addition $1");
      const recorded = recordedRecipeAdditions.has(recipeAdditionMark(item.key, item.name));
      const quantity = hops ? item.quantity_input : `${item.amount} ${unit(item.unit, item.amount)}`;
      const timing = item.recipe_minutes !== undefined
        ? item.recipe_minutes === 0 ? "Recipe: end of boil"
          : `Recipe: ${item.recipe_minutes} min before boil ends`
        : item.kind === "first_wort" ? "First wort (recipe)" : "";
      button.textContent = `${recorded ? "\u2713 Recorded: " : "Record "}${item.name} · ${quantity}${repeated ? ` (${slot})` : ""}`;
      if (timing) {
        const label = document.createElement("span");
        label.className = "recipe-choice-timing";
        label.textContent = timing;
        button.append(label);
      }
      button.disabled = !canRecord || saving;
      if (recorded) button.setAttribute("aria-disabled", "true");
      button.title = recorded ? "This recipe addition is already recorded. Use Other for an additional dose."
        : `Record ${item.quantity_input} ${item.name} as actually added, from ${item.step_name}.${timing ? ` ${timing}.` : ""}`;
      button.addEventListener("click", () => { if (!recorded) run(() => saveEntries([kind], item), $(form)); });
      container.append(button);
    }
  });
}

/* A recipe hop or fining counts as recorded when this recipe link has an entry from the same slot naming the same
   ingredient. Another ingredient put in the slot in CraftBeerPi since (a hop swapped mid-brew) is still to record. */
const recipeAdditionMark = (key, name) => JSON.stringify([key, name]);
function renderRecipeAdditions(entries) {
  const resets = new Map(), steps = recipeForFollowing?.steps || [];
  let resetAll = 0;
  for (const entry of entries) {
    const {event, step} = entry.data;
    if (entry.kind !== "step" || event !== "step_state_observed" || step?.status !== "I") continue;
    if (step.id === steps[0]?.id) resetAll = Math.max(resetAll, entry.sequence);
    else resets.set(step.id, Math.max(resets.get(step.id) || 0, entry.sequence));
  }
  recordedRecipeAdditions = new Set(entries.flatMap(entry => {
    const {recipe_link_id, recipe_hop_key, recipe_addition_key, recipe_addition_name, name} = entry.data;
    const key = recipe_hop_key || recipe_addition_key;
    if (!key || recipe_link_id !== contextRecipeLinkId) return [];
    const stepId = key.slice(0, key.lastIndexOf(":"));
    if (!entry.pending && entry.sequence <= Math.max(resetAll, resets.get(stepId) || 0)) return [];
    return [recipeAdditionMark(key.replace(/#1$/, ""), recipe_addition_name || name)];
  }));
  renderRecipeChoices(expectedHops, "recipe-hop", "hops", "hops-form");
  renderRecipeChoices(expectedFinings, "recipe-addition", "addition", "addition-form");
}

function contextLabel() {
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  // BrewScribe's stage name, as the stage title shows it; the recipe's own step name sits under the title.
  if (stage) return stageName(stage);
  return recordingPrompt ? recordingPrompt.step_name || "Recipe reminder" : followingStep?.name || "General observations";
}
function draftHasValues(draft) {
  return draftFields.some(id => draft.values[id]?.trim() &&
    !(id === "addition-name" && draft.values[id] === draft.presetOnlyName && !draft.values.amount?.trim())) || draft.atcRange || draft.badInput;
}
function draftHasVesselValues(draft) {
  return draftHasValues({...draft, values: {...draft.values, note: ""}});
}
function stashDraft(validate = true) {
  if (!selected) return;
  const invalid = [...$("recording-fields").querySelectorAll('input[type="number"]')].find(input => input.validity.badInput);
  if (validate && invalid) {
    throw new Error("Finish or clear the number you are typing before changing stages. Other drafts are kept in this tab.");
  }
  const key = worksheetKey(), previous = drafts.get(key);
  const draft = {
    dayId: selected, label: contextLabel(), promptId: recordingPrompt?.prompt_id,
    stage: recordingPrompt?.measurement_stage || manualStage?.id || "", general: contextId() === "general",
    badInput: !!invalid, recipeLinkId: contextRecipeLinkId,
    values: Object.fromEntries([...draftFields, ...draftPreferences].map(id => [id, typedValue(id)])),
    atcRange: $("atc-range").checked, setup: JSON.stringify(instrumentSetup),
    gravityOrigin: gravityOrigin ? {...gravityOrigin} : undefined,
    waterUnit: waterUnitDefault, quantityGuard, quantityOriginUnit, quantityExplicitUnits: {...quantityExplicitUnits}, presetOnlyName, customUnit: $("custom-unit").checked,
    unitWarnings: Object.fromEntries([...readingControls].map(([id, control]) => [id, !!control.unitChanged])),
    readingOrigins: Object.fromEntries([...readingControls].map(([id, control]) => [id, control.originUnit])),
    sampleConfirmations: Object.fromEntries([...readingControls].map(([id, control]) => [id, control.sampleConfirmed])),
    disclosures: Object.fromEntries(["additions-area", "hops-area", "other-hops"].map(id => [id, $(id).open])),
    spargeMode,
  };
  // A poll may rename a vessel, but must never move an unfinished reading to another one.
  if (draftHasVesselValues(draft)) draft.vesselId = previous?.vesselId ?? $("vessel").value;
  drafts.set(key, draft);
}
function restoreDraft() {
  const draft = drafts.get(worksheetKey());
  contextRecipeLinkId = draft && draftHasValues(draft) ? draft.recipeLinkId || ""
    : activeRecipeLink?.recipe && recipeIdentity(activeRecipeLink.recipe) === recipeIdentity(recipeForFollowing)
      ? activeRecipeLink.entry_id : "";
  for (const id of draftFields) $(id).value = draft?.values[id] || "";
  // The kept level, if any, goes back in the Before box as the page is drawn.
  delete $("level-before").dataset.kept;
  spargeMode = draft?.spargeMode || "levels";
  levelsLeft = false;
  gravityOrigin = draft?.gravityOrigin ? {...draft.gravityOrigin} : undefined;
  // Units and instrument give typed numbers their meaning, so they stay with them. A stage with nothing typed uses the
  // latest choice instead, as the sample-temperature units do below: one worksheet per stage mustn't revive an
  // instrument picked there hours ago.
  if (draft && draftHasValues(draft)) {
    for (const id of draftPreferences) $(id).value = draft.values[id];
  } else {
    $("volume-unit").value = preferredVolumeUnit;
    $("instrument").value = preferredGravity.instrument;
    $("scale").value = preferredGravity.scale;
  }
  for (const id of ["gravity-temperature", "ph-temperature"]) {
    if (!$(id).value) $(`${id}-unit`).value = preferredTemperatureUnit;
  }
  waterUnitDefault = draft?.waterUnit || (waterTreatmentPhase() === "mash" ? "mL" : "g");
  if (waterTreatmentPhase() === "mash" && !$("amount").value && !$("addition-name").value) waterUnitDefault = "mL";
  quantityGuard = draft?.quantityGuard || "";
  quantityOriginUnit = draft?.quantityOriginUnit || "";
  quantityExplicitUnits = {...draft?.quantityExplicitUnits};
  presetOnlyName = draft?.presetOnlyName || "";
  $("custom-unit").checked = !!draft?.customUnit;
  for (const [id, open] of Object.entries({
    "additions-area": !!waterTreatmentPhase() || !!($("addition-name").value || $("amount").value),
    "hops-area": (recordingPrompt?.measurement_stage || manualStage?.id) === "boil" || !!($("hop-name").value || $("hop-amount").value || $("alpha-acid").value),
    "other-hops": !expectedHops.some(item => !item.error) || !!($("hop-name").value || $("hop-amount").value || $("alpha-acid").value),
  })) $(id).open = draft?.disclosures?.[id] ?? open;
  $("confirm-mash-target").checked = false;
  $("atc-range").checked = !!draft?.atcRange && draft.setup === JSON.stringify(instrumentSetup);
  for (const [id, control] of readingControls) {
    control.unit = readingRange(id).label;
    control.originUnit = draft?.readingOrigins?.[id];
    control.unitChanged = !!draft?.unitWarnings?.[id];
    control.sampleConfirmed = draft?.sampleConfirmations?.[id];
  }
  syncReadingControls();
  // The cursor may still be in the SG box, which the stage's own boxes have just emptied.
  startSg(document.activeElement);
  // Undo clear belongs to the stage it emptied; elsewhere Clear is what's needed.
  if (clearedReadings && clearedReadings.worksheet !== worksheetKey()) offerUndoClear(undefined);
  return !!draft && draftHasValues(draft);
}
// What an unsaved worksheet holds, in a few words: "6.2 US gal, pH 5.4, a note".
function draftSummary(draft) {
  const values = draft.values, filled = id => !!values[id]?.trim();
  const gravity = draft.gravityOrigin?.raw?.trim() ? draft.gravityOrigin
    : filled("gravity") ? {raw: values.gravity, scale: values.scale} : undefined;
  const addition = filled("amount") || (filled("addition-name") && values["addition-name"] !== draft.presetOnlyName);
  return [
    filled("volume") ? `${values.volume.trim()} ${unit(values["volume-unit"])}` : "",
    levelSummary(draft),
    gravity ? `${gravity.raw.trim()} ${gravityLabel(gravity.scale)}` : "",
    filled("ph") ? `pH ${values.ph.trim()}` : "",
    addition ? [values["addition-name"], values.amount].map(item => item?.trim()).filter(Boolean).join(" ") : "",
    [values["hop-name"], values["hop-amount"]].map(item => item?.trim()).filter(Boolean).join(" "),
    filled("note") ? "a note" : "",
  ].filter(Boolean).join(", ") || (draft.badInput ? "an unfinished number" : "unfinished fields");
}
function draftPlace(draft) {
  return draft.stage ? stageName(draft.stage) : draft.general ? "General observations" : draft.label;
}
/* The HLT's levels typed at Sparge water, in a few words: "HLT level before the sparge, 10.0 US gal", or with both
   "HLT levels 10.0 → 4.6 US gal". Empty when neither is typed. */
function levelSummary(draft) {
  const [before, after] = levelIds.map(id => draft.values[id]?.trim() || "");
  if (!before && !after) return "";
  const vessel = vessels.find(item => item.id === draft.vesselId)?.name || "HLT", word = unit(draft.values["volume-unit"]);
  return before && after ? `${vessel} levels ${before} → ${after} ${word}`
    : `${vessel} level ${before ? "before" : "after"} the sparge, ${before || after} ${word}`;
}
function updateDraftNotice() {
  const key = worksheetKey();
  const other = [...drafts.entries()].filter(([id, draft]) => id !== key && draft.dayId === selected && draftHasValues(draft));
  const current = currentHasDraft();
  const message = !canRecord && (current || other.length)
    ? "Unrecorded fields from this tab remain in this finished log. They were not saved and cannot be added now. Copy anything you need before reloading or closing this page."
    : current || other.length ? "Unsaved fields are kept only while this tab stays open. Reloading or closing it loses them. They are not recorded entries." : "";
  $("draft-state").hidden = !message;
  setText("draft-state", message);
  setText("draft-brief", current ? "Not saved yet. These fields stay in this tab until you save them." : "");
  $("draft-brief").hidden = !current;
  // Unsaved fields elsewhere are named by place, with a way back to them.
  const elsewhere = canRecord ? other.map(([, draft]) => draft) : [];
  paint("other-drafts", elsewhere.map(draft => [draft.stage, draft.general, draft.label, draftSummary(draft)]), container => {
    for (const draft of elsewhere) {
      const line = document.createElement("p"), stage = manualCheckpoints.find(item => item.id === draft.stage);
      line.textContent = `Unsaved in ${draftPlace(draft)}: ${draftSummary(draft)}.`;
      if (stage || draft.general) {
        const go = document.createElement("button");
        go.type = "button";
        go.className = "quiet";
        go.textContent = "Go there";
        go.setAttribute("aria-label", `Go to ${draftPlace(draft)}`);
        go.addEventListener("click", () => run(async () => {
          if (!canRecord || saving) return;
          if (stage) await goToStage(stage, true);
          else await chooseContext(undefined, undefined, {bringIntoView: true});
        }));
        line.append(" ", go);
      }
      container.append(line);
    }
  });
  $("other-drafts").hidden = !elsewhere.length;
  const noteDraft = !!$("note").value.trim();
  setText("note-draft-state", noteDraft ? "Not saved. This note stays only in this tab until you save it." : "");
  $("note-draft-state").hidden = !noteDraft;
}
function stageNavigation() {
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  const step = followingStep || recipeForFollowing?.steps?.find(item => item.id === recordingPrompt?.step_id) ||
    (recordingPrompt ? {name: recordingPrompt.step_name} : undefined);
  return worksheetNavigation(manualCheckpoints.map(item => item.id), stage, recipeForFollowing, step);
}
// Short forms of saved values for the stage list and the open stage: "pH 5.40", "7.5 US gal", "12.8 °Bx". With the sample,
// a sample temperature follows its reading and the sparge water the HLT's levels it came from, unless withLevels is false.
function entryValue(entry, withSample = false, withLevels = withSample) {
  const data = entry.data;
  const sample = withSample && data.temperature !== undefined
    ? ` (${data.temperature} °${String(data.temperature_unit).toUpperCase()})` : "";
  if (entry.kind === "ph") return `pH ${readingNumber(data.value, PH_DECIMALS)}${sample}`;
  if (entry.kind === "volume") return volumeText(data, withLevels);
  if (entry.kind === "gravity") return `${data.value} ${gravityLabel(data.scale)}${sample}`;
  if (entry.kind === "addition") return `${data.name} ${data.amount} ${unit(data.unit, data.amount)}`;
  return "";
}
/* A volume as the page writes it: "7.5 US gal". A Sparge water volume worked out from the HLT's levels gives its numbers
   the same decimals, so they add up, and in full names the levels too: "5.4 US gal (HLT 10.0 → 4.6)". */
function volumeText(data, full = false) {
  const levels = savedLevels(data);
  if (!levels) return `${data.value} ${unit(data.unit)}`;
  const places = Math.max(...[data.value, ...levels].map(decimalPlaces));
  const [value, before, after] = [data.value, ...levels].map(number => readingNumber(number, places));
  return `${value} ${unit(data.unit)}${full ? ` (${data.vessel} ${before} → ${after})` : ""}`;
}
// A Sparge water entry's HLT levels before and after the sparge, or undefined for a volume typed as it is.
function savedLevels(data) {
  const levels = [data?.level_before, data?.level_after];
  return data?.measurement_stage === SPARGE_WATER &&
    levels.every(number => typeof number === "number" && Number.isFinite(number)) ? levels : undefined;
}
// A time of day in this device's time zone, as CraftBeerPi's clock setting writes it: "2:41 PM", or "14:41".
function clockTime(instant) {
  return timeOfDay(instant, clockFormat);
}
// Everything saved in one stage, oldest first, with nothing left out: "pH 5.42 · 7.5 US gal · Lactic acid 2 mL · 1 note".
// With times, readings saved together share one: "7.5 US gal · 1.050 SG · pH 5.42, 2:28 PM · pH 5.38, 2:40 PM".
function stageValues(matching, withTimes = false) {
  const ordered = [...matching].reverse();
  const measured = ordered.filter(entry => entry.kind !== "note");
  const values = measured.map((entry, index) => {
    if (!withTimes) return entryValue(entry);
    const time = clockTime(entry.occurred_at), next = measured[index + 1];
    return next && clockTime(next.occurred_at) === time ? entryValue(entry, true) : `${entryValue(entry, true)}, ${time}`;
  });
  const notes = ordered.filter(entry => entry.kind === "note").length;
  return [...values, notes ? counted(notes, "note") : ""].filter(Boolean).join(" · ");
}
// What the open stage is: the recipe's live step, in the recipe's words, under BrewScribe's stage title.
function liveRecipe() {
  return activeRecipeLink?.recipe && recipeIdentity(activeRecipeLink.recipe) === recipeIdentity(recipeForFollowing)
    ? currentRecipeContext(recipeForFollowing, recipePrompts) : undefined;
}
/* The selected brew's plan from its recipe file, as the server sends it with the brew and this device keeps it, so it
   shows offline too: the planned OG (BeerXML EST_OG), whether the equipment profile adds top-up water in the
   fermenter, and the yeasts, each with the words Final volume / transfer shows. It comes from the file the report's
   targets use. */
function recipePlan() {
  return recipePlans[selected] || null;
}
function plannedOg() {
  const og = recipePlan()?.og;
  return typeof og === "number" && Number.isFinite(og) ? og : undefined;
}
/* Each yeast in the selected brew's recipe file, as Final volume / transfer says it: "Yeast: " and the server's words
   for it, the report's without the attenuation: "Yeast: Cablecar (Imperial Yeast L05): liquid, 2.0 pkg, ferments
   55–65 °F". None with no recipe file, or no yeast in it. */
function yeastLines() {
  const yeasts = recipePlan()?.yeasts;
  return (Array.isArray(yeasts) ? yeasts : []).filter(yeast => typeof yeast?.text === "string" && yeast.text)
    .map(yeast => `Yeast: ${yeast.text}`);
}
// A saved value with its unit, kept on one line: "15.3 °Bx", "11.4 US gal".
function unbroken(text) {
  return text.replace(/ /g, "\u00a0");
}
/* What a draft has typed in, as the Finish dialog names it: "a gravity", "a note". A sample temperature counts only
   on its own, as it belongs to the reading typed beside it. */
function typedKinds(draft) {
  const has = id => !!draft.values[id]?.trim();
  const kinds = [];
  if (has("volume")) kinds.push(["volume", "a volume"]);
  const [before, after] = levelIds.map(has);
  if (before || after) {
    kinds.push(["volume", before && after ? "the HLT's levels before and after the sparge"
      : `the HLT's level ${before ? "before" : "after"} the sparge`]);
  }
  if (["gravity", ...gravityEquivalentIds].some(has)) kinds.push(["gravity", "a gravity"]);
  if (has("ph")) kinds.push(["ph", "a pH"]);
  if ((has("gravity-temperature") && !kinds.some(([kind]) => kind === "gravity")) ||
      (has("ph-temperature") && !kinds.some(([kind]) => kind === "ph"))) kinds.push(["temperature", "a sample temperature"]);
  if (has("amount") || has("hop-name") || has("hop-amount") || has("alpha-acid") ||
      (has("addition-name") && draft.values["addition-name"] !== draft.presetOnlyName)) kinds.push(["addition", "an addition"]);
  if (has("note")) kinds.push(["note", "a note"]);
  if (!kinds.length) kinds.push(draft.badInput ? ["number", "an unfinished number"] : ["setting", "a refractometer setting"]);
  return kinds;
}
/* Whether a volume is in the boil kettle, as the report decides it (report_data in_kettle): the recipe's boil step
   names its kettle, compared by vessel ID, or by name when the entry has no ID. With no boil step, or an entry that
   names no vessel, any volume counts. */
function kettleCheck() {
  const boil = recipeForFollowing?.steps?.find(step => step.type === "BoilStep");
  const kettleId = typeof boil?.props?.Kettle === "string" ? boil.props.Kettle : "";
  const kettleName = kettleId ? vessels.find(vessel => vessel.id === kettleId)?.name || "" : "";
  return entry => !boil ? true
    : kettleId && entry.data.vessel_id ? entry.data.vessel_id === kettleId
      : kettleName && entry.data.vessel ? entry.data.vessel === kettleName : true;
}
/* Finish asks first, because a finished log is read-only. It names what isn't saved yet at Final volume / transfer,
   where the report's OG and the volume into the fermenter come from; with both saved it says what they are. Resolves
   to {action: "finish" | "record" | "cancel" | "", focus}: focus is the reading Record puts the cursor in. */
function askToFinish(unsaved) {
  const at = (stage, kind) => openBrewEntries.filter(entry => entry.kind === kind && entry.data.measurement_stage === stage);
  const inKettle = kettleCheck(), volumes = at("transfer", "volume");
  const volume = newestEntry(volumes.filter(inKettle)), elsewhere = newestEntry(volumes.filter(entry => !inKettle(entry)));
  const gravity = newestEntry(at("transfer", "gravity")), afterBoil = newestEntry(at("post_boil", "gravity"));
  const usingAfterBoil = !gravity && !!afterBoil, ogReading = gravity || afterBoil;
  const planned = plannedOg(), plan = planned === undefined ? "" : ` The recipe plans ${fixed3(planned)}.`;
  // The commonest slip: the reading is typed at Final volume / transfer, but Save readings was never pressed.
  const typedThere = unsaved.filter(draft => draft.stage === "transfer").flatMap(draft => typedKinds(draft).map(([kind]) => kind));
  const typedNote = "You've typed one but not saved it. ";
  const missing = [];
  if (!ogReading) {
    const typed = typedThere.includes("gravity");
    missing.push(["The OG going into the fermenter.",
      `${typed ? `${typedNote}If you finish now, the report will have no OG, as there's no After boil gravity either.` : "There's no After boil gravity either, so the report will have no OG."}${plan}`]);
  }
  if (!volume) {
    const where = elsewhere
      ? `The volume saved here, ${unbroken(entryValue(elsewhere))}, is in ${elsewhere.data.vessel ? `the ${elsewhere.data.vessel}` : "another vessel"}. Without the Boil Kettle's, `
      : "Without it, ";
    missing.push(["The volume in the Boil Kettle.", `${typedThere.includes("volume") ? typedNote : ""}${where}the report can't work out the volume into the fermenter, or the brewhouse efficiency for BeerSmith.`]);
  }
  $("finish-missing-list").replaceChildren(...missing.map(([what, why]) => {
    const item = document.createElement("li"), name = document.createElement("strong");
    name.textContent = what;
    item.append(name, " ", why);
    return item;
  }));
  $("finish-missing").hidden = !missing.length;
  let saved = "";
  if (!missing.length) {
    const reading = readingSg(ogReading.data), against = ogAgainstPlan(ogReading.data, planned);
    const og = reading ? ogText(reading) : unbroken(entryValue(ogReading));
    saved = `Saved at Final volume / transfer: ${unbroken(entryValue(volume))} in the ${volume.data.vessel || "kettle"}, and an OG of ${og}${reading?.rough ? `, worked out from ${unbroken(entryValue(ogReading))}` : ""}${against ? `, ${against.replace(/^≈[\d.]+ SG, /, "")}` : ""}.`;
    if (usingAfterBoil) {
      saved = `The report will use the After boil gravity as OG: ${og}${reading?.rough ? `, worked out from ${unbroken(entryValue(afterBoil))}` : ""}.${plan} No duplicate reading will be added. Saved at Final volume / transfer: ${unbroken(entryValue(volume))} in the ${volume.data.vessel || "kettle"}.`;
    }
  } else if (usingAfterBoil) {
    const reading = readingSg(afterBoil.data);
    saved = `The report will use the After boil gravity as OG: ${reading ? ogText(reading) : unbroken(entryValue(afterBoil))}${reading?.rough ? `, worked out from ${unbroken(entryValue(afterBoil))}` : ""}.${plan} No duplicate reading will be added.`;
  }
  setText("finish-saved", saved);
  $("finish-saved").hidden = !saved;
  // Anything else typed but not saved, by kind and place; what the list above already names isn't repeated.
  const covered = new Set([...(!ogReading ? ["gravity"] : []), ...(!volume ? ["volume"] : [])]);
  const and = new Intl.ListFormat("en", {type: "conjunction"});
  let count = 0;
  const places = unsaved.map(draft => {
    const kinds = typedKinds(draft).filter(([kind]) => !(draft.stage === "transfer" && covered.has(kind)));
    count += kinds.length;
    return kinds.length ? `${and.format(kinds.map(([, name]) => name))} at ${draft.stage ? stageName(draft.stage) : draft.label || "General observations"}` : "";
  }).filter(Boolean);
  setText("finish-unsaved", places.length
    ? `Typed in this tab but not saved: ${places.join("; ")}. Finishing won't save ${count > 1 ? "them" : "it"}.` : "");
  $("finish-unsaved").hidden = !places.length;
  // The level BrewScribe keeps before the sparge isn't an entry: it waits for the level after, which finishing stops.
  const kept = keptLevel(), spargeSaved = at(SPARGE_WATER, "volume").length > 0;
  const level = kept && `the ${kept.vessel || "HLT"}'s level before the sparge (${kept.value} ${unit(kept.unit)}, ${clockTime(kept.given_at)})`;
  setText("finish-kept", !kept ? "" : spargeSaved
    ? `BrewScribe also has ${level}, with no level after it. Finishing won't use it.`
    : `The sparge water isn't saved: BrewScribe has ${level} but not the level after. Finishing won't save it.`);
  $("finish-kept").hidden = !kept;
  // The temperature-log status the page shows for this brew; unknown when it was fetched for another brew or not at all.
  const capture = temperatureCaptureFor === selected ? temperatureCapture : undefined;
  const logs = capture?.state === "not_configured" ? ""
    : capture ? "BrewScribe then copies this brew's temperatures from CraftBeerPi's logs. "
      : "BrewScribe then copies this brew's temperatures from CraftBeerPi's logs, if it has them. ";
  setText("finish-more", `${logs}CraftBeerPi and your equipment keep running. Anything already saved on another device while it was offline still goes into the log when that device reconnects.`);
  /* Something missing: Record is the blue button and has the cursor, Finish is the slate one, and Cancel the quiet
     third. Nothing missing: Finish is blue, and the cursor is on Keep recording, as nothing can be undone after Finish. */
  const record = $("finish-record"), confirmButton = $("finish-confirm"), cancel = $("finish-cancel");
  const one = missing.length === 1;
  record.hidden = !missing.length;
  record.textContent = !missing.length ? "" : one ? (ogReading ? "Record the volume" : "Record the OG") : "Record them";
  confirmButton.textContent = usingAfterBoil ? (missing.length ? "Use After boil gravity and finish without volume" : "Use After boil gravity and finish")
    : !missing.length ? "Finish brew day" : one ? "Finish without it" : "Finish without them";
  confirmButton.className = missing.length ? "secondary" : "";
  cancel.textContent = missing.length ? "Cancel" : "Keep recording";
  cancel.className = missing.length ? "quiet" : "secondary";
  const dialog = $("finish-dialog");
  // Read after the heading: what's missing or saved, what's typed or kept but not saved, and that finishing closes the log.
  dialog.setAttribute("aria-describedby",
    ["finish-missing", "finish-saved", "finish-unsaved", "finish-kept", "finish-closes"].filter(id => !$(id).hidden).join(" "));
  dialog.returnValue = "";
  return new Promise(resolve => {
    dialog.addEventListener("close", () => resolve({action: dialog.returnValue, focus: ogReading ? "volume" : "gravity"}), {once: true});
    dialog.showModal();
    /* Where it's taller than the screen, the dialog opens at its heading, with the cursor there, so what's missing is
       read first. showModal() has already put the cursor in the first button and scrolled down to it, so the scroll
       goes back to the top. Where it fits, the cursor goes on the button named above. */
    const title = $("finish-title");
    title.tabIndex = -1;
    if (dialog.scrollHeight > dialog.clientHeight) { title.focus({preventScroll: true}); dialog.scrollTop = 0; }
    else (missing.length ? record : cancel).focus();
  });
}
function updateStageNavigation(entries, recipe) {
  const id = recordingPrompt?.measurement_stage || manualStage?.id;
  const navigation = stageNavigation();
  const live = canRecord ? liveRecipe() : undefined;
  setText("stage-position", !live || live.warning ? ""
    : live.complete ? "CraftBeerPi's recipe is finished."
      : live.planned ? "CraftBeerPi's recipe hasn't started."
        : followingRecipe && !recipeFollowNotice ? `CraftBeerPi step: ${live.step.name}` : `CraftBeerPi is at ${live.step.name}`);
  $("stage-position").hidden = !$("stage-position").textContent;
  $("previous-stage").disabled = !canRecord || saving || !navigation.previous;
  $("next-stage").disabled = !canRecord || saving || !navigation.next;
  const recorded = entries.filter(entry => id ? entry.data.measurement_stage === id
    : recordingPrompt ? entry.data.recipe_prompt_id === recordingPrompt.prompt_id : !entry.data.measurement_stage && !entry.data.recipe_prompt_id);
  const measurements = recorded.filter(entry => Object.hasOwn(kindNames, entry.kind));
  const pending = measurements.filter(entry => entry.pending).length;
  // The stage starts with what's already saved in it, values rather than counts.
  paint("stage-records", [measurements.map(entry => [entry.entry_id, entry.pending]), pending, clockFormat], line => {
    if (!measurements.length) return;
    const label = document.createElement("strong");
    label.textContent = "Saved here: ";
    line.append(label, `${stageValues(measurements, true)}. ${pending
      ? `${counted(pending, "entry", "entries")} waiting to send from this device.` : "All on the server."}`);
  });
  $("stage-records").hidden = !measurements.length;
  // Beside each reading: its last value saved in this stage, so an empty box reads as "ready for the next one". At Final
  // volume / transfer the saved OG is also set against the plan's, in the report's words, on a line of its own.
  for (const kind of ["volume", "gravity", "ph"]) {
    const latest = measurements.find(entry => entry.kind === kind);
    const last = latest ? `Last saved here: ${entryValue(latest, true).replace(/^pH /, "")}, ${clockTime(latest.occurred_at)}${latest.pending ? " (waiting to send)" : ""}` : "";
    const against = kind === "gravity" && id === "transfer" && latest ? ogAgainstPlan(latest.data, plannedOg()) : "";
    paint(`${kind}-last`, [last, against], line => {
      line.append(last);
      if (!against) return;
      const second = document.createElement("span");
      second.className = "last-against";
      second.textContent = against;
      line.append(second);
    });
    $(`${kind}-last`).hidden = !latest;
  }
  // The plan's OG goes in the Gravity label where the OG is measured, as the mash pH target goes in pH's.
  const planned = plannedOg();
  setText("gravity-planned", id === "transfer" && planned !== undefined ? `planned OG ${fixed3(planned)}` : "");
  // Where a mash pH usually lands, in the label rather than as a grey number in the box, unless the brew has a target.
  const target = mashPhTarget(recipe);
  setText("ph-usual-range", !["mash", "mash_start", "mash_end"].includes(id) ? ""
    : target !== undefined ? `recipe target ${target}` : "most mashes 5.3–5.5");
}
function renderBrewSequence(state, entries) {
  const composer = $("composer"), focused = document.activeElement;
  let activePanel, activeStep;
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  // BrewScribe's own stages keep their numbers; an earlier-mash row, general observations and a recipe step without a
  // stage are unnumbered, so "2 · Early mash" is always 2.
  const steps = manualCheckpoints.map((item, index) => ({key: item.id, stage: item, name: item.name, number: index + 1}));
  if (stage === "mash" || entries.some(entry => entry.data.measurement_stage === "mash")) {
    steps.splice(1, 0, {key: "mash", stage: {id: "mash", name: stageName("mash")}, name: stageName("mash")});
  }
  let current = stage || "general";
  const generalEntries = entries.some(entry => Object.hasOwn(kindNames, entry.kind) && !entry.data.measurement_stage);
  if (!stage && (recordingPrompt || followingStep)) {
    current = contextId();
    const previous = stageNavigation().previous;
    const index = steps.findIndex(item => item.key === previous);
    steps.splice(Math.max(0, index + 1), 0, {key: current, name: contextLabel(),
      prompt: recordingPrompt, step: followingStep});
  }
  if (current === "general" || generalEntries) steps.unshift({key: "general", name: "General observations"});
  const nodes = [];
  for (const step of steps) {
    let row = sequenceRows.get(step.key);
    if (!row) {
      const element = document.createElement("li"), heading = document.createElement("h3"),
        button = document.createElement("button"), mark = document.createElement("span"),
        number = document.createElement("span"), name = document.createElement("span"),
        values = document.createElement("p"), panel = document.createElement("div");
      element.className = "brew-step";
      element.dataset.step = step.key;
      heading.className = "brew-step-heading";
      button.type = "button";
      button.className = "brew-step-button";
      button.id = `brew-step-${sequenceRows.size}-button`;
      values.id = `brew-step-${sequenceRows.size}-values`;
      panel.id = `brew-step-${sequenceRows.size}-panel`;
      panel.className = "brew-step-panel";
      panel.setAttribute("aria-labelledby", button.id);
      button.setAttribute("aria-controls", panel.id);
      button.setAttribute("aria-describedby", values.id);
      mark.className = "brew-step-mark";
      mark.setAttribute("aria-hidden", "true");
      number.className = "brew-step-number";
      name.className = "brew-step-name";
      values.className = "brew-step-values";
      button.append(mark, number, name);
      button.addEventListener("click", () => run(async () => {
        if (!canRecord || saving) return;
        if (element.classList.contains("current")) { focusComposer(); return; }
        await chooseContext(step.prompt, step.stage, {bringIntoView: true});
      }));
      heading.append(button);
      element.append(heading, values, panel);
      row = {element, button, mark, number, name, values, panel};
      sequenceRows.set(step.key, row);
    }
    const active = current === step.key;
    row.element.classList.toggle("current", active);
    if (active) row.element.setAttribute("aria-current", "step");
    else row.element.removeAttribute("aria-current");
    row.number.textContent = step.number ? String(step.number) : "";
    row.name.textContent = step.name;
    row.button.disabled = !canRecord || saving;
    row.button.setAttribute("aria-expanded", String(active));
    row.button.setAttribute("aria-disabled", String(active));
    row.panel.hidden = !active;
    const matching = entries.filter(entry => Object.hasOwn(kindNames, entry.kind) &&
      (step.stage ? entry.data.measurement_stage === step.stage.id
        : step.prompt ? entry.data.recipe_prompt_id === step.prompt.prompt_id
          : step.key === "general" ? !entry.data.measurement_stage &&
            (!recordingPrompt || entry.data.recipe_prompt_id !== recordingPrompt.prompt_id)
            : false));
    const waiting = matching.filter(entry => entry.pending).length;
    // Folded to one line of values: "✓ 2 Early mash   pH 5.42 · 7.5 US gal · 1 note".
    row.element.dataset.recorded = String(!!matching.length);
    row.mark.textContent = matching.length ? "\u2713" : "";
    row.values.textContent = matching.length
      ? `${stageValues(matching)}${waiting ? ` · ${waiting} waiting to send` : ""}` : "";
    row.values.hidden = !matching.length || active;
    if (active) { activePanel = row.panel; activeStep = step; }
    nodes.push(row.element);
  }
  const list = $("brew-step-list");
  if ([...list.children].map(node => node.dataset.step).join() !== nodes.map(node => node.dataset.step).join()) {
    list.replaceChildren(...nodes);
  }
  if (composer.parentElement !== activePanel) activePanel.append(composer);
  setText("stage-title", `${activeStep.number ? `${activeStep.number} · ` : ""}${activeStep.name}`);
  setText("stage-navigation-current", $("stage-title").textContent);
  if (composer.contains(focused) && document.activeElement !== focused) focused.focus({preventScroll: true});
}
async function navigateStage(direction) {
  if (saving) throw new Error("Wait for the current save before changing recording worksheets.");
  const navigation = stageNavigation(), target = direction < 0 ? navigation.previous : navigation.next;
  const stage = manualCheckpoints.find(item => item.id === target);
  if (!canRecord || !stage) return;
  await goToStage(stage);
}
// As Previous/Next stage do: each stage keeps its own draft, and its recipe checkpoint when it has one.
async function goToStage(stage, bringIntoView = false) {
  const parent = recordingPrompt && recipePrompts.find(prompt => prompt.prompt_id === recordingPrompt.prompt_id);
  const linked = parent && (parent.measurement_stage === stage.id || parent.followup_stages?.includes(stage.id));
  const preferred = stageContexts.get(vesselChoiceKey(selected, stage.id));
  const remembered = preferred?.promptId && recipePrompts.find(prompt => prompt.prompt_id === preferred.promptId);
  await chooseContext(linked ? parent : remembered || undefined, stage, {bringIntoView});
  $("recipe-details").open = false;
  if (!bringIntoView) $("stage-title").focus({preventScroll: true});
}
// CraftBeerPi's running or last finished recipe step: "" before the recipe starts, once it's complete, or when unclear.
function recipeStepNow(target) {
  return target.planned ? "" : target.step?.id || "";
}
/* A stage link from Brew Day (#stage=mash_end), or RECORD on a reminder here: the open log, at that stage. Like
   Current brew it leaves Past brews or a finished log for the open one. Drafts stay with their own stages. */
async function openStage({stage: id, known, focus, hop = ""}) {
  const stage = known && manualCheckpoints.find(item => item.id === id);
  if (!stage) throw new Error(`BrewScribe has no stage called "${id}", so the link wasn't followed. Nothing changed.`);
  if (saving) throw new Error(`Wait for the current save to finish, then open ${stage.name} again.`);
  const state = await localState(db), open = state.days.find(day => day.status !== "finished");
  if (!open) return showStartFor(stage.name);
  if (browsingBrewDays || selected !== open.day_id) await openLog(open.day_id);
  if ((recordingPrompt?.measurement_stage || manualStage?.id) === stage.id) {
    // Already showing it, so recipe following carries on as it was.
    $("recipe-details").open = false;
    focusComposer();
  } else {
    // As for any stage you choose: kept until CraftBeerPi moves to its next step, then the recipe is followed again.
    await goToStage(stage, true);
  }
  if (hop) focusRecipeHop(hop);
  else if (focus && $(focus)) {
    // A link to one of the HLT's levels shows them, if the sparge volume was being typed instead.
    if (levelIds.includes(focus) && atSpargeWater() && spargeMode !== "levels") setSpargeMode("levels");
    focusReading($(readingBox(focus)));
  }
}
// A hop alert's RECORD lands on that hop's one-click recipe button, or on Hops → Other without a recipe for it.
function focusRecipeHop(hop) {
  $("hops-area").open = true;
  const button = $("recipe-hop-choices").querySelector(`button[data-recipe-key$=":${hop}"]:not(:disabled)`);
  if (!button) $("other-hops").open = true;
  updatePhaseLayout();
  focusReading(button || $("hop-name"));
}
// RECORD or a stage link with no brew in progress: the Start panel, saying why, rather than an error.
async function showStartFor(place) {
  if (browsingBrewDays || selected) await openLog("");
  setText("start-notice", `No brew is in progress, so there's nowhere to record ${place} yet. Start one here first.`);
  $("start-notice").hidden = false;
  $("start-heading").scrollIntoView({block: "start"});
  $("brew-name").focus({preventScroll: true});
}
// The open stage's heading, just under the sticky top: from a step away, the first thing seen is where you are.
function showOpenStage() {
  if ($("brew-workspace").hidden) return;
  const top = $("composer").getBoundingClientRect().top + scrollY - stickyTopHeight() - 8;
  window.scrollTo({top: Math.max(0, top), behavior: "instant"});
}
// How much of the sticky top stays in view once the page has scrolled (see updateNavigationHeight).
function stickyTopHeight() {
  return Math.ceil($("app-top").getBoundingClientRect().height) - topScrollAway;
}
function focusComposer() {
  showOpenStage();
  $("composer").focus({preventScroll: true});
}
/* Choosing a worksheet. A stage you choose yourself (Previous, Next, the list, HLT treatments,
   RECORD or a Brew Day link) is kept until CraftBeerPi moves to its next step, and then the recipe is followed
   again; choosing the stage the recipe is on just follows it. A pause made with Pause automatic following stays.
   exactReminder: the reminder link (or none) was chosen on purpose, so following must not swap it. */
async function chooseContext(prompt, stage, {bringIntoView = false, followRecipe = false, associateStage = true,
  followAfterStep, exactReminder = false} = {}) {
  const previousKey = worksheetKey();
  stashDraft();
  const keptDraft = drafts.get(previousKey);
  const linkedRecipe = !!activeRecipeLink?.recipe &&
    recipeIdentity(activeRecipeLink.recipe) === recipeIdentity(recipeForFollowing);
  if (associateStage && !prompt && stage && linkedRecipe) {
    prompt = stageRecipePrompt(recipeForFollowing, recipePrompts, stage.id);
  }
  if (!followRecipe && followAfterStep === undefined && linkedRecipe && (followingRecipe || followResumesAtNextStep)) {
    const live = currentRecipeContext(recipeForFollowing, recipePrompts);
    if (!live.warning) {
      if (!exactReminder && stage && stage.id === live.stage) followRecipe = true;
      else followAfterStep = recipeStepNow(live);
    }
  }
  contextGeneration++;
  recordingPrompt = prompt ? {...prompt, ...(stage ? {measurement_stage: stage.id} : {}), dayId: selected} : undefined;
  manualStage = !prompt && stage ? {...stage, dayId: selected} : undefined;
  contextWarning = "";
  const stageId = recordingPrompt?.measurement_stage || manualStage?.id;
  if (stageId) stageContexts.set(vesselChoiceKey(selected, stageId), {promptId: recordingPrompt?.prompt_id});
  followingStep = undefined;
  const restored = restoreDraft();
  await rememberContext(db, selected, {stage_id: stageId || "", prompt_id: recordingPrompt?.prompt_id || "",
    recipe_link_id: activeRecipeLink?.recipe ? activeRecipeLink.entry_id : "", follow_recipe: followRecipe,
    ...(typeof followAfterStep === "string" ? {follow_after_step: followAfterStep} : {})});
  clearAllFormFeedback();
  await render();
  const moved = worksheetKey() !== previousKey;
  setText("context-status", moved ? `${restored ? "Your unsaved fields here are back." : ""}${keptDraft && draftHasValues(keptDraft)
    ? ` Your unsaved fields in ${draftPlace(keptDraft)} are kept there.` : ""}`.trim() : "");
  if (bringIntoView) {
    $("recipe-details").open = false;
    focusComposer();
  }
}

function resolveMashVessel(state) {
  return recipeVessel({vessels, recipe: state.recipe,
    stage: recordingPrompt?.measurement_stage || manualStage?.id, prompt: recordingPrompt, stepId: followingStep?.id});
}

function resolveVessel(state) {
  const key = vesselChoiceKey(selected, contextId());
  const draft = drafts.get(worksheetKey());
  if (draft && draftHasVesselValues(draft) && draft.vesselId !== undefined) {
    return vessels.some(vessel => vessel.id === draft.vesselId)
      ? {id: draft.vesselId, reason: "Kept with your unfinished worksheet. Choose explicitly to change its vessel."}
      : {id: "", reason: draft.vesselId ? "Your draft's vessel is no longer configured. Choose the actual vessel."
        : "Your draft has no vessel yet. Choose the actual vessel."};
  }
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  const stageKey = vesselChoiceKey(selected, `stage:${stage}`);
  const explicitKey = stage && Object.hasOwn(state.vesselChoices, stageKey) ? stageKey : key;
  if (Object.hasOwn(state.vesselChoices, explicitKey)) {
    const id = state.vesselChoices[explicitKey];
    return vessels.some(vessel => vessel.id === id)
      ? {id, reason: "Your explicit choice, remembered for this log and stage."}
      : {id: "", reason: id ? "Your previously chosen vessel is no longer configured. Choose the actual vessel."
        : "Choose the actual vessel for this checkpoint."};
  }
  if (stage === "strike_water" || stage === "sparge_water") {
    // Water preparation and the sparge water follow the HLT role, not a recipe's heating vessel.
    return defaultVessel({vessels, stage, roles: state.equipmentRoles});
  }
  const mashOutHeater = stage === "mash_end" && followingStep?.type !== "MashStep" &&
    recipeStepPhase(followingStep) === "mash_out";
  if (followingStep && !recordingPrompt && !mashOutHeater &&
      !["first_runnings", "last_runnings", "transfer"].includes(stage)) {
    const step = state.recipe?.steps?.find(item => item.id === followingStep.id);
    const id = step?.props?.Kettle;
    if (id) return vessels.some(vessel => vessel.id === id)
      ? {id, source: "recipe", reason: `From the confirmed recipe's current step: ${step.name}.`}
      : {id: "", reason: "The confirmed recipe step's vessel is no longer configured. Choose the actual vessel."};
  }
  const resolved = defaultVessel({vessels, recipe: state.recipe, stage, prompt: recordingPrompt,
    stepId: followingStep?.id, roles: state.equipmentRoles});
  if (resolved.source === "recipe" && !recipeRefreshed) resolved.reason += " Last saved recipe; not verified live.";
  return resolved;
}

function renderEquipmentRoles(state) {
  for (const role of equipmentRoles) {
    const id = `equipment-${role.id}`;
    const selectedId = equipmentSetupDirty ? $(id).value : state.equipmentRoles?.[role.id] || "";
    paint(id, [vessels, state.equipmentRoles], select => {
      select.add(new Option("Automatic (no saved role)", ""));
      for (const vessel of vessels) select.add(new Option(vesselOptionLabel(vessel, vessels), vessel.id));
      if (selectedId && !vessels.some(vessel => vessel.id === selectedId)) {
        select.add(new Option(`No longer in CraftBeerPi (${selectedId})`, selectedId));
      }
      select.value = selectedId;
    });
  }
}

function fieldError(id, message) {
  const error = new Error(message);
  error.field = id;
  return error;
}
const formStatus = {"entry-form": "save-status", "addition-form": "addition-save-status",
  "hops-form": "hops-save-status", "note-form": "note-save-status"};
function clearSaveReceipt(form) {
  const status = formStatus[form?.id];
  if (!status) return;
  saveReceipts.delete(status);
  setText(status, "");
  setText(`${status}-brief`, "");
  if (form.id === "hops-form") setText("recipe-hop-receipt", "");
  if (form.id === "addition-form") setText("recipe-addition-receipt", "");
}
function clearFormFeedback(form) {
  if (!form) return;
  if (form.id === "entry-form") { $("reading-errors").hidden = true; $("reading-errors").replaceChildren(); }
  for (const field of form.querySelectorAll('[aria-invalid="true"]')) field.removeAttribute("aria-invalid");
  for (const message of form.querySelectorAll(".field-error")) message.hidden = true;
  for (const message of document.querySelectorAll(".field-error")) if (message.dataset.form === form.id) {
    message.hidden = true;
    $(message.dataset.field)?.removeAttribute("aria-invalid");
  }
  clearSaveReceipt(form);
}
function clearAllFormFeedback() {
  for (const id of Object.keys(formStatus)) clearFormFeedback($(id));
}
function currentHasDraft() {
  return draftHasValues({values: Object.fromEntries(draftFields.map(id => [id, typedValue(id)])),
    atcRange: $("atc-range").checked, presetOnlyName,
    badInput: [...$("recording-fields").querySelectorAll('input[type="number"]')].some(input => input.validity.badInput)});
}
function showError(error, source = "action", form) {
  if (error.name === "QuotaExceededError") {
    error = new Error("Browser storage is full. This entry was not saved; your fields are kept. Download a local backup, free other storage without clearing BrewScribe's site data, then try Save again.");
  }
  if (form) {
    clearFormFeedback(form);
    setText("context-status", "");
    const errors = error.errors || [error];
    if (errors.some(item => item.field === "vessel")) openVesselList(form.id === "addition-form" ? "addition" : "volume");
    for (const [index, error] of errors.entries()) {
    const target = $(error.field) || form;
    const id = `${target.id || form.id}-error`;
    let message = $(id);
    if (!message) {
      message = document.createElement("p");
      message.id = id;
      message.className = "field-error";
      message.setAttribute("role", "alert");
      if (target === form) { form.prepend(message); form.tabIndex = -1; }
      else if (gravityEquivalentIds.includes(target.id)) $("gravity-scale-fields").after(message);
      else if (target.closest(".unit-box")) target.closest(".unit-box").after(message);
      else target.after(message);
    }
    const position = form.id === "entry-form" && errors.length > 1
      ? `Reading ${index + 1} of ${errors.length} to correct. ` : "";
    message.textContent = `${form.id === "dilution-form" ? "Not calculated" : "Not saved"}: ${position}${error.message || String(error)}`;
    message.dataset.form = form.id;
    message.dataset.field = target.id;
    message.hidden = false;
    if (target !== form) target.setAttribute("aria-invalid", "true");
    const control = readingControls.get(target.id);
    if (control?.sampleConfirm && !control.sampleConfirm.hidden) {
      control.help.textContent = target.id === "gravity"
        ? "Confirm below only if this exact reading and scale were measured."
        : "Confirm below only if this exact temperature and unit were measured.";
    }
    if (control?.unitChanged) control.help.hidden = true;
    const described = new Set((target.getAttribute("aria-describedby") || "").split(" ").filter(Boolean));
    described.add(id);
    target.setAttribute("aria-describedby", [...described].join(" "));
    }
    if (form.id === "entry-form" && errors.length > 1) {
      const summary = $("reading-errors"), heading = document.createElement("p"), list = document.createElement("ul");
      heading.textContent = `${errors.length} readings need correction. Nothing was saved.`;
      summary.append(heading, list);
      for (const error of errors) {
        const target = $(error.field), item = document.createElement("li"), link = document.createElement("a");
        link.href = `#${target.id}`;
        link.textContent = `${target.labels?.[0]?.textContent.trim() || target.id}: ${error.message}`;
        link.addEventListener("click", event => { event.preventDefault(); focusReading(target); });
        item.append(link); list.append(item);
      }
      summary.hidden = false;
    }
    const target = $(errors[0].field) || $(errors[0].focusField || "") || form;
    focusReading(target);
    if (["addition-form", "hops-form"].includes(form.id)) updateQuantityPreviews();
    return;
  }
  setText("error", error.message || String(error));
  $("error").hidden = false;
  errorSource = source;
}

function revealDetails(element) {
  for (let ancestor = element.parentElement; ancestor; ancestor = ancestor.parentElement) {
    if (ancestor.tagName === "DETAILS") ancestor.open = true;
  }
}
function focusReading(input, block = "center") {
  revealDetails(input);
  input.focus({preventScroll: true});
  input.scrollIntoView({block, behavior: "instant"});
}

async function run(action, form) {
  $("error").hidden = true;
  if (form) clearFormFeedback(form);
  try { await action(); } catch (error) { showError(error, "action", form); }
}

async function api(path, payload) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    let response;
    try { response = await fetch(new URL(path, base), {
      method: payload === undefined ? "GET" : "POST", credentials: "same-origin",
      cache: "no-store", signal: controller.signal,
      headers: payload === undefined ? {} : {"Content-Type": "application/json"},
      body: payload === undefined ? undefined : JSON.stringify(payload),
    }); } catch (error) {
      if (error instanceof TypeError || error.name === "AbortError") {
        const offline = new Error("Cannot reach BrewScribe. Saved locally; sending will retry automatically.");
        offline.transport = true;
        throw offline;
      }
      throw error;
    }
    if (response.status === 401 || response.status === 403) {
      // BrewScribe has no login, so a refusal names its own reason, sent by the server.
      let reason = "";
      try { reason = String((await response.json())?.error || "").trim(); } catch { /* the reason is optional */ }
      const because = reason ? `: ${reason.replace(/\.$/, "")}` : "";
      const error = new Error(path === "api/reminder"
        ? `BrewScribe's server refused to check CraftBeerPi's mash pH reminder${because}.`
        : `BrewScribe's server refused this${because}. Entries stay saved on this device and will retry.`);
      error.status = response.status;
      throw error;
    }
    if (!response.headers.get("Content-Type")?.startsWith("application/json")) {
      throw new Error("BrewScribe's server didn't answer as expected. Entries stay saved on this device; reload BrewScribe and try again.");
    }
    let value;
    try { value = await response.json(); }
    catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
      throw new Error("BrewScribe returned invalid JSON. Local records and queued changes are retained. Check the server and retry connection; download a local backup before changing data.");
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) {
      throw new Error("BrewScribe returned an invalid response. Local records are retained. Check the server and retry connection.");
    }
    if (!response.ok) {
      const error = new Error(value.error || `Server returned HTTP ${response.status}.`);
      error.status = response.status;
      throw error;
    }
    return value;
  } finally { clearTimeout(timeout); }
}

function unit(value, amount) {
  return value === "us_gal" ? "US gal" : value === "l" ? "L"
    : value === "tablet" ? (amount === 1 ? "tablet" : "tablets") : value;
}

function quantityDefault(kind) {
  return kind === "hops" ? "oz" : waterUnitDefault;
}

function updateQuantityPreviews() {
  setText("addition-unit-hint", `(${unit(waterUnitDefault)} by default)`);
  $("amount").placeholder = `e.g. ${waterUnitDefault === "mL" ? "2.5" : "3"} ${unit(waterUnitDefault)}`;
  $("custom-unit-label").hidden = true;
  for (const [kind, field, output] of [
    ["addition", "amount", "addition-quantity-preview"],
    ["hops", "hop-amount", "hop-quantity-preview"],
  ]) {
    const entered = $(field).value.trim();
    $(output).hidden = !entered || ($(field).getAttribute("aria-invalid") === "true" && !$(`${field}-error`)?.hidden);
    if (!entered) { setText(output, ""); continue; }
    try {
      const quantity = parseAdditionQuantity(kind);
      setText(output, `Will record: ${quantity.amount} ${unit(quantity.unit, quantity.amount)}.`);
      if (kind === "addition" && $("custom-unit").checked) {
        try { parseQuantity(entered, quantityDefault(kind)); }
        catch (error) {
          if (error.customUnit) {
            $("custom-unit-label").hidden = false;
            setText("custom-unit-text", `I checked “${error.customUnit}”: save it as my custom unit, with no conversion.`);
          }
        }
      }
    } catch (error) {
      setText(output, kind === "addition" && quantityGuard && quantityGuard !== error.message
        ? `${quantityGuard} ${error.message}` : error.message);
      if (kind === "addition" && error.customUnit) {
        $("custom-unit-label").hidden = false;
        setText("custom-unit-text", `I checked “${error.customUnit}”: save it as my custom unit, with no conversion.`);
      }
    }
  }
}

function parseAdditionQuantity(kind) {
  const field = kind === "hops" ? "hop-amount" : "amount", entered = $(field).value;
  const quantity = parseQuantity(entered, quantityDefault(kind),
    {allowCustomUnit: kind !== "hops" && $("custom-unit").checked,
      example: kind === "hops" ? "1 oz or 28 g" : undefined, weightOnly: kind === "hops"});
  if (kind !== "hops" && additionPreset($("addition-name").value)?.name === "Whirlfloc" && quantity.unit !== "tablet") {
    throw new QuantityError("Whirlfloc is recorded in tablets, not oz or g. Enter the actual tablet count; no conversion was made.");
  }
  if (quantityExplicitUnits[field] && !quantityHasUnit(entered)) {
    throw new Error(`The explicit ${unit(quantityExplicitUnits[field])} unit was removed. Include the measured unit, or clear the quantity before using the displayed default. No unit was changed.`);
  }
  if (kind !== "hops" && quantityGuard && !quantityHasUnit(entered)) {
    throw new Error(quantityGuard);
  }
  return quantity;
}
function setWaterIngredient(name) {
  const preset = additionPreset(name);
  const next = preset?.unit === "us_gal" ? $("volume-unit").value : preset?.unit || "g";
  const raw = $("amount").value;
  updateQuantityGuard(raw, next);
  waterUnitDefault = next;
  $("addition-name").value = name;
  updateQuantityPreviews();
  updateAdditionContext();
  stashDraft(false);
}
function updateQuantityGuard(raw, next = waterUnitDefault) {
  if (raw.trim()) {
    quantityOriginUnit ||= waterUnitDefault;
    try {
      parseQuantity(raw, quantityOriginUnit);
      quantityGuard = quantityHasUnit(raw) || next === quantityOriginUnit ? ""
        : `Ingredient changed; “${raw}” is kept unchanged. Include an explicit unit (for example ${raw} ${unit(quantityOriginUnit)}) or clear the quantity. The new ingredient's default will not reinterpret it.`;
    } catch (error) {
      if (!(error instanceof QuantityError)) throw error;
      quantityGuard = next === quantityOriginUnit ? ""
        : `Ingredient changed; unfinished quantity “${raw}” is kept. Finish it with an explicit valid unit, or clear it before using the new default.`;
    }
  }
}
function counted(number, singular, plural = `${singular}s`) {
  return `${number} ${number === 1 ? singular : plural}`;
}

function waitingStatus(commands, entries) {
  if (!commands.length) return "Nothing waiting to send.";
  const pending = entries.filter(entry => entry.pending).length;
  return `${counted(commands.length, "saved change")}${pending ? ` (${counted(pending, "entry", "entries")})` : ""} waiting to send.`;
}

function readingRange(id) {
  if (id === "ph") return {label: "pH", min: 4, max: 7, step: .01, nudge: .01, anchor: 5.4, low: 0, high: 14};
  if (id === "alpha-acid") return {label: "alpha acid percent", min: 0, max: 25, step: .1, nudge: .01, anchor: 10, low: 0, high: 100};
  if (id === "gravity") return $("scale").value !== "sg"
    ? {label: $("scale").value === "plato" ? "Plato" : "Brix", min: 0, max: 25, step: .1, nudge: .1, anchor: 12, low: 0, high: 100}
    : {label: "SG", min: 1, max: 1.12, step: .001, nudge: .001, anchor: 1.05, low: .9, high: 1.5};
  if (id === "volume" || levelIds.includes(id)) return $("volume-unit").value === "l"
    ? {label: "liters", min: 0, max: 80, step: .5, nudge: .1, anchor: 20, low: 0}
    : {label: "US gallons", min: 0, max: 20, step: .1, nudge: .01, anchor: 5, low: 0};
  const sample = id === "ph-temperature" ? "pH" : "gravity";
  return $(`${id}-unit`).value === "c"
    ? {label: `${sample} sample temperature, Celsius`, min: 10, max: 35, step: .5, nudge: .1, anchor: 20, low: -273.15}
    : {label: `${sample} sample temperature, Fahrenheit`, min: 50, max: 90, step: 1, nudge: .1, anchor: 68, low: -459.67};
}

function readingWarning(id) {
  if (id === "gravity") {
    const observation = gravityObservation();
    return gravityScaleWarning(observation.raw, observation.scale);
  }
  return id.endsWith("-temperature") ? sampleTemperatureWarning(Number($(id).value), $(`${id}-unit`).value) : "";
}

function readingConfirmationKey(id) {
  const observation = id === "gravity" ? gravityObservation() : null;
  return observation ? `${observation.raw}:${observation.scale}` : `${$(id).value}:${readingRange(id).label}`;
}

function gravityLabel(scale) {
  return {sg: "SG", brix: "°Bx", plato: "°P"}[scale] || "unknown scale";
}

function gravityObservation() {
  if (gravityOrigin && gravityOrigin.baseScale === $("scale").value &&
      gravityOrigin.canonical === $("gravity").value) {
    const field = gravityEquivalentIds[["sg", "brix", "plato"]
      .filter(scale => scale !== gravityOrigin.baseScale).indexOf(gravityOrigin.scale)];
    return {scale: gravityOrigin.scale, raw: gravityOrigin.raw, field,
      invalid: gravityOrigin.invalid || !field || $(field).validity.badInput};
  }
  gravityOrigin = undefined;
  return {scale: $("scale").value, raw: typedValue("gravity"), field: "gravity",
    invalid: $("gravity").validity.badInput};
}

function hasGravityReading() {
  const observation = gravityObservation();
  return !!observation.raw.trim() || observation.invalid;
}

function syncGravityScales() {
  const primaryScale = $("scale").value, source = gravityObservation();
  const others = ["sg", "brix", "plato"].filter(scale => scale !== primaryScale);
  let converted, unavailable = "";
  if (source.raw.trim() && !source.invalid) {
    try { converted = gravityScales(Number(source.raw), source.scale); }
    catch (error) {
      if (!(error instanceof RangeError)) throw error;
      unavailable = error.message;
    }
  }
  $("gravity-primary-cell").style.order = String(["sg", "brix", "plato"].indexOf(primaryScale));
  for (const [index, id] of gravityEquivalentIds.entries()) {
    const input = $(id), scale = others[index];
    input.dataset.scale = scale;
    input.parentElement.style.order = String(["sg", "brix", "plato"].indexOf(scale));
    setText(`${id}-label`, gravityLabel(scale));
    input.min = scale === "sg" ? ".9" : "0";
    input.max = scale === "sg" ? "1.5" : "100";
    if (gravityOrigin?.scale !== scale && !sgStartOnly(input)) {
      input.value = !converted ? "" : scale === "sg"
        ? converted.sg.toFixed(3) : String(Number(converted[scale].toFixed(3)));
    }
  }
  const cells = [...$("gravity-scale-fields").children].sort((a, b) => Number(a.style.order) - Number(b.style.order));
  if ([...$("gravity-scale-fields").children].some((cell, index) => cell !== cells[index])) {
    $("gravity-scale-fields").append(...cells);
  }
  // "1.0" alone is no reading, so it shows as a hint does, grey and slanted, until the rest of the figure is typed.
  for (const box of gravityBoxes()) box.classList.toggle("sg-start", sgStartOnly(box));
  const sourceDescription = source.raw.trim() || source.invalid
    ? source.invalid ? "Finish or clear the entered gravity number."
      : `Entered ${source.raw} ${gravityLabel(source.scale)}; the other scales are calculated.`
    : sgStartOnly(sgBox()) ? "SG starts at 1.0: type the rest, such as 40 for 1.040."
    : "Enter SG, °Bx or °P. The other scales are calculated.";
  setText("gravity-linked-status", unavailable ? `${sourceDescription} ${unavailable}` : sourceDescription);
  const control = readingControls.get("gravity");
  if (control && converted) {
    control.range.setAttribute("aria-valuetext",
      `${converted.sg.toFixed(3)} SG, ${converted.brix.toFixed(3)} degrees Brix, ${converted.plato.toFixed(3)} degrees Plato. One observation.`);
  }
  if (control && gravityOrigin && !converted) {
    control.range.disabled = control.minus.disabled = control.plus.disabled = true;
  }
}

function enterEquivalentGravity(input) {
  const scale = input.dataset.scale, raw = typedValue(input.id);
  if (!raw.trim() && !input.validity.badInput) {
    $("gravity").value = "";
    gravityOrigin = undefined;
  } else {
    let canonical = "";
    if (!input.validity.badInput) {
      try {
        const equivalent = gravityScales(Number(raw), scale)[$("scale").value];
        // Three decimals, as the calculated boxes show them; the reading saved is still the number typed.
        canonical = $("scale").value === "sg" ? equivalent.toFixed(3) : String(Number(equivalent.toFixed(3)));
      }
      catch (error) { if (!(error instanceof RangeError)) throw error; }
    }
    $("gravity").value = canonical;
    gravityOrigin = {scale, raw, invalid: input.validity.badInput,
      canonical, baseScale: $("scale").value};
    readingControls.get("gravity").originUnit = readingRange("gravity").label;
    readingControls.get("gravity").sampleConfirmed = undefined;
  }
  clearFormFeedback($("entry-form"));
  syncReadingControls();
  updateGravityPreview();
  stashDraft(false);
  updateDraftNotice();
}

function syncReadingControls() {
  for (const [id, control] of readingControls) {
    const config = readingRange(id), input = $(id);
    // "1.0" alone in the SG box is no reading.
    const value = sgStartOnly(input) ? "" : input.value;
    const entered = value !== "" || input.validity.badInput, number = Number(value);
    if (control.unit && control.unit !== config.label) {
      input.removeAttribute("aria-invalid");
      const error = $(`${id}-error`);
      if (error) error.hidden = true;
      $("reading-errors").hidden = true;
      $("reading-errors").replaceChildren();
    }
    if (!entered) control.originUnit = undefined;
    else control.originUnit ||= control.unit || config.label;
    control.unitChanged = entered && control.originUnit !== config.label;
    control.unit = config.label;
    input.min = String(config.low);
    if (config.high !== undefined) input.max = String(config.high);
    else input.removeAttribute("max");
    const valid = entered && !input.validity.badInput && Number.isFinite(number) && number >= config.low &&
      (config.high === undefined || number <= config.high);
    const sampleWarning = valid ? readingWarning(id) : "";
    const sampleConfirmed = control.sampleConfirmed === readingConfirmationKey(id);
    const observed = id === "gravity" ? gravityObservation() : null;
    const sampleDescription = observed ? `${observed.raw} ${gravityLabel(observed.scale)}` : `${value} ${config.label}`;
    const min = valid ? Math.min(config.min, number) : config.min;
    const max = valid ? Math.max(config.max, number) : config.max;
    const step = valid ? Math.min(config.step, 10 ** -Math.min(15, decimalPlaces(value))) : config.step;
    control.range.min = String(min);
    control.range.max = String(max);
    control.range.step = String(step);
    control.range.value = valid ? value : String(config.anchor);
    control.range.setAttribute("aria-label", `${config.label} quick adjustment`);
    const unknownTemperatureUnit = id.endsWith("-temperature") && !["c", "f"].includes($(`${id}-unit`).value);
    if (id.endsWith("-temperature")) {
      input.disabled = unknownTemperatureUnit;
      setText(`${id}-unit-label`, unknownTemperatureUnit ? "(unit unavailable)" : `(\u00b0${$(`${id}-unit`).value.toUpperCase()})`);
    }
    control.range.disabled = control.minus.disabled = control.plus.disabled = unknownTemperatureUnit || entered && !valid;
    control.range.setAttribute("aria-valuetext", !entered ? "No reading entered. Use this slider or the fine-adjustment buttons to choose a value."
      : input.validity.badInput ? "Incomplete number. Finish typing or clear the reading."
      : valid ? `${value} ${config.label}` : `Typed value ${value} is outside the supported range`);
    control.wrapper.classList.toggle("unentered", !entered);
    control.minus.setAttribute("aria-label", `Decrease ${config.label} by ${config.nudge}`);
    control.plus.setAttribute("aria-label", `Increase ${config.label} by ${config.nudge}`);
    // A box with no slider has no fine adjustment to describe: only what's wrong with the number, or its unit.
    const nothingToSay = !control.slider && valid && !control.unitChanged && !sampleWarning;
    control.help.hidden = !entered || nothingToSay || (!!control.unitChanged && !!$(`${id}-error`) && !$(`${id}-error`).hidden);
    control.help.textContent = !entered ? ""
      : input.validity.badInput ? "Finish or clear the number you are typing."
      : !valid ? `Typed value kept. Supported range: ${config.low}${config.high === undefined ? " or higher" : ` to ${config.high}`}.`
      : control.unitChanged ? "Not ready to save: the scale or unit changed. No conversion was made. Confirm the new meaning below, or re-enter the actual number."
      : sampleWarning ? sampleConfirmed ? `Confirmed actual reading: ${sampleDescription}. No conversion was made.`
        : sampleWarning
      : `Fine adjustment: ${config.nudge}. Exact typed values are retained.`;
    control.confirm.hidden = !valid || !control.unitChanged;
    control.confirm.textContent = `Keep ${value} as ${config.label}`;
    control.help.classList.toggle("unit-warning", !!control.unitChanged);
    control.sampleConfirm.hidden = !sampleWarning || sampleConfirmed || !!control.unitChanged;
    control.sampleConfirm.textContent = `I checked: keep ${sampleDescription}`;
  }
  syncGravityScales();
}

function setupReadingControls() {
  for (const id of ["ph", "gravity", "volume", ...levelIds, "gravity-temperature", "ph-temperature", "alpha-acid"]) {
    const wrapper = document.createElement("div"), minus = document.createElement("button"),
      plus = document.createElement("button"), range = document.createElement("input"), help = document.createElement("span"),
      confirm = document.createElement("button"), sampleConfirm = document.createElement("button");
    // The HLT's levels have no slider: only the notes about what's typed, under the box and its unit.
    const slider = !levelIds.includes(id);
    wrapper.className = "reading-adjustment";
    minus.type = plus.type = "button";
    minus.className = plus.className = "secondary nudge";
    minus.textContent = "\u2212";
    plus.textContent = "+";
    range.type = "range";
    range.id = `${id}-range`;
    help.id = `${id}-adjustment-help`;
    help.className = "adjustment-help";
    range.setAttribute("aria-describedby", help.id);
    wrapper.append(minus, range, plus);
    confirm.type = "button";
    confirm.id = `${id}-confirm-unit`;
    confirm.className = "secondary unit-confirmation";
    confirm.hidden = true;
    sampleConfirm.type = "button";
    sampleConfirm.id = `${id}-confirm-sample`;
    sampleConfirm.className = "secondary unit-confirmation";
    sampleConfirm.hidden = true;
    if (slider) $(id).after(wrapper, help, confirm, sampleConfirm);
    else $(id).closest(".unit-box").after(help, confirm, sampleConfirm);
    const control = {wrapper, minus, plus, range, help, confirm, sampleConfirm, slider};
    readingControls.set(id, control);
    const entered = () => {
      const originUnit = control.originUnit;
      $(id).dispatchEvent(new Event("input", {bubbles: true}));
      control.originUnit = originUnit;
      syncReadingControls();
      stashDraft(false);
    };
    confirm.addEventListener("click", () => {
      control.originUnit = readingRange(id).label;
      syncReadingControls();
      updateGravityPreview();
      clearFormFeedback($("entry-form"));
      stashDraft(false);
      $(id).focus({preventScroll: true});
    });
    sampleConfirm.addEventListener("click", () => {
      control.sampleConfirmed = readingConfirmationKey(id);
      syncReadingControls();
      updateGravityPreview();
      clearFormFeedback($("entry-form"));
      stashDraft(false);
      $(id).focus({preventScroll: true});
    });
    let touchDraft;
    // A tap on the hollow handle of an empty reading enters its starting value. The browser sends no input event when
    // the handle doesn't move, so pointerup enters it.
    let pressedEmpty = false;
    const fromRange = () => id === "gravity" && $("scale").value === "sg" ? Number(range.value).toFixed(3) : range.value;
    range.addEventListener("pointerdown", event => {
      pressedEmpty = !range.disabled && $(id).value === "" && !$(id).validity.badInput;
      if (!range.disabled) activeReadingPointers.add(id);
      if (event.pointerType === "touch" && !range.disabled) {
        touchDraft = {value: $(id).value, originUnit: control.originUnit, unitChanged: control.unitChanged,
          sampleConfirmed: control.sampleConfirmed,
          gravity: id === "gravity" ? {origin: gravityOrigin ? {...gravityOrigin} : undefined,
            values: gravityEquivalentIds.map(field => $(field).value)} : undefined};
      }
    });
    range.addEventListener("pointerup", () => {
      activeReadingPointers.delete(id);
      touchDraft = undefined;
      if (pressedEmpty && !range.disabled && $(id).value === "" && !$(id).validity.badInput) {
        $(id).value = fromRange();
        entered();
      }
      pressedEmpty = false;
    });
    range.addEventListener("pointercancel", () => {
      pressedEmpty = false;
      activeReadingPointers.delete(id);
      if (!touchDraft) return;
      $(id).value = touchDraft.value;
      control.originUnit = touchDraft.originUnit;
      control.unitChanged = touchDraft.unitChanged;
      control.sampleConfirmed = touchDraft.sampleConfirmed;
      if (touchDraft.gravity) {
        gravityOrigin = touchDraft.gravity.origin;
        gravityEquivalentIds.forEach((field, index) => { $(field).value = touchDraft.gravity.values[index]; });
      }
      touchDraft = undefined;
      syncReadingControls();
      updateGravityPreview();
      stashDraft(false);
      updateDraftNotice();
    });
    range.addEventListener("input", () => {
      if (range.disabled) return;
      $(id).value = fromRange();
      entered();
    });
    for (const [button, direction] of [[minus, -1], [plus, 1]]) {
      button.addEventListener("click", () => {
        const config = readingRange(id), raw = $(id).value;
        if (button.disabled || $(id).validity.badInput) return;
        const initial = raw === "" ? Number(range.value) : Number(raw);
        const precision = id === "gravity" && $("scale").value === "sg"
          ? 3 : Math.min(15, Math.max(decimalPlaces(raw), decimalPlaces(config.nudge)));
        $(id).value = String(Number((initial + direction * config.nudge).toFixed(precision)));
        entered();
      });
    }
    $(id).addEventListener("input", () => {
      if (id === "gravity") gravityOrigin = undefined;
      if (id.endsWith("-temperature") && !$(id).value && !$(id).validity.badInput) {
        $(`${id}-unit`).value = preferredTemperatureUnit;
      }
      control.originUnit = readingRange(id).label;
      control.sampleConfirmed = undefined;
      clearFormFeedback($(id).form);
      syncReadingControls();
    });
  }
  syncReadingControls();
}

document.addEventListener("wheel", event => {
  if (event.target.matches('input[type="number"]') && document.activeElement === event.target) {
    event.preventDefault();
    window.scrollBy({top: event.deltaY, left: event.deltaX, behavior: "instant"});
  }
}, {passive: false});

function describe(entry) {
  const data = entry.data;
  // Sparge water is what went from the HLT into the mash tun, so it's never written as the HLT's volume.
  if (entry.kind === "volume" && data.measurement_stage === SPARGE_WATER) return `Sparge water from ${data.vessel}: ${volumeText(data, true)}`;
  if (entry.kind === "volume") return `${data.vessel}: ${data.value} ${unit(data.unit)}`;
  if (entry.kind === "gravity") {
    const reading = String(data.value);
    const raw = `${data.vessel}: ${reading} ${gravityLabel(data.scale)}, ${data.instrument}${data.temperature !== undefined ? `; sample ${data.temperature} ${data.temperature_unit.toUpperCase()}` : ""}`;
    if (data.instrument !== "refractometer" || data.scale !== "brix") return raw;
    try {
      const estimate = refractometerEstimate(data);
      return `${raw}; estimated SG ${estimate.estimated_sg.toFixed(3)}${estimate.suitable_for_advice ? "" : " (uncorrected or temperature not confirmed)"}`;
    } catch (error) { return `${raw}; SG estimate unavailable: ${error.message}`; }
  }
  if (entry.kind === "ph") return `${data.vessel}: pH ${readingNumber(data.value, PH_DECIMALS)}${data.temperature !== undefined ? ` at ${data.temperature} ${data.temperature_unit.toUpperCase()}` : ""}`;
  if (entry.kind === "addition") return `${data.vessel}: added ${data.amount} ${unit(data.unit, data.amount)} ${data.name}${data.alpha_acid_percent !== undefined ? ` (${data.alpha_acid_percent}% alpha acid)` : ""}`;
  if (entry.kind === "note") return data.text;
  if (entry.kind === "withdrawal") return `Took back ${counted(data.withdraws?.length || 0, "entry", "entries")}. They stay in the log, marked as withdrawn.`;
  if (entry.kind === "history") {
    return data.action === "leave_out"
      ? `Left out of the BeerSmith figures${data.reason ? `: ${data.reason}` : ""}`
      : "Counted in the BeerSmith figures again";
  }
  if (entry.kind === "lifecycle") return lifecycleLabels[data.action] || "Brew log updated";
  if (entry.kind === "step") {
    if (data.event === "recipe_observed" && data.settings_changed === true) return `Recipe settings changed: ${data.recipe.name || "(unnamed recipe)"}`;
    if (data.event === "recipe_observed") return `Recipe snapshot: ${data.recipe.name || "(unnamed recipe)"}`;
    if (data.event === "recipe_link_confirmed") return `Following recipe: ${data.recipe?.name || "(unnamed recipe)"}${data.automatic === true ? ", loaded before any step had run" : ""}`;
    if (data.event === "recipe_link_removed") return data.recipe_name ? `Stopped following ${data.recipe_name}` : "Stopped following the recipe";
    if (data.event === "step_state_observed") return `${data.step.name}: observed ${stepStates[data.step.status]}`;
    if (data.event === "recipe_complete_observed") return `Recipe marked done: ${data.recipe_name}`;
    if (data.event === "checkpoint_dismissal_received") return "Recipe checkpoint reminder dismissed.";
  }
  if (entry.kind === "step") return "Recipe update recorded";
  if (entry.kind === "equipment") return "Equipment update recorded";
  return "Additional activity recorded";
}

function updateFields() {
  syncReadingControls();
  updatePhaseLayout();
  $("vessel").disabled = !canRecord || saving || !vessels.length;
  $("use-mash-vessel").disabled = !canRecord || saving;
  $("confirm-mash-target").disabled = !canRecord || saving;
  const transfer = (recordingPrompt?.measurement_stage || manualStage?.id) === "transfer";
  $("vessel-label").textContent = isRunnings() ? "Receiving vessel" : transfer ? "Measured vessel" : "Vessel";
  $("transfer-vessel-help").hidden = !transfer;
  // Where to take the OG, beside the boxes it's typed in. Top-up water dilutes the wort, and the planned OG counts it.
  $("gravity-transfer-help").hidden = !transfer;
  if (transfer) {
    setText("gravity-transfer-help", `For final transfer, take the OG ${recipePlan()?.top_up === true
      ? "in the fermenter once the top-up water is mixed in" : "from the cooled wort going into the fermenter"}. The report uses it as this brew's OG.`);
  }
  for (const box of ["gravity", ...gravityEquivalentIds]) {
    const described = new Set(($(box).getAttribute("aria-describedby") || "").split(" ").filter(Boolean));
    if (transfer) described.add("gravity-transfer-help");
    else described.delete("gravity-transfer-help");
    $(box).setAttribute("aria-describedby", [...described].join(" "));
  }
  const vesselDescriptions = new Set(($("vessel").getAttribute("aria-describedby") || "").split(" ").filter(Boolean));
  if (transfer) vesselDescriptions.add("transfer-vessel-help");
  else vesselDescriptions.delete("transfer-vessel-help");
  $("vessel").setAttribute("aria-describedby", [...vesselDescriptions].join(" "));
  renderVesselPlaces();
  renderSpargeForm();
  $("runnings-guidance").hidden = !isRunnings();
  const stage = manualCheckpoints.find(stage => stage.id === (recordingPrompt?.measurement_stage || manualStage?.id));
  // Final volume / transfer, where the yeast is pitched, has the recipe file's yeasts as its guidance, one to a line.
  const guidance = stage?.guidance && !isRunnings() ? [stage.guidance] : stage?.id === "transfer" ? yeastLines() : [];
  paint("stage-guidance", guidance, box => guidance.forEach((line, index) =>
    box.append(...(index ? [document.createElement("br")] : []), line)));
  $("stage-guidance").hidden = !guidance.length;
  const mashContext = (recordingPrompt?.measurement_stage || manualStage?.id) === "mash_start" || followingStep?.type === "MashInStep" ||
    recipeForFollowing?.steps?.find(item => item.id === recordingPrompt?.step_id)?.type === "MashInStep";
  $("ph-reminder-status").hidden = !canRecord || !mashContext;
  const reminderUnavailable = !!nativeReminderError || !nativeReminder?.enabled || nativeReminder.state === "disabled";
  const reminderText = nativeReminderError
    ? /\bcheck pH manually\b/i.test(nativeReminderError) ? nativeReminderError
      : `${nativeReminderError} Check pH manually about 15 minutes after mixing; do not assume an alarm is set.`
    : connectionUnavailable && nativeReminder?.enabled
      ? "CraftBeerPi owns the reminder, but this page is offline. Open or reconnect CraftBeerPi to see its current reminder; the status here is not live."
    : !nativeReminder ? "Checking CraftBeerPi's native pH reminder status..."
      : !nativeReminder.enabled ? "CraftBeerPi's automatic pH reminder is disabled. Check pH manually about 15 minutes after mixing."
        : {
          waiting_for_mash_in: "CraftBeerPi will remind you 15 brewing minutes after you confirm mash-in, not when heating starts.",
          pending: "The 15-minute mash pH reminder is scheduled from your mash-in confirmation. CraftBeerPi owns the countdown; you do not need to keep BrewScribe open.",
          shown: "Your 15-minute mash pH reminder is waiting in CraftBeerPi. Acknowledging it does not save a measurement.",
          acknowledged: "The 15-minute mash pH reminder was acknowledged in CraftBeerPi. Record your measured pH here.",
        }[nativeReminder.state] || "CraftBeerPi's automatic pH reminder is disabled. Check pH manually about 15 minutes after mixing.";
  setText("ph-reminder-status", reminderText);
  // Amber only when the status can't be read; a reminder that's switched off is guidance.
  $("ph-reminder-status").className = nativeReminderError ? "notice" : reminderUnavailable ? "guidance" : "muted";
  $("retry-reminder").hidden = $("ph-reminder-status").hidden || !nativeReminderError;
  if (!$("ph-reminder-status").hidden && !connectionUnavailable && (nativeReminder || nativeReminderError)) {
    $("stage-guidance").hidden = true;
  }
  renderFlowTrend();
  setText("save", saving ? "Saving..." : "Save readings");
  setText("save-addition", saving ? "Saving..." : waterTreatmentPhase() === "mash"
    ? "Save mash adjustment" : waterTreatmentPhase() === "strike_water" ? "Save HLT treatment" : "Save addition");
  const vessel = vessels.find(item => item.id === $("vessel").value);
  setText("volume-number-unit", `(${unit($("volume-unit").value)})`);
  setText("gravity-number-unit", gravityLabel($("scale").value));
  setText("gravity-format-summary", `${$("instrument").selectedOptions[0]?.textContent || "Choose instrument"} · ${$("scale").selectedOptions[0]?.textContent || "Choose scale"}`);
  const destination = `${contextLabel()} · ${vessel?.name || "choose a vessel"}`;
  for (const id of ["reading-destination", "addition-destination", "hops-destination"]) {
    setText(id, `To: ${destination}`);
  }
  setText("note-destination", `To: ${contextLabel()} · note (no vessel)`);
  for (const [status, description] of [
    ["save-status", "reading-destination"], ["addition-save-status", "addition-destination"],
    ["hops-save-status", "hops-destination"], ["note-save-status", "note-destination"],
  ]) {
    const text = $(description).textContent;
    setText(`${status}-context`, status === "note-save-status"
      ? `Note · ${contextLabel()}`
      : `${vessel?.name || "Choose vessel"} · ${contextLabel()}`);
    $(`${status}-context`).title = text;
  }
  for (const id of ["save", "save-hops", "save-addition"]) $(id).disabled = !canRecord || saving || !vessels.length;
  $("save-note").disabled = !canRecord || saving;
  updateAdditionContext();
  updateQuantityPreviews();
  updateGravityPreview();
}

// The stage's vessel, named only where it changes something: beside Total volume and on additions.
// pH and gravity just use it. The list opens with Change, or by itself when BrewScribe can't tell which vessel it is.
function renderVesselPlaces() {
  const chosen = vessels.find(vessel => vessel.id === $("vessel").value);
  const context = `${selected}:${contextId()}`;
  if (context !== vesselListContext) {
    vesselListContext = context;
    vesselListOpen = false;
    vesselListHome = "volume";
  }
  const open = vesselListOpen || !chosen, field = $("vessel-field");
  const row = $(vesselListHome === "addition" ? "addition-target" : "volume-vessel");
  if (row.nextElementSibling !== field) {
    const focused = field.contains(document.activeElement) ? document.activeElement : null;
    row.after(field);
    // Moving the list drops the cursor; put it back only if the list stays open.
    if (open) focused?.focus({preventScroll: true});
  }
  field.hidden = !open;
  // Sparge water comes from its vessel, the HLT, rather than being in it.
  for (const [id, prefix, home] of [["volume-vessel", atSpargeWater() ? "From" : "In", "volume"], ["addition-target", "Into", "addition"]]) {
    const here = open && vesselListHome === home, button = $(id).querySelector(".vessel-change");
    $(id).hidden = here;
    button.setAttribute("aria-expanded", String(here));
    button.firstChild.nodeValue = chosen ? "Change" : "Choose";
    const text = $(id).querySelector(".vessel-row-text"), signature = `${prefix}\n${chosen?.name ?? ""}`;
    if (text.dataset.signature === signature) continue;
    text.dataset.signature = signature;
    const name = document.createElement("strong");
    name.textContent = chosen?.name;
    if (chosen) text.replaceChildren(`${prefix} `, name);
    else text.replaceChildren("No vessel chosen yet");
  }
}
// Said at the level after the sparge when it isn't lower than the level before, and when such levels are saved.
const LEVEL_NOT_LOWER = "The level after the sparge should be lower than before it. If water went into the HLT during the sparge, type the sparge volume instead.";
const VOLUME_HELP = {
  total: "The measured total, including your initial strike water. Record a later top-up separately as Extra water under additions; it does not change this reading automatically.",
  sparge: "Sparge water is the hot water that goes from the HLT into the mash tun after the mash, to rinse the sugar out of the grain. BrewScribe saves it here as a volume, not as an addition.",
};
/* The volume group at Sparge water: the HLT's levels before and after the sparge first, with the sparge water they give
   worked out as they're typed, or the sparge volume typed instead. At every other stage it's the vessel's total. */
function renderSpargeForm() {
  const sparge = atSpargeWater(), levels = usingLevels();
  setText("volume-legend", sparge ? "Sparge water" : "Total volume");
  setText("volume-label-text", sparge ? "Sparge water into the mash tun" : "Total volume in this vessel");
  setText("volume-help", VOLUME_HELP[sparge ? "sparge" : "total"]);
  $("sparge-levels").hidden = !levels;
  $("volume-cell").hidden = levels;
  $("sparge-use-levels").hidden = !sparge || levels;
  const vessel = vessels.find(item => item.id === $("vessel").value)?.name || "HLT", word = unit($("volume-unit").value);
  setText("sparge-level-legend", `${vessel} level`);
  for (const node of $("sparge-levels").querySelectorAll(".level-vessel")) node.textContent = vessel;
  for (const node of $("sparge-levels").querySelectorAll(".level-unit")) node.textContent = word;
  const [before, after] = levelIds.map($);
  const typed = input => !!input.value.trim() || input.validity.badInput;
  const level = input => typed(input) && !input.validity.badInput && Number.isFinite(Number(input.value)) && Number(input.value) >= 0;
  // A unit changed after the levels were typed is confirmed at each box first, so nothing is worked out until then.
  const unitChanged = levelIds.some(id => readingControls.get(id)?.unitChanged);
  const goesUp = level(before) && level(after) && Number(after.value) >= Number(before.value);
  const notLower = levels && goesUp;
  const water = levels && !unitChanged ? spargeWater(before.value, after.value) : null;
  const line = water
    ? `Sparge water ${water.value.toFixed(water.places)} ${word}: ${before.value.trim()} before the sparge less ${after.value.trim()} after.`
    : !levels || unitChanged || notLower ? "" : levelLine(level(before), typed(before), level(after), typed(after));
  setText("sparge-line", line);
  $("sparge-line").hidden = !line;
  // Said at the level after once a level box is left with the levels not going down, and gone as soon as they're put
  // right. A message from Save stays until the boxes change.
  if (!goesUp) levelsLeft = false;
  const problem = $("level-after-error");
  if (notLower && levelsLeft && (problem.hidden || problem.dataset.live)) {
    problem.dataset.live = "true";
    setText("level-after-error", LEVEL_NOT_LOWER);
    problem.hidden = false;
    after.setAttribute("aria-invalid", "true");
  } else if (!notLower && problem.dataset.live) {
    delete problem.dataset.live;
    problem.hidden = true;
    after.removeAttribute("aria-invalid");
  }
  const described = new Set((after.getAttribute("aria-describedby") || "").split(" ").filter(Boolean));
  if (problem.hidden) described.delete(problem.id);
  else described.add(problem.id);
  if (described.size) after.setAttribute("aria-describedby", [...described].join(" "));
  else after.removeAttribute("aria-describedby");
}
/* The line under the HLT's levels while they don't give the sparge water yet. The level before alone is kept by
   BrewScribe once saved, until the level after comes, here or in Brew Day; a level kept in another unit waits for
   that unit. */
function levelLine(beforeLevel, beforeTyped, afterLevel, afterTyped) {
  const kept = keptLevel();
  if (kept && keptLevelShown() && !afterTyped) {
    return `BrewScribe kept this level at ${clockTime(kept.given_at)}. Add the level after the sparge here or in Brew Day when the sparge ends.`;
  }
  if (beforeLevel && !afterTyped) {
    return connectionUnavailable
      ? "BrewScribe's server can't be reached, so this level stays in this tab until you save. Add the level after the sparge, then save."
      : "Save now and BrewScribe keeps this level until the sparge ends. Then add the level after the sparge here or in Brew Day.";
  }
  if (!beforeTyped && kept && kept.unit !== $("volume-unit").value) {
    const name = $("volume-unit").querySelector(`option[value="${kept.unit}"]`)?.textContent || unit(kept.unit);
    return `BrewScribe is keeping a level before the sparge of ${kept.value} ${unit(kept.unit)}. Choose ${name} as the volume unit to use it here.`;
  }
  return afterLevel && !beforeTyped ? "Add the HLT's level before the sparge too, then save." : "";
}
// Which way Sparge water takes its volume. It stays with the stage's unsaved fields, and nothing typed is lost.
function setSpargeMode(mode) {
  if (!atSpargeWater() || saving) return;
  spargeMode = mode;
  clearFormFeedback($("entry-form"));
  stashDraft(false);
  updateFields();
  updateDraftNotice();
  focusReading($(mode === "levels" ? "level-before" : "volume"), "nearest");
}
function openVesselList(home) {
  vesselListContext = `${selected}:${contextId()}`;
  vesselListOpen = true;
  vesselListHome = home;
  renderVesselPlaces();
}
/* A list that opened by itself, because no vessel was chosen, stays open once someone picks from it. Otherwise the
   first arrow key would choose a vessel, close the list and leave the cursor nowhere. */
function keepVesselListOpen() {
  if (!$("vessel-field").hidden) openVesselList(vesselListHome);
}

function updateAdditionContext() {
  const chosen = vessels.find(vessel => vessel.id === $("vessel").value);
  const expected = vessels.find(vessel => vessel.id === mashVessel?.id);
  const verify = isMash() && !!chosen && !!expected && chosen.id !== expected.id;
  const signature = JSON.stringify([selected, contextId(), chosen?.id, expected?.id]);
  if (signature !== additionTargetSignature) $("confirm-mash-target").checked = false;
  additionTargetSignature = signature;
  $("addition-target").dataset.vesselId = chosen?.id || "";
  const name = $("addition-name").value.trim();
  $("acid-strength-help").hidden = !/\bacid\b/i.test(name);
  setText("addition-context", /^water$/i.test(name)
    ? "Extra water added as a top-up or dilution, not the initial strike-water total. Record the measured total under Total volume; neither entry changes the other."
    : isMash()
    ? "Record acid, water or salts actually added to this mash. Shortcuts fill names and usual units, never doses."
    : "Record only what you actually added. Shortcuts fill names and usual units, never doses.");
  $("addition-name").placeholder = isMash() ? "Lactic acid (88%) or phosphoric acid" : "Gypsum, DME, lactic acid (88%)...";
  const warning = !isMash() ? "" : !chosen ? "Choose the actual mash vessel before recording an addition."
    : expected && chosen.id !== expected.id
      ? `This worksheet targets ${chosen.name}, but the recipe's mash step uses ${expected.name}. Your selection and drafts have not been changed. Use the mash vessel, or explicitly verify this different target before saving.`
      : !expected && mashVessel?.reason ? `${mashVessel.reason} Check that ${chosen.name} is the actual mash target before saving.` : "";
  setText("addition-target-warning", warning);
  $("addition-target-warning").hidden = !warning;
  $("confirm-mash-target-label").hidden = !verify;
  setText("confirm-mash-target-text", `I have checked the actual vessel and intend to record this addition in ${chosen?.name || "the selected vessel"}${expected ? `, not the recipe's ${expected.name}` : ""}.`);
  $("use-mash-vessel").hidden = !isMash() || !expected || chosen?.id === expected.id;
  setText("use-mash-vessel", expected ? `Use ${expected.name}` : "Use recipe mash vessel");
}

function formatFlow(value) {
  return value !== 0 && Math.abs(value) < 0.001 ? value.toPrecision(3)
    : value.toLocaleString(undefined, {maximumFractionDigits: 3});
}

function formatRate(value) {
  return value.toLocaleString(undefined, {maximumSignificantDigits: 2});
}

function renderFlowTrend() {
  const vessel = vessels.find(item => item.id === $("vessel").value);
  // The volume-change rate follows one vessel's total over time, which the sparge water isn't.
  const relevant = !!vessel && !atSpargeWater();
  $("flow").hidden = true;
  $("flow-trend").hidden = true;
  $("flow-help").hidden = atSpargeWater();
  if (!relevant) return;
  const volumeUnit = $("volume-unit").value;
  const rateUnit = volumeUnit === "us_gal" ? "US gal/min" : "L/min";
  const trend = flowTrend(volumeReadings, {vessel_id: vessel.id, vessel: vessel.name}, volumeUnit);
  const points = trend.segments.flat();
  const latestInterval = trend.intervals.at(-1);
  $("flow-trend").hidden = !points.length && !trend.warnings.length;
  $("flow-plot").hidden = !points.length;
  $("flow-values-details").hidden = !points.length;
  $("flow-warning-details").hidden = !trend.warnings.length;
  setText("flow-heading", points.length ? "Net volume-change rate" : "Volume interval limits");
  setText("flow-rate-unit", points.length ? rateUnit : "");
  setText("flow-rate-column", rateUnit);
  if (latestInterval) {
    $("flow").hidden = false;
    setText("flow", `${vessel.name}: ${formatFlow(latestInterval.from_volume)} to ${formatFlow(latestInterval.to_volume)} ${unit(volumeUnit)} (${formatFlow(latestInterval.change)} ${unit(volumeUnit)} change)${latestInterval.minutes === null ? "" : ` over ${formatDuration(latestInterval.minutes)}`}. ${latestInterval.no_rate_reason || `Average net change: about ${formatRate(latestInterval.rate)} ${rateUnit}, not an instantaneous runoff or pump rate.`}`);
  }
  if (points.length) {
    const low = Math.min(0, ...points.map(point => point.rate));
    const high = Math.max(0, ...points.map(point => point.rate)) || (low === 0 ? 1 : 0);
    setText("flow-high", formatRate(high));
    setText("flow-low", formatRate(low));
    paint("flow-chart", [vessel.id, volumeUnit, trend.segments], chart => {
      const svg = (tag, attributes, text) => {
        const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
        if (text !== undefined) node.textContent = text;
        return node;
      };
      chart.dataset.points = String(points.length);
      chart.dataset.segments = String(trend.segments.length);
      chart.append(svg("title", {id: "flow-chart-title"}, `${vessel.name} flow-rate trend`),
        svg("desc", {id: "flow-chart-description"},
          `${points.length} interval averages in ${rateUnit}. Positive rates mean volume increased; negative rates mean it decreased. Gaps are not connected. Displayed rates are approximate, rounded to two significant digits; interval values are in the table below.`));
      const x = point => points.length === 1 ? 300 : 10 + point.index / points.at(-1).index * 580;
      const y = point => 170 - (point.rate - low) / (high - low) * 160;
      for (const height of [10, 90, 170]) chart.append(svg("line", {x1: 0, x2: 600, y1: height, y2: height, class: "flow-grid"}));
      if (low < 0 && high > 0) chart.append(svg("line", {x1: 0, x2: 600,
        y1: y({rate: 0}), y2: y({rate: 0}), class: "flow-zero"}));
      for (const segment of trend.segments) {
        if (segment.length > 1) chart.append(svg("polyline", {
          points: segment.map(point => `${x(point)},${y(point)}`).join(" "), class: "flow-line",
        }));
        for (const point of segment) {
          const dot = svg("circle", {cx: x(point), cy: y(point), r: 4, class: "flow-point"});
          dot.append(svg("title", {}, `Interval ${point.index + 1}: about ${formatRate(point.rate)} ${rateUnit}; ${point.from_volume} to ${point.to_volume} ${unit(volumeUnit)} over ${formatDuration(point.minutes)}.`));
          chart.append(dot);
        }
      }
    });
    paint("flow-values", [volumeUnit, trend.segments], body => {
      for (const point of points) {
        const row = document.createElement("tr");
        for (const value of [point.index + 1, `about ${formatRate(point.rate)}`, formatDuration(point.minutes)]) {
          const cell = document.createElement("td");
          cell.textContent = String(value);
          row.append(cell);
        }
        body.append(row);
      }
    });
  }
  paint("flow-warnings", trend.warnings, list => {
    for (const warning of trend.warnings) {
      const item = document.createElement("li");
      item.textContent = warning;
      list.append(item);
    }
  });
}

function refractometerData() {
  const observation = gravityObservation();
  const data = {
    value: value(observation.field), temperature_compensation: instrumentSetup?.temperature_compensation || "unknown",
    atc_range_confirmed: instrumentSetup?.temperature_compensation === "yes" && $("atc-range").checked,
  };
  if (instrumentSetup?.wort_correction_factor !== undefined) {
    data.wort_correction_factor = instrumentSetup.wort_correction_factor;
  }
  const temperatureUnit = $("gravity-temperature-unit").value;
  if ($("gravity-temperature").value.trim() || $("gravity-temperature").validity.badInput) {
    data.temperature = value("gravity-temperature");
    data.temperature_unit = temperatureUnit;
    if (data.temperature < (temperatureUnit === "c" ? -273.15 : -459.67)) {
      throw fieldError("gravity-temperature", "Temperature cannot be below absolute zero.");
    }
  }
  if (instrumentSetup?.calibration_temperature !== undefined) {
    const calibration = instrumentSetup.calibration_temperature;
    data.calibration_temperature = instrumentSetup.calibration_temperature_unit === temperatureUnit
      ? calibration : temperatureUnit === "f" ? calibration * 9 / 5 + 32 : (calibration - 32) * 5 / 9;
    data.temperature_unit = temperatureUnit;
  }
  return data;
}

function updateGravityPreview() {
  const observation = gravityObservation();
  const visible = $("instrument").value === "refractometer" && observation.scale === "brix";
  const entered = observation.raw.trim() || observation.invalid;
  $("refractometer-fields").hidden = !visible;
  $("gravity-conversion").hidden = $("use-gravity").hidden = !visible || !entered;
  $("hydrometer-help").hidden = $("instrument").value !== "hydrometer";
  $("atc-range").disabled = !visible || instrumentSetup?.temperature_compensation !== "yes";
  $("atc-confirmation").hidden = instrumentSetup?.temperature_compensation !== "yes";
  setText("change-instrument", instrumentSetup ? "Change instrument setup" : "Set up refractometer");
  setText("instrument-summary", instrumentSetup
    ? `Using your browser's saved setup${instrumentSetup.wort_correction_factor !== undefined ? `; wort factor ${instrumentSetup.wort_correction_factor}` : "; no measured wort factor"}. ${instrumentSetup.temperature_compensation === "yes" ? "Confirm ATC conditions for each reading." : "Sample/prism temperature must match the saved calibration temperature for dilution advice."}`
    : "No refractometer setup saved on this browser. You can save raw Brix; corrected dilution advice needs your instrument setup.");
  gravityPreview = undefined;
  $("use-gravity").disabled = true;
  if (!visible) return;
  if (!entered) {
    setText("gravity-conversion", "");
    return;
  }
  try {
    gravityPreview = refractometerEstimate(refractometerData());
    if (readingControls.get("gravity")?.unitChanged || readingControls.get("gravity-temperature")?.unitChanged ||
        (readingWarning("gravity") && readingControls.get("gravity")?.sampleConfirmed !== `${$("gravity").value}:${readingRange("gravity").label}`)) {
      setText("gravity-conversion", "Check and confirm the gravity scale or changed sample-temperature unit before using this estimate. No conversion was made.");
      gravityPreview = undefined;
      return;
    }
    setText("gravity-conversion", `Estimated SG: ${gravityPreview.estimated_sg.toFixed(3)}. ${gravityPreview.warnings.join(" ")}${gravityPreview.suitable_for_advice ? " Wort factor and temperature conditions supplied." : " Raw Brix can be saved; this estimate is not ready for dilution advice."}`);
    $("use-gravity").disabled = !gravityPreview.suitable_for_advice;
  } catch (error) { setText("gravity-conversion", `SG estimate unavailable: ${error.message}. The raw reading can still be recorded if valid.`); }
}

function recipeForLog(state, day) {
  const observations = state.entries.filter(entry => entry.day_id === selected &&
    entry.kind === "step").sort((a, b) => (a.sequence || 0) - (b.sequence || 0));
  const observed = observations.filter(entry =>
    entry.kind === "step" && entry.data.event === "recipe_observed" &&
    (!activeRecipeLink?.recipe || recipeIdentity(entry.data.recipe) === recipeIdentity(activeRecipeLink.recipe)))
    .at(-1);
  const recorded = day?.recipe && typeof day.recipe === "object" && !Array.isArray(day.recipe) &&
    Object.keys(day.recipe).length ? day.recipe : undefined;
  const recipe = observed?.data.recipe || activeRecipeLink?.recipe || recorded || (day?.status !== "finished" ? state.recipe : undefined);
  if (!recipe) return undefined;
  const steps = new Map((Array.isArray(recipe.steps) ? recipe.steps : []).map(step => [step.id, {...step}]));
  for (const entry of observations) {
    if ((entry.sequence || 0) <= (observed?.sequence || 0) ||
        entry.data.event !== "step_state_observed" || entry.data.recipe_name !== recipe.name) continue;
    const step = steps.get(entry.data.step?.id);
    if (step) step.status = entry.data.step.status;
  }
  return {...recipe, steps: [...steps.values()]};
}

async function followConfirmedRecipe(state, day, generation) {
  // A stage chosen since this redraw read storage stands; the redraw after its write follows the recipe from there.
  if (generation !== contextGeneration) return;
  followingRecipe = false;
  followResumesAtNextStep = false;
  recipeFollowNotice = "";
  if (!day || day.status === "finished" || !activeRecipeLink?.recipe) {
    followingStep = undefined;
    return;
  }
  if (recipeIdentity(activeRecipeLink.recipe) !== recipeIdentity(recipeForFollowing)) {
    recipeFollowNotice = "CraftBeerPi has a different recipe. Confirm it before following new steps; existing entries stay unchanged.";
    return;
  }
  const saved = state.selectedContexts[selected];
  const target = currentRecipeContext(recipeForFollowing, state.prompts[selected] || []);
  if (saved?.recipe_link_id === activeRecipeLink.entry_id && saved.follow_recipe === false) {
    // A stage chosen by hand is kept until CraftBeerPi is on another step; a pause stays.
    const waiting = typeof saved.follow_after_step === "string";
    if (!waiting || recipeStepNow(target) === saved.follow_after_step) {
      followResumesAtNextStep = waiting;
      recipeFollowNotice = waiting
        ? "This stage stays open until CraftBeerPi moves to its next step; then BrewScribe follows the recipe again."
        : "Not following the recipe. Follow recipe goes back to CraftBeerPi's current step; your entries still belong to the confirmed recipe.";
      return;
    }
  }
  followingRecipe = true;
  if (target.warning) { recipeFollowNotice = target.warning; return; }
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  const unchanged = stage === target.stage && recordingPrompt?.prompt_id === target.prompt?.prompt_id &&
    (!!target.stage || !!target.prompt || followingStep?.id === target.step?.id);
  // One worksheet per stage: when only the reminder behind the stage changes, unsaved fields simply stay on it.
  const sameStage = !!target.stage && stage === target.stage;
  if ((activeReadingPointers.size && !unchanged) || (currentHasDraft() && ((!unchanged && !sameStage) ||
      (contextRecipeLinkId && contextRecipeLinkId !== activeRecipeLink.entry_id)))) {
    recipeFollowNotice = "The recipe has moved on. Unsaved fields keep you on this stage: save or clear them, or use Follow recipe.";
    return;
  }
  if (!unchanged) {
    stashDraft(false);
    recordingPrompt = target.prompt ? {...target.prompt, ...(target.stage ? {measurement_stage: target.stage} : {}), dayId: selected} : undefined;
    manualStage = !target.prompt && target.stage ? {...manualCheckpoints.find(item => item.id === target.stage), dayId: selected} : undefined;
    followingStep = target.planned && target.stage ? undefined : target.step;
    restoreDraft();
    if (!sameStage) followMoved = true;
  }
  contextWarning = "";
  if (!currentHasDraft()) contextRecipeLinkId = activeRecipeLink.entry_id;
  else contextRecipeLinkId ||= activeRecipeLink.entry_id;
  followingStep = target.planned && target.stage ? undefined : target.step;
  if (saved?.recipe_link_id !== activeRecipeLink.entry_id || saved.follow_recipe !== true ||
      saved.stage_id !== (target.stage || "") || saved.prompt_id !== (target.prompt?.prompt_id || "") ||
      saved.recipe_step_id !== (target.step?.id || "")) {
    await rememberContext(db, selected, {stage_id: target.stage || "", prompt_id: target.prompt?.prompt_id || "",
      recipe_link_id: activeRecipeLink.entry_id, recipe_step_id: target.step?.id || "", follow_recipe: true});
  }
}

/* Whether BrewScribe is following CraftBeerPi's recipe, said where it can be seen from the top bar: following, kept on
   a chosen stage until the recipe moves on, paused, or held by unsaved fields. */
function followStatus(open) {
  if (!open || !activeRecipeLink?.recipe) return {state: "none", text: ""};
  if (recipeIdentity(activeRecipeLink.recipe) !== recipeIdentity(recipeForFollowing)) {
    return {state: "different", text: "CraftBeerPi has a different recipe"};
  }
  if (currentRecipeContext(recipeForFollowing, recipePrompts).warning) return {state: "unclear", text: "Recipe step unclear: choose a stage"};
  if (followingRecipe) return recipeFollowNotice
    ? {state: "held-by-draft", text: "Recipe moved on: unsaved fields keep you here"}
    : {state: "following", text: "Following the recipe"};
  return followResumesAtNextStep ? {state: "held", text: "Here until the recipe moves on"}
    : {state: "paused", text: "Not following the recipe"};
}
function renderRecipeConnection(state, day) {
  const loaded = state.recipe;
  $("start-recipe-panel").hidden = !availableRecipe(loaded);
  setText("start-recipe-label", `Use ${recipeRefreshed ? "the open CraftBeerPi recipe" : "the last saved CraftBeerPi recipe"}: ${loaded?.name || "(unnamed)"}`);
  renderBrewNameDefault(loaded);
  $("recipe-link-panel").hidden = !day || day.status === "finished";
  const same = activeRecipeLink?.recipe && recipeIdentity(activeRecipeLink.recipe) === recipeIdentity(loaded);
  $("confirm-recipe").hidden = !availableRecipe(loaded) || !!same;
  $("confirm-recipe").disabled = saving;
  setText("confirm-recipe", `Use recipe: ${loaded?.name || "(unnamed)"}`);
  $("stop-following").hidden = !activeRecipeLink?.recipe || !day || day.status === "finished";
  $("stop-following").disabled = saving || !(followingRecipe || followResumesAtNextStep);
  $("unlink-recipe").hidden = $("stop-following").hidden;
  $("unlink-recipe").disabled = saving;
  // One name for one action everywhere: the stage it goes to is in its title and the line beside it.
  const liveTarget = currentRecipeContext(loaded || {});
  const open = !!day && day.status !== "finished";
  $("follow-current-step").hidden = !same || !open || (followingRecipe && !recipeFollowNotice);
  $("follow-current-step").disabled = saving || !!liveTarget.warning;
  $("follow-current-step").title = liveTarget.step && !liveTarget.warning
    ? `Go to ${liveTarget.complete ? "the end of the recipe" : liveTarget.step.name} and follow CraftBeerPi's recipe again. This only changes what BrewScribe shows.` : "";
  const follow = followStatus(open);
  $("follow-state").dataset.state = follow.state;
  setText("follow-state", follow.text);
  $("follow-control").hidden = follow.state === "none";
  setText("recipe-link-status", activeRecipeLink?.recipe
    ? `Recipe: ${activeRecipeLink.recipe.name || "(unnamed)"}.${activeRecipeLink.pending ? " Link saved here; waiting for confirmation." : ""}${recipeFollowNotice ? ` ${recipeFollowNotice}` : followingRecipe ? " Following recipe steps automatically." : ""}`
    : availableRecipe(loaded) ? `CraftBeerPi has "${loaded.name || "(unnamed)"}" open. Confirm it once to follow this brew day.`
      : "No recipe is linked. You can brew manually or load a recipe in CraftBeerPi.");
}

function restoreContext(state) {
  recordingPrompt = manualStage = undefined;
  followingStep = undefined;
  const saved = state.selectedContexts[selected];
  contextWarning = "";
  if (saved) {
    const stage = manualCheckpoints.find(item => item.id === saved.stage_id);
    const prompt = (state.prompts[selected] || []).find(item => item.prompt_id === saved.prompt_id);
    if (saved.stage_id && !stage) contextWarning = "The remembered stage is no longer available. Choose a stage; no readings were relabelled.";
    else if (saved.prompt_id && !prompt) {
      contextWarning = "The remembered recipe reminder is missing. Recipe linkage was not guessed. Choose an available reminder or continue explicitly with a manual stage.";
      if (stage) manualStage = {...stage, dayId: selected};
    } else if (prompt) recordingPrompt = {...prompt, ...(stage ? {measurement_stage: stage.id} : {}), dayId: selected};
    else if (stage) manualStage = {...stage, dayId: selected};
    if (saved.recipe_step_id && saved.recipe_link_id === activeRecipeLink?.entry_id) {
      followingStep = recipeForFollowing?.steps?.find(step => step.id === saved.recipe_step_id);
    }
    for (const [id, promptId] of Object.entries(saved.stage_links || {})) {
      stageContexts.set(vesselChoiceKey(selected, id), {promptId});
    }
  }
  restoredDay = selected;
  restoreDraft();
}

function renderRecipeWork(state, day, recipe) {
  if (contextWarning) {
    setText("context-status", contextWarning);
    $("context-status").dataset.warning = "true";
    $("context-status").classList.add("notice");
  } else if ($("context-status").dataset.warning) {
    delete $("context-status").dataset.warning;
    $("context-status").classList.remove("notice");
    setText("context-status", "");
  }
  setText("recipe-status", day?.status === "finished"
    ? recipe ? `Recorded recipe: ${recipe.name || "(unnamed)"}. Historical snapshot, not today's live recipe.` : "No recorded recipe snapshot for this log. Today's live recipe is not substituted."
    : recipeError ? `${recipeError} ${recipe ? `Saved recipe: ${recipe.name || "(unnamed)"}.` : "Manual recording is available."}`
      : recipe?.steps?.length ? `Recipe: ${recipe.name || "(unnamed)"}.${!recipeRefreshed ? " Last saved observation; not verified live." : ""}`
        : "No brewing recipe connected. Manual recording is available.");
  paint("recipe-steps", recipe?.steps, list => {
    for (const step of recipe?.steps || []) {
      const item = document.createElement("li");
      item.textContent = `${step.name}: ${stepStates[step.status] || "state unknown"}`;
      list.append(item);
    }
  });
  const reference = recipe?.reference_values || {};
  const format = number => number.toLocaleString(undefined, {maximumFractionDigits: 3});
  const known = number => typeof number === "number" && Number.isFinite(number);
  const facts = [];
  for (const [key, label] of [["mash_water", "Planned mash water"], ["sparge_water", "Planned sparge water"], ["grist", "Planned grist"]]) {
    const text = recipeQuantityText(recipe, key);
    if (text) facts.push(`${label}: ${text}.`);
  }
  const ratio = reference.water_grist_ratio;
  const compact = [];
  if (ratio && known(ratio.l_per_kg) && known(ratio.us_qt_per_lb)) {
    facts.push(`Planned water/grist: ${format(ratio.l_per_kg)} L/kg · ${format(ratio.us_qt_per_lb)} US qt/lb (mash water only).`);
    compact.push(`Planned mash water/grist: ${format(ratio.l_per_kg)} L/kg (${format(ratio.us_qt_per_lb)} US qt/lb).`);
  }
  const ions = Object.entries(reference.ions_ppm || {}).filter(([, value]) => known(value));
  if (ions.length) facts.push(`Planned ions (ppm): ${ions.map(([name, value]) => `${name} ${format(value)}`).join("; ")}.`);
  if (known(reference.chloride_sulfate_ratio)) facts.push(`Planned chloride : sulfate = ${format(reference.chloride_sulfate_ratio)} : 1. Compare the absolute ppm above, not the ratio alone.`);
  if (known(reference.chloride_sulfate_ratio) && known(reference.ions_ppm?.chloride) && known(reference.ions_ppm?.sulfate)) {
    compact.push(`Planned chloride : sulfate ${format(reference.chloride_sulfate_ratio)} : 1 (${format(reference.ions_ppm.chloride)} / ${format(reference.ions_ppm.sulfate)} ppm).`);
  }
  setText("recipe-reference-summary", compact.join(" "));
  $("recipe-reference-summary").hidden = !compact.length;
  if (known(reference.mash_ph_target)) facts.push(`Planned mash pH target: ${format(reference.mash_ph_target)}.`);
  paint("recipe-reference-values", facts, list => {
    for (const fact of facts) { const item = document.createElement("li"); item.textContent = fact; list.append(item); }
  });
  setText("recipe-reference-availability", [
    !ratio ? "Water/grist ratio unavailable: explicit mash water and grist are not both known." : "",
    !known(reference.chloride_sulfate_ratio) ? "Chloride:sulfate ratio unavailable; both concentrations and a nonzero sulfate value are needed." : "",
    !facts.length ? "No explicit planned water facts are available. Batch volume, prose and salt entries are not used to invent them." : "",
    ...(reference.warnings || []),
  ].filter(Boolean).join(" "));
  recipePrompts = state.prompts[selected] || [];
  const dayEntries = state.entries.filter(entry => entry.day_id === selected), takenBack = supersededEntries(dayEntries);
  const responses = dayEntries.filter(entry => Object.hasOwn(kindNames, entry.kind) && !takenBack.has(entry.entry_id));
  const addressed = prompt => (prompt.recorded_entries || []).some(id => !takenBack.has(id)) ||
    responses.some(entry => entry.data.recipe_prompt_id === prompt.prompt_id);
  const pending = recipePrompts.filter(prompt => prompt.status === "pending" && !prompt.superseded_by && !addressed(prompt) &&
    !(prompt.kind === "recipe_complete" && day?.status === "finished"));
  const finished = day?.status === "finished";
  setText("prompt-count", `${pending.filter(prompt => prompt.kind === "step").length} ${finished ? "unaddressed" : "waiting"}`);
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  const linked = recipePrompts.find(prompt => prompt.prompt_id === recordingPrompt?.prompt_id);
  const current = [...pending].reverse();
  if (linked && !current.includes(linked)) current.push(linked);
  const earlier = recipePrompts.filter(prompt => !current.includes(prompt)).reverse();
  $("earlier-reminders").hidden = !earlier.length;
  const buildPrompt = (prompt, container) => {
    const group = document.createElement("div"), message = document.createElement("p");
    const resolved = addressed(prompt), dismissed = prompt.status === "dismissed";
    group.className = `recipe-reminder${resolved ? " addressed" : ""}`;
    group.dataset.promptId = prompt.prompt_id;
    group.dataset.addressed = String(resolved);
    message.textContent = `${resolved ? "Response recorded — " : dismissed ? "Dismissed — " : prompt.superseded_by ? "Replaced by a later reminder — " : ""}${prompt.actions.includes("close") ? finished ? "Recipe completion was observed." : "Recipe finished: review the brew-log Finish action." : `${prompt.step_name || "Recipe"}: ${prompt.measurement_stage ? stageName(prompt.measurement_stage) : "checkpoint"} reminder (observed ${stepStates[prompt.phase] || prompt.phase || "state unknown"}).`}`;
    group.append(message);
    const instructions = document.createElement("details"), instructionTitle = document.createElement("summary"), fullMessage = document.createElement("p");
    instructionTitle.textContent = "Reminder instructions";
    fullMessage.textContent = prompt.message;
    instructions.append(instructionTitle, fullMessage); group.append(instructions);
    if (resolved) {
      const receipt = document.createElement("p");
      receipt.className = "muted";
      receipt.textContent = "An actual entry is linked to this reminder. This does not mark the stage complete.";
      group.append(receipt);
    }
    if (finished) { container.append(group); return; }
    const actions = document.createElement("div"), use = document.createElement("button");
    actions.className = "actions";
    use.type = "button";
    use.className = "secondary";
    use.textContent = prompt.actions.includes("close") ? "Review finish action" : recordingPrompt?.prompt_id === prompt.prompt_id ? "Linked to this worksheet" : "Link this reminder";
    use.disabled = !canRecord || recordingPrompt?.prompt_id === prompt.prompt_id;
    use.addEventListener("click", () => run(async () => {
      if (prompt.actions.includes("close")) { $("close").scrollIntoView({block: "center"}); $("close").focus(); return; }
      await chooseContext(prompt, manualCheckpoints.find(item => item.id === prompt.measurement_stage),
        {bringIntoView: true, exactReminder: true});
    }));
    actions.append(use);
    if (!dismissed && !resolved) {
      const dismiss = document.createElement("button");
      dismiss.type = "button"; dismiss.className = "quiet"; dismiss.textContent = "Dismiss reminder"; dismiss.disabled = !canRecord;
      dismiss.addEventListener("click", () => run(async () => {
        stashDraft();
        await dismissPrompt(db, selected, prompt.prompt_id);
        await render();
        $("recipe-details").querySelector("summary").focus({preventScroll: true});
        await sync();
      }));
      actions.append(dismiss);
    }
    group.append(actions); container.append(group);
  };
  paint("recipe-prompts", [selected, day?.status, current, current.map(addressed), contextId()], container => {
    if (current.length) for (const prompt of current) buildPrompt(prompt, container);
    else {
      const empty = document.createElement("p");
      empty.className = "muted"; empty.textContent = finished
        ? "No unaddressed measurement reminders in this historical log."
        : "No outstanding reminders. Record any actual readings you need.";
      container.append(empty);
    }
  });
  paint("recipe-earlier", [selected, day?.status, earlier, earlier.map(addressed), contextId()], container => {
    for (const prompt of earlier) buildPrompt(prompt, container);
  });
  $("recording-context").hidden = !recordingPrompt && !manualStage && !contextWarning;
  $("clear-context").hidden = !recordingPrompt && !manualStage;
  setText("recording-context", contextWarning || (recordingPrompt
    ? `Linked recipe reminder: ${recordingPrompt.step_name || "Recipe"}. ${stage ? `Stage: ${stageName(stage)}.` : ""}`
    : manualStage ? "No recipe reminder linked." : ""));
  if (!recordingPrompt && !contextWarning) {
    const waiting = !finished && pending.some(prompt => stage && (prompt.measurement_stage === stage || prompt.followup_stages?.includes(stage)));
    $("recording-context").hidden = !waiting && !activeRecipeLink?.recipe;
    if (activeRecipeLink?.recipe) setText("recording-context", `Confirmed recipe: ${activeRecipeLink.recipe.name}.${followingStep ? ` Recipe step: ${followingStep.name}.` : ""} New entries are associated with this recipe.`);
    else if (waiting) setText("recording-context", "No recipe reminder linked. A reminder for this stage is waiting above. Use Link this reminder to record a response; choosing a stage alone does not link it.");
  }
  $("clear-context").hidden = !recordingPrompt && !manualStage && !followingStep && !contextWarning;
  setText("clear-context", recordingPrompt ? "Unlink recipe reminder" : "Use a general entry");
}

function initializeSelectedDay(state) {
  if (selected === undefined) {
    selected = state.selected ?? state.days.find(day => day.status !== "finished")?.day_id;
  }
}

async function render() {
  if (!db) return;
  const generation = contextGeneration;
  const state = await localState(db);
  initializeSelectedDay(state);
  const day = state.days.find(item => item.day_id === selected);
  activeRecipeLink = state.recipeLinks[selected] || null;
  recipePlans = state.recipePlans;
  // A sparge water saved on this device and not sent yet uses up the kept level, as it will on the server once sent.
  const spargeWaiting = new Set(state.entries.filter(entry => entry.pending && entry.kind === "volume" &&
    entry.data?.measurement_stage === SPARGE_WATER).map(entry => entry.day_id));
  keptLevels = Object.fromEntries(Object.entries(state.keptLevels).filter(([dayId]) => !spargeWaiting.has(dayId)));
  recipeForFollowing = state.recipe || activeRecipeLink?.recipe;
  preferredTemperatureUnit = state.hostTemperatureUnit || "";
  clockFormat = readClockFormat(state.hostClockFormat);
  for (const id of ["gravity-temperature", "ph-temperature"]) {
    if (!$(id).value && !$(id).validity.badInput) $(`${id}-unit`).value = preferredTemperatureUnit;
  }
  const retainedUnits = ["gravity-temperature", "ph-temperature"].some(id =>
    $(id).value && $(`${id}-unit`).value !== preferredTemperatureUnit);
  const temperatureNotice = temperatureSettingError
    ? `${temperatureSettingError}${preferredTemperatureUnit ? ` Using CraftBeerPi's last saved \u00b0${preferredTemperatureUnit.toUpperCase()} setting.` : " Sample temperatures are unavailable until its setting can be read."}`
    : !preferredTemperatureUnit ? "Reading CraftBeerPi's temperature setting. No sample unit has been guessed."
      : retainedUnits ? `CraftBeerPi now uses \u00b0${preferredTemperatureUnit.toUpperCase()}. Unfinished samples keep their displayed original units and numbers; fresh samples use the new setting.` : "";
  setText("temperature-setting-status", temperatureNotice);
  $("temperature-setting-status").hidden = !temperatureNotice;
  preferredVolumeUnit = state.preferredVolumeUnit;
  preferredGravity = state.preferredGravity;
  if (restoredDay !== selected) restoreContext(state);
  if (recordingPrompt && recordingPrompt.dayId !== selected) recordingPrompt = undefined;
  if (manualStage && manualStage.dayId !== selected) manualStage = undefined;
  await followConfirmedRecipe(state, day, generation);
  const dayCommands = state.commands.filter(command => command.dayId === selected);
  vessels = state.vessels || [];
  const recipe = recipeForLog(state, day);
  const stage = recordingPrompt?.measurement_stage || manualStage?.id;
  const matchingDraft = !contextRecipeLinkId || contextRecipeLinkId === activeRecipeLink?.entry_id;
  expectedHops = activeRecipeLink?.recipe && matchingDraft
    ? recipeHopsForStage(recipe, stage, recordingPrompt?.step_id || followingStep?.id) : [];
  expectedFinings = activeRecipeLink?.recipe && matchingDraft
    ? recipeFiningsForStage(recipe, stage, recordingPrompt?.step_id || followingStep?.id) : [];
  const hopContext = `${selected}:${contextId()}:${activeRecipeLink?.entry_id || ""}`;
  if (hopContext !== expectedHopContext) {
    expectedHopContext = hopContext;
    if (expectedHops.length && !drafts.has(worksheetKey())) $("hops-area").open = true;
    if (expectedFinings.length && !drafts.has(worksheetKey())) $("additions-area").open = true;
    if (!["hop-name", "hop-amount", "alpha-acid"].some(id => $(id).value || $(id).validity.badInput)) {
      $("other-hops").open = !expectedHops.some(item => !item.error);
    }
  }
  const contextState = {...state, recipe: day?.status === "finished" || activeRecipeLink?.recipe ? recipe : state.recipe || recipe};
  mashVessel = isMash() ? resolveMashVessel(contextState) : undefined;
  if (JSON.stringify(instrumentSetup) !== JSON.stringify(state.instrumentSetup)) $("atc-range").checked = false;
  instrumentSetup = state.instrumentSetup;
  paint("vessel", vessels, select => {
    select.add(new Option(vessels.length ? "Choose a vessel" : "No configured vessels available", ""));
    for (const vessel of vessels) select.add(new Option(vesselOptionLabel(vessel, vessels), vessel.id));
  });
  const resolved = resolveVessel(contextState);
  if ($("vessel").value !== resolved.id) $("vessel").value = resolved.id;
  const availability = vesselError || (!vessels.length
    ? "No configured vessels available. Connect to CraftBeerPi or configure its kettles. Notes can still be recorded."
    : !vesselsRefreshed ? "Using the last saved CraftBeerPi vessel list." : "");
  setText("vessel-status", [resolved.reason, availability].filter(Boolean).join(" "));
  $("vessel-status").hidden = !!resolved.id && !availability && !contextWarning &&
    (recordingPrompt?.measurement_stage || manualStage?.id) !== "transfer";
  renderEquipmentRoles(state);
  setText("status", connection === offlineMessage && !state.commands.length
    ? "BrewScribe server: offline or interrupted. Nothing is waiting to send."
    : `${connection} ${waitingStatus(state.commands, state.entries)}`);
  $("sync").disabled = false;
  $("sync").hidden = !connectionUnavailable;
  // Not connected shows in the sticky top as well, so a save made now isn't taken for one on the server.
  const unsent = state.entries.filter(entry => entry.pending).length;
  $("offline-bar").hidden = !connectionUnavailable;
  setText("offline-text", `${connection === offlineMessage ? "Offline" : /refused/.test(connection)
    ? "BrewScribe server refused" : "BrewScribe server update incomplete"}: saving on this device${unsent
    ? ` · ${counted(unsent, "entry", "entries")} waiting to send` : ""}.`);
  const openDay = state.days.find(item => item.status !== "finished");
  // A reminder whose reading this brew already has says so, rather than offering Record again.
  const openEntries = state.entries.filter(entry => entry.day_id === openDay?.day_id), openGone = supersededEntries(openEntries);
  openBrewEntries = openEntries.filter(entry => entry.kind !== "withdrawal" && !openGone.has(entry.entry_id));
  openKeptLevel = validKeptLevel(keptLevels[openDay?.day_id]);
  renderAlarms();
  document.body.dataset.view = browsingBrewDays ? "history" : day?.status === "finished" ? "review" : "current";
  $("start-panel").hidden = browsingBrewDays || day?.status === "finished" || !!openDay;
  $("selected-log").hidden = browsingBrewDays || !day;
  $("brew-workspace").hidden = browsingBrewDays || !day || day.status === "finished";
  $("stage-actions").hidden = $("brew-workspace").hidden;
  $("log-history").hidden = !browsingBrewDays;
  pastBrewDays = state.days.filter(item => item.status === "finished");
  $("open-day-notice").hidden = browsingBrewDays || !openDay || openDay.day_id === selected;
  for (const [id, current] of [
    ["show-current-brew", !browsingBrewDays && day?.status !== "finished"],
    ["show-brew-days", browsingBrewDays || day?.status === "finished"],
  ]) {
    $(id).disabled = saving;
    if (current) $(id).setAttribute("aria-current", "page");
    else $(id).removeAttribute("aria-current");
  }
  $("return-open").hidden = $("open-day-notice").hidden;
  $("return-open").dataset.dayId = openDay?.day_id || "";
  setText("open-day-message", openDay ? `"${openDay.name}" is still open. Finish it before starting another brew day.` : "");
  $("start").disabled = !!openDay;
  setText("start-help", openDay ? `Finish "${openDay.name}" before starting another brew day.`
    : "You can brew manually or follow a CraftBeerPi recipe.");
  renderRecipeConnection(state, day);
  renderTemperatureCapture(day);
  renderPastBrews();
  canRecord = !!day && day.status !== "finished";
  $("recording-fields").disabled = !canRecord || saving;
  $("recording-availability").hidden = canRecord;
  setText("recording-availability", day?.status === "finished"
    ? `This log is finished. Review its entries or download its summary above. ${openDay
      ? "Use Return to open log to record more." : "Start a new log to record more."}`
    : "Start a brew log above to record your first entry. No recipe is required.");
  const dayView = `${selected || "none"}:${day?.status || ""}`;
  if (lastDayView !== dayView) {
    lastDayView = dayView;
    clearAllFormFeedback();
  }
  $("close").disabled = !day || day.status === "finished";
  $("close").hidden = browsingBrewDays || !canRecord;
  $("finish-help").hidden = !canRecord;
  $("resume").hidden = day?.status !== "interrupted";
  $("download").disabled = !day || day.status !== "finished";
  $("download").hidden = !day || day.status !== "finished";
  $("backup").disabled = !day;
  const finishedDay = state.days.find(item => item.day_id === state.lastFinished && item.status === "finished");
  $("finished-day").hidden = !finishedDay || !!openDay;
  $("review-finished").dataset.dayId = finishedDay?.day_id || "";
  $("download-finished").dataset.dayId = finishedDay?.day_id || "";
  const finishedPending = state.commands.some(command => command.dayId === finishedDay?.day_id);
  $("download-finished").disabled = !finishedDay || finishedPending;
  const finishedDraft = [...drafts.values()].some(draft => draft.dayId === finishedDay?.day_id && draftHasValues(draft));
  setText("finished-state", finishedDay ? `"${finishedDay.name}" is finished.` : "");
  setText("finished-detail", finishedPending
    ? "Finished on this device. Saved changes will send automatically before the summary is available."
    : finishedDraft
      ? "Your recorded entries are kept. Unrecorded fields were not included and remain only in this tab."
      : "Your recorded entries are kept in Past brews. You can review or download them without starting another brew.");
  setText("log-eyebrow", day?.status === "finished" ? "REVIEWING A FINISHED BREW DAY" : "CURRENT BREW DAY");
  setText("log-title", day?.name || "Ready when you are");
  $("day-state").classList.toggle("sr-only", day?.status !== "finished");
  const backupHost = $(day?.status === "finished" ? "selected-log" : "tools-panel");
  if ($("log-tools").parentElement !== backupHost) backupHost.append($("log-tools"));
  setText("log-badge", day ? ({active: "In progress", interrupted: "Interrupted", finished: "Finished"}[day.status] || day.status) : "Not started");
  $("log-badge").dataset.status = day?.status || "none";
  setText("day-state", day
    ? `${day.status === "finished" ? "Read-only brew log." : day.status === "interrupted" ? "Recording is available; resume this interrupted log when ready." : "Record what you measure. A recipe is optional."} ${dayCommands.length ? waitingStatus(dayCommands, state.entries.filter(entry => entry.day_id === selected)) : "All saved changes sent."}`
    : "Start a log to keep measurements, additions and notes together. You don't need a recipe or targets.");
  setText("summary-state", day?.status === "finished"
    ? (dayCommands.length ? "Finished on this device. Saved changes will send automatically before the full report is available."
      : "Read your brew-day report below. Downloading a ZIP is optional.")
    : "");
  renderRecipeWork(state, day, recipe);
  const entries = state.entries.filter(entry => entry.day_id === selected).sort((a, b) => {
    if (a.pending !== b.pending) return a.pending ? -1 : 1;
    if (!a.pending) return b.sequence - a.sequence;
    const commands = state.commands;
    const order = entry => commands.find(command =>
      command.payload.entries?.some(item => item.entry_id === entry.entry_id))?.seq || 0;
    return order(b) - order(a);
  });
  // Corrections and withdrawals add entries; nothing is edited. The stage views use what still stands; the brew log
  // keeps everything, marked.
  const gone = supersededEntries(entries);
  const standing = entries.filter(entry => entry.kind !== "withdrawal" && !gone.has(entry.entry_id));
  const correctable = !!day && day.status !== "finished";
  for (const status of Object.values(formStatus)) {
    const receipt = saveReceipts.get(status), brief = $(`${status}-brief`);
    // A level kept for the level after isn't an entry: its receipt goes once BrewScribe stops keeping it, as the
    // sparge water is saved or a new level replaces it.
    if (!receipt || receipt.dayId !== selected || receipt.worksheet !== worksheetKey() ||
        receipt.kept && keptLevel()?.entry_id !== receipt.kept) {
      setText(status, ""); setText(`${status}-brief`, "");
      delete brief.dataset.state;
      $(`${status}-undo`).hidden = $(`${status}-correct`).hidden = true;
      continue;
    }
    if (receipt.kept) {
      // Nothing to undo or correct: a new level replaces it.
      setText(status, "");
      brief.dataset.state = "synced";
      setText(`${status}-brief`, `\u2713 Kept · ${receipt.names} · ${receipt.stage} · ${clockTime(receipt.at)} · on the server`);
      $(`${status}-undo`).hidden = $(`${status}-correct`).hidden = true;
      continue;
    }
    const saved = receipt.ids.map(id => state.entries.find(entry => entry.entry_id === id));
    const synced = saved.every(entry => entry && !entry.pending && Number.isSafeInteger(entry.sequence));
    const stands = receipt.ids.filter(id => !gone.has(id));
    // Did it save, and where? Answered beside Save, large, by shape and words as well as colour; receipts name the
    // vessel and stage. Receipt numbers stay in the brew log's details.
    setText(status, "");
    brief.dataset.state = receipt.undone ? "undone" : synced ? "synced" : "local";
    const what = [`${receipt.names}${receipt.vessel ? ` ${receipt.from ? "from" : "in"} ${receipt.vessel}` : ""}`, receipt.stage].filter(Boolean).join(" · ");
    setText(`${status}-brief`, receipt.undone ? `\u21B6 Undone · ${receipt.names} withdrawn${receipt.restored ? " · back in the boxes to fix" : ""}`
      : !stands.length ? `${receipt.names} · since replaced or withdrawn (see the brew log)`
        : synced ? `\u2713 ${receipt.corrects ? "Corrected" : "Saved"} · ${what} · ${clockTime(receipt.at)} · on the server`
          : `\u25F7 ${receipt.corrects ? "Corrected" : "Saved"} on this device · ${what} · ${clockTime(receipt.at)} · sends when connected`);
    // A slip is fixed where it's seen: Undo for 10 seconds, then Correct... while the receipt shows.
    const undoable = !receipt.undone && stands.length === receipt.ids.length && Date.now() - receipt.savedAt < UNDO_MS;
    $(`${status}-undo`).hidden = !undoable || !correctable;
    $(`${status}-correct`).hidden = undoable || receipt.undone || !stands.length || !correctable;
  }
  for (const [status, id] of [["hops-save-status", "recipe-hop-receipt"],
    ["addition-save-status", "recipe-addition-receipt"]]) {
    const receipt = saveReceipts.get(status);
    setText(id, receipt?.recipeChoice && receipt.dayId === selected && receipt.worksheet === worksheetKey()
      ? $(`${status}-brief`).textContent : "");
  }
  const pendingCount = entries.filter(entry => entry.pending).length;
  updateStageNavigation(standing, recipe);
  renderBrewSequence(state, standing);
  renderNewBrew(state, entries, standing);
  setText("entry-count", entries.length ? `${counted(entries.length, "entry", "entries")}, ${pendingCount
    ? `${pendingCount} waiting to send` : "all on the server"}` : "No entries yet");
  $("history-empty").hidden = !!entries.length;
  $("history-order").hidden = !entries.length;
  renderBrewLog(state, entries, gone, correctable);
  volumeReadings = standing.filter(entry => entry.kind === "volume").reverse();
  renderIngredientShortcuts(state);
  renderRecipeAdditions(standing);
  showKeptLevel();
  updateFields();
  updateDraftNotice();
  $("composer").dataset.context = contextId();
  $("composer").dataset.stage = recordingPrompt?.measurement_stage || manualStage?.id || "";
  renderFinishedReport(day, dayCommands, entries);
  if (followMoved) {
    followMoved = false;
    // Following the recipe opened another stage: show it, unless that would pull the page from under the brewer.
    const active = document.activeElement;
    if (!document.querySelector("dialog[open]") && !activeReadingPointers.size &&
        !(active?.matches("input, textarea, select") || active?.closest("#tools-panel"))) showOpenStage();
    setText("stage-announce", `Following the recipe: now ${$("stage-title").textContent}.`);
  }
}

// "today at 9:34 AM", or "on Thu, Dec 3 at 9:34 AM": the day in this browser's own form, the time in CraftBeerPi's.
function dayAndTime(instant) {
  const time = new Date(instant);
  const day = time.toDateString() === new Date().toDateString() ? "today"
    : `on ${new Intl.DateTimeFormat(undefined, {weekday: "short", month: "short", day: "numeric"}).format(time)}`;
  return `${day} at ${clockTime(time)}`;
}

/* The brew log: every entry in this brew in the order the server received them, oldest first, so the newest is at the
   bottom like a paper log; entries still waiting on this device come last. A date line starts each day. The brewer's
   own entries say what was saved and in which stage; CraftBeerPi's steps and BrewScribe's own records are one quieter
   line each. Every row opens for its details and, while the brew is open, Correct…. The log stays at the newest entry
   unless the brewer has scrolled up to read; then new ones are counted on a button that goes down to them. */
function renderBrewLog(state, entries, gone, correctable) {
  const list = $("entries"), prompts = state.prompts[selected] || [];
  // Waiting entries in the order they were saved, each save's entries as sent: the order the server will give them.
  const saved = new Map();
  state.commands.forEach(command => command.payload.entries?.forEach((item, index) =>
    saved.set(item.entry_id, [command.seq, index])));
  const ordered = [...entries].sort((a, b) => {
    if (a.pending !== b.pending) return a.pending ? 1 : -1;
    if (!a.pending) return a.sequence - b.sequence;
    const [first, at] = saved.get(a.entry_id) || [0, 0], [second, to] = saved.get(b.entry_id) || [0, 0];
    return first - second || at - to;
  });
  const byId = new Map(entries.map(entry => [entry.entry_id, entry]));
  const shortly = entry => entry ? `${entry.kind === "note" ? "note" : entryValue(entry, true)}, ${clockTime(entry.occurred_at)}` : "an entry not on this device";
  const sameLog = logDay === selected;
  if (!sameLog) openLogRows.clear();
  const atEnd = !sameLog || logAtEnd(list), kept = list.scrollTop;
  const shown = new Set([...list.querySelectorAll("li[data-entry-id]")].map(row => row.dataset.entryId));
  let repainted = false;
  paint("entries", [selected, entries, prompts, correctable, clockFormat, new Date().toDateString()], list => {
    repainted = true;
    let day = "";
    for (const entry of ordered) {
      const occurred = new Date(entry.occurred_at), dated = Number.isFinite(occurred.getTime());
      if (dated && occurred.toDateString() !== day) {
        day = occurred.toDateString();
        const line = document.createElement("li"), heading = document.createElement("h3");
        line.className = "log-day";
        heading.textContent = logDate(occurred);
        line.append(heading);
        list.append(line);
      }
      const own = Object.hasOwn(kindNames, entry.kind) || entry.kind === "withdrawal";
      const taken = gone.get(entry.entry_id);
      const row = document.createElement("li");
      row.dataset.entryId = entry.entry_id;
      row.className = own ? "log-entry" : "log-entry log-auto";
      row.classList.toggle("log-step-start", entry.data.event === "step_state_observed" && entry.data.step?.status === "A");
      row.classList.toggle("superseded", !!taken);
      row.classList.toggle("pending", !!entry.pending);
      const details = document.createElement("details"), summary = document.createElement("summary");
      details.className = "log-row";
      details.open = openLogRows.has(entry.entry_id);
      const time = document.createElement("time");
      time.className = "entry-time";
      if (dated) {
        time.dateTime = entry.occurred_at;
        time.textContent = clockTime(occurred);
        // Read out with its date, in this browser's own short form.
        time.setAttribute("aria-label", `Reported time: ${stampText(occurred, clockFormat, {dateStyle: "short", timeStyle: "short"})}`);
      }
      const text = document.createElement("span"), data = document.createElement("span");
      text.className = "log-text";
      data.className = "entry-data";
      if (entry.kind === "note") {
        const kind = document.createElement("span");
        kind.className = "log-kind";
        kind.textContent = "Note";
        data.append(kind, " ", entry.data.text);
      } else {
        data.textContent = entry.kind === "withdrawal"
          ? `Took back: ${(entry.data.withdraws || []).map(id => shortly(byId.get(id))).join("; ")}`
          : own ? describe(entry) : logLine(entry);
      }
      text.append(data);
      const place = own ? entryPlace(entry, prompts) : "";
      if (place) text.append(logPart("entry-context", place));
      if (entry.data.replaces || taken) {
        text.append(logPart("entry-fate", [entry.data.replaces ? `Corrects ${shortly(byId.get(entry.data.replaces))}.` : "",
          taken ? `${taken.how === "replaced" ? "Replaced by a correction" : "Withdrawn"} at ${clockTime(taken.by.occurred_at)}. Left out of readings and calculations.` : ""]
          .filter(Boolean).join(" ")));
      }
      if (entry.pending) text.append(logPart("entry-sync pending", "\u25F7 Waiting to send"));
      summary.append(time, text);
      details.append(summary, logDetails(state, entry, correctable && own && !taken && entry.kind !== "withdrawal", shortly));
      row.append(details);
      list.append(row);
    }
  });
  fitBrewLog();
  if (!repainted) return;
  logDay = selected;
  if (atEnd) {
    list.scrollTop = list.scrollHeight;
    logNewer = 0;
  } else {
    list.scrollTop = kept;
    logNewer += ordered.filter(entry => !shown.has(entry.entry_id)).length;
  }
  showLogNewer();
}
function logPart(className, text) {
  const part = document.createElement("span");
  part.className = className;
  part.textContent = text;
  return part;
}
// A brew log's date line: "Thu, Dec 3", or "Fri, Dec 4 (today)", in this browser's own form.
function logDate(time) {
  const date = new Intl.DateTimeFormat(undefined, {weekday: "short", month: "short", day: "numeric"}).format(time);
  return time.toDateString() === new Date().toDateString() ? `${date} (today)` : date;
}
// Where a reading was taken, under it in the brew log: "Early mash, during Protein Rest".
function entryPlace(entry, prompts) {
  const stage = entry.data.measurement_stage ? stageName(entry.data.measurement_stage) : "";
  const step = entry.data.recipe_prompt_id
    ? prompts.find(item => item.prompt_id === entry.data.recipe_prompt_id)?.step_name || "" : "";
  return stage && step ? `${stage}, during ${step}` : stage || (step ? `During ${step}` : "");
}
// CraftBeerPi's steps and BrewScribe's own records as one line of the brew log: "Mash Out started".
const stepWords = {A: "started", D: "done", S: "stopped", E: "stopped with an error", I: "reset"};
function logLine(entry) {
  const data = entry.data;
  if (entry.kind === "step" && data.event === "step_state_observed") {
    return `${data.step.name} ${stepWords[data.step.status] || stepStates[data.step.status] || "changed"}`;
  }
  if (entry.kind === "step" && data.event === "recipe_observed" && data.settings_changed !== true) {
    return `Recipe read: ${data.recipe.name || "(unnamed recipe)"}`;
  }
  if (entry.kind === "step" && data.event === "recipe_complete_observed") return `${data.recipe_name} ran to the end`;
  return describe(entry);
}
// An opened row of the brew log: the recipe and stage in full, Correct…, when and how it was saved, and the record.
function logDetails(state, entry, correctable, shortly) {
  const more = document.createElement("div");
  more.className = "log-more";
  let context = "";
  if (entry.data.recipe_prompt_id) {
    const prompt = (state.prompts[selected] || []).find(item => item.prompt_id === entry.data.recipe_prompt_id);
    context = `Recipe: ${prompt?.step_name || entry.data.recipe_prompt_id}`;
  }
  if (entry.data.recipe_link_id) {
    const link = state.entries.find(item => item.entry_id === entry.data.recipe_link_id);
    const recipeName = link?.data.recipe?.name ||
      (activeRecipeLink?.entry_id === entry.data.recipe_link_id ? activeRecipeLink.recipe?.name : "");
    context = `Recipe: ${recipeName || "(confirmed recipe)"}${context ? ` / ${context.slice(8)}` : ""}`;
  }
  if (entry.data.measurement_stage) {
    context += `${context ? " / " : "Manual stage: "}${stageName(entry.data.measurement_stage)}`;
  }
  if (context) {
    const line = document.createElement("p");
    line.className = "log-recipe";
    line.textContent = context;
    more.append(line);
  }
  if (correctable) {
    const correct = document.createElement("button");
    correct.type = "button";
    correct.className = "quiet entry-correct";
    correct.dataset.correct = entry.entry_id;
    correct.textContent = "Correct\u2026";
    correct.setAttribute("aria-label", `Correct ${shortly(entry)}`);
    more.append(correct);
  }
  const meta = document.createElement("p"), record = document.createElement("details"),
    title = document.createElement("summary"), raw = document.createElement("pre");
  meta.className = "entry-meta";
  meta.textContent = `${entry.occurred_at} | ${entry.pending ? "Saved on this device; waiting to send" : `Server receipt ${entry.sequence}`} | ${entry.timing?.occurred_time_quality || "client-reported time"}`;
  if (entry.timing?.estimated_occurred_at) {
    meta.textContent += ` | Estimated time: ${entry.timing.estimated_occurred_at} (original unchanged)`;
  }
  record.className = "entry-details";
  record.dataset.record = entry.entry_id;
  record.open = openLogRows.has(`${entry.entry_id}:record`);
  title.textContent = "Record details";
  raw.className = "entry-raw";
  raw.textContent = JSON.stringify(entry, null, 2);
  record.append(title, raw);
  more.append(meta, record);
  return more;
}
// Within a few pixels of the bottom: the brewer is reading the newest entries, so the log keeps to them.
function logAtEnd(list) {
  return list.scrollHeight - list.scrollTop - list.clientHeight < 24;
}
function showLogNewer() {
  $("log-newer").hidden = !logNewer;
  setText("log-newer", logNewer ? `\u2193 ${counted(logNewer, "new entry", "new entries")}` : "");
}
/* Beside the worksheet, the log is as tall as the screen allows under the top bar: shorter while the page is scrolled
   to its top and the column starts lower down, full height once the column is pinned. */
const besideLog = matchMedia("(min-width: 1600px)");
let logHeight = "";
function fitBrewLog() {
  const log = $("brew-log"), list = $("entries");
  const height = besideLog.matches && !$("brew-workspace").hidden
    ? `${Math.round(Math.max(240, innerHeight - Math.max(log.getBoundingClientRect().top, stickyTopHeight() + 12) - 12))}px` : "";
  if (height === logHeight) return;
  const atEnd = logAtEnd(list);
  logHeight = height;
  if (height) log.style.setProperty("--brew-log-height", height);
  else log.style.removeProperty("--brew-log-height");
  if (atEnd) list.scrollTop = list.scrollHeight;
}
function newBrewProblem(text) {
  setText("new-brew-error", text);
  $("new-brew-error").hidden = !text;
}
/* Another brew begun in an open log whose recipe already ran to the end in it, as when a recipe is started again the
   next day without finishing the log: what ran to the end and when, what Start a new log does, and the entries saved
   since, which stay where they are. Asked again for each brew begun this way until the brewer answers it. */
function renderNewBrew(state, entries, standing) {
  const again = canRecord && !browsingBrewDays ? brewAgain(entries) : null;
  const recipe = availableRecipe(state.recipe) ? state.recipe : undefined;
  const wasShown = !$("new-brew").hidden;
  newBrew = again && state.keptLogs[selected] !== again.started.entry_id
    ? {...again, dayId: selected, name: defaultBrewName(recipe)} : null;
  $("new-brew").hidden = !newBrew;
  if (!newBrew) {
    newBrewProblem("");
    return;
  }
  const since = standing.filter(entry => Object.hasOwn(kindNames, entry.kind) &&
    (entry.pending || entry.sequence > newBrew.started.sequence)).length;
  setText("new-brew-text", [
    `${newBrew.finished.data.recipe_name || "The recipe"} ran to the end in this log ${dayAndTime(newBrew.finished.occurred_at)}.`,
    `Start a new log finishes this one and opens "${newBrew.name}" for this brew.`,
    since ? `The ${counted(since, "entry", "entries")} saved since this brew began ${since === 1 ? "stays" : "stay"} in this log.` : "",
  ].filter(Boolean).join(" "));
  if (!wasShown) setText("stage-announce", "CraftBeerPi is brewing again, and this log already holds a finished brew.");
}

function clearReportTimer() {
  clearTimeout(reportTimer);
  reportTimer = undefined;
}

function stopReportObserver() {
  reportResizeObserver?.disconnect();
  reportResizeObserver = undefined;
}

function renderUnrecordedFields(day) {
  const pending = day?.status === "finished" ? [...drafts.values()]
    .filter(draft => draft.dayId === day.day_id && draftHasValues(draft)) : [];
  $("review-unsaved").hidden = !pending.length;
  paint("review-unsaved-fields", pending, container => {
    const labels = {
      volume: "Volume", "level-before": "HLT level before the sparge", "level-after": "HLT level after the sparge",
      gravity: "Gravity", ph: "pH", "gravity-temperature": "Gravity sample temperature",
      "ph-temperature": "pH sample temperature", "addition-name": "Ingredient", amount: "Quantity",
      "hop-name": "Hop name", "hop-amount": "Hop weight", "alpha-acid": "Packet alpha acid", note: "Note",
    };
    for (const [index, draft] of pending.entries()) {
      const label = document.createElement("label"), copy = document.createElement("textarea");
      copy.id = `unsaved-copy-${index}`;
      label.htmlFor = copy.id;
      label.textContent = draft.label;
      copy.readOnly = true;
      copy.rows = 5;
      const lines = draftFields.filter(id => draft.values[id]?.trim())
        .map(id => `${labels[id]}: ${draft.values[id]}`);
      for (const [fields, preference, label] of [
        [["volume", ...levelIds], "volume-unit", "Volume unit"], [["gravity"], "scale", "Gravity scale"],
        [["gravity-temperature"], "gravity-temperature-unit", "Gravity temperature unit"],
        [["ph-temperature"], "ph-temperature-unit", "pH temperature unit"],
      ]) if (fields.some(field => draft.values[field]?.trim())) lines.push(`${label}: ${draft.values[preference]}`);
      if (draft.values.amount?.trim()) lines.push(`Original addition default unit: ${draft.quantityOriginUnit || draft.waterUnit}`);
      if (draft.quantityGuard) lines.push(draft.quantityGuard);
      if (draft.badInput) lines.push("An unfinished number was left in this worksheet; it was not saved.");
      copy.value = lines.join("\n");
      container.append(label, copy);
    }
  });
}

function reportFailure(message) {
  clearReportTimer();
  stopReportObserver();
  reportView.loaded = false;
  reportView.blocked = true;
  reportView.offline = connectionUnavailable;
  $("finished-report-frame").hidden = true;
  setText("finished-report-status", "");
  setText("finished-report-error", message);
  $("finished-report-error").hidden = false;
  $("review-local").open = true;
}

function resizeFinishedReport() {
  if (!reportView.loaded) return;
  const frame = $("finished-report-frame"), doc = frame.contentDocument;
  const report = doc?.querySelector("main[data-brewscribe-report]");
  if (!report) return;
  const contentStyle = doc.defaultView.getComputedStyle(report), bodyStyle = doc.defaultView.getComputedStyle(doc.body);
  const spacing = [
    contentStyle.marginTop, contentStyle.marginBottom,
    bodyStyle.marginTop, bodyStyle.marginBottom, bodyStyle.paddingTop, bodyStyle.paddingBottom,
    bodyStyle.borderTopWidth, bodyStyle.borderBottomWidth,
  ].reduce((total, value) => total + (parseFloat(value) || 0), 0);
  const height = `${Math.ceil(report.getBoundingClientRect().height + spacing)}px`;
  if (frame.style.height !== height) frame.style.height = height;
}

function renderFinishedReport(day, commands, entries, force = false) {
  const frame = $("finished-report-frame");
  $("finished-report").hidden = browsingBrewDays || day?.status !== "finished";
  renderUnrecordedFields(day);
  if (browsingBrewDays || day?.status !== "finished") {
    clearReportTimer();
    stopReportObserver();
    if (reportView.key) {
      reportView = {key: "", dayId: "", loaded: false, blocked: false, offline: false};
      frame.removeAttribute("src");
      frame.hidden = true;
    }
    return;
  }
  paint("review-local-entries", [day.day_id, entries], list => {
    for (const entry of [...entries].reverse()) {
      const item = document.createElement("li"), heading = document.createElement("strong"), value = document.createElement("p");
      heading.textContent = `${activityNames[entry.kind] || "Activity"}${entry.pending ? " · waiting to send" : ` · receipt #${entry.sequence}`}`;
      value.textContent = describe(entry);
      item.append(heading, value);
      list.append(item);
    }
  });
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const sequence = Math.max(0, ...entries.filter(entry => !entry.pending).map(entry => entry.sequence || 0));
  // The server writes the report's times of day as CraftBeerPi's clock setting says, so a change of it reopens the report.
  const key = `${day.day_id}:${sequence}:${zone}:${clockFormat}`;
  if (connectionUnavailable && reportView.loaded && reportView.dayId === day.day_id) {
    setText("finished-report-status", "Connection unavailable — this is the last loaded report. Reconnect to refresh it.");
    return;
  }
  if (!force && reportView.key === key && !reportView.blocked &&
      !(reportView.offline && !connectionUnavailable)) return;
  const changedDay = reportView.dayId !== day.day_id;
  clearReportTimer();
  stopReportObserver();
  reportView = {key, dayId: day.day_id, loaded: false, blocked: !!commands.length, offline: connectionUnavailable};
  frame.hidden = true;
  $("finished-report-error").hidden = true;
  if (changedDay) $("review-local").open = false;
  if (commands.length || connectionUnavailable) {
    reportView.blocked = true;
    setText("finished-report-status", commands.length
      ? "This finished day has saved changes waiting to send. Read its entries below; the full report will open after synchronization."
      : connection === offlineMessage
        ? "You are offline. Read the entries saved on this browser below; reconnect to open the full report and archived charts."
        : "BrewScribe's server can't be reached. Read this browser's saved entries below; the full report will open when the connection recovers.");
    $("review-local").open = true;
    return;
  }
  setText("finished-report-status", "Opening your brew-day report...");
  const url = new URL(`api/days/${day.day_id}/summary/view`, base);
  url.searchParams.set("time_zone", zone);
  frame.src = url.href;
  reportTimer = setTimeout(() => {
    if (reportView.key === key && !reportView.loaded && !reportView.blocked) {
      reportFailure("The report did not load. Check the connection, then choose Refresh report. Your saved entries are kept below.");
    }
  }, 15000);
}

$("finished-report-frame").addEventListener("load", () => {
  if (!reportView.key || $("finished-report").hidden || reportView.blocked) return;
  const frame = $("finished-report-frame");
  let doc;
  try { doc = frame.contentDocument; }
  catch (error) {
    if (error.name !== "SecurityError") throw error;
    reportFailure("The report could not be opened. Check your connection, then choose Refresh report. Your saved entries are kept below.");
    return;
  }
  if (doc?.URL === "about:blank") return;
  const report = doc?.querySelector("main[data-brewscribe-report]");
  if (report && report.dataset.dayId !== reportView.dayId) {
    if (doc.URL !== frame.src) return;
    reportFailure("The returned report belongs to a different brew day. Your saved entries are kept below; retry the report.");
    return;
  }
  if (!report) {
    reportFailure("The report could not be opened. Check your connection, then choose Refresh report. Your saved entries are kept below.");
    return;
  }
  const reportZone = new URL(frame.src).searchParams.get("time_zone") || "UTC";
  for (const link of doc.querySelectorAll('a[href="temperatures.csv"]')) {
    const url = new URL(`api/days/${reportView.dayId}/summary/temperatures.csv`, base);
    url.searchParams.set("time_zone", reportZone);
    link.href = url.href;
  }
  reportView.loaded = true;
  clearReportTimer();
  reportView.offline = false;
  frame.hidden = false;
  $("finished-report-error").hidden = true;
  setText("finished-report-status", "Your saved readings, charts and brew-day entries. No download is needed.");
  resizeFinishedReport();
  stopReportObserver();
  if ("ResizeObserver" in window) {
    reportResizeObserver = new ResizeObserver(() => requestAnimationFrame(resizeFinishedReport));
    reportResizeObserver.observe(report);
  }
});
window.addEventListener("resize", () => requestAnimationFrame(resizeFinishedReport));
$("refresh-report").addEventListener("click", () => run(async () => {
  await sync();
  const state = await localState(db), day = state.days.find(day => day.day_id === selected);
  renderFinishedReport(day, state.commands.filter(command => command.dayId === selected),
    state.entries.filter(entry => entry.day_id === selected), true);
}));

async function performSync() {
  $("status").setAttribute("aria-busy", "true");
  vesselsRefreshed = false;
  recipeRefreshed = false;
  try {
    let state = await localState(db);
    const blockedDays = new Set();
    const errors = [];
    for (const command of state.commands.sort((a, b) => a.seq - b.seq)) {
      if (blockedDays.has(command.dayId)) continue;
      const path = command.kind === "start" ? "api/days"
        : `api/days/${command.dayId}/${command.kind}`;
      try {
        await acknowledge(db, command, await api(path, command.payload));
      } catch (error) {
        if (error.status === 400 || error.status === 409) {
          blockedDays.add(command.dayId);
          errors.push(`${command.dayId}: ${error.message} Original local records are retained; download a local backup before resolving this conflict.`);
        } else { throw error; }
      }
    }
    const clock = await api("api/clock");
    const confidence = {unknown: "not verified", unsynchronized: "not synchronized", synchronized: "synchronized"};
    setText("clock-status", `Server clock at last sync: ${confidence[clock.clock.sync_state] || "not verified"}. Original timestamps are kept; existing temperature-log times are not corrected.`);
    $("clock-warning").hidden = clock.clock.sync_state === "synchronized";
    // Amber when the server says its clock isn't synchronized (a Pi with no network may be days out); "not
    // verified" is plain information.
    $("clock-warning").className = clock.clock.sync_state === "unsynchronized" ? "notice" : "guidance";
    setText("clock-warning", `Server clock ${confidence[clock.clock.sync_state] || "not verified"}. Recorded times may be unreliable. Original timestamps are retained.`);
    try {
      const settings = await api("api/settings");
      await cacheClockFormat(db, readClockFormat(settings.clock_format));
      await cacheTemperatureUnit(db, settings.temperature_unit);
      temperatureSettingError = "";
    } catch (error) {
      temperatureSettingError = error.message;
    }
    try {
      const current = await api("api/reminder");
      if (typeof current.enabled !== "boolean" ||
          !["disabled", "waiting_for_mash_in", "pending", "shown", "acknowledged"].includes(current.state)) {
        throw new Error("CraftBeerPi returned an invalid native pH reminder status.");
      }
      nativeReminder = current;
      nativeReminderError = "";
    } catch (error) {
      nativeReminderError = error.transport ? "Cannot reach CraftBeerPi to verify its native mash pH reminder."
        : error.message;
    }
    try {
      const configured = await api("api/vessels");
      await cacheVessels(db, configured.vessels);
      vesselsRefreshed = true;
      vesselError = "";
    } catch (error) {
      const cached = await localState(db);
      vesselError = `${error.message} ${cached.vessels?.length ? "Using the last saved vessel list." : "Notes can still be recorded."}`;
    }
    try {
      const current = await api("api/recipe");
      await cacheRecipe(db, current.recipe);
      recipeRefreshed = true;
      recipeError = "";
    } catch (error) {
      recipeError = error.message;
    }
    const listing = await api("api/days");
    for (const day of listing.days) await mergeSnapshot(db, {day, entries: []});
    state = await localState(db);
    initializeSelectedDay(state);
    const activeCaptureDay = state.days.find(day => day.day_id === selected && day.status !== "finished");
    const captureFor = activeCaptureDay?.day_id || "";
    try {
      const capture = await api(`api/temperature-status${captureFor ? `?day_id=${encodeURIComponent(captureFor)}` : ""}`);
      if (!["not_configured", "unavailable", "warning", "waiting", "available"].includes(capture.state) ||
          typeof capture.configured !== "boolean" || !Array.isArray(capture.sources) ||
          !Array.isArray(capture.warnings) || !capture.warnings.every(item => typeof item === "string") ||
          !capture.sources.every(item => typeof item.label === "string" && typeof item.available === "boolean" &&
            typeof item.has_new_bytes === "boolean" && typeof item.starting_interval_retained === "boolean" &&
            ["c", "f", "unknown"].includes(item.unit)) ||
          ["available", "waiting"].includes(capture.state) &&
            (!capture.configured || !capture.sources.length || capture.warnings.length ||
             capture.sources.some(item => !item.available || item.unit === "unknown" || !item.starting_interval_retained))) {
        throw new Error("BrewScribe returned an invalid temperature-log status.");
      }
      temperatureCapture = capture;
      temperatureCaptureFor = captureFor;
      temperatureCaptureError = "";
    } catch (error) {
      temperatureCapture = undefined;
      temperatureCaptureError = `Temperature-log status is unavailable: ${error.message}`;
    }
    const toRefresh = new Set([selected, state.lastFinished, ...state.days.filter(day => day.status !== "finished").map(day => day.day_id)]);
    for (const dayId of toRefresh) {
      if (dayId && !state.commands.some(command => command.dayId === dayId && command.kind === "start")) {
        await mergeSnapshot(db, await api(`api/days/${dayId}`));
      }
    }
    connection = "BrewScribe server: connected.";
    connectionUnavailable = false;
    if (errors.length) showError(new Error(errors.join("\n")), "sync");
    else if (errorSource === "sync") $("error").hidden = true;
  } catch (error) {
    connectionUnavailable = true;
    connection = error.status === 401 || error.status === 403
      ? "BrewScribe server: refused this page's requests. Entries stay saved on this device."
      : error.transport ? offlineMessage
        : "BrewScribe server: update incomplete. Entries stay saved on this device; see the error and retry.";
    if (error.transport) {
      if (errorSource === "sync") $("error").hidden = true;
    } else showError(error, "sync");
  }
  try { await render(); }
  finally { $("status").setAttribute("aria-busy", "false"); }
}

function sync() {
  if (!syncPromise) syncPromise = performSync().finally(() => { syncPromise = undefined; });
  return syncPromise;
}

async function syncCommittedChanges() {
  const alreadyRunning = !!syncPromise;
  await sync();
  // A poll may have read its queue just before this save committed. Flush once more,
  // but do not spin on an unavailable connection or a rejected protocol response.
  if (alreadyRunning && !connectionUnavailable) await sync();
}

function value(id) {
  const input = $(id);
  if (input.validity.badInput || !input.value.trim()) throw fieldError(id, `Enter a valid ${input.labels?.[0]?.textContent.trim() || "measurement"} before saving.`);
  const number = Number(input.value);
  if (!Number.isFinite(number)) throw fieldError(id, "Measurements must be finite numbers.");
  return number;
}

function text(id) {
  const content = $(id).value.trim();
  if (!content) throw fieldError(id, "Fill in this field before saving.");
  return content;
}

function entryData(kind, recipeAddition) {
  if (kind === "note") return {text: text("note")};
  const vesselId = $("vessel").value;
  const configured = vessels.find(vessel => vessel.id === vesselId);
  if (!configured) throw fieldError("vessel", "Choose the actual configured vessel before saving readings or additions. Notes do not require a vessel.");
  const vessel = configured.name;
  if (recipeAddition) {
    const hops = recipeAddition.addition_type === "hops";
    if (kind !== (hops ? "hops" : "addition")) throw new Error("The recipe addition belongs in a different recording form.");
    if (recordedRecipeAdditions.has(recipeAdditionMark(recipeAddition.key, recipeAddition.name))) throw new Error("This recipe addition is already recorded. Use the manual fields for an additional dose.");
    if (!contextRecipeLinkId || !(hops ? expectedHops : expectedFinings).some(item => item.key === recipeAddition.key &&
        item.name === recipeAddition.name && item.amount === recipeAddition.amount && item.unit === recipeAddition.unit && !item.error)) {
      throw new Error("This recipe addition is no longer current. Review the current recipe before recording.");
    }
    return {vessel, vessel_id: vesselId, name: recipeAddition.name, amount: recipeAddition.amount,
      unit: recipeAddition.unit, quantity_input: recipeAddition.quantity_input, addition_type: recipeAddition.addition_type,
      [hops ? "recipe_hop_key" : "recipe_addition_key"]: recipeAddition.key};
  }
  if (kind === "volume") {
    if (usingLevels()) return {vessel, vessel_id: vesselId, ...levelData(), unit: $("volume-unit").value, basis: "observed"};
    requireReadingMeaning("volume");
    const volume = value("volume");
    if (volume < 0) throw fieldError("volume", "Volume can't be negative.");
    return {vessel, vessel_id: vesselId, value: volume, unit: $("volume-unit").value, basis: "observed"};
  }
  if (["addition", "hops"].includes(kind)) {
    const hops = kind === "hops";
    if (!hops && isMash() && mashVessel?.id && vesselId !== mashVessel.id && !$("confirm-mash-target").checked) {
      throw fieldError("confirm-mash-target", "Verify the actual mash target before saving this addition. Choose the recipe's mash vessel or explicitly confirm the different target.");
    }
    const field = hops ? "hop-amount" : "amount";
    if (hops && additionPreset($("hop-name").value.trim())?.name === "Whirlfloc") {
      throw fieldError("hop-name", "Whirlfloc is a fining, not hops. Record the actual tablet count in Treatments & additions; grams are not converted to tablets.");
    }
    const quantity_input = text(field);
    let quantity;
    try { quantity = parseAdditionQuantity(kind); }
    catch (error) { error.field = field; throw error; }
    const data = {vessel, vessel_id: vesselId, ...quantity, quantity_input,
      name: text(hops ? "hop-name" : "addition-name")};
    if (hops) {
      if (!["oz", "g", "lb", "kg"].includes(data.unit.toLowerCase())) {
        throw fieldError(field, "Hop additions need a weight unit: oz, g, lb, or kg.");
      }
      data.addition_type = "hops";
      if ($("alpha-acid").value.trim() || $("alpha-acid").validity.badInput) {
        data.alpha_acid_percent = value("alpha-acid");
        if (data.alpha_acid_percent < 0 || data.alpha_acid_percent > 100) {
          throw fieldError("alpha-acid", "Alpha acid percentage must be between 0 and 100.");
        }
      }
    } else if (additionPreset(data.name)?.name === "Whirlfloc") {
      data.addition_type = "fining";
    }
    return data;
  }
  if (kind === "ph") {
    const reading = value("ph");
    if (reading < 0 || reading > 14) throw fieldError("ph", "pH must be between 0 and 14.");
    const data = {vessel, vessel_id: vesselId, value: reading};
    if ($("ph-temperature").value.trim() || $("ph-temperature").validity.badInput) {
      requireSampleTemperature("ph-temperature");
      data.temperature = value("ph-temperature");
      data.temperature_unit = $("ph-temperature-unit").value;
      if (data.temperature < (data.temperature_unit === "c" ? -273.15 : -459.67)) {
        throw fieldError("ph-temperature", "Temperature cannot be below absolute zero.");
      }
    }
    return data;
  }
  const instrument = $("instrument").value, observation = gravityObservation(), scale = observation.scale;
  if (!gravityOrigin) {
    requireReadingMeaning("gravity");
  }
  requireSampleConfirmation("gravity");
  if ($("gravity-temperature").value.trim() || $("gravity-temperature").validity.badInput) requireSampleTemperature("gravity-temperature");
  const reading = value(observation.field);
  if (scale === "sg" ? reading < 0.9 || reading > 1.5 : reading < 0 || reading > 100) {
    throw fieldError(observation.field, "Use SG from 0.900 to 1.500, or Brix/Plato from 0 to 100.");
  }
  const data = {vessel, vessel_id: vesselId, instrument, scale, value: reading};
  if (instrument === "refractometer" && scale === "brix") {
    return {...data, ...refractometerData()};
  }
  if ($("gravity-temperature").value.trim() || $("gravity-temperature").validity.badInput) {
    data.temperature = value("gravity-temperature");
    data.temperature_unit = $("gravity-temperature-unit").value;
    if (data.temperature < (data.temperature_unit === "c" ? -273.15 : -459.67)) {
      throw fieldError("gravity-temperature", "Temperature cannot be below absolute zero.");
    }
  }
  return data;
}
/* Sparge water's volume from the HLT's levels, checked as BrewScribe's server checks it: both levels, neither negative,
   the level after lower than before, and the value the difference, rounded to the decimals typed. A level on its own
   waits in its box for the other. */
function levelData() {
  const [beforeId, afterId] = levelIds;
  if (!$(beforeId).value.trim() && !$(beforeId).validity.badInput) {
    throw fieldError(beforeId, "Add the HLT's level before the sparge too, then save.");
  }
  if (!$(afterId).value.trim() && !$(afterId).validity.badInput) {
    throw fieldError(afterId, "Add the HLT's level after the sparge, then save. The level before stays in this tab until then.");
  }
  for (const id of levelIds) requireReadingMeaning(id);
  const before = value(beforeId), after = value(afterId);
  for (const [id, level] of [[beforeId, before], [afterId, after]]) {
    if (level < 0) throw fieldError(id, "The HLT's level can't be negative.");
  }
  if (after >= before) throw fieldError(afterId, LEVEL_NOT_LOWER);
  const data = {value: spargeWater($(beforeId).value, $(afterId).value).value, level_before: before, level_after: after};
  // The kept level brings the time it was given, here or in Brew Day.
  const kept = keptLevelShown() && keptLevel();
  if (kept) data.level_before_at = kept.given_at;
  return data;
}
// The level before the sparge typed on its own at Sparge water: Save keeps it in BrewScribe until the level after.
function levelToKeep() {
  return usingLevels() && !keptLevelShown() && !!$("level-before").value.trim() && !$("level-before").validity.badInput &&
    !$("level-after").value.trim() && !$("level-after").validity.badInput;
}
// The kept level in the Before box with nothing after it: no sparge water to save yet.
function keptLevelAlone() {
  return usingLevels() && keptLevelShown() && !$("level-after").value.trim() && !$("level-after").validity.badInput;
}
// The level after the sparge typed with no level before: it waits in its box for that.
function afterAlone() {
  return usingLevels() && !!$("level-after").value.trim() && !$("level-after").validity.badInput &&
    !$("level-before").value.trim() && !$("level-before").validity.badInput;
}
/* Keeps the level before the sparge, typed on its own at Sparge water, in BrewScribe's server until the level after,
   given here or in Brew Day. It isn't an entry: a new level replaces it, and a sparge water saved from either screen
   uses it up. False when the server can't be reached: the level then stays typed in this tab. */
async function keepLevelBefore() {
  const vesselId = $("vessel").value, vessel = vessels.find(item => item.id === vesselId);
  if (!vessel) throw fieldError("vessel", "Choose the actual configured vessel before saving readings or additions. Notes do not require a vessel.");
  requireReadingMeaning("level-before");
  const level = value("level-before");
  if (level < 0) throw fieldError("level-before", "The HLT's level can't be negative.");
  const dayId = selected, worksheet = worksheetKey(), typed = $("level-before").value, volumeUnit = $("volume-unit").value;
  saving = true;
  $("recording-fields").disabled = true;
  updateFields();
  try {
    let kept;
    try {
      ({kept_level: kept} = await api(`api/days/${encodeURIComponent(dayId)}/kept-level`, {entry_id: uuid(), value: level,
        unit: volumeUnit, vessel: vessel.name, vessel_id: vesselId, source_id: device}));
    } catch (error) {
      if (!error.transport) throw error;
      // As a failed sync would say: the page is offline until the server answers again.
      connectionUnavailable = true;
      connection = offlineMessage;
      return false;
    }
    if (!validKeptLevel(kept)) throw new Error("BrewScribe's server didn't say it kept the level. Nothing was saved; try again.");
    await keepLevel(db, dayId, kept);
    // The box now shows the kept level, as it was typed.
    if (selected === dayId && worksheetKey() === worksheet && $("level-before").value === typed) {
      $("level-before").dataset.kept = typed;
    }
    stashDraft(false);
    saveReceipts.set("save-status", {dayId, worksheet, at: kept.given_at, kept: kept.entry_id, ids: [],
      names: `${vessel.name} ${typed.trim()} ${unit(volumeUnit)} before the sparge`, stage: contextLabel(), savedAt: Date.now()});
    return true;
  } finally {
    saving = false;
    await render();
  }
}
// Whether there's a volume to save: at Sparge water the HLT's levels, unless the sparge volume is typed instead.
function volumeTyped() {
  return (usingLevels() ? levelIds : ["volume"]).some(id => $(id).value.trim() || $(id).validity.badInput);
}

function requireReadingMeaning(id) {
  if (!readingControls.get(id)?.unitChanged) return;
  const config = readingRange(id), input = $(id), number = Number(input.value);
  const outside = input.validity.badInput || !Number.isFinite(number) || number < config.low ||
    (config.high !== undefined && number > config.high);
  throw fieldError(id, outside
    ? `The unit or scale changed while this number was entered. ${input.value || "This number"} is outside the supported ${config.label} range (${config.low}${config.high === undefined ? " or higher" : ` to ${config.high}`}). Switch back to the measured unit or scale, or re-enter the actual number. No conversion was made.`
    : "The unit or scale changed while this number was entered. Confirm its new meaning below or re-enter the actual number. No conversion was made.");
}
function requireSampleTemperature(id) {
  if (!["c", "f"].includes($(`${id}-unit`).value)) {
    throw fieldError(id, "Connect to CraftBeerPi to read its temperature setting before entering a sample temperature.");
  }
  requireReadingMeaning(id);
  requireSampleConfirmation(id);
}
function requireSampleConfirmation(id) {
  const field = id === "gravity" ? gravityObservation().field : id;
  value(field);
  const control = readingControls.get(id);
  let warning;
  try { warning = readingWarning(id); }
  catch (error) { throw fieldError(field, error.message); }
  if (warning && control.sampleConfirmed !== readingConfirmationKey(id)) {
    throw fieldError(field, warning);
  }
}
function localBackupName(day) {
  const name = (day.name || "Brew day").normalize("NFC")
    .replace(/[<>:"/\\|?*\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, "-")
    .replace(/\s+/g, " ").replace(/[. ]+$/, "").slice(0, 100) || "Brew day";
  const started = new Date(day.started_at);
  const stamp = Number.isFinite(started.getTime())
    ? `${started.toISOString().slice(0, 19).replace("T", " ").replace(/:/g, "-")} UTC`
    : "recorded time unavailable";
  return `${name} - ${stamp} - local backup.json`;
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

$("start-form").addEventListener("submit", event => {
  event.preventDefault();
  run(async () => {
    stashDraft();
    const state = await localState(db);
    await beginLog(state, startRecipe(state.recipe), $("brew-name").value.trim(), "log-title");
  });
});
// Starts a log following `recipe` (or none) and shows it, with the cursor at `focus`. A blank name gets the default.
async function beginLog(state, recipe, name, focus) {
  const recipeLink = recipe ? {entry_id: uuid(), recipe} : undefined;
  const startedAt = new Date();
  const payload = {day_id: uuid(), started_at: startedAt.toISOString(), name: name || defaultBrewName(recipe, startedAt)};
  await startDay(db, payload, recipeLink);
  $("start-notice").hidden = true;
  selected = payload.day_id;
  activeRecipeLink = recipeLink || null;
  recipeForFollowing = state.recipe;
  followingStep = undefined;
  recordingPrompt = undefined;
  manualStage = undefined;
  restoreDraft();
  $("brew-name").value = "";
  await render();
  $(focus).focus();
  await syncCommittedChanges();
}
async function saveEntries(kinds, recipeAddition) {
    if (saving) return;
    if (!canRecord) throw new Error("Select an open brew log before recording.");
    if (contextWarning) throw fieldError("stage-navigation", "The remembered stage or recipe link is unavailable. Use the stage arrows or choose an available recipe observation before recording. Existing readings were not relabelled.");
    if (!kinds.length) {
      // Nothing is wrong with any box, so none is marked: the cursor just goes to the stage's first reading.
      const error = new Error("Enter a volume, gravity or pH reading first. Empty boxes are never recorded.");
      error.focusField = readingBox($("volume-group").parentElement.firstElementChild.id.replace(/-group$/, ""));
      throw error;
    }
    const errors = [];
    const entries = kinds.map(kind => {
      let data;
      try { data = entryData(kind, recipeAddition); }
      catch (error) {
        if (!errors.some(previous => previous.field === error.field && previous.message === error.message)) errors.push(error);
        return;
      }
      if (contextRecipeLinkId) data.recipe_link_id = contextRecipeLinkId;
      if (recordingPrompt) data.recipe_prompt_id = recordingPrompt.prompt_id;
      if (recordingPrompt?.measurement_stage) data.measurement_stage = recordingPrompt.measurement_stage;
      if (manualStage) data.measurement_stage = manualStage.id;
      return {
        entry_id: uuid(), kind: kind === "hops" ? "addition" : kind, source_id: device,
        occurred_at: new Date().toISOString(), data,
        source_clock: {clock_id: clockId, monotonic_ms: Math.floor(performance.now())},
      };
    });
    if (errors.length) {
      const error = errors[0];
      error.errors = errors;
      throw error;
    }
    const destination = `${contextLabel()}${entries[0].data.vessel ? ` · ${entries[0].data.vessel}` : " · note (no vessel)"}`;
    saving = true;
    const focused = document.activeElement;
    $("recording-fields").disabled = true;
    updateFields();
    try {
      await addEntries(db, selected, entries);
      // A sparge water uses up the level kept before the sparge, as the server does once it's sent.
      if (entries.some(entry => entry.kind === "volume" && entry.data.measurement_stage === SPARGE_WATER)) {
        await keepLevel(db, selected, null);
        delete $("level-before").dataset.kept;
      }
      const fields = {
        // A saved Sparge water volume empties both ways of giving it: the HLT's levels and the typed volume.
        volume: ["volume", ...levelIds], gravity: ["gravity", ...gravityEquivalentIds, "gravity-temperature"], ph: ["ph", "ph-temperature"],
        note: ["note"], addition: ["amount", "addition-name"], hops: ["hop-amount", "hop-name", "alpha-acid"],
      };
      // What was typed, so Undo can put it back to fix.
      const typed = recipeAddition ? undefined : readingSnapshot(kinds.flatMap(kind => fields[kind]));
      if (!recipeAddition) for (const kind of kinds) for (const id of fields[kind]) $(id).value = "";
      for (const kind of kinds) {
        if (kind === "addition" && !recipeAddition) delete quantityExplicitUnits.amount;
        if (kind === "hops" && !recipeAddition) delete quantityExplicitUnits["hop-amount"];
      }
      if (kinds.includes("gravity")) { $("atc-range").checked = false; gravityOrigin = undefined; }
      if (kinds.includes("addition") && !recipeAddition) {
        $("confirm-mash-target").checked = false;
        waterUnitDefault = waterTreatmentPhase() === "mash" ? "mL" : "g";
        quantityGuard = ""; quantityOriginUnit = ""; presetOnlyName = ""; $("custom-unit").checked = false;
      }
      stashDraft(false);
      const names = entries.map(entry => entry.kind === "note" ? "note" : entryValue(entry, true, false)).join(", ");
      const status = kinds[0] === "addition" ? "addition-save-status" : kinds[0] === "hops" ? "hops-save-status"
        : kinds[0] === "note" ? "note-save-status" : "save-status";
      saveReceipts.set(status, {dayId: selected, worksheet: worksheetKey(), at: entries[0].occurred_at,
        recipeChoice: !!recipeAddition, ids: entries.map(entry => entry.entry_id), names, destination,
        vessel: entries[0].data.vessel || "", stage: contextLabel(), savedAt: Date.now(), typed,
        // Readings at Sparge water come from the HLT: its volume is what went into the mash tun.
        from: status === "save-status" && atSpargeWater()});
      // Undo is offered for 10 seconds; redraw when it goes.
      setTimeout(() => run(render), UNDO_MS + 50);
      syncReadingControls();
    } finally {
      saving = false; await render();
      // A one-click recipe record rebuilds its button as "✓ Recorded": the cursor goes back onto it.
      const again = recipeAddition && [...document.querySelectorAll("button[data-recipe-key]")]
        .find(button => button.dataset.recipeKey === recipeAddition.key);
      if (again && !focused?.isConnected) again.focus({preventScroll: true});
      else if (canRecord && $("recording-fields").contains(focused)) {
        const reading = [...readingControls].find(([, control]) =>
          control.wrapper.contains(focused) || control.confirm === focused || control.sampleConfirm === focused);
        const target = reading && (focused.matches(":disabled") || !focused.checkVisibility())
          ? $(reading[0]) : focused;
        target.focus({preventScroll: true});
      }
    }
    await syncCommittedChanges();
}
$("entry-form").addEventListener("submit", event => {
  event.preventDefault();
  run(async () => {
    if (saving) return;
    const kinds = ["volume", "gravity", "ph"].filter(id => id === "gravity" ? hasGravityReading()
      : id === "volume" ? volumeTyped() : $(id).value.trim() || $(id).validity.badInput);
    const others = kinds.filter(kind => kind !== "volume");
    // The level before the sparge on its own is kept by BrewScribe for the level after, and the rest saves.
    if (levelToKeep()) {
      if (!await keepLevelBefore() && !others.length) {
        throw fieldError("level-after", "BrewScribe's server can't be reached, so it can't keep this level yet. It stays in this tab: add the level after the sparge and save, or save again once connected.");
      }
      if (others.length) await saveEntries(others);
      return;
    }
    // The level before, already kept, or the level after on its own waits for the other while the rest saves.
    if (keptLevelAlone() || afterAlone()) {
      if (others.length) return saveEntries(others);
      if (keptLevelAlone()) {
        throw fieldError("level-after", "BrewScribe is already keeping the level before the sparge. Add the level after the sparge, then save.");
      }
    }
    return saveEntries(kinds);
  }, $("entry-form"));
});
for (const [form, kind] of [["hops-form", "hops"], ["addition-form", "addition"], ["note-form", "note"]]) {
  $(form).addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      if (kind === "addition") setWaterIngredient($("addition-name").value.trim());
      await saveEntries([kind]);
      const receipt = saveReceipts.get("note-save-status");
      if (kind === "note" && receipt?.dayId === selected && receipt.worksheet === worksheetKey() &&
          !$("note").value.trim() && document.body.dataset.editingForm === "note-form" &&
          ["volume", "gravity", "ph"].some(id => id === "gravity"
            ? hasGravityReading() : id === "volume" ? volumeTyped() : $(id).value.trim() || $(id).validity.badInput)) {
        document.body.dataset.editingForm = "entry-form";
      }
    }, $(form));
  });
}
/* ---------- Undo, Correct... and Withdraw ----------
   Nothing in the log is edited or deleted. Undo and Withdraw add a "withdrawal" entry naming what they take back; a
   correction is a new entry naming the one it replaces. All of them stay in the log and the report. */
function readingSnapshot(ids) {
  const gravity = ids.includes("gravity");
  return {values: Object.fromEntries(ids.map(id => [id, $(id).value])), atcRange: gravity && $("atc-range").checked,
    gravityOrigin: gravity && gravityOrigin ? {...gravityOrigin} : undefined,
    units: Object.fromEntries(["gravity-temperature", "ph-temperature"].filter(id => ids.includes(id))
      .map(id => [`${id}-unit`, $(`${id}-unit`).value])),
    spargeMode: ids.some(id => levelIds.includes(id)) ? spargeMode : undefined};
}
// Back in the boxes, unless something new has been typed there since. True if it was put back.
function restoreReadings(snapshot) {
  const values = Object.entries(snapshot?.values || {}).filter(([, value]) => value);
  if (!values.length || values.some(([id]) => typedValue(id))) return false;
  for (const [id, value] of values) $(id).value = value;
  if (snapshot.values["level-before"]) delete $("level-before").dataset.kept;
  for (const [id, value] of Object.entries(snapshot.units || {})) if (value) $(id).value = value;
  if (snapshot.atcRange) $("atc-range").checked = true;
  if (snapshot.gravityOrigin) gravityOrigin = {...snapshot.gravityOrigin};
  if (snapshot.spargeMode && atSpargeWater()) spargeMode = snapshot.spargeMode;
  stashDraft(false);
  syncReadingControls();
  updateGravityPreview();
  renderSpargeForm();
  updateDraftNotice();
  return true;
}
function withdrawal(ids) {
  return {entry_id: uuid(), kind: "withdrawal", source_id: device, occurred_at: new Date().toISOString(),
    data: {withdraws: ids}, source_clock: {clock_id: clockId, monotonic_ms: Math.floor(performance.now())}};
}
async function undoSave(status) {
  const receipt = saveReceipts.get(status);
  if (!receipt || receipt.undone || receipt.kept || saving) return;
  if (receipt.dayId !== selected) throw new Error("That save belongs to another brew log. Nothing changed.");
  saving = true;
  try {
    await addEntries(db, receipt.dayId, [withdrawal(receipt.ids)]);
    saveReceipts.set(status, {...receipt, undone: true, restored: restoreReadings(receipt.typed)});
  } finally { saving = false; await render(); }
  const target = Object.keys(receipt.typed?.values || {}).map(id => $(id)).find(field => field.value && field.checkVisibility());
  (target || $(`${status}-brief`).closest(".save-row").querySelector("button[type=submit]") || $("composer")).focus();
  await syncCommittedChanges();
}

let correcting, correctingBusy = false;
function entryLabel(entry) {
  return `${entry.kind === "note" ? `Note "${entry.data.text.length > 40 ? `${entry.data.text.slice(0, 40)}\u2026` : entry.data.text}"` : entryValue(entry, true)}, ${clockTime(entry.occurred_at)}`;
}
async function openCorrection(ids, origin = {}) {
  if (saving) throw new Error("Wait for the current save to finish, then try Correct\u2026 again.");
  const state = await localState(db), day = state.days.find(item => item.day_id === selected);
  if (!day || day.status === "finished") throw new Error("A finished brew log can't be corrected. Its report shows every entry as recorded.");
  const dayEntries = state.entries.filter(entry => entry.day_id === selected), gone = supersededEntries(dayEntries);
  const candidates = ids.map(id => dayEntries.find(entry => entry.entry_id === id))
    .filter(entry => entry && Object.hasOwn(kindNames, entry.kind) && !gone.has(entry.entry_id));
  if (!candidates.length) throw new Error("That entry has already been replaced or withdrawn. The brew log shows what happened.");
  correcting = {origin, candidates, entry: undefined, opener: document.activeElement};
  $("correct-choose").hidden = candidates.length === 1;
  $("correct-form").hidden = true;
  paint("correct-choices", [clockFormat, ...candidates.map(entry => entry.entry_id)], container => {
    for (const entry of candidates) {
      const choice = document.createElement("button");
      choice.type = "button";
      choice.className = "secondary";
      choice.textContent = entryLabel(entry);
      choice.addEventListener("click", () => showCorrection(entry));
      container.append(choice);
    }
  });
  $("correct-dialog").showModal();
  if (candidates.length === 1) showCorrection(candidates[0]);
  else $("correct-choices").querySelector("button").focus();
}
function correctionField(id, label, value, {multiline = false, hint = ""} = {}) {
  const wrap = document.createElement("label"), input = document.createElement(multiline ? "textarea" : "input");
  wrap.htmlFor = id;
  input.id = id;
  input.value = value ?? "";
  if (multiline) { input.rows = 4; input.maxLength = 4000; }
  else { input.autocomplete = "off"; input.spellcheck = false; }
  wrap.append(label);
  if (hint) {
    const optional = document.createElement("span");
    optional.className = "optional";
    optional.textContent = ` ${hint}`;
    wrap.append(optional);
  }
  wrap.append(input);
  return wrap;
}
function showCorrection(entry) {
  correcting.entry = entry;
  const {data} = entry, fields = [];
  const temperatureUnit = data.temperature_unit || preferredTemperatureUnit;
  const numeric = (id, label, value, hint) => {
    const field = correctionField(id, label, value, {hint});
    field.querySelector("input").inputMode = "decimal";
    return field;
  };
  if (entry.kind === "ph") fields.push(numeric("correct-value", "pH", data.value, "(0–14)"));
  if (entry.kind === "gravity") fields.push(numeric("correct-value", `Gravity (${gravityLabel(data.scale)})`, data.value,
    data.scale === "sg" ? "(for example 1.050)" : "(0–100)"));
  if (entry.kind === "volume") {
    // Sparge water worked out from the HLT's levels is corrected by its levels, so the two never disagree.
    const levels = savedLevels(data), word = unit(data.unit);
    if (levels) {
      fields.push(numeric("correct-level-before", `${data.vessel} level before the sparge (${word})`, levels[0]),
        numeric("correct-level-after", `${data.vessel} level after the sparge (${word})`, levels[1]));
    } else {
      fields.push(numeric("correct-value", `${data.measurement_stage === SPARGE_WATER ? "Sparge water" : "Volume"} (${word})`, data.value));
    }
  }
  if (["ph", "gravity"].includes(entry.kind) && temperatureUnit) {
    fields.push(numeric("correct-temperature", `Sample temperature (°${temperatureUnit.toUpperCase()})`, data.temperature, "(optional)"));
  }
  if (entry.kind === "addition") {
    fields.push(correctionField("correct-name", "Ingredient", data.name),
      numeric("correct-amount", `Amount (${unit(data.unit, 2)})`, data.amount));
  }
  if (entry.kind === "note") fields.push(correctionField("correct-text", "Note", data.text, {multiline: true}));
  $("correct-fields").replaceChildren(...fields);
  setText("correct-original", `Saved ${clockTime(entry.occurred_at)}${data.measurement_stage ? ` in ${stageName(data.measurement_stage)}` : ""}${data.vessel ? ` · ${data.vessel}` : ""}: ${entry.kind === "note" ? "note" : entryValue(entry, true)}`);
  $("correct-error").hidden = true;
  $("correct-choose").hidden = true;
  $("correct-form").hidden = false;
  const first = $("correct-fields").querySelector("input, textarea");
  first.focus();
  first.select?.();
}
function correctedData(entry) {
  const data = {...entry.data, replaces: entry.entry_id};
  const number = (id, what) => {
    const text = $(id).value.trim().replace(",", ".");
    const value = Number(text);
    if (!text || !Number.isFinite(value)) throw fieldError(id, `Enter ${what} as a number.`);
    return value;
  };
  if (entry.kind === "ph") {
    data.value = number("correct-value", "the pH");
    if (data.value < 0 || data.value > 14) throw fieldError("correct-value", "pH must be between 0 and 14.");
  } else if (entry.kind === "gravity") {
    data.value = number("correct-value", "the gravity");
    if (data.scale === "sg" ? data.value < .9 || data.value > 1.5 : data.value < 0 || data.value > 100) {
      throw fieldError("correct-value", data.scale === "sg" ? "Enter SG as a decimal, for example 1.050." : "Brix and Plato must be between 0 and 100.");
    }
  } else if (entry.kind === "volume" && $("correct-level-before")) {
    const before = number("correct-level-before", "the level before the sparge");
    const after = number("correct-level-after", "the level after the sparge");
    if (before < 0) throw fieldError("correct-level-before", "The HLT's level can't be negative.");
    if (after < 0) throw fieldError("correct-level-after", "The HLT's level can't be negative.");
    if (after >= before) throw fieldError("correct-level-after", "The level after the sparge should be lower than before it.");
    const typed = ["correct-level-before", "correct-level-after"].map(id => $(id).value.trim().replace(",", "."));
    Object.assign(data, {value: spargeWater(...typed).value, level_before: before, level_after: after});
  } else if (entry.kind === "volume") {
    data.value = number("correct-value", "the volume");
    if (data.value < 0) throw fieldError("correct-value", "Volume can't be negative.");
  } else if (entry.kind === "addition") {
    data.name = $("correct-name").value.trim();
    if (!data.name) throw fieldError("correct-name", "Enter what was added.");
    data.amount = number("correct-amount", "the amount");
    if (data.amount <= 0) throw fieldError("correct-amount", "The amount must be more than 0.");
    if (data.quantity_input) data.quantity_input = `${data.amount} ${data.unit}`;
  } else if (entry.kind === "note") {
    data.text = $("correct-text").value.trim();
    if (!data.text) throw fieldError("correct-text", "Enter the note, or use Withdraw to take it back.");
  }
  if ($("correct-temperature")) {
    if ($("correct-temperature").value.trim()) {
      data.temperature = number("correct-temperature", "the sample temperature");
      data.temperature_unit = entry.data.temperature_unit || preferredTemperatureUnit;
    } else {
      delete data.temperature;
      if (!("calibration_temperature" in data)) delete data.temperature_unit;
    }
  }
  const canonical = value => JSON.stringify(Object.keys(value).filter(key => key !== "replaces").sort().map(key => [key, value[key]]));
  if (canonical(data) === canonical(entry.data)) throw fieldError($("correct-fields").querySelector("input, textarea").id, "Nothing changed. Change a value, or Cancel.");
  return data;
}
function correctionFailed(error) {
  setText("correct-error", error.message);
  $("correct-error").hidden = false;
  for (const field of $("correct-fields").querySelectorAll("[aria-invalid]")) field.removeAttribute("aria-invalid");
  if (error.field && $(error.field)) { $(error.field).setAttribute("aria-invalid", "true"); $(error.field).focus(); }
}
function correctingDone(message) {
  $("correct-dialog").close();
  setText("history-status", message);
  setText("stage-announce", message);
}
async function finishCorrection(change) {
  if (correctingBusy || !correcting?.entry) return;
  correctingBusy = true;
  for (const id of ["correct-save", "correct-cancel", "correct-withdraw"]) $(id).disabled = true;
  try {
    await change(correcting.entry);
  } catch (error) {
    correctionFailed(error);
    return;
  } finally {
    correctingBusy = false;
    for (const id of ["correct-save", "correct-cancel", "correct-withdraw"]) $(id).disabled = false;
  }
  await render();
  const {opener} = correcting;
  if (opener?.isConnected && opener.checkVisibility()) opener.focus();
  else $("history-heading").focus();
  await syncCommittedChanges();
}
$("correct-form").addEventListener("submit", event => {
  event.preventDefault();
  run(() => finishCorrection(async entry => {
    const data = correctedData(entry);
    const clock = entry.source_clock || entry.timing?.source_clock;
    // Same measurement, corrected: it keeps the reading's own time and capture instant.
    const fixed = {entry_id: uuid(), kind: entry.kind, source_id: device, occurred_at: entry.occurred_at, data,
      ...(clock ? {source_clock: {clock_id: clock.clock_id, monotonic_ms: clock.monotonic_ms}} : {})};
    await addEntries(db, selected, [fixed]);
    const {status} = correcting.origin, receipt = status && saveReceipts.get(status);
    if (receipt?.ids.includes(entry.entry_id)) {
      saveReceipts.set(status, {...receipt, ids: receipt.ids.map(id => id === entry.entry_id ? fixed.entry_id : id),
        names: entry.kind === "note" ? "note" : entryValue(fixed, true, false), corrects: true, savedAt: 0, at: new Date().toISOString()});
    }
    correctingDone(`\u2713 Correction saved: ${entry.kind === "note" ? "the note" : entryValue(fixed, true)} replaces ${entryLabel(entry)}. The old entry stays in the log, marked as replaced.`);
  }));
});
$("correct-withdraw").addEventListener("click", () => run(() => finishCorrection(async entry => {
  await addEntries(db, selected, [withdrawal([entry.entry_id])]);
  correctingDone(`Withdrawn: ${entryLabel(entry)}. It stays in the log, marked as withdrawn, and readings leave it out.`);
})));
$("correct-cancel").addEventListener("click", () => $("correct-dialog").close());
$("correct-dialog").addEventListener("cancel", event => { if (correctingBusy) event.preventDefault(); });
$("entries").addEventListener("click", event => {
  const button = event.target.closest("button[data-correct]");
  if (button) run(() => openCorrection([button.dataset.correct]));
});

// Clear empties the reading boxes. For 10 seconds Undo clear takes its place and puts them back: right after a clear
// there's nothing left to clear, and on a phone the two side by side would wrap the pinned Save row onto a third line.
function offerUndoClear(snapshot) {
  const hadFocus = [$("clear-readings"), $("undo-clear")].includes(document.activeElement);
  clearedReadings = snapshot;
  clearTimeout(clearedTimer);
  $("undo-clear").hidden = !snapshot;
  $("clear-readings").hidden = !!snapshot;
  if (snapshot) clearedTimer = setTimeout(() => offerUndoClear(undefined), UNDO_MS);
  if (hadFocus) $(snapshot ? "undo-clear" : "clear-readings").focus({preventScroll: true});
}
$("clear-readings").addEventListener("click", () => {
  // The level BrewScribe keeps before the sparge isn't typed in this tab, so it stays in the Before box.
  const kept = keptLevelShown(), typed = readingFields.filter(id => !(kept && id === "level-before"));
  const snapshot = readingSnapshot(typed);
  const cleared = Object.values(snapshot.values).some(Boolean) ? {...snapshot, worksheet: worksheetKey()} : undefined;
  gravityOrigin = undefined;
  clearFormFeedback($("entry-form"));
  for (const id of typed) $(id).value = "";
  $("gravity-temperature-unit").value = $("ph-temperature-unit").value = preferredTemperatureUnit;
  $("atc-range").checked = false;
  stashDraft(false);
  syncReadingControls();
  updateGravityPreview();
  renderSpargeForm();
  updateDraftNotice();
  setText("save-status", cleared ? "Unsaved readings cleared. Saved entries are unchanged." : "Nothing to clear. Saved entries are unchanged.");
  offerUndoClear(cleared);
});
$("undo-clear").addEventListener("click", () => {
  const snapshot = clearedReadings;
  offerUndoClear(undefined);
  if (!snapshot || snapshot.worksheet !== worksheetKey() || !restoreReadings(snapshot)) {
    setText("save-status", "Couldn't put the readings back: something new was typed, or the stage changed.");
    return;
  }
  setText("save-status", "Readings put back. Nothing was saved.");
  Object.keys(snapshot.values).map(id => $(id)).find(field => field.value && field.checkVisibility())?.focus();
});
$("close").addEventListener("click", () => run(async () => {
  if (saving) throw new Error("Wait for the current save to finish before closing the log.");
  stashDraft();
  const unsaved = [...drafts.values()].filter(draft => draft.dayId === selected && draftHasValues(draft));
  const choice = await askToFinish(unsaved);
  if (choice.action === "record") {
    await openStage({stage: "transfer", known: true, focus: choice.focus});
    // A gravity typed but not saved: the cursor goes in the box it was typed in, not the slider scale's.
    const typedIn = choice.focus === "gravity" ? gravityObservation().field : "";
    if (typedIn && typedIn !== "gravity" && $(typedIn).value) focusReading($(typedIn));
    return;
  }
  if (choice.action !== "finish") return;
  const finishedId = selected;
  await changeDay(db, finishedId, "finish");
  selected = "";
  if (location.hash) {
    const url = new URL(location.href);
    url.hash = "";
    history.replaceState(null, "", url);
  }
  await render();
  $("brew-name").focus();
  await syncCommittedChanges();
}));
$("resume").addEventListener("click", () => run(async () => {
  await changeDay(db, selected, "resume");
  await render();
  await syncCommittedChanges();
}));
/* Finishes the open log and starts another for the brew begun in it, following the recipe CraftBeerPi has. Saved entries
   never move, so anything typed here and not saved holds it back: saved, it would stay in this log. */
$("start-new-log").addEventListener("click", () => run(async () => {
  newBrewProblem("");
  const again = newBrew;
  if (!again || again.dayId !== selected || !canRecord) return;
  if (saving) return newBrewProblem("Wait for the save under way to finish, then start the new log.");
  stashDraft(false);
  if ([...drafts.values()].some(draft => draft.dayId === selected && (draft.badInput || draftHasValues(draft)))) {
    return newBrewProblem("Something is typed here but not saved. Save it to keep it in this log, or clear it. Then start the new log.");
  }
  const state = await localState(db);
  await changeDay(db, again.dayId, "finish");
  selected = "";
  await beginLog(state, availableRecipe(state.recipe) ? state.recipe : undefined, again.name, "stage-title");
  setText("stage-announce", `Started "${again.name}". The earlier log is finished.`);
}));
$("keep-log").addEventListener("click", () => run(async () => {
  const again = newBrew;
  if (!again) return;
  await keepLog(db, again.dayId, again.started.entry_id);
  await render();
  $("stage-title").focus();
}));
async function downloadSummary(dayId) {
  await sync();
  const state = await localState(db);
  if (state.commands.some(command => command.dayId === dayId)) {
    throw new Error("Some saved changes have not reached BrewScribe yet. They retry automatically; a local backup is also available.");
  }
  const url = new URL(`api/days/${dayId}/summary/download`, base);
  url.searchParams.set("time_zone", Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
  let response;
  try { response = await fetch(url, {credentials: "same-origin", cache: "no-store"}); }
  catch (error) {
    if (!(error instanceof TypeError) && error.name !== "AbortError") throw error;
    throw new Error("The summary cannot be downloaded while disconnected. Your log remains saved; reconnect and try Download summary ZIP again.");
  }
  if (!response.ok || response.headers.get("Content-Type") !== "application/zip") {
    throw new Error("The summary could not be downloaded. Check the connection, then retry.");
  }
  const disposition = response.headers.get("Content-Disposition") || "";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  let filename;
  try {
    filename = encoded ? decodeURIComponent(encoded[1]) : disposition.match(/filename="([^"]+)"/i)?.[1];
  } catch (error) {
    if (!(error instanceof URIError)) throw error;
    throw new Error("BrewScribe returned an unreadable summary filename. Your records are kept; retry the download.");
  }
  if (!filename || /[\\/\x00-\x1f\x7f]/.test(filename) || !filename.endsWith(".zip")) {
    throw new Error("BrewScribe did not return a valid summary filename. Your records are kept; retry the download.");
  }
  saveBlob(await response.blob(), filename);
}
$("download").addEventListener("click", () => run(() => downloadSummary(selected)));
$("download-finished").addEventListener("click", () => run(() => downloadSummary($("download-finished").dataset.dayId)));
$("review-finished").addEventListener("click", () => run(() => openSavedLog($("review-finished").dataset.dayId)));
$("backup").addEventListener("click", () => run(async () => {
  const dayId = selected;
  const state = await localState(db);
  const day = state.days.find(day => day.day_id === dayId);
  if (!day) throw new Error("Select a saved brew day before downloading its local backup.");
  const backup = {
    format_version: 1, scope: "This device only; may include unsynchronized entries.",
    day,
    entries: state.entries.filter(entry => entry.day_id === dayId),
    pending_operations: state.commands.filter(command => command.dayId === dayId),
    recipe_checkpoints: state.prompts[dayId] || [],
    recipe_link: state.recipeLinks[dayId] || null,
    last_retrieved_host_recipe: state.recipe,
  };
  saveBlob(new Blob([JSON.stringify(backup, null, 2)], {type: "application/json"}), localBackupName(day));
}));
async function openLog(dayId) {
  if (saving) throw new Error("Wait for the current save before changing logs.");
  stashDraft();
  browsingBrewDays = false;
  leaveOutOpen = "";
  selected = dayId;
  await selectDay(db, selected);
  clearAllFormFeedback();
  setText("context-status", "");
  await render();
  const heading = $("finished-report").hidden ? $("log-title") : $("finished-report-heading");
  heading.focus();
  heading.scrollIntoView({block: "start"});
  await sync();
}
async function openSavedLog(dayId) {
  let state = await localState(db), day = state.days.find(item => item.day_id === dayId);
  // Past brews lists every finished brew the server has; one this device hasn't seen yet is fetched first.
  if (!day && !connectionUnavailable && pastBrews?.brews.some(brew => brew.day_id === dayId)) {
    await mergeSnapshot(db, await api(`api/days/${dayId}`));
    state = await localState(db);
    day = state.days.find(item => item.day_id === dayId);
  }
  if (!day || day.status !== "finished") {
    throw new Error("Past brews shows finished brews only. Use Current brew to continue the brew in progress.");
  }
  await openLog(dayId);
}

// Past brews -------------------------------------------------------------------------------------------------------

const figureLabels = {brewhouse_efficiency: "Brewhouse efficiency", boil_off: "Boil-off", mash_efficiency: "Mash efficiency"};
const pastBrewsOffline = "The figures need BrewScribe's server. Your brews are listed from this device; reconnect to see them.";

function checkPastBrews(value) {
  if (!value || !Array.isArray(value.brews) || typeof value.complete !== "boolean" || !Number.isSafeInteger(value.window) ||
      !value.brews.every(brew => typeof brew?.day_id === "string" && typeof brew.name === "string" &&
        typeof brew.status === "string" && (brew.figures === null || Array.isArray(brew.figures))) ||
      (value.beersmith !== null && (!Array.isArray(value.beersmith?.counted) || !Array.isArray(value.beersmith?.lines)))) {
    throw new Error("BrewScribe returned an invalid list of past brews.");
  }
  return value;
}

// Asks the server again until every brew is worked out: it works out the ones it hasn't yet a few at a time.
async function loadPastBrews() {
  if (pastBrewsLoading || !db) return;
  pastBrewsLoading = true;
  const asked = pastBrewDays.map(day => day.day_id).sort().join(" ");
  try {
    for (let round = 0; round < 500 && browsingBrewDays; round++) {
      pastBrews = checkPastBrews(await api("api/history"));
      pastBrewsProblem = "";
      pastBrewsFor = asked;
      renderPastBrews();
      if (pastBrews.complete) break;
    }
  } catch (error) {
    pastBrewsProblem = error.transport ? "offline" : error.message;
    renderPastBrews();
  } finally {
    pastBrewsLoading = false;
  }
}

function pastBrewsWanted() {
  return browsingBrewDays && !connectionUnavailable && !pastBrewsLoading &&
    (!pastBrews?.complete || !!pastBrewsProblem || pastBrewsFor !== pastBrewDays.map(day => day.day_id).sort().join(" "));
}

function figureCell(figure) {
  const cell = document.createElement("td"), value = document.createElement("span");
  cell.className = figure.value === null ? "n need" : "n";
  cell.dataset.l = figureLabels[figure.key];
  value.className = "v";
  if (figure.value === null) value.textContent = figure.short;
  else {
    if (figure.rough) {
      const rough = document.createElement("span");
      rough.className = "rough";
      rough.textContent = "≈";
      rough.setAttribute("aria-label", "rough: ");
      value.append(rough);
    }
    const shownUnit = document.createElement("span");
    shownUnit.className = "u";
    shownUnit.textContent = figure.unit;
    value.append(figure.shown, shownUnit);
  }
  cell.append(value);
  return cell;
}

function brewRow(item, brew, server, offline, window) {
  const row = document.createElement("tr");
  row.dataset.dayId = item.day_id;
  if (brew && server) row.className = brew.status === "counted" ? "yes" : brew.status === "pending" ? "" : "off";
  const head = document.createElement("th"), open = document.createElement("button"), when = document.createElement("span");
  head.scope = "row";
  open.type = "button";
  open.className = "brew-name";
  open.dataset.open = item.day_id;
  open.textContent = item.name;
  when.className = "brew-when";
  when.textContent = `${brewTime(item.started_at, {clockFormat})}${brew?.simulator ? " · simulator" : ""}`;
  head.append(open, when);
  row.append(head);
  const across = (words, className = "none-row") => {
    const cell = document.createElement("td");
    cell.className = className;
    cell.colSpan = 3;
    cell.textContent = words;
    row.append(cell);
  };
  if (offline) for (const key of Object.keys(figureLabels)) row.append(figureCell({key, value: null, short: ""}));
  else if (!server || brew?.state === "pending") {
    for (const key of Object.keys(figureLabels)) row.append(figureCell({key, value: null, short: "Working out…"}));
  } else if (!brew) across("Not on BrewScribe's server yet.");
  else if (brew.state === "error") across("Couldn't work these out.");
  else if (brew.nothing_recorded) across("No volumes or gravities were recorded.");
  else for (const figure of brew.figures) row.append(figureCell(figure));
  const status = document.createElement("td");
  status.className = "st";
  status.dataset.l = "In the BeerSmith figures:";
  if (!offline) status.append(brew && server ? statusText(brew, window) : server ? "" : "Working out…");
  const action = !offline && server && brew ? {counted: ["leaveOut", "Leave out…", " "], left_out: ["countAgain", "Count it again", ": "]}[brew.status] : null;
  if (action && leaveOutOpen !== item.day_id) {
    const button = document.createElement("button"), name = document.createElement("span");
    button.type = "button";
    button.className = "quiet";
    button.dataset[action[0]] = item.day_id;
    button.disabled = pastBrewsSaving;
    name.className = "sr-only";
    name.textContent = `${action[2]}${item.name}`;
    button.append(action[1], name);
    status.append(" ", button);
  }
  row.append(status);
  return row;
}

function leaveOutRow(item, server) {
  const row = document.createElement("tr"), cell = document.createElement("td"), form = document.createElement("form");
  const label = document.createElement("label"), optional = document.createElement("span"), reason = document.createElement("input");
  const save = document.createElement("button"), cancel = document.createElement("button"), effect = document.createElement("p");
  row.className = "leave";
  cell.colSpan = 5;
  form.id = "leave-out-form";
  label.htmlFor = "leave-out-reason";
  optional.className = "optional";
  optional.textContent = "(optional)";
  label.append(`Why leave ${item.name} out of the BeerSmith figures? `, optional, reason);
  reason.id = "leave-out-reason";
  reason.type = "text";
  reason.maxLength = 120;
  reason.autocomplete = "off";
  reason.placeholder = "For example: stuck sparge";
  reason.value = leaveOutReason;
  reason.setAttribute("aria-describedby", "leave-out-effect");
  save.type = "submit";
  save.textContent = pastBrewsSaving ? "Leaving it out…" : "Leave it out";
  cancel.type = "button";
  cancel.className = "secondary";
  cancel.dataset.cancel = item.day_id;
  cancel.textContent = "Cancel";
  save.disabled = cancel.disabled = pastBrewsSaving;
  effect.id = "leave-out-effect";
  effect.className = "muted";
  effect.textContent = leaveOutEffect(server, item.day_id);
  form.append(label, save, cancel, effect);
  cell.append(form);
  row.append(cell);
  return row;
}

function renderPastBrews() {
  const server = pastBrews && !pastBrewsProblem ? pastBrews : null;
  const offline = connectionUnavailable || !!pastBrewsProblem;
  const fromServer = new Map((pastBrews?.brews || []).map(brew => [brew.day_id, brew]));
  const known = new Map(pastBrewDays.map(day => [day.day_id, {day_id: day.day_id, name: day.name, started_at: day.started_at}]));
  for (const brew of pastBrews?.brews || []) if (!known.has(brew.day_id)) known.set(brew.day_id, brew);
  const list = newestFirst([...known.values()]);
  const window = server?.window || 5;
  if (leaveOutOpen && (offline || fromServer.get(leaveOutOpen)?.status !== "counted")) leaveOutOpen = "";
  $("brew-days-empty").hidden = !!list.length;
  $("brew-history").hidden = !list.length;
  setText("brew-days-count", list.length ? countWords(list.length, "finished brew") : "");
  $("beersmith").hidden = offline;
  const intro = server ? beerSmithIntro(server) : "Working out…";
  setText("beersmith-intro", intro);
  $("beersmith-intro").classList.toggle("working", intro === "Working out…");
  const lines = !offline && server?.beersmith?.lines || [];
  $("beersmith-lines").hidden = !lines.length;
  paint("beersmith-lines", lines, dl => {
    for (const line of lines) {
      const row = document.createElement("div"), name = document.createElement("dt");
      row.className = `bs-row${line.key === "mash_efficiency" ? " compare" : ""}`;
      name.textContent = line.label;
      row.append(name);
      if (line.empty) {
        const empty = document.createElement("dd");
        empty.className = "bs-empty";
        empty.textContent = line.empty;
        row.append(empty);
      } else {
        const value = document.createElement("dd"), shownUnit = document.createElement("span"), note = document.createElement("dd");
        value.className = "bs-value";
        if (line.rough) {
          const rough = document.createElement("span");
          rough.className = "rough";
          rough.textContent = "≈";
          rough.setAttribute("aria-label", "rough: ");
          value.append(rough);
        }
        shownUnit.className = "u";
        shownUnit.textContent = line.unit;
        value.append(line.shown, shownUnit);
        note.className = "bs-note";
        note.textContent = line.note;
        row.append(value, note);
      }
      dl.append(row);
    }
  });
  $("brews-count").hidden = !server?.complete || offline;
  setText("brews-count", server?.complete ? brewCounts(server.brews) : "");
  $("brews-offline").hidden = !offline;
  setText("brews-offline", pastBrewsProblem && pastBrewsProblem !== "offline" && !connectionUnavailable
    ? `The figures couldn't be worked out: ${pastBrewsProblem.replace(/\.$/, "")}. Your brews are listed from this device.`
    : pastBrewsOffline);
  const typing = document.activeElement?.id === "leave-out-reason";
  paint("brews-body", [list, server, offline, leaveOutOpen, pastBrewsSaving, clockFormat], body => {
    for (const item of list) {
      const brew = fromServer.get(item.day_id);
      const row = brewRow(item, brew, server, offline, window);
      body.append(row);
      if (leaveOutOpen === item.day_id) {
        row.classList.add("picked");
        body.append(leaveOutRow(item, server));
      }
    }
    if (typing && $("leave-out-reason")) $("leave-out-reason").focus({preventScroll: true});
  });
  if (pastBrewsWanted()) loadPastBrews();
}

function openLeaveOut(dayId) {
  leaveOutOpen = dayId;
  leaveOutReason = "";
  leaveOutEntry = uuid();
  setText("brews-status", "");
  renderPastBrews();
  $("leave-out-reason")?.focus();
}

function closeLeaveOut() {
  const dayId = leaveOutOpen;
  leaveOutOpen = "";
  renderPastBrews();
  $("brews-body").querySelector(`button[data-leave-out="${CSS.escape(dayId)}"]`)?.focus();
}

// Leaving a brew out, or counting it again, saves a new entry on it; the server sends Past brews back worked out again.
async function changeCounting(dayId, action) {
  if (pastBrewsSaving) return;
  const before = pastBrews;
  pastBrewsSaving = true;
  setText("brews-status", "");
  renderPastBrews();
  try {
    const reason = action === "leave_out" ? leaveOutReason.trim() : "";
    const result = await api(`api/days/${dayId}/history`, {
      entry_id: action === "leave_out" ? leaveOutEntry : uuid(), action, ...(reason ? {reason} : {}),
    });
    pastBrews = checkPastBrews(result.history);
    pastBrewsProblem = "";
    leaveOutOpen = "";
    leaveOutReason = "";
    setText("brews-status", countingChange(before, pastBrews, dayId, action));
  } catch (error) {
    setText("brews-status", error.transport
      ? "Nothing changed: BrewScribe's server can't be reached. Try again when it's back."
      : `Nothing changed: ${error.message}`);
    if (error.status === 409) loadPastBrews();
  } finally {
    pastBrewsSaving = false;
    renderPastBrews();
  }
  const row = $("brews-body").querySelector(`tr[data-day-id="${CSS.escape(dayId)}"]`);
  (row?.querySelector("button[data-count-again], button[data-leave-out]") || row?.querySelector("button.brew-name"))?.focus();
}

$("brews-body").addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button || button.disabled) return;
  if (button.dataset.open) run(() => openSavedLog(button.dataset.open));
  else if (button.dataset.leaveOut) openLeaveOut(button.dataset.leaveOut);
  else if (button.dataset.countAgain) changeCounting(button.dataset.countAgain, "count_again");
  else if (button.dataset.cancel) closeLeaveOut();
});
$("brews-body").addEventListener("submit", event => {
  event.preventDefault();
  if (leaveOutOpen) changeCounting(leaveOutOpen, "leave_out");
});
$("brews-body").addEventListener("input", event => {
  if (event.target.id === "leave-out-reason") leaveOutReason = event.target.value;
});
$("brews-body").addEventListener("keydown", event => {
  if (event.key === "Escape" && event.target.closest("#leave-out-form")) {
    event.preventDefault();
    closeLeaveOut();
  }
});
$("start-use-recipe").addEventListener("change", () => run(async () => renderBrewNameDefault((await localState(db)).recipe)));
// Past brews, as its button opens it. status is a line under its heading, such as why a link's brew isn't shown; it
// shows whether or not there are finished brews to list.
async function showPastBrews(status = "") {
  if (saving) throw new Error("Wait for the current save before changing views.");
  stashDraft();
  browsingBrewDays = true;
  // Each visit asks the server again: another device may have left a brew out, or a late entry changed one.
  pastBrewsFor = "";
  setText("brews-status", "");
  setText("brews-link-status", status);
  await render();
  $("log-history-title").focus();
  $("log-history-title").scrollIntoView({block: "start"});
}
$("show-brew-days").addEventListener("click", () => run(() => showPastBrews()));
$("show-current-brew").addEventListener("click", () => run(async () => {
  const state = await localState(db), openDay = state.days.find(day => day.status !== "finished");
  await openLog(openDay?.day_id || "");
  if (!openDay) {
    $("brew-name").focus();
    $("start-heading").scrollIntoView({block: "start"});
  }
}));
async function resumeRecipeFollowing() {
  const target = currentRecipeContext(recipeForFollowing || {}, recipePrompts);
  if (target.warning) throw new Error(target.warning);
  await chooseContext(target.prompt, manualCheckpoints.find(stage => stage.id === target.stage), {bringIntoView: true, followRecipe: true});
}
$("follow-current-step").addEventListener("click", () => run(resumeRecipeFollowing));
// Back from HLT treatments to the stage you came from, with its unsaved fields; following carries on as it was there.
$("water-return").addEventListener("click", () => run(async () => {
  const previous = waterReturnContext;
  if (!previous || previous.dayId !== selected || saving) return;
  const live = liveRecipe() || {};
  const resume = previous.followRecipe && previous.recipeLinkId === activeRecipeLink?.entry_id &&
    previous.step?.id === live.step?.id;
  waterReturnContext = undefined;
  await chooseContext(previous.prompt, previous.stage, {bringIntoView: true, followRecipe: resume});
  if (!resume && previous.step && previous.recipeLinkId === activeRecipeLink?.entry_id) {
    followingStep = previous.step;
    const saved = (await localState(db)).selectedContexts[selected];
    contextGeneration++;
    await rememberContext(db, selected, {stage_id: previous.stage?.id || "",
      prompt_id: previous.prompt?.prompt_id || "", recipe_step_id: previous.step.id,
      recipe_link_id: previous.recipeLinkId, follow_recipe: false,
      ...(typeof saved?.follow_after_step === "string" ? {follow_after_step: saved.follow_after_step} : {})});
    await render();
  }
}));
$("confirm-recipe").addEventListener("click", () => run(async () => {
  const state = await localState(db);
  if (!availableRecipe(state.recipe)) throw new Error("Load a brewing recipe in CraftBeerPi first.");
  stashDraft();
  await confirmRecipeLink(db, selected, {entry_id: uuid(), recipe: state.recipe});
  await render();
  await syncCommittedChanges();
}));
$("stop-following").addEventListener("click", () => run(async () => {
  if (saving) throw new Error("Wait for the current save before changing recipe following.");
  if (!activeRecipeLink?.recipe) throw new Error("Confirm a recipe before pausing its worksheet following.");
  stashDraft();
  const state = await localState(db), previous = state.selectedContexts[selected];
  contextGeneration++;
  await rememberContext(db, selected, {
    stage_id: previous?.stage_id || recordingPrompt?.measurement_stage || manualStage?.id || "",
    prompt_id: previous?.prompt_id || recordingPrompt?.prompt_id || "",
    recipe_step_id: previous?.recipe_step_id || followingStep?.id || "",
    recipe_link_id: activeRecipeLink.entry_id, follow_recipe: false,
  });
  await render();
}));
$("unlink-recipe").addEventListener("click", () => run(async () => {
  if (saving) throw new Error("Wait for the current save before unlinking the recipe.");
  if (currentHasDraft()) throw new Error("Save or clear the current unrecorded fields before unlinking the recipe. Pausing following keeps their recipe association.");
  if (!confirm("Unlink the recipe for future entries? Existing records keep their original association. This does not stop CraftBeerPi or change your saved recipe.")) return;
  stashDraft();
  await confirmRecipeLink(db, selected, {entry_id: uuid(), recipe: null});
  contextGeneration++;
  activeRecipeLink = null;
  recordingPrompt = manualStage = followingStep = undefined;
  contextRecipeLinkId = "";
  contextWarning = "";
  restoreDraft();
  await rememberContext(db, selected, {stage_id: "", prompt_id: "", recipe_link_id: "", follow_recipe: false});
  await render();
  await syncCommittedChanges();
}));
$("return-open").addEventListener("click", () => {
  run(() => openLog($("return-open").dataset.dayId));
});
$("open-tools").addEventListener("click", () => {
  $("tools-panel").open = true;
  $("tools-panel").scrollIntoView({block: "start"});
  $("tools-panel").querySelector("summary").focus({preventScroll: true});
});
$("previous-stage").addEventListener("click", () => run(() => navigateStage(-1)));
$("next-stage").addEventListener("click", () => run(() => navigateStage(1)));
for (const id of ["volume", "gravity", "ph"]) $(`jump-${id}`).addEventListener("click", event => {
  event.preventDefault();
  if (canRecord && !saving) focusReading($(readingBox(id)));
});
$("jump-addition").addEventListener("click", event => {
  event.preventDefault();
  if (!canRecord || saving) return;
  const hops = (recordingPrompt?.measurement_stage || manualStage?.id) === "boil" || expectedHops.length > 0;
  $(hops ? "hops-area" : "additions-area").open = true;
  const recipeChoice = hops && expectedHops.some(item => !item.error) && !$("other-hops").open;
  if (hops && !recipeChoice) $("other-hops").open = true;
  updatePhaseLayout();
  focusReading(recipeChoice ? $("recipe-hop-choices").querySelector("button:not(:disabled)") ||
    $("other-hops").querySelector("summary") : $(hops ? "hop-name" : "addition-name"));
});
$("open-water-preparation").addEventListener("click", () => run(async () => {
  const stageId = recordingPrompt?.measurement_stage || manualStage?.id;
  waterReturnContext = {dayId: selected, place: stageId ? stageName(stageId) : contextLabel(), prompt: recordingPrompt,
    stage: manualCheckpoints.find(stage => stage.id === stageId),
    step: followingStep, recipeLinkId: activeRecipeLink?.entry_id, followRecipe: followingRecipe && !recipeFollowNotice};
  await chooseContext(undefined, manualCheckpoints.find(stage => stage.id === "strike_water"), {bringIntoView: true});
}));
function openNoteEntry() {
  if (!canRecord || saving) return;
  focusReading($("note"));
}
$("quick-note").addEventListener("click", openNoteEntry);
$("jump-note").addEventListener("click", event => { event.preventDefault(); openNoteEntry(); });
$("additions-area").addEventListener("toggle", updatePhaseLayout);
$("hops-area").addEventListener("toggle", updatePhaseLayout);
$("vessel").addEventListener("change", () => run(async () => {
  keepVesselListOpen();
  const draft = drafts.get(worksheetKey());
  if (draft) draft.vesselId = $("vessel").value;
  await rememberVessel(db, selected, contextId(), $("vessel").value, recordingPrompt?.measurement_stage || manualStage?.id || "");
  await render();
}));
function resetEquipmentForm() {
  equipmentSetupDirty = false;
  for (const role of equipmentRoles) renderKeys.delete(`equipment-${role.id}`);
}
$("equipment-role-form").addEventListener("change", () => {
  equipmentSetupDirty = true;
  $("equipment-role-error").hidden = true;
  setText("equipment-role-status", "Equipment-role changes are not saved yet. Save equipment roles to use them on this browser.");
});
$("equipment-role-form").addEventListener("submit", event => {
  event.preventDefault();
  run(async () => {
    try {
      await saveEquipmentRoles(db, Object.fromEntries(equipmentRoles
        .map(role => [role.id, $(`equipment-${role.id}`).value]).filter(([, id]) => id)));
      resetEquipmentForm();
      $("equipment-role-error").hidden = true;
      setText("equipment-role-status", "Equipment roles saved on this browser. Explicit choices, unfinished readings and recorded entries are unchanged.");
      await render();
    } catch (error) {
      setText("equipment-role-error", error.message);
      $("equipment-role-error").hidden = false;
    }
  });
});
$("clear-equipment-roles").addEventListener("click", () => run(async () => {
  await saveEquipmentRoles(db, {});
  resetEquipmentForm();
  $("equipment-role-error").hidden = true;
  setText("equipment-role-status", "Saved equipment roles cleared. Explicit stage choices and unfinished readings are unchanged.");
  await render();
}));
$("use-mash-vessel").addEventListener("click", () => {
  if (!mashVessel?.id) return;
  $("vessel").value = mashVessel.id;
  $("vessel").dispatchEvent(new Event("change", {bubbles: true}));
});
for (const [id, home] of [["change-vessel", "volume"], ["change-addition-vessel", "addition"]]) {
  $(id).addEventListener("click", () => {
    openVesselList(home);
    $("vessel").focus();
  });
}
$("instrument").addEventListener("change", () => {
  $("scale").value = $("instrument").value === "refractometer" ? "brix" : "sg";
  updateFields();
});
$("scale").addEventListener("change", updateFields);
for (const id of ["instrument", "scale"]) $(id).addEventListener("change", () => run(async () => {
  const choice = {instrument: $("instrument").value, scale: $("scale").value};
  await savePreferredGravity(db, choice);
  preferredGravity = choice;
}));
$("volume-unit").addEventListener("change", () => {
  // The kept level is in its own unit: it leaves the Before box for another unit, and comes back with its own.
  showKeptLevel();
  syncReadingControls(); updateFields();
  run(async () => {
    await savePreferredVolumeUnit(db, $("volume-unit").value);
    preferredVolumeUnit = $("volume-unit").value;
  });
});
$("sparge-type-volume").addEventListener("click", () => setSpargeMode("typed"));
$("sparge-use-levels").addEventListener("click", () => setSpargeMode("levels"));
// Left empty, the Before box shows the level BrewScribe keeps again: emptying it doesn't stop BrewScribe keeping it.
$("level-before").addEventListener("blur", () => {
  if ($("level-before").value || $("level-before").validity.badInput || !keptLevel()) return;
  showKeptLevel();
  syncReadingControls();
  renderSpargeForm();
});
for (const id of ["ph-temperature-unit", "gravity-temperature-unit"]) $(id).addEventListener("change", syncReadingControls);
for (const id of gravityEquivalentIds) $(id).addEventListener("input", () => enterEquivalentGravity($(id)));
$("gravity-scale-fields").addEventListener("focusin", event => startSg(event.target));
// The cursor leaving the SG box empties "1.0" alone, however it got there.
$("gravity-scale-fields").addEventListener("focusout", event => {
  if (sgPoint?.input === event.target) sgPoint = undefined;
  if (!sgStartOnly(event.target)) return;
  event.target.value = "";
  syncGravityScales();
});
/* Before the boxes' own listeners, so they see the figure meant. Digits typed into "1.0" alone go after it, wherever
   the cursor is and whatever is selected ("52" gives 1.052), and a figure arriving whole takes its place. A point typed
   straight after the first digit is the point of a figure typed in full ("1.052", "0.998"): the box is put back to that
   digit for the browser to add the point, as a number box refuses a second one. */
$("gravity-scale-fields").addEventListener("beforeinput", event => {
  const input = event.target, data = event.data || "", point = sgPoint?.input === input && sgPoint;
  sgPoint = undefined;
  if (!isSgBox(input) || event.inputType !== "insertText" || !event.cancelable) return;
  if (point && data === ".") {
    input.value = point.digit;
    return;
  }
  if (input.value !== SG_START || !/^(\d+|\d*\.\d+)$/.test(data)) return;
  event.preventDefault();
  input.value = data.includes(".") ? data : SG_START + data;
  if (/^\d$/.test(data)) sgPoint = {input, digit: data};
  input.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "insertText", data}));
}, true);
// Digits typed into the empty SG box, or over everything in it, are what comes after "1.0": select all and type "52"
// for 1.052. Any other edit, a partial selection replaced included, is the browser's alone.
$("gravity-scale-fields").addEventListener("input", event => {
  const input = event.target;
  if (!event.isTrusted || !isSgBox(input)) return;
  sgPoint = undefined;
  if (event.inputType !== "insertText" || !/^\d+$/.test(input.value) || input.value !== event.data) return;
  input.value = SG_START + event.data;
  if (/^\d$/.test(event.data)) sgPoint = {input, digit: event.data};
}, true);
// A figure pasted into "1.0" alone takes its place.
$("gravity-scale-fields").addEventListener("paste", event => {
  if (sgStartOnly(event.target)) event.target.value = "";
});
for (const event of ["input", "change"]) {
  $("recording-fields").addEventListener(event, event => {
    if (!draftFields.includes(event.target.id) && !draftPreferences.includes(event.target.id) && event.target.id !== "atc-range") return;
    clearSaveReceipt(event.target.form);
    // Something new in the boxes: Clear is useful again, and Undo clear could no longer put the old readings back.
    if (clearedReadings && readingFields.some(id => typedValue(id))) offerUndoClear(undefined);
    stashDraft(false);
    updateGravityPreview();
    if (event.type === "change" && levelIds.includes(event.target.id)) levelsLeft = true;
    renderSpargeForm();
    updateDraftNotice();
  });
}
$("use-gravity").addEventListener("click", () => run(async () => {
  updateGravityPreview();
  if (!gravityPreview?.suitable_for_advice) throw new Error("Confirm the wort factor and temperature conditions first.");
  $("dilution-sg").value = gravityPreview.estimated_sg.toFixed(3);
  $("dilution-sg").dataset.originalValue = String(gravityPreview.estimated_sg);
  $("dilution-sg").dataset.displayValue = $("dilution-sg").value;
  revealDetails($("dilution-form"));
  clearFormFeedback($("dilution-form"));
  $("dilution-result").textContent = "SG filled from the refractometer estimate. Enter a compatible current volume and target SG; no addition has been recorded.";
  $("dilution-form").scrollIntoView({block: "start"});
}));
$("clear-context").addEventListener("click", () => run(async () => {
  await chooseContext(undefined, manualCheckpoints.find(stage => stage.id === recordingPrompt?.measurement_stage),
    {associateStage: false, exactReminder: true});
  focusReading($("stage-title"));
}));
// The brew log keeps the rows the brewer opened across redraws, and stops counting new entries once they're read.
$("entries").addEventListener("toggle", event => {
  const row = event.target.closest?.("li[data-entry-id]");
  if (!row || !event.target.matches("details")) return;
  const key = event.target.dataset.record ? `${row.dataset.entryId}:record` : row.dataset.entryId;
  if (event.target.open) openLogRows.add(key);
  else openLogRows.delete(key);
}, true);
$("entries").addEventListener("scroll", () => {
  if (logNewer && logAtEnd($("entries"))) {
    logNewer = 0;
    showLogNewer();
  }
}, {passive: true});
$("log-newer").addEventListener("click", () => {
  const list = $("entries");
  list.scrollTo({top: list.scrollHeight, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"});
  logNewer = 0;
  showLogNewer();
  list.querySelector("li[data-entry-id]:last-child summary")?.focus({preventScroll: true});
});
let fitRequested = false;
const requestFit = () => {
  if (fitRequested) return;
  fitRequested = true;
  requestAnimationFrame(() => { fitRequested = false; fitBrewLog(); });
};
window.addEventListener("scroll", requestFit, {passive: true});
window.addEventListener("resize", requestFit);
besideLog.addEventListener("change", requestFit);

function openInstrumentSetup() {
  $("wort-factor").value = instrumentSetup?.wort_correction_factor ?? "";
  $("refractometer-atc").value = instrumentSetup?.temperature_compensation || "unknown";
  const calibrationUnit = preferredTemperatureUnit || instrumentSetup?.calibration_temperature_unit || "";
  const original = instrumentSetup?.calibration_temperature;
  $("calibration-temperature").value = original === undefined ? "" :
    calibrationUnit === instrumentSetup.calibration_temperature_unit ? original :
      Number((calibrationUnit === "f" ? original * 9 / 5 + 32 : (original - 32) * 5 / 9).toPrecision(12));
  $("calibration-unit").value = calibrationUnit;
  setText("calibration-unit-label", calibrationUnit ? `(\u00b0${calibrationUnit.toUpperCase()})` : "(unit unavailable)");
  $("calibration-temperature").disabled = !calibrationUnit;
  $("instrument-error").hidden = true;
  $("instrument-dialog").showModal();
}
function setSetupBusy(busy) {
  savingSetup = busy;
  for (const id of ["save-instrument", "cancel-instrument", "clear-instrument"]) $(id).disabled = busy;
  $("instrument-dialog").setAttribute("aria-busy", String(busy));
}
$("instrument-dialog").addEventListener("cancel", event => { if (savingSetup) event.preventDefault(); });
$("change-instrument").addEventListener("click", openInstrumentSetup);
$("open-instrument-settings").addEventListener("click", openInstrumentSetup);
$("cancel-instrument").addEventListener("click", () => $("instrument-dialog").close());
$("instrument-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (savingSetup) return;
  $("instrument-error").hidden = true;
  setSetupBusy(true);
  try {
    const setup = {
      temperature_compensation: $("refractometer-atc").value,
      calibration_temperature_unit: $("calibration-unit").value,
    };
    if ($("wort-factor").value.trim()) setup.wort_correction_factor = value("wort-factor");
    if ($("calibration-temperature").value.trim()) setup.calibration_temperature = value("calibration-temperature");
    await saveInstrumentSetup(db, setup);
    for (const id of ["gravity-temperature", "ph-temperature"]) {
      if (!$(id).value && !$(id).validity.badInput) $(`${id}-unit`).value = preferredTemperatureUnit;
    }
    syncReadingControls();
    stashDraft(false);
    instrumentSetup = setup;
    $("atc-range").checked = false;
    $("instrument-dialog").close();
    updateGravityPreview();
    setText("save-status", "Instrument setup saved on this browser. Your entry draft is unchanged.");
  } catch (error) {
    setText("instrument-error", error.message || String(error));
    $("instrument-error").hidden = false;
  } finally { setSetupBusy(false); }
});
$("clear-instrument").addEventListener("click", async () => {
  if (savingSetup) return;
  setSetupBusy(true);
  $("instrument-error").hidden = true;
  try {
    await saveInstrumentSetup(db, null);
    instrumentSetup = null;
    $("atc-range").checked = false;
    $("instrument-dialog").close();
    updateGravityPreview();
    setText("save-status", "Instrument setup cleared on this browser. Your entry draft is unchanged.");
  } catch (error) {
    setText("instrument-error", error.message || String(error));
    $("instrument-error").hidden = false;
  } finally { setSetupBusy(false); }
});
$("sync").addEventListener("click", () => run(sync));
$("retry-reminder").addEventListener("click", () => run(sync));
$("dilution-form").addEventListener("submit", event => {
  event.preventDefault();
  setText("dilution-result", "");
  run(async () => {
    const volume = value("dilution-volume");
    if (volume <= 0) throw fieldError("dilution-volume", "Enter a current volume greater than zero.");
    const sg = $("dilution-sg").value === $("dilution-sg").dataset.displayValue
      ? Number($("dilution-sg").dataset.originalValue) : value("dilution-sg");
    if (sg <= 1 || sg > 1.5) throw fieldError("dilution-sg", "Enter corrected SG above 1.000 and no higher than 1.500.");
    const target = value("target-sg");
    if (target <= 1) throw fieldError("target-sg", "Enter a target SG above 1.000.");
    if (target > sg) throw fieldError("target-sg", "Water can only lower SG. Enter a target no higher than the corrected reading.");
    if (!["us_gal", "l"].includes($("dilution-unit").value)) throw fieldError("dilution-unit", "Choose US gallons or liters.");
    const amount = dilutionWater(volume, sg, target, $("dilution-unit").value);
    $("dilution-result").textContent = `Suggested water: ${amount.toFixed(3)} ${unit($("dilution-unit").value)}. Advice only; not recorded as an addition.`;
  }, $("dilution-form"));
});
$("dilution-form").addEventListener("input", () => {
  clearFormFeedback($("dilution-form"));
  setText("dilution-result", "");
});
window.addEventListener("online", () => { if (db) sync().catch(error => showError(error, "sync")); });
window.addEventListener("offline", () => {
  connectionUnavailable = true;
  vesselsRefreshed = false;
  recipeRefreshed = false;
  connection = offlineMessage;
  if (db) render().catch(error => showError(error, "sync"));
});
window.addEventListener("beforeunload", event => {
  const current = currentHasDraft();
  const key = worksheetKey();
  if (current || [...drafts.entries()].some(([id, draft]) => id !== key && draftHasValues(draft))) {
    event.preventDefault();
    event.returnValue = "";
  }
});
$("reset-ingredient-shortcuts").addEventListener("click", () => run(async () => {
  await resetIngredientShortcuts(db);
  await render();
  setText("ingredient-shortcut-status", "Remembered ingredient shortcuts reset on this browser. Current fields, saved additions and their quantities are unchanged.");
  $("more-ingredients").querySelector("summary").focus({preventScroll: true});
}, $("addition-form")));
$("addition-name").addEventListener("input", () => run(() => {
  setWaterIngredient($("addition-name").value);
  updateAdditionContext();
}, $("addition-form")));
$("amount").addEventListener("input", () => {
  $("custom-unit").checked = false;
  if (!$("amount").value.trim()) { quantityGuard = ""; quantityOriginUnit = ""; }
  else {
    quantityOriginUnit ||= waterUnitDefault;
    try {
      parseQuantity($("amount").value, undefined);
      quantityGuard = "";
      quantityOriginUnit = "";
    } catch (error) {
      if (!(error instanceof QuantityError)) throw error;
      if (quantityGuard) updateQuantityGuard($("amount").value);
    }
  }
  clearFormFeedback($("addition-form"));
  stashDraft(false);
});
$("custom-unit").addEventListener("change", () => {
  clearFormFeedback($("addition-form"));
  if ($("custom-unit").checked && quantityHasUnit($("amount").value)) {
    try {
      quantityExplicitUnits.amount = parseQuantity($("amount").value, undefined, {allowCustomUnit: true}).unit;
      quantityGuard = "";
    }
    catch (error) { showError(error, "action", $("addition-form")); }
  }
  updateQuantityPreviews(); stashDraft(false);
});
for (const id of ["amount", "hop-amount"]) {
  if (id === "hop-amount") $(id).addEventListener("input", () => clearFormFeedback($("hops-form")));
  $(id).addEventListener("input", () => {
    if (!$(id).value.trim()) delete quantityExplicitUnits[id];
    else if (quantityHasUnit($(id).value)) {
      try {
        quantityExplicitUnits[id] = parseQuantity($(id).value, undefined, {
          allowCustomUnit: id === "amount" && $("custom-unit").checked, weightOnly: id === "hop-amount",
        }).unit;
      } catch (error) {
        if (!(error instanceof QuantityError)) throw error;
      }
    }
    updateQuantityPreviews();
    stashDraft(false);
  });
}
for (const event of ["focusin", "pointerdown", "input"]) document.addEventListener(event, event => {
  const form = event.target.closest("form");
  if (formStatus[form?.id]) document.body.dataset.editingForm = form.id;
  else if (event.target.closest("#water-presets")) document.body.dataset.editingForm = "addition-form";
  else if (event.target.closest("#additions-area")) document.body.dataset.editingForm = "addition-form";
  else if (event.target.closest("#hops-area")) document.body.dataset.editingForm = "hops-form";
  else if (event.target.closest("#notes-area")) document.body.dataset.editingForm = "note-form";
  else delete document.body.dataset.editingForm;
});
setInterval(() => { if (db) sync().catch(error => showError(error, "sync")); }, 15000);
$("phase-additions-slot").append($("additions-area"));
$("phase-recipe-plans").append($("recipe-hop-plan"), $("recipe-addition-plan"));
$("step-support").insertBefore($("notes-area"), $("phase-additions-slot"));
$("phase-recording").append($("entry-form"), $("step-support"));
$("addition-actions").after($("addition-target"), $("addition-target-warning"), $("use-mash-vessel"),
  $("confirm-mash-target-label"), document.querySelector('label[for="addition-name"]'), $("addition-name"),
  document.querySelector('label[for="amount"]'), $("amount"), $("addition-quantity-preview"),
  $("addition-follow-actions"), $("custom-unit-label"), $("acid-strength-help"));
$("more-ingredients").append($("addition-context"), $("ingredient-shortcut-status"));
for (const [bar, destination, status] of [
  ["reading-actions", "reading-destination", "save-status"],
  ["addition-actions", "addition-destination", "addition-save-status"],
  ["note-actions", "note-destination", "note-save-status"],
  ["hops-actions", null, "hops-save-status"],
]) {
  if (destination) $(bar).after($(destination), $(status));
  const brief = document.createElement("span");
  brief.id = `${status}-brief`;
  brief.className = "save-brief";
  brief.setAttribute("role", "status");
  $(bar).append(brief);
  const context = document.createElement("span");
  context.id = `${status}-context`;
  context.className = "save-context";
  context.setAttribute("aria-hidden", "true");
  $(bar).append(context);
  // Beside the receipt: Undo for 10 seconds after a save, then Correct...
  for (const [action, label] of [["undo", "Undo"], ["correct", "Correct\u2026"]]) {
    const button = document.createElement("button");
    button.type = "button";
    button.id = `${status}-${action}`;
    button.className = `secondary save-${action}`;
    button.hidden = true;
    button.textContent = label;
    button.addEventListener("click", () => run(() => action === "undo" ? undoSave(status)
      : openCorrection(saveReceipts.get(status)?.ids || [], {status})));
    $(bar).append(button);
  }
  if (destination) $(destination).classList.add("sr-only");
}
// Clear sits at the far end of its row, away from Save, with Undo clear beside it.
$("reading-actions").append($("clear-readings"), $("undo-clear"));
$("volume").closest(".field-grid").prepend($("volume").parentElement);
const gravityFormat = document.createElement("details"), gravityFormatTitle = document.createElement("summary");
gravityFormat.className = "field-help";
gravityFormatTitle.id = "gravity-format-summary";
gravityFormatTitle.textContent = "Instrument & scale";
gravityFormat.append(gravityFormatTitle, $("instrument").closest(".field-grid"),
  $("gravity-group").querySelector(".field-caption"));
$("gravity-group").append(gravityFormat);
matchMedia("(min-width: 1001px)").addEventListener("change", updatePhaseLayout);
$("recipe-details").append($("recipe-context-tools"), $("recipe-work"),
  $("stop-following"), $("unlink-recipe"), $("recipe-link-help"));
document.querySelector(".app-navigation").append($("stage-actions"), $("brew-day-link"));
$("stage-actions").setAttribute("role", "group");
$("stage-actions").setAttribute("aria-label", "Recording worksheet navigation");
$("stage-actions").hidden = true;
// The sticky top: the navigation and, while Brew Day waits for something, its alarm line. On a phone or narrower
// window its first row (Current brew, Past brews, Brew Day) scrolls away and the stage row and what's under it stay.
const appTop = $("app-top");
const narrowTop = matchMedia("(max-width: 1000px)");
function updateNavigationHeight() {
  const stageRow = $("stage-actions"), row = appTop.querySelector(".app-navigation");
  topScrollAway = narrowTop.matches && !stageRow.hidden ? Math.max(0, Math.round(stageRow.getBoundingClientRect().top -
    appTop.getBoundingClientRect().top - parseFloat(getComputedStyle(row).paddingTop))) : 0;
  document.documentElement.style.setProperty("--top-scroll-away", `${topScrollAway}px`);
  document.documentElement.style.setProperty("--navigation-height", `${stickyTopHeight()}px`);
}
if ("ResizeObserver" in window) new ResizeObserver(updateNavigationHeight).observe(appTop);
else window.addEventListener("resize", updateNavigationHeight);
narrowTop.addEventListener("change", updateNavigationHeight);
updateNavigationHeight();
$("report-actions").append($("download"));
setupReadingControls();
for (const [primary, sample, label] of [
  ["gravity", "gravity-temperature", "Gravity"],
  ["ph", "ph-temperature", "pH"],
]) {
  const pair = $(primary).closest(".reading-pair");
  const adjustments = document.createElement("div");
  adjustments.className = "paired-adjustments";
  for (const [id, title] of [[primary, `${label} fine adjustment`], [sample, "Sample-temperature fine adjustment"]]) {
    const control = readingControls.get(id), group = document.createElement("div"),
      caption = document.createElement("p");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", title);
    caption.className = "field-caption";
    caption.textContent = title;
    group.append(caption, control.wrapper, control.help, control.confirm, control.sampleConfirm);
    adjustments.append(group);
  }
  pair.after(adjustments);
}
/* ---------- BrewScribe in its own tab beside Brew Day ---------- */
const alarmTitle = item => item.title || (item.tone === "prompt" ? "Waiting for you" : item.tone);
async function followStageLink() {
  const link = stageLink(location.hash, manualCheckpoints.map(stage => stage.id));
  if (!link || !db) return;
  // Out of the address once followed, so the same link from Brew Day works again.
  history.replaceState(null, "", location.pathname + location.search);
  if (link.now) await showNow();
  else if (link.past) await showPastBrews();
  else if (Object.hasOwn(link, "brew")) await openBrewLink(link.brew);
  else await openStage(link);
}
/* #brew=<day_id>, as CraftBeerPi's Figures page links to one brew: a finished brew opens as a click on it in Past brews
   does, fetched first when this device hasn't seen it, and the open brew as #now shows it. A link to no brew that
   BrewScribe has shows Past brews, saying so. */
async function openBrewLink(dayId) {
  let state = await localState(db), day = state.days.find(item => item.day_id === dayId);
  let unreachable = connectionUnavailable;
  if (dayId && !day && !unreachable) {
    try {
      await mergeSnapshot(db, await api(`api/days/${dayId}`));
    } catch (error) {
      if (error.transport) unreachable = true;
      else if (error.status !== 404) throw error;
    }
    state = await localState(db);
    day = state.days.find(item => item.day_id === dayId);
  }
  if (!day) {
    return showPastBrews(dayId && unreachable
      ? "BrewScribe's server can't be reached, so the brew in that link can't be opened yet. Follow the link again once it's back."
      : "BrewScribe has no brew for that link.");
  }
  if (day.status !== "finished") return showNow();
  await openSavedLog(day.day_id);
}
// #now, from Brew Day's BREWSCRIBE tab: the brew being recorded, at its open stage, wherever this tab had been.
async function showNow() {
  if (saving) return;
  const state = await localState(db), open = state.days.find(day => day.status !== "finished");
  if (open && (browsingBrewDays || selected !== open.day_id)) await openLog(open.day_id);
  else if (!open && (browsingBrewDays || selected)) {
    await openLog("");
    $("start-heading").scrollIntoView({block: "start"});
  }
  showOpenStage();
}
function linkFailed(error) {
  showError(error);
  $("error").scrollIntoView({block: "nearest"});
}
window.addEventListener("hashchange", () => run(() => followStageLink().catch(linkFailed)));

function updateAlarms(next) {
  if (next === alarms) return;
  alarms = next;
  renderAlarms();
}
// Brew Day's own icons: a bell for something waiting for an answer, a warning triangle for an error or warning.
function alarmIcon(tone) {
  return $("alarm-icons").content.querySelector(tone === "prompt" ? ".icon-bell" : ".icon-warn").cloneNode(true);
}
// "✓ pH 5.31 recorded 11:52 AM" once this brew has what a reminder asks for; empty until then. A reminder that asks for
// several readings lists the newest of each, with the newest one's time: "✓ 11.4 US gal · 1.053 SG recorded 2:59 PM".
function alarmDone(item) {
  const found = reminderRecorded(item.target, openBrewEntries);
  const entries = Array.isArray(found) ? found : found ? [found] : [];
  // The level before the sparge isn't an entry: BrewScribe keeps it for the level after.
  const kept = !entries.length && item.target?.focus === "level-before" ? openKeptLevel : null;
  if (kept) return `\u2713 ${kept.vessel || "HLT"} ${kept.value} ${unit(kept.unit)} kept ${clockTime(kept.given_at)}`;
  if (!entries.length) return "";
  const latest = entries.reduce((a, b) => Date.parse(b.occurred_at) >= Date.parse(a.occurred_at) ? b : a);
  return `\u2713 ${entries.map(entry => entryValue(entry)).join(" · ")} recorded ${clockTime(latest.occurred_at)}`;
}
function alarmStage(item) {
  return item.target ? manualCheckpoints.find(stage => stage.id === item.target.stage) : undefined;
}
function lostSince() {
  return alarms.lostAt ? ` since ${clockTime(alarms.lostAt)}` : "";
}
function alarmRecordButton(item, stage, button = document.createElement("button")) {
  button.title = item.target?.hop
    ? `Opens ${stage.name} at this hop's recipe button. Nothing is recorded until you press that button.`
    : `Opens ${stage.name}. Nothing is recorded until you save.`;
  return button;
}
function alarmRow(item) {
  const row = document.createElement("li"), icon = document.createElement("span"), words = document.createElement("p"),
    title = document.createElement("strong"), actions = document.createElement("div");
  row.dataset.tone = item.tone;
  icon.className = "cbpi-alarm-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.append(alarmIcon(item.tone));
  words.className = "cbpi-alarm-text";
  title.textContent = shout(alarmTitle(item));
  words.append(title, " ", item.message);
  actions.className = "cbpi-alarm-actions";
  const done = alarmDone(item), stage = alarmStage(item);
  if (done) {
    const mark = document.createElement("span");
    mark.className = "cbpi-alarm-done";
    mark.textContent = done;
    actions.append(mark);
  } else if (stage) {
    const record = alarmRecordButton(item, stage), where = document.createElement("small");
    record.type = "button";
    record.className = "alarm-record";
    record.dataset.alarm = item.key;
    record.dataset.action = "record";
    where.textContent = stage.name;
    record.append("Record ", where);
    actions.append(record);
  }
  if (item.tone !== "prompt") {
    const ok = document.createElement("button");
    ok.type = "button";
    ok.className = "secondary";
    ok.dataset.alarm = item.key;
    ok.dataset.action = "ok";
    ok.textContent = "OK";
    ok.setAttribute("aria-label", `OK, ${alarmTitle(item)} seen`);
    actions.append(ok);
  }
  row.append(icon, words, actions);
  return row;
}
function renderAlarms() {
  const queue = alarmQueue(alarms), [first, ...others] = queue, link = $("brew-day-link");
  const state = alarms.connected ? (queue.length ? "waiting" : "clear") : alarmChecked ? "unknown" : "checking";
  link.dataset.state = state;
  // Coloured as Brew Day's own title bar is, by what comes first there: an error red, anything else amber.
  link.dataset.tone = state === "waiting" ? first.tone : "";
  const lamp = state === "clear" ? "tick" : state !== "waiting" ? "" : first.tone === "prompt" ? "bell" : "warn";
  if ($("brew-day-lamp").dataset.icon !== lamp) {
    $("brew-day-lamp").dataset.icon = lamp;
    $("brew-day-lamp").replaceChildren(...lamp ? [$("alarm-icons").content.querySelector(`.icon-${lamp}`).cloneNode(true)] : []);
  }
  setText("brew-day-alarms", {checking: "checking…", unknown: "not connected", waiting: `${queue.length} waiting`, clear: "no alarms"}[state]);
  link.title = state === "unknown" ? `BrewScribe can't see Brew Day's alarms${lostSince()}. Check the Brew Day tab.`
    : state === "clear" ? "Nothing waiting in Brew Day. Sounds come from the Brew Day tab." : "";
  // BrewScribe stays silent and says where the sounds come from.
  $("brew-day-status").hidden = !craftBeerPi;
  setText("brew-day-status", state === "unknown" ? `Brew Day: BrewScribe can't see its alarms${lostSince()}. Check the Brew Day tab.`
    : `Brew Day: ${{checking: "checking for alarms", clear: "nothing waiting", waiting: `${queue.length} waiting, shown at the top`}[state]}. Sounds come from the Brew Day tab.`);
  // Each new one is announced once, without moving the cursor.
  const fresh = queue.filter(item => !announcedAlarms.has(item.key));
  for (const item of fresh) announcedAlarms.add(item.key);
  if (fresh.length) setText("cbpi-alarm-announce", `Brew Day: ${alarmTitle(fresh.at(-1))}. ${fresh.at(-1).message}`);
  $("cbpi-alarm").hidden = !first;
  if (!others.length) alarmListOpen = false;
  if (!first) return;
  // When the link drops, what was showing stays, greyed, under a line that says so.
  const stale = !alarms.connected;
  $("cbpi-alarm").dataset.tone = first.tone;
  $("cbpi-alarm").dataset.stale = String(stale);
  $("cbpi-alarm-stale").hidden = !stale;
  setText("cbpi-alarm-stale", stale ? `Can't see Brew Day's alarms${lostSince()}. This may be out of date: check the Brew Day tab.` : "");
  const icon = first.tone === "prompt" ? "bell" : "warn";
  if ($("cbpi-alarm-icon").dataset.icon !== icon) {
    $("cbpi-alarm-icon").dataset.icon = icon;
    $("cbpi-alarm-icon").replaceChildren(alarmIcon(first.tone));
  }
  setText("cbpi-alarm-title", shout(alarmTitle(first)));
  setText("cbpi-alarm-message", first.message);
  const done = alarmDone(first), stage = alarmStage(first);
  setText("cbpi-alarm-done", done);
  $("cbpi-alarm-done").hidden = !done;
  $("cbpi-alarm-record").hidden = !stage || !!done;
  setText("cbpi-alarm-record-stage", stage ? stage.name : "");
  if (stage) alarmRecordButton(first, stage, $("cbpi-alarm-record"));
  $("cbpi-alarm-ok").hidden = first.tone === "prompt";
  // A prompt is answered in Brew Day. For an error or warning, the Brew Day link in the top bar is the only one.
  $("cbpi-alarm-go").hidden = first.tone !== "prompt";
  // The rest, by name, and openable: a hop alert must not hide behind two pH reminders.
  $("cbpi-alarm-more").hidden = !others.length;
  $("cbpi-alarm-more").setAttribute("aria-expanded", String(alarmListOpen));
  setText("cbpi-alarm-more-label", others.length ? `${others.length} more waiting: ${others.map(alarmTitle).join(" · ")}` : "");
  $("cbpi-alarm-list").hidden = !alarmListOpen;
  paint("cbpi-alarm-list", others.map(item => [item.key, item.title, item.message, alarmDone(item), alarmStage(item)?.id || ""]),
    list => { for (const item of others) list.append(alarmRow(item)); });
}
function connectAlarms() {
  clearTimeout(alarmTimer);
  if (alarmSocket) return;
  let socket;
  try { socket = new WebSocket(alarmSocketURL(craftBeerPi)); } catch { return retryAlarms(); }
  alarmSocket = socket;
  socket.addEventListener("message", event => {
    let message;
    try { message = JSON.parse(event.data); } catch { return; }
    if (message?.topic === "connection/success") {
      alarmTries = 0;
      alarmChecked = true;
    }
    updateAlarms(alarmUpdate(alarms, message));
  });
  socket.addEventListener("close", () => {
    if (alarmSocket !== socket) return;
    alarmSocket = undefined;
    alarmChecked = true;
    alarms = alarmsDisconnected(alarms);
    renderAlarms();
    retryAlarms();
  });
}
function retryAlarms() {
  clearTimeout(alarmTimer);
  alarmTimer = setTimeout(connectAlarms, Math.min(30000, 2000 * 2 ** alarmTries++));
}
// RECORD only opens the stage (at the hop's own recipe button for a hop alert); nothing is saved until you save. A
// reminder that asks for several readings puts the cursor in the first not yet saved.
async function recordFromAlarm(item) {
  if (!item?.target) return;
  const focus = item.target.focus || reminderStillNeeded(item.target, openBrewEntries)[0] || "";
  await openStage({stage: item.target.stage, known: true, focus, hop: item.target.hop || ""}).catch(linkFailed);
}
function focusAlarmLine() {
  ($("cbpi-alarm").hidden ? $("brew-day-link") : !$("cbpi-alarm-more").hidden && alarmListOpen ? $("cbpi-alarm-more")
    : $("cbpi-alarm-ok").hidden ? $("cbpi-alarm-go") : $("cbpi-alarm-ok")).focus();
}
$("cbpi-alarm-record").addEventListener("click", () => run(() => recordFromAlarm(alarmQueue(alarms)[0])));
$("cbpi-alarm-ok").addEventListener("click", () => {
  const [first] = alarmQueue(alarms);
  if (first && first.tone !== "prompt") updateAlarms(dismissNotice(alarms, first.key));
  focusAlarmLine();
});
$("cbpi-alarm-more").addEventListener("click", () => {
  alarmListOpen = !alarmListOpen;
  renderAlarms();
});
$("cbpi-alarm-list").addEventListener("click", event => {
  const button = event.target.closest("button[data-alarm]");
  const item = button && alarmQueue(alarms).find(candidate => candidate.key === button.dataset.alarm);
  if (!item) return;
  if (button.dataset.action === "record") return run(() => recordFromAlarm(item));
  if (item.tone !== "prompt") updateAlarms(dismissNotice(alarms, item.key));
  focusAlarmLine();
});
if (craftBeerPi) {
  // Brew Day's links reuse this tab; BREW DAY returns to Brew Day's tab rather than opening another.
  window.name = "brewscribe";
  try {
    if (window.opener && !window.opener.closed && !window.opener.name &&
        window.opener.location.origin === location.origin) window.opener.name = "craftbeerpi";
  } catch { /* another site's page: not ours to name */ }
  $("brew-day-link").href = $("cbpi-alarm-go").href =
    brewDayURL(craftBeerPi, document.querySelector('meta[name="brewscribe-brew-day"]')?.content, base);
  $("brew-day-link").hidden = false;
  renderAlarms();
  connectAlarms();
  // Back to this tab, or back online: try again now rather than at the next retry.
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !alarmSocket) connectAlarms(); });
  window.addEventListener("online", () => { if (!alarmSocket) connectAlarms(); });
}

updateFields();
$("reload-shell").addEventListener("click", () => {
  if (saving || currentHasDraft() || [...drafts.values()].some(draftHasValues)) {
    showError(new Error("Save or clear unfinished readings, additions and notes before reloading BrewScribe."));
    return;
  }
  location.reload();
});
async function enableOfflineReopening() {
  if (isSecureContext && "serviceWorker" in navigator) {
    try {
      const version = document.querySelector('meta[name="brewscribe-version"]').content;
      navigator.serviceWorker.addEventListener("message", event => {
        if (event.data?.type === "brewscribe-shell-version" && event.data.version !== version) {
          $("shell-update").hidden = false;
        }
      });
      const checkVersion = () => navigator.serviceWorker.controller?.postMessage({type: "brewscribe-shell-version"});
      navigator.serviceWorker.addEventListener("controllerchange", checkVersion);
      const registration = await navigator.serviceWorker.register(new URL("service-worker.js", base), {updateViaCache: "none"});
      await navigator.serviceWorker.ready;
      checkVersion();
      const checkUpdate = () => registration.update().catch(error => console.warn("BrewScribe update check failed:", error));
      window.addEventListener("online", checkUpdate);
      document.addEventListener("visibilitychange", () => { if (!document.hidden) checkUpdate(); });
      $("offline-support").textContent = "Offline page reopening is available after this page finishes caching. Browser storage is device-specific; clearing site data removes unsynchronized entries.";
    } catch (error) {
      $("offline-support").textContent = `Offline reopening could not be enabled: ${error.message}. Keep this page open while disconnected.`;
    }
  } else {
    $("offline-support").textContent = "Keep this page open while disconnected. Reopening offline requires HTTPS (or localhost); plain HTTP to the Pi does not provide it. Clearing site data removes unsynchronized entries.";
  }
}

run(async () => {
  db = await openDatabase(`brewscribe:${base.pathname}`);
  await initializeBrewDayNavigation(db);
  device = await sourceId(db);
  await render();
  const linked = !!stageLink(location.hash, manualCheckpoints.map(stage => stage.id));
  await followStageLink().catch(linkFailed);
  // The open stage under the top bar on arrival, and again once the first update has
  // settled the recipe and the page's height, unless the brewer has scrolled since.
  if (!linked) showOpenStage();
  const landed = scrollY;
  // The first update doesn't wait for offline reopening, which can take a while to set up: until the server answers,
  // a new device can't know about a brew opened elsewhere and would offer to start another.
  const offline = enableOfflineReopening();
  await sync();
  if (!linked && Math.abs(scrollY - landed) < 2) showOpenStage();
  await offline;
});
