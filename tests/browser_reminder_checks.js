// Status-only synthetic fixture. Actual native timing and pop-up acceptance are separate.
import * as storage from "/storage.js";
const $ = id => document.getElementById(id);
let checks = 0;
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const until = performance.now() + 20000;
  while (performance.now() < until) {
    if (await condition()) return;
    await new Promise(resolve => setTimeout(resolve, 40));
  }
  throw new Error(`${message}; ${$("error").textContent}; ${$("ph-reminder-status").textContent}`);
};
async function host(value) {
  const response = await fetch("/__tests__/host", {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(value)});
  check(response.ok, "Private native-status fixture failed");
  window.dispatchEvent(new Event("online"));
}
export async function runReminderChecks() {
  const db = await storage.openDatabase("brewscribe:/");
  try {
    const state = () => storage.localState(db);
    const synced = async () => !(await state()).commands.length &&
      $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("Connected.");
    await host({recipe: {basic: {name: "Native status fixture"}, steps: [
      {id: "mash-in", name: "MashIn", type: "MashInStep", status: "A", props: {Kettle: "test-mash"}},
    ]}});
    await wait(async () => (await state()).recipe?.name === "Native status fixture" && await synced(), "Recipe fixture did not load");
    $("start-form").requestSubmit();
    await wait(async () => $("stage-title").textContent === "MashIn" && await synced() &&
      !$("ph-reminder-status").hidden, "Native status did not accompany the active mash-in");
    check($("ph-reminder-status").textContent.includes("after you confirm mash-in") &&
      $("ph-reminder-status").textContent.includes("not when heating starts"),
      "Waiting status starts from heating or claims a reminder is already scheduled");
    const before = (await state()).entries.map(entry => entry.entry_id);
    const input = (id, value) => {
      $(id).value = value;
      $(id).dispatchEvent(new Event("input", {bubbles: true}));
    };
    input("ph", "5.35"); input("ph-temperature", "70");
    for (const [phase, text] of [
      ["pending", "scheduled from your mash-in confirmation"],
      ["shown", "waiting in CraftBeerPi"],
      ["acknowledged", "acknowledged in CraftBeerPi"],
    ]) {
      await host({reminder: {enabled: true, state: phase, run_id: "fixture-run",
        step_id: "mash-in", confirmed_at: 10000, due_at: 10900, remaining_seconds: phase === "pending" ? 900 : 0}});
      await wait(async () => $("ph-reminder-status").textContent.includes(text) && await synced(), `Native ${phase} status did not render`);
      check($("ph").value === "5.35" && $("ph-temperature").value === "70" &&
        JSON.stringify((await state()).entries.map(entry => entry.entry_id)) === JSON.stringify(before),
        "Reading reminder status recorded or changed an unsaved measurement");
    }
    await host({reminder: {enabled: false, state: "disabled"}});
    await wait(() => $("ph-reminder-status").classList.contains("notice") &&
      $("ph-reminder-status").textContent.includes("disabled"), "Disabled reminder is not explicit");
    await host({reminder: {enabled: true, state: "invented"}});
    await wait(() => $("ph-reminder-status").textContent.includes("do not assume an alarm") &&
      $("ph-reminder-status").classList.contains("notice"), "Invalid status looks scheduled or fails silently");
    const rejected = await fetch("/api/reminder", {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify({confirmed_at: 10000})});
    check(rejected.status === 405, "Browser status route can arm a reminder with a guessed timestamp");
    await host({reminder: {enabled: true, state: "pending", run_id: "fixture-run",
      step_id: "mash-in", confirmed_at: 10000, due_at: 10900, remaining_seconds: 900}});
    await wait(() => $("ph-reminder-status").textContent.includes("scheduled from your mash-in confirmation"), "Reminder status did not recover");
    const originalFetch = window.fetch;
    try {
      window.fetch = (url, options) => String(url).endsWith("/api/reminder")
        ? Promise.resolve(new Response(JSON.stringify({error: "Private sign-in fixture",
          sign_in_url: "http://127.0.0.1:8000/"}), {
          status: 401, headers: {"Content-Type": "application/json"},
        })) : originalFetch(url, options);
      window.dispatchEvent(new Event("online"));
      await wait(() => $("ph-reminder-status").textContent.includes("Sign in to CraftBeerPi") &&
        $("ph-reminder-status").textContent.includes("do not assume an alarm"), "Native sign-in failure was hidden or looks armed");
      check(!$("ph-reminder-status").textContent.includes("Saved locally") && $("ph").value === "5.35",
        "Reading reminder status claimed to save an alarm or changed the sample");
      check(!$("reminder-sign-in").hidden && $("reminder-sign-in").href === "http://127.0.0.1:8000/" &&
        !$("retry-reminder").hidden && $("reminder-sign-in").rel.includes("noopener"),
        "Missing login does not provide the configured host sign-in link and explicit retry");
      window.fetch = (url, options) => String(url).endsWith("/api/reminder")
        ? Promise.resolve(new Response(JSON.stringify({sign_in_url: "https://unrelated.invalid/"}), {
          status: 401, headers: {"Content-Type": "application/json"},
        })) : originalFetch(url, options);
      $("retry-reminder").click();
      await wait(() => $("reminder-sign-in").hidden &&
        !$("reminder-sign-in").hasAttribute("href"), "An untrusted sign-in destination was offered");
    } finally { window.fetch = originalFetch; }
    $("retry-reminder").click();
    await wait(() => $("ph-reminder-status").textContent.includes("scheduled from your mash-in confirmation"), "Native sign-in recovery failed");
    check($("reminder-sign-in").hidden && $("retry-reminder").hidden && $("ph").value === "5.35",
      "Successful authentication retry kept a stale link or changed the unsaved sample");
    check($("composer").dataset.stage === "" && (await state()).recipe.steps[0].status === "A",
      "Reminder status advanced the recipe or invented a measurement stage");
    return {passed: true, checks, statusOnlyFixture: true, noMeasurementSaved: true,
      noBrowserArmingEndpoint: true, heatingNotConfirmation: true};
  } finally { db.close(); }
}
