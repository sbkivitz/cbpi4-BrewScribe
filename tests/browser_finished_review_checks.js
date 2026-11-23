// All records and temperatures here are synthetic, on browser_runner.py's private origin.
import * as storage from "/storage.js";
import {chooseWorksheet} from "/__tests__/stages.js";
const $ = id => document.getElementById(id);
let db, checks = 0, firstId, secondId;
const name = "Crème West Coast IPA";
const started = "2025-07-14T15:00:00Z";
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const state = () => storage.localState(db);
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const end = performance.now() + 20000;
  while (performance.now() < end) {
    if (await condition()) return;
    await new Promise(resolve => setTimeout(resolve, 40));
  }
  throw new Error(`${message}; ${$("error").textContent}; ${$("finished-report-error").textContent}`);
};
const input = (id, value) => {
  $(id).value = value;
  $(id).dispatchEvent(new Event("input", {bubbles: true}));
  $(id).dispatchEvent(new Event("change", {bubbles: true}));
};
async function post(path, body) {
  const response = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  if (!response.ok) throw new Error(`Private report fixture failed: ${path} ${response.status}`);
  return response.json();
}
const synced = async () => !(await state()).commands.length &&
  $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("BrewScribe server: connected.");
const brewRows = () => [...$("brews-body").querySelectorAll("tr[data-day-id]")];
const brewRow = dayId => brewRows().find(row => row.dataset.dayId === dayId);
const brewName = dayId => brewRow(dayId)?.querySelector("button.brew-name");
async function open(dayId) {
  $("show-brew-days").click();
  await wait(() => !$("log-history").hidden && brewName(dayId), "Past brews did not list the brew");
  brewName(dayId).click();
  await wait(async () => (await state()).selected === dayId &&
    $("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId === dayId &&
    !$("finished-report-frame").hidden && await synced(), "Requested historical report was not shown");
}
export async function runFinishedReviewCase(which) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (which === "empty-library") {
    await wait(() => !$("log-history").hidden, "Empty saved-brew view did not open");
    check(!$("brew-days-empty").hidden && $("brew-history").hidden && !brewRows().length,
      "Empty history pretends there is a saved day to open");
    check($("start-panel").hidden && $("selected-log").hidden && $("brew-workspace").hidden,
      "History still includes the long recording page");
    check(/Local pre-alpha\s*·\s*\d+\.\d+\.\d+/.test($("app-version").textContent),
      "The pre-alpha badge does not identify the installed version");
  } else if (which === "setup") {
    await wait(async () => $("log-history").hidden && !$("start-panel").hidden && await synced(),
      "Current brew did not finish returning to the new-day screen");
    firstId = storage.uuid();
    await storage.startDay(db, {day_id: firstId, name, started_at: started,
      recipe: {name: "Recorded 2025 recipe", steps: []}});
    window.dispatchEvent(new Event("online"));
    await wait(async () => (await state()).days.some(day => day.day_id === firstId) && await synced(),
      "Synthetic open day did not synchronize");
    $("show-current-brew").click();
    await wait(async () => $("log-title").textContent === name && !$("recording-fields").disabled && await synced(), "Synthetic historical-start day did not open");
    await chooseWorksheet("boil");
    input("vessel", "test-bk");
    input("volume", "9.875"); input("gravity", "12.75"); input("ph", "5.3");
    input("gravity-temperature-unit", "c"); input("gravity-temperature", "22");
    input("ph-temperature-unit", "f"); input("ph-temperature", "69.8");
    $("entry-form").requestSubmit();
    await wait(async () => (await state()).entries.filter(entry => ["volume", "gravity", "ph"].includes(entry.kind)).length === 3 &&
      await synced(), "Synthetic readings were not saved");
    await post("/__tests__/temperatures", {rows: [
      "2025-07-14 08:01:00,60", "1970-01-01 00:01:00,152", "1969-12-31 backward clock,210",
    ]});
    input("volume", "10.25");
  } else if (which === "library-active") {
    await wait(() => !$("log-history").hidden && $("brew-workspace").hidden,
      "Past brews did not replace the recording view");
    const saved = await state(), day = saved.days.find(day => day.day_id === firstId);
    check(saved.selected === firstId && day.status === "active" && !saved.commands.length,
      "Opening history selected, finished or queued a change to the active brew");
    check($("volume").value === "10.25", "Opening history lost the unrecorded sample");
    check($("show-brew-days").getAttribute("aria-current") === "page" &&
      !$("show-current-brew").hasAttribute("aria-current"), "Navigation does not identify the current view");
    check(!brewRow(firstId) && $("brew-history").hidden && !$("brew-days-empty").hidden,
      "The review-only library exposes the open day as an editable selection");
    const bounds = $("brew-days-empty").getBoundingClientRect();
    check(bounds.top >= 0 && bounds.bottom <= innerHeight,
      `Past brews still requires scrolling at ${innerWidth}px to say there are no finished brews`);
  } else if (which === "returned-active") {
    await wait(() => $("log-history").hidden && !$("brew-workspace").hidden,
      "Current brew did not return to recording");
    check((await state()).selected === firstId && $("volume").value === "10.25" &&
      !$("recording-fields").disabled, "Returning from history changed the brew or lost its draft");
  } else if (which === "closed") {
    await wait(async () => !$("start-panel").hidden && (await state()).selected === "" && await synced(), "Native Finish did not return to the new-day landing");
    await post("/__tests__/temperatures", {rows: ["after finish,999"]});
    await post("/__tests__/host", {recipe: {basic: {name: "Wrong current recipe"}, steps: [
      {id: "other", name: "Other live step", type: "BoilStep", status: "I", props: {Kettle: "test-bk"}},
    ]}});
    window.dispatchEvent(new Event("online"));
    await wait(synced, "Unrelated current profile did not synchronize");
  } else if (which === "assert-report") {
    await wait(() => !$("finished-report-frame").hidden &&
      $("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId === firstId,
      "Native Review did not open the report");
    const doc = $("finished-report-frame").contentDocument, text = doc.body.textContent;
    // The log sheet prints volume to 1 place, Brix to 1 and pH to 2.
    check(text.includes(name) && !text.includes("Wrong current recipe") &&
      text.includes("9.9") && text.includes("12.8") && text.includes("5.30"), "Report substituted the live recipe or lost actual recorded readings");
    check(!text.includes("10.25") && !text.includes("10.3") && doc.scripts.length === 0 &&
      doc.querySelectorAll(".vessel").length === 1, "Report includes an unrecorded value, scripts or no archived chart");
    check($("brew-workspace").hidden && !$("finished-report").hidden,
      "Review still opens the recording worksheet instead of the report");
    check(!$("review-unsaved").hidden && [...$("review-unsaved-fields").querySelectorAll("textarea")]
      .some(field => field.readOnly && field.value.includes("10.25")), "Finished review made unrecorded tab fields unrecoverable");
    check(!$("finished-report-frame").sandbox.contains("allow-scripts") &&
      $("finished-report-frame").sandbox.contains("allow-downloads"), "Report sandbox does not preserve script-free optional downloads");
  } else if (which === "second-day") {
    secondId = storage.uuid();
    await post("/api/days", {day_id: secondId, name: "Second historical day", started_at: "2024-02-03T18:00:00Z"});
    await post("/api/days/" + secondId + "/entries", {entries: [{
      entry_id: storage.uuid(), source_id: storage.uuid(), kind: "volume", occurred_at: "2024-02-03T18:01:00Z",
      data: {value: 7, unit: "l", vessel: "Boil Kettle", vessel_id: "test-bk", basis: "observed", measurement_stage: "post_boil"},
    }]});
    await post("/__tests__/temperatures", {rows: ["second day sample,180"]});
    await post("/api/days/" + secondId + "/finish", {});
    window.dispatchEvent(new Event("online"));
    await wait(async () => (await state()).days.some(day => day.day_id === secondId) && await synced(), "Second historical day did not cache");
    $("show-brew-days").click();
    await wait(() => !$("log-history").hidden && brewName(firstId) && brewName(secondId), "Past brews did not list both brews");
    const ids = brewRows().map(row => row.dataset.dayId);
    check(ids.indexOf(firstId) < ids.indexOf(secondId), "Saved days are not ordered by recorded start, newest first");
    check(brewRows().every(row => /\d{4}/.test(row.querySelector(".brew-when").textContent) &&
      /\d:\d{2}/.test(row.querySelector(".brew-when").textContent)), "A saved brew omits its date or time");
  } else if (which === "leave-out") {
    // Leaving a brew out, then counting it again, adds two entries to it; its reason shows as plain text.
    const row = () => brewRow(secondId);
    await wait(() => !$("brews-count").hidden && row()?.querySelector("button[data-leave-out]"),
      "Past brews did not offer to leave the real brew out");
    check(row().querySelector(".st").textContent.startsWith("Yes"), "A real brew is not in the BeerSmith figures");
    row().querySelector("button[data-leave-out]").click();
    await wait(() => document.activeElement === $("leave-out-reason"), "The Leave out form did not take focus");
    input("leave-out-reason", "<b>Stuck</b> sparge");
    $("leave-out-form").requestSubmit();
    await wait(() => row()?.querySelector("button[data-count-again]"), "The brew was not left out");
    check(row().querySelector(".st").textContent.startsWith("No: left out, <b>Stuck</b> sparge") &&
      !row().querySelector(".st b"), "The reason was lost or drawn as markup");
    check($("brews-status").textContent === "Second historical day is left out of the BeerSmith figures." &&
      document.activeElement === row().querySelector("button[data-count-again]"),
      "Leaving out did not say what changed or lost focus");
    row().querySelector("button[data-count-again]").click();
    await wait(() => row()?.querySelector("button[data-leave-out]"), "The brew was not counted again");
    check($("brews-status").textContent === "Second historical day counts in the BeerSmith figures again.",
      "Counting again did not say what changed");
    const response = await fetch(`/api/days/${secondId}`);
    const entries = (await response.json()).entries.filter(entry => entry.kind === "history");
    check(entries.map(entry => entry.data.action).join() === "leave_out,count_again" &&
      entries[0].data.reason === "<b>Stuck</b> sparge", "Leaving out and counting again did not add entries to the brew");
  } else if (which === "open-second") {
    await open(secondId);
    check($("finished-report-frame").contentDocument.body.textContent.includes("Second historical day") &&
      !$("finished-report-frame").contentDocument.body.textContent.includes(name), "Cross-log review displayed the previous report");
  } else if (which === "open-first") {
    await open(firstId);
  } else if (which === "clock-format") {
    // The report and Past brews follow CraftBeerPi's clock setting from the next sync, without a reload: 12-hour, then
    // 24-hour, then 12-hour again. The log opened at the brew's start, the time Past brews gives it.
    const at = new Date(started), two = number => String(number).padStart(2, "0");
    const forms = {"12-hour": `${at.getHours() % 12 || 12}:${two(at.getMinutes())} ${at.getHours() < 12 ? "AM" : "PM"}`,
      "24-hour": `${two(at.getHours())}:${two(at.getMinutes())}`};
    const date = new Intl.DateTimeFormat(undefined, {year: "numeric", month: "short", day: "numeric"}).format(at);
    const report = () => $("finished-report-frame").hidden ? null
      : $("finished-report-frame").contentDocument?.querySelector(`main[data-brewscribe-report][data-day-id="${firstId}"]`);
    const opened = () => report()?.querySelector(".lo .nw")?.textContent;
    const brackets = () => [...(report()?.querySelectorAll(".tod") || [])].map(node => node.textContent);
    const hours = {"12-hour": /^\(.*\d\s[AP]M\)$/,
      "24-hour": /^\((?:[A-Z][a-z]{2}\s)?\d{2}:\d{2}(?:–(?:[A-Z][a-z]{2}\s)?\d{2}:\d{2})?\)$/};
    const reads = clock => opened() === forms[clock] && brackets().length > 0 &&
      brackets().every(text => hours[clock].test(text));
    const when = () => brewRow(firstId)?.querySelector(".brew-when")?.textContent || "";
    const listed = clock => when().startsWith(date) && when().endsWith(forms[clock]) &&
      (clock === "12-hour" || !/[AP]M/.test(when()));
    const shown = () => `Log open "${opened()}", times of day ${JSON.stringify(brackets())}, Past brews "${when()}"`;
    check(reads("12-hour"), `With the 12-hour clock setting, the report reads ${shown()}`);
    const clock = async setting => {
      await post("/__tests__/host", {clock_format: setting});
      window.dispatchEvent(new Event("online"));
    };
    await clock("24-hour");
    await wait(async () => reads("24-hour") && await synced(), "The report didn't follow the 24-hour clock setting");
    $("show-brew-days").click();
    await wait(() => !$("log-history").hidden && listed("24-hour"), "Past brews didn't follow the 24-hour clock setting");
    await clock("12-hour");
    await wait(async () => listed("12-hour") && await synced(), "Past brews didn't go back to 12-hour times");
    await open(firstId);
    check(reads("12-hour"), `Back on the 12-hour clock setting, the report reads ${shown()}`);
  } else if (which === "missing-recorded-time") {
    const saved = await state(), original = saved.days.find(day => day.day_id === firstId);
    const missingId = storage.uuid();
    await storage.mergeSnapshot(db, {day: {...original, day_id: missingId,
      name: "Missing recorded start", started_at: null}, entries: []});
    $("show-brew-days").click();
    await wait(() => !$("log-history").hidden && brewName(missingId), "Missing-time fixture did not appear");
    const last = brewRows().at(-1);
    check(last.dataset.dayId === missingId &&
      last.querySelector(".brew-when").textContent.includes("Recorded start time unavailable"),
      "Missing start time was fabricated or sorted as a known timestamp");
    check((await state()).commands.length === saved.commands.length,
      "Browsing a missing-time record queued a change");
  } else if (which === "brew-links") {
    // CraftBeerPi's Figures page links to one brew: in the tab already open, a finished brew's link opens its report
    // as a click on it in Past brews does, whatever the case of its id. #past opens Past brews, and a link to a brew
    // BrewScribe doesn't have opens Past brews, saying so.
    const report = dayId => !$("finished-report").hidden && !$("finished-report-frame").hidden && !location.hash &&
      $("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId === dayId;
    for (const [link, dayId] of [[secondId.toUpperCase(), secondId], [`{${firstId}}`, firstId]]) {
      location.hash = `#brew=${link}`;
      await wait(async () => report(dayId) && (await state()).selected === dayId && await synced(),
        `The link #brew=${link} didn't open that finished brew's report`);
    }
    location.hash = "#past";
    await wait(() => !$("log-history").hidden && !location.hash && brewName(secondId) && !$("brews-link-status").textContent,
      "#past didn't open Past brews");
    location.hash = `#brew=${storage.uuid()}`;
    await wait(() => !$("log-history").hidden && !location.hash && $("brews-link-status").checkVisibility() &&
      $("brews-link-status").textContent === "BrewScribe has no brew for that link.", "A link to no brew didn't say so in Past brews");
  } else if (which === "offline-second") {
    $("show-brew-days").click();
    await wait(() => !$("log-history").hidden && brewName(secondId), "Offline saved-brew choices did not open");
    check(!$("brews-offline").hidden && $("beersmith").hidden,
      "Offline Past brews shows figures it can't have worked out");
    brewName(secondId).click();
    await wait(() => !$("finished-report").hidden && $("log-history").hidden &&
      $("finished-report-frame").hidden && $("review-local").open &&
      $("review-local-entries").textContent.includes("7"), "Offline review did not show that day's locally saved entries");
    check($("finished-report-status").textContent.includes("offline"), "Offline report limit is not explicit");
  } else throw new Error(`Unknown finished-review case: ${which}`);
  return {passed: true, checks, firstId, secondId, name, started};
}
