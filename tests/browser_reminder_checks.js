// Status-only synthetic fixture. Actual native timing and pop-up acceptance are separate.
import * as storage from "/storage.js";
import {finishBrewDay} from "/__tests__/stages.js";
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
      $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("BrewScribe server: connected.");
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
    await wait(() => $("ph-reminder-status").classList.contains("guidance") &&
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
        ? Promise.resolve(new Response(JSON.stringify({error: "Private reminder unavailable fixture"}), {
          status: 503, headers: {"Content-Type": "application/json"},
        })) : originalFetch(url, options);
      window.dispatchEvent(new Event("online"));
      await wait(() => $("ph-reminder-status").textContent.includes("Private reminder unavailable fixture") &&
        $("ph-reminder-status").textContent.includes("do not assume an alarm"), "Native status failure was hidden or looks armed");
      check(!$("ph-reminder-status").textContent.includes("Saved locally") && $("ph").value === "5.35",
        "Reading reminder status claimed to save an alarm or changed the sample");
      check(!$("reminder-sign-in") && !$("retry-reminder").hidden,
        "Reading reminder status asks for a sign-in or offers no retry");
    } finally { window.fetch = originalFetch; }
    $("retry-reminder").click();
    await wait(() => $("ph-reminder-status").textContent.includes("scheduled from your mash-in confirmation"), "Reminder status retry failed");
    check($("retry-reminder").hidden && $("ph").value === "5.35",
      "Successful retry kept a stale action or changed the unsaved sample");
    check($("composer").dataset.stage === "" && (await state()).recipe.steps[0].status === "A",
      "Reminder status advanced the recipe or invented a measurement stage");
    return {passed: true, checks, statusOnlyFixture: true, noMeasurementSaved: true,
      noBrowserArmingEndpoint: true, heatingNotConfirmation: true};
  } finally { db.close(); }
}

/* A mash pH saved from Brew Day's reminder pop-up through BrewScribe's own call, with BrewScribe's page open beside
   Brew Day (/?brew-day), its alarm line fed by the fixture's stand-in for CraftBeerPi's /ws. The page must pick the
   reading up on its own, show it as it shows its own, and let Correct… and Withdraw work on it. Each reading is also
   saved on the page after RECORD in the same situation, and the two entries must carry the same data. */
export async function runBrewDayReadingChecks() {
  const db = await storage.openDatabase("brewscribe:/");
  const early = "Check mash pH", late = "BrewScribe: Check mash pH before mash-out";
  const recipe = {basic: {name: "Brew Day readings", brewing_reference: {mash_ph_target: 5.4}}, steps: [
    {id: "dough", name: "Dough in", type: "MashInStep", status: "D", props: {Kettle: "test-mash"}},
    {id: "rest", name: "Saccharification", type: "MashStep", status: "A", props: {Kettle: "test-mash"}},
    {id: "mash-out", name: "Mash out", type: "HeatStep", status: "I", props: {Kettle: "test-hlt"}},
    {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "test-bk"}},
  ]};
  try {
    const state = () => storage.localState(db);
    const synced = async () => !(await state()).commands.length &&
      $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("BrewScribe server: connected.");
    const input = (id, value) => {
      $(id).value = value;
      $(id).dispatchEvent(new Event("input", {bubbles: true}));
    };
    const json = async response => ({status: response.status, body: await response.json()});
    const readings = body => fetch("/api/brew-day/readings", body ? {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : undefined).then(json);
    const alarms = async messages => (await fetch("/__tests__/alarms", {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify({messages})}).then(json)).body.pages;
    const reminder = (id, title) => ({topic: "notifiaction", id, type: "info", title, message: "Check the mash pH.",
      action: [{id: "ok", label: "OK"}]});
    const sorted = value => JSON.stringify(Object.keys(value).sort().map(key => [key, value[key]]));
    let dayId;
    const onServer = async id => (await (await fetch(`/api/days/${dayId}`)).json()).entries.find(entry => entry.entry_id === id);
    const prompt = async (step, phase) => (await state()).prompts[dayId]?.find(item => item.step_id === step && item.phase === phase);
    const saved = async title => (await readings()).body.reminders.find(item => item.title === title).readings[0].saved;
    // Saved on the page with the stage RECORD opened, then from Brew Day with the same reminder: the same data.
    const samePair = async (title, value, sample = "") => {
      const before = new Set((await state()).entries.map(entry => entry.entry_id));
      const mine = entry => entry.kind === "ph" && entry.source_id !== "brew-day" && !before.has(entry.entry_id);
      input("ph", String(value)); input("ph-temperature", sample);
      $("entry-form").requestSubmit();
      await wait(async () => (await state()).entries.some(entry => mine(entry) && !entry.pending) && await synced(),
        `The page didn't save pH ${value}`);
      const typed = (await state()).entries.find(mine);
      const sent = {entry_id: storage.uuid(), day_id: dayId, title, kind: "ph", value,
        ...(sample ? {temperature: Number(sample), temperature_unit: "f"} : {})};
      const answer = await readings(sent);
      check(answer.status === 201 && answer.body.entry_id === sent.entry_id, `Brew Day's pH ${value} wasn't saved: ${JSON.stringify(answer)}`);
      const page = await onServer(typed.entry_id), brewDay = await onServer(sent.entry_id);
      check(brewDay.kind === "ph" && brewDay.source_id === "brew-day" && sorted(brewDay.data) === sorted(page.data),
        `Brew Day saved ${JSON.stringify(brewDay.data)} where the page saved ${JSON.stringify(page.data)}`);
      return {sent, answer: answer.body, typed: page, data: brewDay.data};
    };

    if ((await state()).days.some(day => day.status !== "finished")) {
      await wait(async () => !$("brew-workspace").hidden && await synced(), "The reminder-status brew didn't reopen");
      finishBrewDay();
      await wait(async () => !$("start-panel").hidden && await synced(), "The reminder-status brew didn't finish");
    }
    await host({recipe, vessels: [{id: "test-hlt", name: "HLT"}, {id: "test-mash", name: "Mash Tun"},
      {id: "test-bk", name: "Boil Kettle"}]});
    await wait(async () => (await state()).recipe?.name === recipe.basic.name && await synced() &&
      $("start-recipe-label").textContent.includes(recipe.basic.name), "The mash recipe didn't load");
    check((await readings()).body.log === null, "Brew Day was offered a log before one was started");
    $("start-use-recipe").checked = true;
    $("start-form").requestSubmit();
    await wait(async () => {
      const now = await state();
      dayId = now.selected;
      return $("composer").dataset.stage === "mash_start" && now.recipeLinks[dayId]?.pending === false &&
        $("composer").dataset.context === `recipe:${(await prompt("rest", "A"))?.prompt_id}:mash_start` && await synced();
    }, "The brew didn't start at Early mash, following the rest");

    await wait(async () => await alarms([]) > 0, "The page didn't connect to the stand-in for CraftBeerPi's /ws");
    await alarms([reminder("early", early), reminder("late", late)]);
    await wait(() => $("cbpi-alarm-title").textContent === "CHECK MASH pH" && !$("cbpi-alarm-record").hidden,
      "Brew Day's Check mash pH reminder didn't show with Record");
    const answer = (await readings()).body;
    check(answer.log?.day_id === dayId && answer.temperature_unit === "f" &&
      answer.reminders.map(item => `${item.title}: ${item.vessel} ${item.page}`).join() ===
        `${early}: Mash Tun /#stage=mash_start&focus=ph,${late}: Mash Tun /#stage=mash_end&focus=ph`,
      `Brew Day wasn't offered both reminders at the mash: ${JSON.stringify(answer)}`);
    // Brew Day draws its pH box with what this page shows beside its own: the recipe's target, and the usual range.
    // With no recipe file, the target is the mash_ph_target of CraftBeerPi's recipe.
    const boxes = answer.reminders.map(item => item.readings[0]);
    check($("ph-usual-range").textContent === `recipe target ${boxes[0].target}` && boxes.every(box => box.target === 5.4) &&
      boxes.map(box => box.sample_temperature).join() === "optional,asked" &&
      boxes.every(box => box.sample_usual?.min === 50 && box.sample_usual?.max === 95),
      `Brew Day's pH boxes ${JSON.stringify(boxes)} don't match the page's "${$("ph-usual-range").textContent}"`);
    // A recipe file whose mash pH is 5.2 comes first, on this page and in Brew Day's box. No copy was kept when the brew
    // started, so it's CraftBeerPi's current file, which has the brew's recipe.
    const written = await fetch("/__tests__/recipe-file", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({xml: `<RECIPES><RECIPE><NAME>${recipe.basic.name}</NAME><MASH><PH>5.2000000</PH></MASH>` +
        "</RECIPE></RECIPES>"})});
    check(written.ok, "Private recipe file fixture failed");
    window.dispatchEvent(new Event("online"));
    await wait(async () => (await state()).recipePlans[dayId]?.mash_ph === 5.2 &&
      $("ph-usual-range").textContent === "recipe target 5.2", "The recipe file's mash pH didn't become the page's pH target");
    const fromFile = (await readings()).body.reminders.map(item => item.readings[0].target);
    check(fromFile.every(target => target === 5.2),
      `Brew Day's pH boxes have targets ${JSON.stringify(fromFile)} where the page shows "${$("ph-usual-range").textContent}"`);

    // RECORD on the reminder, as the brewer does on this page, then the same reading from Brew Day. Both end in 0, as
    // readings from a box that steps from 5.40 often do, and both are written with 2 decimals wherever they're read.
    $("cbpi-alarm-record").click();
    await wait(() => document.activeElement === $("ph") && $("composer").dataset.stage === "mash_start",
      "Record didn't open Early mash with the cursor in pH");
    const first = await samePair(early, 5.3, "68");
    await wait(() => $("cbpi-alarm-done").textContent.startsWith("\u2713 pH 5.30 recorded"), "The page's own pH wasn't ticked");
    check($("save-status-brief").textContent.includes("pH 5.30 (68 °F) in Mash Tun") &&
      $("ph-last").textContent.startsWith("Last saved here: 5.30 (68 °F)") &&
      first.answer.text === "pH 5.30 saved in BrewScribe (Early mash, Mash Tun)" && (await saved(early))?.text === "pH 5.30",
      `A pH of 5.3 isn't written as 5.30: "${$("save-status-brief").textContent}", "${$("ph-last").textContent}", ` +
      `${JSON.stringify(first.answer)}`);
    // The tick, the receipt beside Save and the reading's line in Recent activity follow CraftBeerPi's clock setting
    // from the next sync, without a reload: 12-hour, then 24-hour, then 12-hour again. The receipt and the line are
    // the page's own reading; the tick is the newest pH 5.30 the page has, its own or, once a sync brings it, Brew Day's.
    const two = number => String(number).padStart(2, "0");
    const forms = instant => {
      const at = new Date(instant);
      return {"12-hour": `${at.getHours() % 12 || 12}:${two(at.getMinutes())} ${at.getHours() < 12 ? "AM" : "PM"}`,
        "24-hour": `${two(at.getHours())}:${two(at.getMinutes())}`,
        day: new Intl.DateTimeFormat(undefined, {dateStyle: "short"}).format(at)};
    };
    const own = forms(first.typed.occurred_at), brewDay = forms((await onServer(first.sent.entry_id)).occurred_at);
    const line = () => $("entries").querySelector(`li[data-entry-id="${first.typed.entry_id}"] .entry-time`);
    const shows = clock => [own[clock], brewDay[clock]].some(time =>
      $("cbpi-alarm-done").textContent === `\u2713 pH 5.30 recorded ${time}`) &&
      $("save-status-brief").textContent.includes(` · Early mash · ${own[clock]} · on the server`) &&
      !!line() && line().textContent.startsWith(own.day) && line().textContent.endsWith(own[clock]) &&
      line().getAttribute("aria-label") === `Reported time: ${line().textContent}` &&
      (clock === "12-hour" || !/[AP]M/.test(line().textContent));
    const shown = () => `tick "${$("cbpi-alarm-done").textContent}", receipt "${$("save-status-brief").textContent}", ` +
      `Recent activity "${line()?.textContent}"`;
    check(shows("12-hour"), `With the 12-hour clock setting: ${shown()}`);
    await host({clock_format: "24-hour"});
    await wait(() => shows("24-hour"), "The tick, receipt and Recent activity didn't follow the 24-hour clock setting");
    await host({clock_format: "12-hour"});
    await wait(() => shows("12-hour"), "The tick, receipt and Recent activity didn't go back to 12-hour times");
    const sent = {entry_id: storage.uuid(), day_id: dayId, title: early, kind: "ph", value: 5.4, temperature: 68,
      temperature_unit: "f"};
    const posted = await readings(sent), again = await readings(sent);
    check(posted.status === 201 && posted.body.text === "pH 5.40 saved in BrewScribe (Early mash, Mash Tun)" &&
      again.status === 200 && JSON.stringify(again.body) === JSON.stringify(posted.body),
      `Brew Day's pH, or the same one sent again, got ${JSON.stringify([posted, again])}`);
    // Nothing here asks the page to sync: its own check, every 15 seconds, must find the reading.
    const sentAt = performance.now();
    await wait(() => $("stage-records").textContent.includes("pH 5.40") &&
      $("cbpi-alarm-done").textContent.startsWith("\u2713 pH 5.40 recorded"),
      "Within its sync interval, the page didn't show Brew Day's pH in Early mash's readings and the alarm line");
    const pickedUpMs = Math.round(performance.now() - sentAt);
    check((await saved(early))?.entry_id === sent.entry_id, "Brew Day isn't told its own pH is the one standing");
    const logged = $("entries").querySelector(`li[data-entry-id="${sent.entry_id}"] .entry-data`)?.textContent;
    check(logged === "Mash Tun: pH 5.40 at 68 F", `The entry log writes Brew Day's pH as "${logged}"`);

    // Correct… and then Withdraw on it, from the page's list of entries.
    const correct = async id => {
      const button = $("entries").querySelector(`button[data-correct="${id}"]`);
      check(!!button, "The reading has no Correct… in the page's list of entries");
      button.click();
      await wait(() => $("correct-dialog").open && !$("correct-form").hidden, "Correct… didn't open");
    };
    await correct(sent.entry_id);
    check($("correct-original").textContent.endsWith(": pH 5.40 (68 °F)"),
      `Correct… names Brew Day's pH as "${$("correct-original").textContent}"`);
    $("correct-value").value = "5.45";
    $("correct-form").requestSubmit();
    let correction;
    await wait(async () => {
      correction = (await state()).entries.find(entry => entry.data?.replaces === sent.entry_id && !entry.pending);
      return correction && await synced() && $("cbpi-alarm-done").textContent.startsWith("\u2713 pH 5.45 recorded");
    }, "Correct… didn't replace Brew Day's pH on the server and in the alarm line");
    check((await saved(early))?.entry_id === correction.entry_id && correction.data.value === 5.45 &&
      correction.data.measurement_stage === "mash_start" && correction.data.vessel_id === "test-mash",
      "The correction of Brew Day's pH isn't the reading standing in Early mash");
    await correct(correction.entry_id);
    $("correct-withdraw").click();
    await wait(async () => (await state()).entries.some(entry => entry.kind === "withdrawal" && !entry.pending &&
      entry.data.withdraws.includes(correction.entry_id)) && await synced() &&
      $("cbpi-alarm-done").textContent.startsWith("\u2713 pH 5.30 recorded"), "Withdraw didn't take the corrected pH back");
    // Brew Day's own 5.30, saved after the page's, is the newest reading left standing.
    check((await saved(early))?.entry_id === first.sent.entry_id, "After the withdrawal, Brew Day isn't told which pH stands");

    // At mash-out the page follows the recipe to End of mash. Record its reminder there, then Early mash's by link.
    recipe.steps[1].status = "D"; recipe.steps[2].status = "A";
    await host({recipe});
    await wait(async () => $("composer").dataset.stage === "mash_end" &&
      $("composer").dataset.context === `recipe:${(await prompt("mash-out", "A"))?.prompt_id}:mash_end` && await synced(),
      "The page didn't follow the recipe to End of mash at mash-out");
    $("cbpi-alarm-more").click();
    $("cbpi-alarm-list").querySelector('button[data-alarm="prompt:late"][data-action="record"]').click();
    await wait(() => document.activeElement === $("ph") && $("composer").dataset.stage === "mash_end",
      "Record on the end-of-mash reminder didn't open End of mash with the cursor in pH");
    const mashOut = await samePair(late, 5.31);
    check(mashOut.data.recipe_prompt_id === (await prompt("mash-out", "A")).prompt_id && mashOut.data.vessel_id === "test-mash",
      "At mash-out, the end-of-mash pH lost mash-out's reminder or took the heating vessel");
    location.hash = "#stage=mash_start&focus=ph";
    await wait(() => document.activeElement === $("ph") && $("composer").dataset.stage === "mash_start" && !location.hash,
      "The link to Early mash didn't open it with the cursor in pH");
    const lateEarly = await samePair(early, 5.36);
    check(lateEarly.data.recipe_prompt_id === first.data.recipe_prompt_id, "A late early-mash pH lost the rest's reminder");
    return {passed: true, checks, dayId, pickedUpMs, answer, saved: [first, mashOut, lateEarly].map(item => item.data),
      correction: correction.data};
  } finally { db.close(); }
}
