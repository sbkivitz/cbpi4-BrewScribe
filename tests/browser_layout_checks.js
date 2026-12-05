// Layout-only frames share the private origin, not user browser profiles or records.
const check = (condition, message) => { if (!condition) throw new Error(message); };
const frame = document.createElement("iframe");
frame.title = "Private responsive fixture";
frame.style.cssText = "border:0;box-sizing:content-box;max-width:none";
frame.src = "/__tests__/layout"; frame.height = "1000";
document.body.append(frame);
const results = [];
try {
  const until = performance.now() + 20000;
  while (!frame.contentDocument?.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")) {
    if (performance.now() > until) throw new Error("Responsive fixture did not load");
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  const page = frame.contentDocument, view = frame.contentWindow, $ = id => page.getElementById(id);
  await page.fonts.ready;
  const settle = () => new Promise(resolve => view.requestAnimationFrame(() => view.requestAnimationFrame(resolve)));
  const visible = node => !!node.getClientRects().length && !node.closest("[hidden]") &&
    ![...page.querySelectorAll("details:not([open])")].some(d => d.contains(node) && !d.querySelector("summary").contains(node));
  for (const width of [320, 390, 768, 1280]) {
    frame.width = width; frame.style.width = `${width}px`;
    for (const id of ["hops-area", "other-hops", "additions-area"]) $(id).open = true;
    await settle();
    check(page.documentElement.scrollWidth <= width + 1, `Horizontal overflow at ${width}`);
    for (const control of page.querySelectorAll("button,select,input:not([type=checkbox]),textarea,summary,a.secondary-link")) {
      if (!visible(control)) continue;
      const box = control.getBoundingClientRect();
      check(box.width >= 43.5 && box.height >= 43.5, `${control.id || control.textContent} is below a 44px target at ${width}`);
      check(parseFloat(view.getComputedStyle(control).fontSize) >= 16, `${control.id} text is below 16px at ${width}`);
    }
    check(["volume", "gravity", "ph"].every(id => visible($(id))), "A fixed-purpose reading field was hidden");
    const mash = ["mash_start", "mash_end", "mash"].includes($("composer").dataset.stage);
    const order = mash ? ["ph", "volume", "gravity"] : ["volume", "gravity", "ph"];
    const groups = order.map(id => $(`${id}-group`).getBoundingClientRect());
    check(width > 1000
      ? groups.every(group => Math.abs(group.top - groups[0].top) < 2) &&
        groups[0].right <= groups[1].left && groups[1].right <= groups[2].left
      : groups[0].top < groups[1].top && groups[1].top < groups[2].top,
      "The phase readings lost their ordered desktop columns or narrow-screen stack");
    if (width === 1280) {
      const additions = $("step-support").getBoundingClientRect();
      check(Math.abs(additions.top - $("entry-form").getBoundingClientRect().top) < 2 &&
        additions.left >= $("entry-form").getBoundingClientRect().right,
        "Water additions are not beside readings in the desktop logger");
    }
    if (width > 540 && width <= 1000) {
      for (const [number, unit] of [["volume", "volume-unit"]]) {
        check(Math.abs($(number).getBoundingClientRect().top - $(unit).getBoundingClientRect().top) < 2,
          `${unit} is separated from its number by the adjustment controls at ${width}`);
      }
      for (const kind of ["gravity", "ph"]) {
        const reading = $(kind), sample = $(`${kind}-temperature`);
        check(reading.closest(".reading-pair") === sample.closest(".reading-pair"),
          `${kind} sample temperature is separated from its reading`);
        const first = reading.getBoundingClientRect(), second = sample.getBoundingClientRect();
        check(Math.abs(first.top - second.top) < 70 || second.top - first.bottom < 180,
          `${kind} sample temperature is too far from its reading at ${width}`);
      }
      check(parseFloat(view.getComputedStyle($("stage-title")).fontSize) >= 28,
        `Current step is not prominent at ${width}`);
    }
    const placements = [];
    for (const height of width < 400 ? [1000, 480] : [1000]) {
      frame.height = height; await settle();
      for (const [fieldId, buttonId] of [
        ["volume", "save"], ["gravity", "save"], ["gravity-equivalent-1", "save"], ["gravity-equivalent-2", "save"],
        ["gravity-temperature", "save"], ["ph", "save"], ["ph-temperature", "save"],
        ["addition-name", "save-addition"], ["amount", "save-addition"],
        ["hop-name", "save-hops"], ["hop-amount", "save-hops"], ["alpha-acid", "save-hops"], ["note", "save-note"],
      ]) {
        const field = $(fieldId), button = $(buttonId);
        field.focus({preventScroll: true}); field.scrollIntoView({block: "start", behavior: "instant"}); await settle();
        const b = button.getBoundingClientRect(), f = field.getBoundingClientRect();
        check(b.top >= 0 && b.bottom <= height && b.left >= 0 && b.right <= width, `${buttonId} unreachable during ${fieldId} at ${width}x${height}`);
        check(f.top >= b.bottom + 3 && f.bottom <= height, `${buttonId} covers ${fieldId} at ${width}x${height}`);
        check(page.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) === button &&
          page.elementFromPoint(f.x + f.width / 2, f.y + f.height / 2) === field, `Wrong hit target while editing ${fieldId} at ${width}x${height}`);
        if (buttonId !== "save") check(view.getComputedStyle($("reading-actions")).position === "static" &&
          view.getComputedStyle($("reading-actions")).visibility === "visible",
          `Save readings stays pinned, or leaves a blank band, during ${fieldId}`);
        for (const otherId of ["save-addition", "save-hops", "save-note"]) {
          if (otherId === buttonId) continue;
          check(view.getComputedStyle($(otherId).parentElement).position === "static",
            `${otherId} stays pinned while editing ${fieldId} at ${width}x${height}`);
        }
        placements.push({height, field: fieldId, saveTop: Math.round(b.top), saveBottom: Math.round(b.bottom)});
      }
    }
    frame.height = 1000;
    $("instrument-dialog").showModal(); await settle();
    const dialog = $("instrument-dialog"), b = dialog.getBoundingClientRect();
    check(dialog.scrollWidth <= dialog.clientWidth + 1 && b.left >= 0 && b.right <= width + 1 && b.bottom <= 1000,
      `Setup dialog overflows ${width}`);
    dialog.close();
    results.push({width, passed: true, placements});
  }
  // The brew log: a column of its own beside the worksheet from 1600px, with the worksheet as wide as on a 1440px page,
  // pinned under the top bar and no taller than the window; narrower, it stays under the stages.
  for (const width of [1366, 1600, 1920]) {
    frame.width = width; frame.style.width = `${width}px`; frame.height = 1000;
    view.scrollTo(0, 0);
    await settle();
    check(page.documentElement.scrollWidth <= width + 1, `Horizontal overflow at ${width}`);
    const record = page.querySelector(".record-column").getBoundingClientRect(), log = $("brew-log");
    let box = log.getBoundingClientRect();
    if (width < 1600) {
      check(box.top >= record.bottom - 1 && Math.abs(box.left - record.left) < 2 && view.getComputedStyle(log).position !== "sticky",
        `The brew log isn't under the stages at ${width}`);
      continue;
    }
    check(box.left >= record.right + 16 && Math.abs(box.width - 384) < 2 && Math.abs(box.top - record.top) < 12,
      `The brew log isn't a column beside the worksheet at ${width}: ${JSON.stringify([record, box])}`);
    if (width === 1920) check(Math.abs(record.width - 1376) < 2, `The worksheet isn't its 1440px-page width at 1920: ${record.width}`);
    $("composer").scrollIntoView({block: "start", behavior: "instant"});
    view.dispatchEvent(new Event("scroll")); await settle(); await settle();
    box = log.getBoundingClientRect();
    const nav = page.getElementById("app-top").getBoundingClientRect();
    check(box.top >= nav.bottom && box.top - nav.bottom < 20 && box.bottom <= 1000,
      `The brew log isn't pinned under the top bar within the window at ${width}: ${JSON.stringify([nav, box])}`);
    check($("jump-history").getClientRects().length === 0 && log.querySelector(".log-return").getClientRects().length === 0,
      `The jumps between the worksheet and the brew log still show beside it at ${width}`);
    results.push({width, passed: true, log: [Math.round(box.left), Math.round(box.top), Math.round(box.width), Math.round(box.height)]});
  }
  window.brewscribeLayoutResult = {passed: true, viewports: results};
} catch (error) {
  window.brewscribeLayoutResult = {passed: false, error: error.message, viewports: results}; throw error;
} finally { frame.remove(); }
