// Test-only driver: choose worksheets through the same visible arrows as the brewer.
const stages = ["strike_water", "mash_start", "mash_end", "sparge_water", "first_runnings", "last_runnings", "pre_boil", "boil", "post_boil", "transfer"];
const $ = id => document.getElementById(id);
export const currentStage = () => $("composer").dataset.stage || "";
const changed = async before => {
  const until = performance.now() + 15000;
  while (performance.now() < until) {
    if ($("composer").dataset.context !== before) return;
    await new Promise(resolve => setTimeout(resolve, 20));
  }
  throw new Error(`Stage arrows did not navigate; ${$("error").textContent}`);
};
export async function chooseWorksheet(stage = "") {
  if (stage && !stages.includes(stage)) throw new Error(`Unknown test worksheet: ${stage}`);
  for (let tries = 0; tries < 22; tries++) {
    if (stage ? currentStage() === stage : $("composer").dataset.context === "general") return;
    const before = $("composer").dataset.context;
    let button;
    if (!stage) {
      $("recipe-details").open = true;
      button = $("clear-context");
    } else {
      const current = stages.indexOf(currentStage()), target = stages.indexOf(stage);
      button = current < 0 ? !$("previous-stage").disabled ? $("previous-stage") : $("next-stage")
        : target < current ? $("previous-stage") : $("next-stage");
    }
    if (button.disabled || button.hidden) throw new Error(`Worksheet navigation is unavailable for ${stage || "general entry"}`);
    button.click();
    await changed(before);
  }
  throw new Error(`Worksheet arrows did not reach ${stage || "general entry"}`);
}
// Finish brew day…, as the brewer finishes it from BrewScribe's own dialog: Finish brew day, or Finish without them
// when something isn't saved at Final volume / transfer. The dialog opens as Finish is clicked.
export function finishBrewDay() {
  $("close").click();
  if (!$("finish-dialog").open) throw new Error(`Finish brew day… didn't ask first; ${$("error").textContent}`);
  $("finish-confirm").click();
}
