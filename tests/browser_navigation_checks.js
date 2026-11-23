// Fresh isolated browser_runner.py origin. Never operates a real controller.
import * as storage from "/storage.js";
const $ = id => document.getElementById(id);
let db, checks = 0, dayId, linkId;
const recipe = {basic: {name: "Recipe started before BrewScribe"}, steps: [
  {id: "in", name: "MashIn", type: "MashInStep", status: "A", props: {Kettle: "nav-mash"}},
  {id: "mash", name: "Saccharification", type: "MashStep", status: "I", props: {Kettle: "nav-mash"}},
  {id: "boil", name: "Boil", type: "BoilStep", status: "I", props: {Kettle: "nav-bk"}},
]};
const stages = ["strike_water", "mash_start", "mash_end", "sparge_water", "first_runnings", "last_runnings", "pre_boil", "boil", "post_boil", "transfer"];
const check = (condition, message) => { checks++; if (!condition) throw new Error(message); };
const state = () => storage.localState(db);
const wait = async (condition, message) => {
  window.brewscribeTestPhase = message;
  const until = performance.now() + 25000;
  while (performance.now() < until) {
    if (await condition()) return;
    await new Promise(resolve => setTimeout(resolve, 40));
  }
  throw new Error(`${message}; ${$("error").textContent}`);
};
const input = (id, value) => {
  $(id).value = value;
  $(id).dispatchEvent(new Event("input", {bubbles: true}));
  $(id).dispatchEvent(new Event("change", {bubbles: true}));
};
const synced = async () => !(await state()).commands.length &&
  $("status").getAttribute("aria-busy") === "false" && $("status").textContent.startsWith("BrewScribe server: connected.");
async function host(value) {
  const response = await fetch("/__tests__/host", {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(value)});
  check(response.ok, "Private navigation host fixture failed");
}
async function save(form, kind) {
  const before = new Set((await state()).entries.map(entry => entry.entry_id));
  $(form).requestSubmit();
  await wait(async () => (await state()).entries.some(entry => entry.kind === kind && !before.has(entry.entry_id)) &&
    await synced(), `Earlier ${kind} was not saved`);
  const entries = (await state()).entries.filter(entry => entry.kind === kind && !before.has(entry.entry_id));
  check(entries.length === 1 && entries[0].data.measurement_stage === "strike_water" &&
    entries[0].data.recipe_link_id === linkId && entries[0].data.vessel_id === "nav-hlt" &&
    !entries[0].data.recipe_prompt_id, "Backfill lost the confirmed recipe/strike vessel or invented a reminder");
}
export async function runNavigationCase(name) {
  db ||= await storage.openDatabase("brewscribe:/");
  if (name === "already-started") {
    await host({recipe, vessels: [
      {id: "nav-hlt", name: "HLT"}, {id: "nav-mash", name: "Mash Tun"}, {id: "nav-bk", name: "Boil Kettle"},
    ]});
    window.dispatchEvent(new Event("online"));
    await wait(async () => (await state()).recipe?.steps[0]?.status === "A" && await synced(), "Already-started recipe did not appear");
    check($("previous-stage").disabled && $("next-stage").disabled, "An unopened day has actionable recording navigation");
    $("start-form").requestSubmit();
    await wait(async () => $("stage-title").textContent === "MashIn" && await synced(), "BrewScribe did not follow the recipe that was already started");
    dayId = (await state()).selected;
    linkId = (await state()).recipeLinks[dayId].entry_id;
    check(!$("previous-stage").disabled, "REGRESSION: Previous Stage is disabled when opening BrewScribe during an active MashInStep");
    check(!$("next-stage").disabled && $("stage-position").textContent === "CraftBeerPi step: MashIn",
      "The named recipe context is still presented as no selected stage");
  } else if (name === "backfill-and-poll") {
    await wait(() => $("composer").dataset.context === "manual:strike_water", "Previous did not reach strike water");
    check($("vessel").value === "nav-hlt" && $("previous-stage").disabled &&
      [...$("water-presets").querySelectorAll("button")].some(button => button.textContent === "Campden tablet"),
      "Earlier strike worksheet has the wrong boundary, vessel or treatment controls");
    input("volume", "5.5"); $("volume").focus(); await save("entry-form", "volume");
    const campden = [...$("water-presets").querySelectorAll("button")].find(button => button.textContent === "Campden tablet");
    campden.click(); input("amount", "1/2 tablet"); await save("addition-form", "addition");
    check((await state()).recipeLinks[dayId].entry_id === linkId &&
      (await (await fetch("/api/recipe")).json()).recipe.steps[0].status === "A",
      "Recording earlier work changed the live recipe or asked for another confirmation");
    input("volume", "6.25");
    recipe.steps[0].status = "D"; recipe.steps[1].status = "A";
    await host({recipe});
    // Let the real 15-second poll observe forward progress while the earlier worksheet stays selected.
    await wait(async () => (await state()).recipe.steps[1].status === "A" && await synced(), "Actual poll did not observe recipe progress");
    check($("composer").dataset.stage === "strike_water" && $("volume").value === "6.25" &&
      $("vessel").value === "nav-hlt" && !(await state()).selectedContexts[dayId].follow_recipe,
      "Live progress took the brewer out of the earlier worksheet or moved its draft");
    $("follow-current-step").click();
    await wait(() => $("composer").dataset.stage === "mash_start", "Return to current step did not follow the real recipe");
    $("previous-stage").click();
    await wait(() => $("composer").dataset.stage === "strike_water", "Previous from early mash did not reach strike");
    check($("volume").value === "6.25" && $("vessel").value === "nav-hlt", "Returning to the earlier stage lost its draft");
    $("clear-readings").click();
  } else if (name === "boundaries-and-copy") {
    for (let index = 1; index < stages.length; index++) {
      $("next-stage").click();
      await wait(() => $("composer").dataset.stage === stages[index], `Next did not reach ${stages[index]}`);
      check(!$("previous-stage").disabled && $("next-stage").disabled === (index === stages.length - 1),
        `Wrong stage boundary at ${stages[index]}`);
    }
    for (let index = stages.length - 2; index >= 0; index--) {
      $("previous-stage").click();
      await wait(() => $("composer").dataset.stage === stages[index], `Previous did not reach ${stages[index]}`);
    }
    check($("previous-stage").disabled && !$("next-stage").disabled, "Strike boundary is not consistent after the round trip");
    check((await (await fetch("/api/recipe")).json()).recipe.steps[1].status === "A", "Worksheet navigation operated the controller");
    for (const element of document.querySelectorAll("[aria-describedby],[aria-labelledby],[aria-controls]")) {
      for (const attribute of ["aria-describedby", "aria-labelledby", "aria-controls"]) {
        for (const id of (element.getAttribute(attribute) || "").split(/\s+/).filter(Boolean)) {
          check(!!$(id), `Proofreading found an unavailable ${attribute} target: ${id}`);
        }
      }
    }
    const ids = [...document.querySelectorAll("[id]")].map(element => element.id);
    check(new Set(ids).size === ids.length, "Proofreading found duplicate control/feedback IDs");
    check($("stage-navigation-help").textContent.includes("do not control CraftBeerPi"), "Worksheet wording does not distinguish records from controller progress");
  } else if (name === "clutter-preview") {
    recipe.steps[0].status = recipe.steps[1].status = "D"; recipe.steps[2].status = "A";
    await host({recipe});
    window.dispatchEvent(new Event("online"));
    await wait(async () => (await state()).recipe.steps[2].status === "A" && await synced(), "Boil preview did not refresh");
    $("follow-current-step").click();
    await wait(() => $("composer").dataset.stage === "boil", "Preview did not return to live boil");
    $("recipe-details").open = false;
    check(!$("context") && !$("recipe-work").checkVisibility() &&
      [...document.querySelectorAll(".recipe-reminder")].every(node => !node.checkVisibility()),
      "The primary recording view still exposes the rejected selector or reminder backlog");
    check($("phase-additions-slot").contains($("hops-area")) && $("hops-area").open,
      "Boil hop recording is not colocated with the current readings");
    check($("vessel").value === "nav-bk", "The simplified boil view lost its actual vessel");
    dayId = (await state()).selected;
    linkId = (await state()).recipeLinks[dayId].entry_id;
  } else if (name === "brew-links") {
    // CraftBeerPi's Figures page links to Past brews (#past) and to one brew (#brew=<day_id>). In the tab already open,
    // following one changes only the hash. A link to the open brew opens Current brew at its stage, as #now does,
    // with its unsaved fields; a link to no brew opens Past brews, saying so.
    dayId = (await state()).days.find(day => day.status !== "finished").day_id;
    const past = () => !$("log-history").hidden && $("brew-workspace").hidden && !location.hash &&
      $("show-brew-days").getAttribute("aria-current") === "page";
    const current = async () => $("log-history").hidden && !$("brew-workspace").hidden && !location.hash &&
      (await state()).selected === dayId;
    const stage = $("composer").dataset.context;
    input("volume", "6.5");
    location.hash = "#past";
    await wait(() => past() && !$("brews-link-status").textContent, "#past did not open Past brews");
    location.hash = `#brew=${dayId.toUpperCase()}`;
    await wait(async () => await current() && $("composer").dataset.context === stage && $("volume").value === "6.5",
      "A link to the open brew, in capitals, didn't open Current brew at its stage with its unsaved fields");
    for (const link of ["#brew=not-a-brew", `#brew=${dayId.slice(0, -1)}`, `#brew=${storage.uuid()}`]) {
      location.hash = link;
      // Said under the Past brews heading, where it shows even with no finished brews to list.
      await wait(() => past() && $("brews-link-status").textContent === "BrewScribe has no brew for that link." &&
        $("brews-link-status").checkVisibility(), `${link} didn't open Past brews saying BrewScribe has no brew for it`);
      $("show-current-brew").click();
      await wait(current, "Current brew didn't come back after a link to no brew");
    }
    check($("volume").value === "6.5" && $("composer").dataset.context === stage, "Following links lost the unsaved fields or the stage");
    $("clear-readings").click();
  } else throw new Error(`Unknown navigation case: ${name}`);
  return {passed: true, checks, dayId, linkId};
}
