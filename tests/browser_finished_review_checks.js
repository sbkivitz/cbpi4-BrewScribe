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
  $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("Connected.");
async function open(dayId) {
  input("days", dayId);
  await wait(() => $("days").value === dayId && !$("open-log").disabled, "Historical Open action is not ready");
  $("open-log").click();
  await wait(async () => (await state()).selected === dayId &&
    $("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId === dayId &&
    !$("finished-report-frame").hidden && await synced(), "Requested historical report was not shown");
}
export async function runFinishedReviewCase(which) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (which === "setup") {
    firstId = storage.uuid();
    await storage.startDay(db, {day_id: firstId, name, started_at: started,
      recipe: {name: "Recorded 2025 recipe", steps: []}});
    window.dispatchEvent(new Event("online"));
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
    check(text.includes(name) && !text.includes("Wrong current recipe") &&
      text.includes("9.875") && text.includes("12.75") && text.includes("5.3"), "Report substituted the live recipe or lost actual recorded readings");
    check(!text.includes("10.25") && doc.scripts.length === 0 &&
      doc.querySelectorAll(".temperature-svg").length === 1, "Report includes an unrecorded value, scripts or no archived chart");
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
  } else if (which === "open-second") {
    await open(secondId);
    check($("finished-report-frame").contentDocument.body.textContent.includes("Second historical day") &&
      !$("finished-report-frame").contentDocument.body.textContent.includes(name), "Cross-log review displayed the previous report");
  } else if (which === "open-first") {
    await open(firstId);
  } else if (which === "offline-second") {
    input("days", secondId);
    $("open-log").click();
    await wait(() => $("finished-report-frame").hidden && $("review-local").open &&
      $("review-local-entries").textContent.includes("7"), "Offline review did not show that day's locally saved entries");
    check($("finished-report-status").textContent.includes("offline"), "Offline report limit is not explicit");
  } else throw new Error(`Unknown finished-review case: ${which}`);
  return {passed: true, checks, firstId, secondId, name, started};
}
