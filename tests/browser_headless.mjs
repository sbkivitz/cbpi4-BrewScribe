import {readFile, mkdir, writeFile} from "node:fs/promises";
import {randomUUID} from "node:crypto";
import {join, isAbsolute} from "node:path";
import {pathToFileURL} from "node:url";
import {isDeepStrictEqual} from "node:util";

const args = process.argv.slice(2), reportOnly = args[0] === "--report", kettleOnly = args[0] === "--kettle-defaults", recipeOnly = args[0] === "--recipe-follow";
const additionsOnly = args[0] === "--additions";
const navigationOnly = args[0] === "--navigation";
const hopsOnly = args[0] === "--hops";
const finishedReviewOnly = args[0] === "--finished-review";
const reminderOnly = args[0] === "--reminder";
const loggerOnly = args[0] === "--logger";
const [fixture, portFile, output] = reportOnly || kettleOnly || recipeOnly || additionsOnly || navigationOnly || hopsOnly || finishedReviewOnly || reminderOnly || loggerOnly ? args.slice(1) : args;
if (!fixture || !portFile) throw new Error("Usage: node tests\\browser_headless.mjs [--report|--kettle-defaults|--recipe-follow|--additions|--navigation|--hops|--finished-review] <private-fixture-url-or-report-file> <private-profile-DevToolsActivePort> [artifact-directory]");
const origin = reportOnly ? null : new URL(fixture).origin;
if (!reportOnly && !["127.0.0.1", "localhost"].includes(new URL(origin).hostname)) throw new Error("Use a private localhost fixture.");
if (reportOnly && (!isAbsolute(fixture) || /<script\b/i.test(await readFile(fixture, "utf8")))) throw new Error("Offline report must be an absolute script-free local file.");
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
let lines;
const until = Date.now() + 20000;
while (!lines) {
  try {
    const candidate = (await readFile(portFile, "utf8")).trim().split(/\r?\n/);
    if (Number(candidate[0]) > 0 && candidate[1]?.startsWith("/devtools/")) lines = candidate;
    else if (Date.now() > until) throw new Error("Private browser did not publish its DevTools port");
    else await sleep(50);
  } catch (error) {
    if (!["ENOENT", "EBUSY", "EPERM"].includes(error.code) || Date.now() > until) throw error;
    await sleep(50);
  }
}
const socket = new WebSocket(`ws://127.0.0.1:${Number(lines[0])}${lines[1]}`);
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, {once: true}); socket.addEventListener("error", reject, {once: true});
});
let next = 0, session, acceptDialogs = true;
const pending = new Map(), dialogs = [], requests = [], pageErrors = [];
const downloads = [], downloadProgress = new Map(), responses = [];
const pausedRequests = [];
const networkFailures = [];
const call = (method, params = {}, sessionId = session) => new Promise((resolve, reject) => {
  const id = ++next, timer = setTimeout(() => { pending.delete(id); reject(new Error(`${method} timed out`)); }, 300000);
  pending.set(id, {resolve: result => { clearTimeout(timer); resolve(result); }, reject: error => { clearTimeout(timer); reject(error); }});
  socket.send(JSON.stringify({id, method, params, ...(sessionId ? {sessionId} : {})}));
});
socket.addEventListener("message", event => {
  const message = JSON.parse(event.data);
  if (message.id) {
    const request = pending.get(message.id); if (!request) return;
    pending.delete(message.id);
    if (message.error) request.reject(new Error(message.error.message)); else request.resolve(message.result);
  } else if (message.sessionId === session && message.method === "Page.javascriptDialogOpening") {
    dialogs.push(message.params.message);
    call("Page.handleJavaScriptDialog", {accept: acceptDialogs}).catch(error => console.error(error));
  } else if (message.method === "Network.requestWillBeSent") requests.push(message.params.request.url);
  else if (message.method === "Runtime.exceptionThrown") {
    pageErrors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
  }
  else if (message.method === "Browser.downloadWillBegin") downloads.push(message.params);
  else if (message.method === "Browser.downloadProgress") downloadProgress.set(message.params.guid, message.params);
  else if (message.method === "Network.responseReceived") responses.push(message.params.response);
  else if (message.method === "Fetch.requestPaused") pausedRequests.push(message.params);
  else if (message.method === "Network.loadingFailed") networkFailures.push(message.params);
});
socket.addEventListener("close", () => { for (const request of pending.values()) request.reject(new Error("Private browser closed")); pending.clear(); });
const evaluate = async expression => {
  const result = await call("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result.value;
};
const stateExpression = `(async()=>{const s=await import("/storage.js"),db=await s.openDatabase("brewscribe:/");try{return await s.localState(db);}finally{db.close();}})()`;
const stageDriverSource = (await readFile(new URL("./browser_stage_helpers.js", import.meta.url), "utf8"))
  .replace(/^export /gm, "");
const chooseByArrows = stage => evaluate(`(async()=>{${stageDriverSource}\nawait chooseWorksheet(${JSON.stringify(stage)});return true;})()`);
const check = (condition, message) => { if (!condition) throw new Error(message); };
const shot = async name => {
  if (!output) return;
  const image = await call("Page.captureScreenshot", {format: "png"});
  await writeFile(join(output, name + ".png"), Buffer.from(image.data, "base64"));
};
const viewport = async (width, height) => {
  await call("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile: false});
  await evaluate("document.fonts.ready.then(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))");
};
const click = async (point, touch = false) => {
  if (touch) {
    await call("Emulation.setTouchEmulationEnabled", {enabled: true});
    await call("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x: point.x, y: point.y}]});
    await call("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
    await call("Emulation.setTouchEmulationEnabled", {enabled: false});
  } else {
    await call("Input.dispatchMouseEvent", {type: "mousePressed", ...point, button: "left", clickCount: 1});
    await call("Input.dispatchMouseEvent", {type: "mouseReleased", ...point, button: "left", clickCount: 1});
  }
};
const waitFor = async (condition, message) => {
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    try { if (await evaluate(`(async()=>Boolean(${condition}))()`)) return true; }
    catch (error) {
      if (!/Execution context was destroyed|Cannot find context|Inspected target navigated or closed/.test(error.message)) throw error;
    }
    await sleep(50);
  }
  throw new Error(message);
};
try {
  const target = await call("Target.createTarget", {url: "about:blank"}, undefined);
  session = (await call("Target.attachToTarget", {targetId: target.targetId, flatten: true}, undefined)).sessionId;
  await call("Page.enable"); await call("Network.enable"); await call("Runtime.enable");
  await viewport(1280, 900);
  if (output) {
    await mkdir(join(output, "downloads"), {recursive: true});
    await call("Browser.setDownloadBehavior", {behavior: "allow", downloadPath: join(output, "downloads"), eventsEnabled: true}, undefined);
  } else await call("Browser.setDownloadBehavior", {behavior: "deny"}, undefined);
  // CraftBeerPi's clock setting, as the fixture answers for it. With no CraftBeerPi, its answer is 24-hour until a
  // setting is given; every suite starts with 12-hour, CraftBeerPi's own default, and some check 24-hour too.
  if (!reportOnly) {
    const response = await fetch(`${origin}/__tests__/host`, {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({clock_format: "12-hour"})});
    check(response.ok, `The fixture didn't take the 12-hour clock setting (${response.status})`);
  }
  if (reportOnly) {
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await call("Page.navigate", {url: pathToFileURL(fixture).href});
    await waitFor('document.readyState==="complete" && document.querySelector("main[data-brewscribe-report] .vessel")', "Offline report missing");
    const report = await evaluate(`({charts:document.querySelectorAll(".vessel").length,scripts:document.scripts.length,filledPaths:[...document.querySelectorAll(".seg svg path")].filter(n=>getComputedStyle(n).fill!=="none").length,invalidCoordinates:[...document.querySelectorAll("svg path,svg rect")].some(n=>["d","x","width"].some(a=>/NaN|Infinity/.test(n.getAttribute(a)||"")))})`);
    check(report.charts && !report.scripts && !report.filledPaths && !report.invalidCoordinates, "Offline report has missing charts, scripts or invalid geometry");
    const layouts = [];
    // Text is never smaller than .75rem on screen, and nothing scrolls sideways from 334 px up.
    const smallest = 'Math.min(...[...document.querySelectorAll("main *")].filter(n=>[...n.childNodes].some(c=>c.nodeType===3&&c.textContent.trim())&&n.getClientRects().length).map(n=>parseFloat(getComputedStyle(n).fontSize)))';
    for (const width of [1280, 390, 334]) {
      await viewport(width, 1000);
      const layout = await evaluate(`(()=>{document.querySelector(".timeline").scrollIntoView({block:"start"});return {width:innerWidth,contentWidth:document.documentElement.scrollWidth,smallestFont:${smallest}};})()`);
      check(layout.contentWidth <= width + 1 && layout.smallestFont >= 12, `Offline report overflow or text below .75rem at ${width}`);
      layouts.push(layout); await shot(`temperature-report-${width}`);
    }
    // Lines kept off paper, and the version: the Water line prints only when it lists a water profile, About's
    // Download line never prints, and the version is About's heading aside, with no footer line.
    const paperLines = `(()=>{const shown=n=>!!n&&getComputedStyle(n).display!=="none",band=document.querySelector(".band.water"),download=[...document.querySelectorAll(".facts>div")].find(n=>n.querySelector("dt")?.textContent==="Download");return {water:band?{shown:shown(band),listsProfile:!!band.querySelector(".rfv")}:null,download:shown(download),version:document.querySelector("#h-aboutthisrecord .aside")?.textContent||"",footer:!!document.querySelector("main footer")};})()`;
    const onScreen = await evaluate(paperLines);
    check((!onScreen.water || onScreen.water.shown) && onScreen.download, "The Water or Download line is missing on screen");
    // Printed on Letter with 12 mm margins, each page is about 725 × 965 CSS px: nothing is below 7.5 pt (10 px), and
    // page 1 holds the header and the Targets box. Yeast and Equipment share a header row there, which keeps it so.
    await viewport(725, 965);
    await call("Emulation.setEmulatedMedia", {media: "print"});
    const printed = await evaluate(`(()=>{window.scrollTo(0,0);const t=document.querySelector('[aria-labelledby="h-targets"]'),pairs=[...document.querySelectorAll(".sheet-head .fl.pair")].map(n=>n.getBoundingClientRect().top);return {smallestFont:${smallest},targetsBottom:t.getBoundingClientRect().bottom+scrollY,cells:t.querySelectorAll(".tc").length,pairsShareARow:pairs.length<2||Math.abs(pairs[0]-pairs[1])<1};})()`);
    check(printed.smallestFont >= 10, "Printed report text is below 7.5 pt");
    check(printed.pairsShareARow, "Printed header doesn't give Yeast and Equipment one row");
    check(printed.cells === 10 && printed.targetsBottom <= 965, "Printed page 1 doesn't hold the header and the Targets box");
    const onPaper = await evaluate(paperLines);
    check(!onPaper.water || onPaper.water.shown === onPaper.water.listsProfile, "The printed Water line doesn't follow its water profile");
    check(!onPaper.download, "About's Download line prints");
    check(/^BrewScribe \S/.test(onPaper.version) && !onPaper.footer, "The version isn't About's heading aside, or a footer line prints");
    await shot("temperature-report-print-page-1");
    // The whole printout's page count, to compare after any change to the sheet: a box that doesn't split moves whole
    // to the next page, so a line added anywhere can add a page.
    const pdf = Buffer.from((await call("Page.printToPDF", {preferCSSPageSize: true, printBackground: true})).data, "base64");
    const pages = (pdf.toString("latin1").match(/\/Type\s*\/Page(?![s\w])/g) || []).length;
    if (output) await writeFile(join(output, "temperature-report.pdf"), pdf);
    await call("Emulation.setEmulatedMedia", {media: ""});
    layouts.push({print: {...printed, pages}});
    check(!requests.some(url => /^https?:/.test(url)), "Offline report accessed the network");
    console.log(JSON.stringify({offlineReport: {passed: true, ...report, layouts}}));
  } else if (reminderOnly) {
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Reminder-status app did not load");
    const result = await evaluate('(async()=>{const s=await import("/__tests__/reminder.js");return s.runReminderChecks();})()');
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("offline"));true');
    await waitFor('document.getElementById("ph-reminder-status").textContent.includes("status here is not live")',
      "Offline native reminder status still looks live");
    check(await evaluate('document.getElementById("ph").value==="5.35" && !document.getElementById("ph-reminder-status").textContent.includes("Saved locally")'),
      "Offline reminder status rewrote a sample or claimed a saved alarm");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor('document.getElementById("ph-reminder-status").textContent.includes("scheduled from your mash-in confirmation")',
      "Native reminder status did not reconnect");
    const views = [];
    for (const width of [1280, 390, 320]) {
      await viewport(width, 900);
      await evaluate('document.getElementById("composer").scrollIntoView({block:"start"});true');
      const current = await evaluate('({width:innerWidth,content:document.documentElement.scrollWidth})');
      check(current.content <= width + 1, `Reminder status overflows at ${width}`);
      views.push(current);
      await shot(`native-reminder-status-${width}`);
    }
    if (output) await writeFile(join(output, "reminder-status-evidence.json"), JSON.stringify({...result, views}, null, 2));
    console.log(JSON.stringify({nativeReminderStatus: {...result, views}}));
    // The same reminder's pH saved from Brew Day's pop-up, with BrewScribe's page open beside Brew Day.
    const errorsBefore = pageErrors.length;
    await viewport(1280, 900);
    await call("Page.navigate", {url: origin + "/?brew-day"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")',
      "BrewScribe's page beside Brew Day did not load");
    const brewDay = await evaluate('(async()=>{const s=await import("/__tests__/reminder.js");return s.runBrewDayReadingChecks();})()');
    await evaluate('window.scrollTo(0,0);new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');
    await shot("brew-day-reading-alarm-line");
    check(pageErrors.length === errorsBefore, pageErrors.slice(errorsBefore).join("; "));
    if (output) await writeFile(join(output, "brew-day-reading-evidence.json"), JSON.stringify(brewDay, null, 2));
    console.log(JSON.stringify({brewDayReadings: brewDay}));
  } else if (loggerOnly) {
    const suite = name => evaluate(`(async()=>{const module=await import("/__tests__/logger.js");return module.runLoggerCase(${JSON.stringify(name)});})()`);
    const point = async id => evaluate(`(async()=>{const e=document.getElementById(${JSON.stringify(id)});e.scrollIntoView({block:"center"});await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));const b=e.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2;if(document.elementFromPoint(x,y)!==e)throw new Error("Logger native hit target unavailable: "+e.id);return {x,y};})()`);
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Logger did not load");
    await suite("setup");
    await click(await point("start"));
    await viewport(1280, 800);
    await waitFor('document.getElementById("stage-title").textContent==="2 · Early mash"', "Logger did not start");
    await evaluate('window.scrollTo(0,0);new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');
    let result = await suite("first-viewport");
    await shot("logger-first-viewport-1280x800");
    result = await suite("theme");
    for (const [width, height] of [[1280, 800], [390, 720], [320, 480]]) {
      await viewport(width, height);
      result = await suite("sticky-stage-ready");
      await shot(`logger-persistent-stage-navigation-${width}`);
      await click(result.point);
      result = await suite("sticky-stage-next");
      await click(result.point);
      result = await suite("sticky-stage-returned");
    }
    await viewport(1280, 800);
    result = await suite("linked-gravity");
    await call("Input.dispatchKeyEvent", {type:"keyDown", key:"ArrowRight", code:"ArrowRight", windowsVirtualKeyCode:39});
    await call("Input.dispatchKeyEvent", {type:"keyUp", key:"ArrowRight", code:"ArrowRight", windowsVirtualKeyCode:39});
    await shot("logger-linked-gravity-scales");
    result = await suite("linked-slider");
    // SG starts "1.0": a real click into the empty SG box puts it there, even at the box's left edge, and only what's
    // typed after it is a reading. Checked with the SG box as the slider's own and as a linked one.
    const sgBox = async scale => evaluate(`(async()=>{const s=document.getElementById("scale");if(s.value!==${JSON.stringify(scale)}){s.value=${JSON.stringify(scale)};s.dispatchEvent(new Event("change",{bubbles:true}));}
      const e=[...document.querySelectorAll("#gravity-scale-fields input")].find(i=>(i.id==="gravity"?s.value:i.dataset.scale)==="sg");
      e.scrollIntoView({block:"center"});await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));const b=e.getBoundingClientRect(),x=b.x+4,y=b.y+b.height/2;
      if(document.elementFromPoint(x,y)!==e)throw new Error("The SG box can't be clicked at its left edge");return {id:e.id,x,y};})()`);
    const typeText = async text => { for (const character of text) await call("Input.insertText", {text: character}); };
    const tab = async () => { for (const type of ["keyDown", "keyUp"]) await call("Input.dispatchKeyEvent", {type, key: "Tab", code: "Tab", windowsVirtualKeyCode: 9}); };
    const redraw = async () => {
      await evaluate('window.dispatchEvent(new Event("online"));true');
      await sleep(400);
      await waitFor('document.getElementById("status").textContent.startsWith("BrewScribe server: connected.") && document.getElementById("status").getAttribute("aria-busy")==="false"', "The page didn't redraw");
    };
    // The SG box's text, the three boxes in the order shown (SG, °Bx, °P), the line under them, and whether the slider
    // takes it that nothing is entered.
    const gravityState = id => evaluate(`(()=>{const g=id=>document.getElementById(id);return {sg:g(${JSON.stringify(id)}).value,
      boxes:[...document.querySelectorAll("#gravity-scale-fields input")].map(i=>i.value),
      hint:[...document.querySelectorAll("#gravity-scale-fields input")].filter(i=>i.classList.contains("sg-start")).map(i=>i.id),
      slant:getComputedStyle(g(${JSON.stringify(id)})).fontStyle,
      status:g("gravity-linked-status").textContent,unentered:g("gravity-range").closest(".unentered")!==null};})()`);
    const startsAt1 = async (sg, problem) => {
      await click(sg);
      await waitFor(`document.activeElement?.id===${JSON.stringify(sg.id)} && document.activeElement.value==="1.0"`, problem);
    };
    const leave = async id => {
      await evaluate(`(()=>{const e=document.getElementById(${JSON.stringify(id)});e.value="";e.dispatchEvent(new Event("input",{bubbles:true}));return true;})()`);
      await tab();
      await waitFor(`document.activeElement?.id!==${JSON.stringify(id)}`, "Tab didn't move the cursor out of the SG box");
    };
    let sg = await sgBox("sg");
    await startsAt1(sg, "The empty SG box didn't start with 1.0");
    await redraw();
    let seen = await gravityState(sg.id);
    check(seen.boxes.join() === "1.0,," && seen.unentered && seen.status.startsWith("SG starts at 1.0") &&
      seen.hint.join() === sg.id && seen.slant === "italic",
      `The SG box's 1.0 was taken for a reading, isn't shown as a hint, or its line doesn't say to type the rest: ${JSON.stringify(seen)}`);
    await shot("logger-sg-starts-at-1.0");
    await typeText("40");
    seen = await gravityState(sg.id);
    check(seen.sg === "1.040" && seen.boxes.every(Boolean) && !seen.unentered && seen.status.includes("1.040 SG") &&
      !seen.hint.length && seen.slant === "normal",
      `Typing 40 after the 1.0 didn't give 1.040 SG and its linked scales in the usual look: ${JSON.stringify(seen)}`);
    await leave(sg.id);
    await startsAt1(sg, "The SG box didn't start with 1.0 again");
    await tab();
    await waitFor(`document.activeElement?.id!==${JSON.stringify(sg.id)}`, "Tab didn't leave the SG box");
    seen = await gravityState(sg.id);
    check(seen.boxes.every(box => !box) && seen.status.startsWith("Enter SG"),
      `Leaving with only the 1.0 left something behind: ${JSON.stringify(seen)}`);
    await startsAt1(sg, "The SG box didn't start with 1.0 for the rest typed straight after a click");
    await typeText("67");
    seen = await gravityState(sg.id);
    check(seen.sg === "1.067" && seen.boxes.every(Boolean), `67 typed straight after a click didn't give 1.067: ${JSON.stringify(seen)}`);
    await leave(sg.id);
    await startsAt1(sg, "The SG box didn't start with 1.0 for a figure typed in full");
    await typeText("1.067");
    seen = await gravityState(sg.id);
    check(seen.sg === "1.067" && seen.boxes.every(Boolean), `1.067 typed in full after the 1.0 didn't stay 1.067: ${JSON.stringify(seen)}`);
    await leave(sg.id);
    // The keyboard's own keys: a selection, whole or part, is replaced; "1.0" alone is no reading however it got there
    // and leaving empties it; a figure typed in full keeps its point, so 1.000 and 0.998 can be typed.
    const press = async (key, modifiers = 0) => {
      const [code, keyCode] = {a: ["KeyA", 65], ArrowLeft: ["ArrowLeft", 37], Backspace: ["Backspace", 8]}[key];
      await call("Input.dispatchKeyEvent", {type: "rawKeyDown", key, code, windowsVirtualKeyCode: keyCode, modifiers});
      await call("Input.dispatchKeyEvent", {type: "keyUp", key, code, windowsVirtualKeyCode: keyCode, modifiers});
    };
    const keyIn = async text => {
      for (const character of text) {
        const code = character === "." ? "Period" : "Digit" + character, keyCode = character === "." ? 190 : 48 + Number(character);
        await call("Input.dispatchKeyEvent", {type: "keyDown", key: character, code, windowsVirtualKeyCode: keyCode, text: character, unmodifiedText: character});
        await call("Input.dispatchKeyEvent", {type: "keyUp", key: character, code, windowsVirtualKeyCode: keyCode});
      }
    };
    const selectAll = () => press("a", 2);
    const typed = async (expected, problem) => {
      const state = await gravityState(sg.id);
      check(state.sg === expected && state.boxes.every(Boolean) && !state.unentered && !state.hint.length,
        `${problem}: ${JSON.stringify(state)}`);
    };
    const notReading = async problem => {
      const state = await gravityState(sg.id);
      check(state.boxes.join() === "1.0,," && state.unentered && state.status.startsWith("SG starts at 1.0") &&
        state.hint.join() === sg.id, `${problem}: ${JSON.stringify(state)}`);
    };
    await startsAt1(sg, "The SG box didn't start with 1.0 for the keyboard checks");
    await keyIn("40");
    await typed("1.040", "Keys 4 and 0 after the 1.0 didn't give 1.040");
    await selectAll();
    await keyIn("1.052");
    await typed("1.052", "1.052 typed over all of 1.040 didn't replace it");
    await press("ArrowLeft", 8);
    await press("ArrowLeft", 8);
    await keyIn("40");
    await typed("1.040", "40 typed over the 52 selected in 1.052 didn't replace it");
    await selectAll();
    await keyIn("52");
    await typed("1.052", "52 typed over all of 1.040 didn't give 1.052");
    await press("Backspace");
    await press("Backspace");
    await notReading("1.052 deleted back to 1.0 was taken for a reading");
    await keyIn("52");
    await typed("1.052", "52 typed after 1.052 was deleted back to 1.0 didn't give 1.052");
    await selectAll();
    await keyIn("1.0");
    await notReading("1.0 typed in full was taken for a reading");
    await tab();
    await waitFor(`document.activeElement?.id!==${JSON.stringify(sg.id)}`, "Tab didn't leave the SG box holding 1.0 typed");
    seen = await gravityState(sg.id);
    check(seen.boxes.every(box => !box) && seen.status.startsWith("Enter SG"), `Leaving 1.0 typed in full left it behind: ${JSON.stringify(seen)}`);
    await startsAt1(sg, "The SG box didn't start with 1.0 for 1.000 typed in full");
    await keyIn("1.000");
    await typed("1.000", "1.000 typed in full after the 1.0 wasn't the reading 1.000");
    check((await gravityState(sg.id)).status.includes("1.000 SG"), "1.000 typed in full isn't the gravity entered");
    await selectAll();
    await keyIn("0.998");
    check((await gravityState(sg.id)).sg === "0.998", "0.998 typed over all of 1.000 didn't give 0.998");
    await leave(sg.id);
    sg = await sgBox("brix");
    await startsAt1(sg, "The linked SG box didn't start with 1.0");
    await redraw();
    check((await gravityState(sg.id)).sg === "1.0", "A redraw took the linked SG box's 1.0 away under the cursor");
    await typeText("52");
    seen = await gravityState(sg.id);
    check(seen.sg === "1.052" && Number(seen.boxes[1]) > 12 && Number(seen.boxes[1]) < 14,
      `Typing 52 in the linked SG box didn't give 1.052 SG and its Brix: ${JSON.stringify(seen)}`);
    await selectAll();
    await keyIn("48");
    seen = await gravityState(sg.id);
    check(seen.sg === "1.048" && Number(seen.boxes[1]) > 11 && Number(seen.boxes[1]) < 12.5,
      `48 typed over all of the linked SG box's 1.052 didn't give 1.048 SG and its Brix: ${JSON.stringify(seen)}`);
    await leave(sg.id);
    // With °Bx chosen, 1.0 typed in its box is a reading like any other: nothing shows as the SG's hint.
    await evaluate('(()=>{const e=document.getElementById("gravity");e.focus();e.value="";return true;})()');
    await keyIn("1.0");
    seen = await gravityState("gravity");
    check(seen.sg === "1.0" && !seen.hint.length && seen.slant === "normal" && !seen.unentered,
      `1.0 typed in the °Bx box wasn't a reading in the usual look: ${JSON.stringify(seen)}`);
    await leave("gravity");
    seen = await gravityState(sg.id);
    check(seen.boxes.every(box => !box), `The SG checks left a gravity behind: ${JSON.stringify(seen)}`);
    await viewport(320, 480);
    await evaluate('document.getElementById("ph").focus();document.getElementById("ph").scrollIntoView({block:"start"});new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');
    const location = await evaluate('(()=>{const b=document.getElementById("ph").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
    await call("Input.dispatchMouseEvent", {type: "mouseWheel", ...location, deltaX: 0, deltaY: 28});
    await sleep(100);
    result = await suite("destination");
    await shot("logger-visible-destination-320x480");
    result = await suite("sg-first");
    result = await suite("sg-second");
    await viewport(1280, 1000);
    await evaluate('(()=>{const p=document.createElement("p");p.className="notice";p.textContent="PRIVATE REGRESSION DATA: exact SG observations, not real brew records.";document.getElementById("history-heading").before(p);p.scrollIntoView({block:"start"});return true;})()');
    await shot("logger-exact-sg-records");
    await viewport(1280, 800);
    result = await suite("timing");
    await shot("logger-recipe-times");
    result = await suite("fining-guard");
    await shot("logger-tablet-guard");
    result = await suite("fining-clear");
    result = await suite("notes-handoff");
    await shot("logger-note-and-reading-receipts");
    result = await suite("chronological-notes");
    await shot("logger-chronological-steps");
    await viewport(1280, 800);
    result = await suite("inline-strike-ready");
    await click(result.point);
    result = await suite("inline-strike-entered");
    await shot("logger-inline-strike-quantity");
    await click(result.point);
    result = await suite("inline-strike-saved");
    await shot("logger-inline-strike-receipt");
    result = await suite("pause");
    await shot("logger-paused-recipe");
    const beforeReload = result.checks;
    await call("Page.reload");
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")',
      "Paused logger did not reload");
    result = await suite("paused-restored");
    result = await suite("water-flow-ready");
    await click(result.point);
    result = await suite("water-flow-hlt-entry");
    await shot("logger-hlt-treatment-local");
    await click(result.point);
    result = await suite("water-flow-hlt-saved");
    await click(result.point);
    result = await suite("water-flow-mash-ready");
    await click(result.point);
    result = await suite("water-flow-mash-entry");
    await shot("logger-mash-acid-local");
    await click(result.point);
    result = await suite("water-flow-mash-saved");
    await shot("logger-mash-acid-receipt");
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("offline"));true');
    const linkedOffline = await suite("linked-offline-save");
    const linkedState = '(async()=>{const s=await import("/storage.js");return s.localState(await s.openDatabase("brewscribe:/"));})()';
    const linkedBeforeReload = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${linkedBeforeReload} && document.readyState==="complete" && document.getElementById("status")?.textContent.includes("server: offline")`,
      "Linked gravity did not reopen offline");
    check(await evaluate(`(async()=>{for(const [family,weights] of [["Barlow",[400,500,600]],["Barlow Condensed",[500,600,700]]]){
      for(const weight of weights){const faces=await document.fonts.load(weight+' 16px "'+family+'"',"BrewScribe SG °Bx °P Ā ắ");
        if(!faces.length||faces.some(face=>face.status!=="loaded"))return false;}}return true;})()`),
      "Bundled Brew Day fonts did not load after a genuine offline reload");
    check(await evaluate(`(async()=>JSON.stringify((await ${linkedState}).commands)===${JSON.stringify(JSON.stringify(linkedOffline.commands))})()`),
      "Offline reopen changed the Plato entry, original precision or retry identity");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor(`document.getElementById("status").textContent.startsWith("BrewScribe server: connected.") && !(await ${linkedState}).commands.length`,
      "Original Plato retry did not reconnect");
    check(await evaluate(`(async()=>{const entries=(await ${linkedState}).entries.filter(e=>e.entry_id===${JSON.stringify(linkedOffline.entry.entry_id)});
      return entries.length===1 && entries[0].data.scale==="plato" && entries[0].data.value===13.234567 && !entries[0].pending;})()`),
      "Reconnection duplicated or converted the original Plato observation");
    result = {passed: true, checks: linkedOffline.checks, linkedGravityOfflineReload: true, exactOriginalScaleRetry: true};
    result.checks += beforeReload;
    check(!pageErrors.length, pageErrors.join("; "));
    if (output) await writeFile(join(output, "logger-evidence.json"), JSON.stringify(result, null, 2));
    console.log(JSON.stringify({logger: result}));
  } else if (finishedReviewOnly) {
    const waitNative = async (condition, message) => {
      const deadline = Date.now() + 20000;
      while (Date.now() < deadline) { if (condition()) return; await sleep(40); }
      throw new Error(message);
    };
    const point = async id => {
      await evaluate(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({block:"center"});true`);
      return evaluate(`(async()=>{const element=document.getElementById(${JSON.stringify(id)});let previous="",stable=0;
        for(let i=0;i<100&&stable<6;i++){await new Promise(r=>setTimeout(r,50));const b=element.getBoundingClientRect(),current=JSON.stringify([scrollX,scrollY,b.x,b.y,b.width,b.height]);stable=current===previous?stable+1:0;previous=current;}
        if(stable<6)throw new Error("Report action layout did not settle: "+element.id);
        const r=element.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
        if(document.elementFromPoint(x,y)?.closest("button,a")!==element)throw new Error("Report action is not the native hit target: "+element.id);
        return {x,y};})()`);
    };
    const suite = async name => evaluate(`(async()=>{const s=await import("/__tests__/finished-review.js");return s.runFinishedReviewCase(${JSON.stringify(name)});})()`);
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Finished-review app did not load");
    await shot("versioned-header");
    await click(await point("show-brew-days"));
    await suite("empty-library");
    await click(await point("show-current-brew"));
    let result = await suite("setup");
    for (const width of [1280, 390, 320]) {
      await viewport(width, 700);
      await evaluate('window.scrollTo(0,document.documentElement.scrollHeight);true');
      // On a monitor Past brews stays pinned. At 1000 px and narrower its row scrolls away to leave room for the
      // stage row and alarms: the stage row stays, and Past brews is at the top.
      if (width <= 1000) {
        check(await evaluate('(()=>{const r=document.getElementById("stage-actions").getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;})()'),
          `The pinned stage row disappears while scrolling at ${width}`);
        await evaluate('window.scrollTo(0,0);new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');
      }
      const target = await evaluate('(()=>{const e=document.getElementById("show-brew-days"),r=e.getBoundingClientRect();if(r.top<0||r.bottom>innerHeight)throw new Error("Past brews can\'t be reached");return {x:r.x+r.width/2,y:r.y+r.height/2};})()');
      await click(target);
      result = await suite("library-active");
      await shot(`saved-brew-days-${width}`);
      await click(await point("show-current-brew"));
      result = await suite("returned-active");
    }
    await viewport(1280, 900);
    await click(await point("close"));
    // Finish asks first, in BrewScribe's own dialog; nothing is saved at Final volume / transfer in this brew
    await waitFor('document.getElementById("finish-dialog").open && document.activeElement===document.getElementById("finish-record")',
      "Finish brew day… didn't ask first, with the cursor on Record them");
    await shot("finish-dialog-missing-1280");
    await click(await point("finish-confirm"));
    result = await suite("closed");
    const beforeReviewDownloads = downloads.length;
    await shot("review-finished-native-target");
    await click(await point("review-finished"));
    result = await suite("assert-report");
    check(downloads.length === beforeReviewDownloads &&
      !requests.some(url => url.includes("/summary/download")), "Review forced a download or a ZIP request");
    const htmlResponse = responses.find(response => response.url.includes("/summary/view"));
    check(htmlResponse?.mimeType === "text/html", "The report view did not return HTML");
    const header = (response, name) => Object.entries(response.headers).find(([key]) => key.toLowerCase() === name)?.[1] || "";
    check(header(htmlResponse, "cache-control").includes("no-store") &&
      header(htmlResponse, "content-security-policy").includes("frame-ancestors 'self'"),
      "The report view lost its scoped cache/framing policy");
    const collapsedHeight = await evaluate('document.getElementById("finished-report-frame").clientHeight');
    await evaluate('document.getElementById("finished-report-frame").contentDocument.querySelector("details").open=true;true');
    await waitFor(`document.getElementById("finished-report-frame").clientHeight>${collapsedHeight}`,
      "Expanded report details are clipped by the inline viewer");
    await evaluate('document.getElementById("finished-report-frame").contentDocument.querySelector("details").open=false;true');
    const layouts = [];
    for (const width of [1280, 768, 390, 320]) {
      await viewport(width, 1000);
      await evaluate('document.getElementById("finished-report-heading").scrollIntoView({block:"start"});true');
      await sleep(100);
      const layout = await evaluate('(()=>{const f=document.getElementById("finished-report-frame"),d=f.contentDocument;return {width:innerWidth,content:document.documentElement.scrollWidth,frameWidth:f.clientWidth,reportWidth:d.documentElement.scrollWidth,frameHeight:f.clientHeight,reportHeight:d.documentElement.scrollHeight,scripts:d.scripts.length};})()');
      check(layout.content <= width + 1 && layout.reportWidth <= layout.frameWidth + 1 &&
        layout.frameHeight >= layout.reportHeight - 2 && !layout.scripts, `Report overflow/clipping/scripts at ${width}`);
      layouts.push(layout); await shot(`inline-report-${width}`);
    }
    // Both optional downloads must remain meaningful, while the review itself requested none.
    await viewport(1280, 900);
    await evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
    await evaluate('(()=>{const f=document.getElementById("finished-report-frame"),a=[...f.contentDocument.querySelectorAll("a")].find(a=>a.href.includes("/summary/temperatures.csv"));a.scrollIntoView({block:"center"});return true;})()');
    await evaluate(`(async()=>{let previous="",stable=0;for(let i=0;i<100&&stable<6;i++){await new Promise(r=>setTimeout(r,50));const f=document.getElementById("finished-report-frame"),a=[...f.contentDocument.querySelectorAll("a")].find(a=>a.href.includes("/summary/temperatures.csv")),p=f.getBoundingClientRect(),b=a.getBoundingClientRect(),current=JSON.stringify([scrollY,p.x,p.y,p.height,b.x,b.y,b.width,b.height]);stable=current===previous?stable+1:0;previous=current;}if(stable<6)throw new Error("CSV link layout did not settle");return true;})()`);
    await shot("optional-temperature-download-target");
    const csvPoint = await evaluate('(()=>{const f=document.getElementById("finished-report-frame"),a=[...f.contentDocument.querySelectorAll("a")].find(a=>a.href.includes("/summary/temperatures.csv")),p=f.getBoundingClientRect(),r=a.getBoundingClientRect();return {x:p.x+f.clientLeft+r.x+r.width/2,y:p.y+f.clientTop+r.y+r.height/2};})()');
    check(await evaluate(`document.elementFromPoint(${csvPoint.x},${csvPoint.y})===document.getElementById("finished-report-frame")`),
      "The native CSV link moved outside the inline report hit target");
    check(await evaluate(`(()=>{const f=document.getElementById("finished-report-frame"),p=f.getBoundingClientRect();return f.contentDocument.elementFromPoint(${csvPoint.x}-p.x-f.clientLeft,${csvPoint.y}-p.y-f.clientTop)?.closest("a")?.href.includes("/summary/temperatures.csv");})()`),
      "The native CSV coordinates do not hit the actual CSV link inside the frame");
    await click(csvPoint);
    await waitNative(() => downloads.some(item => item.suggestedFilename.endsWith(".csv")), "Native CSV link did not download");
    const csv = downloads.find(item => item.suggestedFilename.endsWith(".csv"));
    await waitNative(() => downloadProgress.get(csv.guid)?.state === "completed", "CSV download did not finish");
    check(csv.suggestedFilename.includes(result.name) && csv.suggestedFilename.includes("2025-07-14") &&
      !csv.suggestedFilename.includes(result.firstId), "CSV filename is not based on the recorded brew/date");
    await click(await point("download"));
    await waitNative(() => downloads.some(item => item.suggestedFilename.endsWith(".zip")), "Optional ZIP did not download");
    const zip = downloads.find(item => item.suggestedFilename.endsWith(".zip"));
    await waitNative(() => downloadProgress.get(zip.guid)?.state === "completed", "ZIP download did not finish");
    check(zip.suggestedFilename.includes(result.name) && zip.suggestedFilename.includes("2025-07-14") &&
      !zip.suggestedFilename.includes(result.firstId), "ZIP filename is not based on the recorded brew/date");
    await evaluate('document.getElementById("log-tools").open=true;true');
    await click(await point("backup"));
    await waitNative(() => downloads.some(item => item.suggestedFilename.endsWith(".json")), "Optional local backup did not download");
    const backup = downloads.find(item => item.suggestedFilename.endsWith(".json"));
    await waitNative(() => downloadProgress.get(backup.guid)?.state === "completed", "Local backup did not finish");
    check(backup.suggestedFilename.includes(result.name) && backup.suggestedFilename.includes("2025-07-14") &&
      !backup.suggestedFilename.includes(result.firstId), "Local backup filename is still an opaque ID");
    const downloadedCsv = await readFile(join(output, "downloads", csv.suggestedFilename), "utf8");
    check(downloadedCsv.includes("1970-01-01 00:01:00") && !downloadedCsv.includes("999"), "CSV changed raw clock text or included a post-finish point");
    result = await suite("second-day");
    result = await suite("leave-out");
    result = await suite("open-second");
    result = await suite("open-first");
    result = await suite("clock-format");
    // A genuine failed iframe response must be explicit, not a forever spinner or a forced ZIP.
    await call("Fetch.enable", {patterns: [{urlPattern: `${origin}/api/days/${result.firstId}/summary/view*`, requestStage: "Request"}]});
    const pausedBefore = pausedRequests.length;
    await click(await point("refresh-report"));
    await waitNative(() => pausedRequests.length > pausedBefore, "Report refresh was not intercepted");
    await call("Fetch.fulfillRequest", {requestId: pausedRequests.at(-1).requestId, responseCode: 503,
      responseHeaders: [{name: "Content-Type", value: "text/html"}],
      body: Buffer.from("<!doctype html><p>Private simulated report failure</p>").toString("base64")});
    await waitFor('!document.getElementById("finished-report-error").hidden && document.getElementById("review-local").open',
      "Failed report did not explain the error and retain local entries");
    await call("Fetch.disable");
    await click(await point("refresh-report"));
    await waitFor(`!document.getElementById("finished-report-frame").hidden && document.getElementById("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId===${JSON.stringify(result.firstId)}`,
      "Report retry did not recover");
    await call("Fetch.enable", {patterns: [{urlPattern: `${origin}/api/days/${result.firstId}/summary/view*`, requestStage: "Request"}]});
    const wrongBefore = pausedRequests.length;
    await click(await point("refresh-report"));
    await waitNative(() => pausedRequests.length > wrongBefore, "Wrong-report fixture did not intercept");
    await call("Fetch.fulfillRequest", {requestId: pausedRequests.at(-1).requestId, responseCode: 200,
      responseHeaders: [{name: "Content-Type", value: "text/html"}],
      body: Buffer.from(`<!doctype html><main data-brewscribe-report="1" data-day-id="${result.secondId}">Wrong private fixture report</main>`).toString("base64")});
    await waitFor('document.getElementById("finished-report-frame").hidden && document.getElementById("finished-report-error").textContent.includes("different brew day")',
      "A wrong-day report was silently displayed");
    await call("Fetch.disable");
    await click(await point("refresh-report"));
    await waitFor(`!document.getElementById("finished-report-frame").hidden && document.getElementById("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId===${JSON.stringify(result.firstId)}`,
      "Wrong-day rejection did not recover to the selected report");
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("offline"));true');
    await waitFor('document.getElementById("status").textContent.includes("server: offline")', "Report fixture did not go offline");
    await click(await point("refresh-report"));
    check(await evaluate('!document.getElementById("finished-report-frame").hidden'), "Offline Refresh discarded an already loaded report");
    result = await suite("offline-second");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor(`!document.getElementById("finished-report-frame").hidden && document.getElementById("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId===${JSON.stringify(result.secondId)}`,
      "Offline historical review did not reconnect to the correct report");
    result = await suite("missing-recorded-time");
    result = await suite("brew-links");
    // A link, on arrival, to a finished brew this device hasn't seen: fetched from BrewScribe's server, then opened. The
    // brew is made while no BrewScribe page is open, so no update can bring it here before the link is followed.
    await call("Page.navigate", {url: "about:blank"});
    // An earlier case leaves a volume typed and not saved, so leaving asks first and the check answers it. The next
    // page waits until this one has gone: opened while the question is answered, the browser refuses it.
    await waitFor('location.href==="about:blank"', "The page didn't leave for a blank one");
    const unseen = randomUUID();
    for (const [path, body] of [["/api/days", {day_id: unseen, name: "Linked from Figures", started_at: "2024-03-04T18:00:00Z"}],
      [`/api/days/${unseen}/finish`, {}]]) {
      const response = await fetch(`${origin}${path}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
      check(response.ok, `The private fixture didn't take ${path} (${response.status})`);
    }
    await call("Page.navigate", {url: `${origin}/#brew=${unseen.toUpperCase()}`});
    await waitFor(`!location.hash && !document.getElementById("finished-report-frame").hidden && document.getElementById("finished-report-frame").contentDocument?.querySelector("main[data-brewscribe-report]")?.dataset.dayId===${JSON.stringify(unseen)} && document.getElementById("finished-report-frame").contentDocument.body.textContent.includes("Linked from Figures")`,
      "A link on arrival to a finished brew this device hadn't seen didn't open its report");
    await shot("figures-link-unseen-brew");
    const evidence = {...result, layouts, nativeReviewNoDownload: true, downloads,
      nativeCsvExactArchive: true, iframeRetry: true, crossLog: true, wrongDayRejected: true,
      expandingDetailsResize: true, offlineReconnect: true,
      unrecordedDraftRecovered: true, figuresLinks: true};
    check(!pageErrors.length, `Unexpected report-viewer exception: ${pageErrors.join("; ")}`);
    if (output) await writeFile(join(output, "finished-review-evidence.json"), JSON.stringify(evidence, null, 2));
    console.log(JSON.stringify({finishedReview: {passed: true, checks: result.checks,
      nativeReviewNoDownload: true, downloads: downloads.map(item => item.suggestedFilename), crossLog: true, offlineReconnect: true}}));
  } else if (hopsOnly) {
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Hop-plan app did not load");
    let result;
    for (const name of ["recipe-plan", "draft-and-whirlpool", "changed-plan"]) {
      result = await evaluate(`(async()=>{const suite=await import("/__tests__/hops.js");return suite.runHopCase(${JSON.stringify(name)});})()`);
      await evaluate('document.getElementById("hops-area").scrollIntoView({block:"start"});true');
      await shot(`recipe-hops-${name}`);
    }
    await viewport(390, 800);
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await waitFor('document.getElementById("status").textContent.includes("server: offline")', "Offline hop fixture did not settle");
    await evaluate('document.activeElement?.blur();new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
    const option = await evaluate('(()=>{const b=[...document.querySelectorAll("#recipe-hop-choices button")].find(b=>b.textContent.includes("Mandarina"));b.scrollIntoView({block:"center"});const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()');
    await shot("recipe-hop-native-choice");
    const settledOption = await evaluate('(()=>{const b=[...document.querySelectorAll("#recipe-hop-choices button")].find(b=>b.textContent.includes("Mandarina")),r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()');
    check(await evaluate(`document.elementFromPoint(${settledOption.x},${settledOption.y})?.closest("button")?.textContent.includes("Mandarina")`),
      "The native recipe choice is obscured");
    await click(settledOption);
    await waitFor(`(await ${stateExpression}).entries.some(e=>e.kind==="addition"&&e.pending&&e.data.name==="Mandarina"&&e.data.amount===2)`,
      "Native one-click recipe dose was not recorded offline without Save");
    const pending = (await evaluate(stateExpression)).entries.find(e => e.kind === "addition" && e.pending && e.data.name === "Mandarina");
    check(pending.data.recipe_link_id === result.linkId && pending.data.unit === "oz" &&
      pending.data.recipe_hop_key === "boil:Hop_2_text", "Offline actual hop lost its confirmed source, slot or unit");
    await waitFor('document.activeElement?.dataset.recipeKey==="boil:Hop_2_text" && document.activeElement.textContent.includes("Recorded:") && document.activeElement.getAttribute("aria-disabled")==="true"',
      "After a one-click record the cursor was lost instead of returning to its ✓ Recorded button");
    check(await evaluate('document.getElementById("hop-name").value==="" && document.getElementById("hop-amount").value==="" && !document.getElementById("other-hops").open'),
      "One-click recording required or populated manual fields");
    const other = await evaluate('(()=>{const s=document.querySelector("#other-hops > summary");s.scrollIntoView({block:"center"});const b=s.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
    await click(other);
    await waitFor('document.getElementById("other-hops").open && document.getElementById("hop-name").checkVisibility()',
      "Other did not expose manual hop entry");
    await evaluate('document.getElementById("hop-name").focus();true');
    await call("Input.insertText", {text: "Manual offline hop"});
    await evaluate('document.getElementById("hop-amount").focus();true');
    await call("Input.insertText", {text: "28 g"});
    await evaluate('document.getElementById("hop-amount").scrollIntoView({block:"start"});new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
    const otherSave = await evaluate('(()=>{const b=document.getElementById("save-hops").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
    check(await evaluate(`document.elementFromPoint(${otherSave.x},${otherSave.y})?.closest("button")===document.getElementById("save-hops")`),
      "Other's manual Save is obscured");
    await click(otherSave);
    await waitFor(`(await ${stateExpression}).entries.some(e=>e.pending&&e.data.name==="Manual offline hop"&&e.data.amount===28)`,
      "Other did not require and accept an explicit manual Save");
    const otherPending = (await evaluate(stateExpression)).entries.find(e => e.pending && e.data.name === "Manual offline hop");
    check(otherPending.data.unit === "g" && !otherPending.data.recipe_hop_key,
      "Manual Other was confused with a planned dose or lost its explicit grams");
    const before = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${before} && [...document.querySelectorAll("#recipe-hop-choices button")].some(b=>b.textContent.includes("Mandarina")&&b.getAttribute("aria-disabled")==="true"&&b.textContent.includes("Recorded:")) && !document.getElementById("recording-fields").disabled`,
      "Recipe-hop expectations did not reopen from the saved offline recipe");
    check(await evaluate('document.getElementById("hop-amount").value==="" && document.getElementById("hop-name").value===""'),
      "Offline reload turned a planned addition into an unsaved actual entry");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor(`!(await ${stateExpression}).commands.length && (await ${stateExpression}).entries.some(e=>e.entry_id===${JSON.stringify(pending.entry_id)}&&!e.pending)`,
      "Offline actual hop did not receive an exact reconnect receipt");
    const actual = (await evaluate(stateExpression)).entries.filter(e => e.entry_id === pending.entry_id);
    check(actual.length === 1 && isDeepStrictEqual(actual[0].data, pending.data), "Reconnect changed or duplicated the actual hop");
    const otherActual = (await evaluate(stateExpression)).entries.filter(e => e.entry_id === otherPending.entry_id);
    check(otherActual.length === 1 && !otherActual[0].pending && isDeepStrictEqual(otherActual[0].data, otherPending.data),
      "Reconnect changed or duplicated the manual Other dose");
    const evidence = {...result, nativeRecipeChoice: true, nativeOneClickWithoutSave: true, nativeOtherManualSave: true, offlineReload: true, exactReconnect: true,
      actualOfflineEntry: pending};
    if (output) await writeFile(join(output, "hop-evidence.json"), JSON.stringify(evidence, null, 2));
    console.log(JSON.stringify({recipeHops: {passed: true, checks: result.checks, offlineReload: true, exactReconnect: true}}));
  } else if (navigationOnly) {
    console.log(JSON.stringify({navigationPhase: "opening-private-fixture"}));
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Navigation app did not load");
    let result = await evaluate('(async()=>{const suite=await import("/__tests__/navigation.js");return suite.runNavigationCase("already-started");})()');
    console.log(JSON.stringify({navigationPhase: "started-recipe-navigation-accepted"}));
    await evaluate('document.getElementById("previous-stage").scrollIntoView({block:"center"});true');
    await shot("started-recipe-navigation");
    const previous = await evaluate('(()=>{const b=document.getElementById("previous-stage").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
    await click(previous);
    result = await evaluate('(async()=>{const suite=await import("/__tests__/navigation.js");return suite.runNavigationCase("backfill-and-poll");})()');
    console.log(JSON.stringify({navigationPhase: "earlier-capture-and-real-poll-accepted"}));
    await shot("earlier-strike-after-live-progress");
    result = await evaluate('(async()=>{const suite=await import("/__tests__/navigation.js");return suite.runNavigationCase("boundaries-and-copy");})()');
    console.log(JSON.stringify({navigationPhase: "arrow-boundaries-and-copy-accepted"}));
    const navigationChecks = result.checks;
    result = await evaluate('(async()=>{const suite=await import("/__tests__/navigation.js");return suite.runNavigationCase("clutter-preview");})()');
    const previews = [];
    for (const [width, height] of [[1280, 900], [390, 1000], [320, 1000]]) {
      await viewport(width, height);
      await evaluate('document.getElementById("composer").scrollIntoView({block:"start"});true');
      const visible = await evaluate('({width:innerWidth,content:document.documentElement.scrollWidth,contextSelector:!!document.getElementById("context"),recipeHistoryVisible:document.getElementById("recipe-work").checkVisibility()})');
      check(visible.content <= width + 1 && !visible.contextSelector && !visible.recipeHistoryVisible,
        "The simplified preview overflows or exposes the rejected controls");
      previews.push(visible);
      await shot(`simplified-boil-${width}`);
    }
    console.log(JSON.stringify({navigationPhase: "simplified-preview-captured"}));
    await evaluate('(async()=>{const stages=await import("/__tests__/stages.js");await stages.chooseWorksheet("strike_water");return true;})()');
    const beforeReload = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${beforeReload} && document.getElementById("composer")?.dataset.context==="manual:strike_water" && document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")`,
      "Reload returned the manually chosen earlier worksheet to the live recipe");
    check(await evaluate('document.getElementById("volume").value==="" && document.getElementById("vessel").value==="nav-hlt"'),
      "Reload invented a saved reading or moved the earlier vessel");
    // Figures links followed as the hash changes in the open tab, then on arrival, as a new tab opens them.
    const links = await evaluate('(async()=>{const suite=await import("/__tests__/navigation.js");return suite.runNavigationCase("brew-links");})()');
    console.log(JSON.stringify({navigationPhase: "figures-links-followed-in-the-open-tab"}));
    const arrive = async (hash, shown, message) => {
      await call("Page.navigate", {url: "about:blank"});
      await call("Page.navigate", {url: `${origin}/${hash}`});
      await waitFor(`location.origin===${JSON.stringify(origin)} && !location.hash && document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.") && (${shown})`, message);
    };
    const pastShown = '!document.getElementById("log-history").hidden && document.getElementById("brew-workspace").hidden';
    await arrive("#past", `${pastShown} && !document.getElementById("brews-link-status").textContent`, "#past on arrival didn't open Past brews");
    await arrive(`#brew=${links.dayId.toUpperCase()}`, 'document.getElementById("log-history").hidden && !document.getElementById("brew-workspace").hidden && document.getElementById("composer").dataset.context==="manual:strike_water"',
      "A link to the open brew on arrival didn't open Current brew at its stage");
    for (const hash of ["#brew=12345", `#brew=${randomUUID()}`]) {
      await arrive(hash, `${pastShown} && document.getElementById("brews-link-status").checkVisibility() && document.getElementById("brews-link-status").textContent==="BrewScribe has no brew for that link."`,
        `${hash} on arrival didn't open Past brews saying BrewScribe has no brew for it`);
    }
    await shot("figures-link-to-no-brew");
    const evidence = {...result, checks: navigationChecks + result.checks + links.checks, previews,
      nativePrevious: true, actualPollPreservedEarlierDraft: true, earlierStageReload: true, figuresLinks: true};
    if (output) await writeFile(join(output, "navigation-evidence.json"), JSON.stringify(evidence, null, 2));
    console.log(JSON.stringify({navigation: evidence}));
  } else if (additionsOnly) {
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Additions app did not load");
    let result = await evaluate('(async()=>{const suite=await import("/__tests__/additions.js");return suite.runAdditionsCase("phase-and-favorites");})()');
    result = await evaluate('(async()=>{const suite=await import("/__tests__/additions.js");return suite.runAdditionsCase("water-and-mixed-units");})()');
    const views = [];
    for (const width of [1280, 768, 390, 320]) {
      await viewport(width, 700);
      // The stage as BrewScribe opens it (showOpenStage: its heading just under the pinned top), not as a generic scroll.
      const placement = await evaluate(`(async()=>{const $=id=>document.getElementById(id);document.querySelector(".brew-step.current .brew-step-button").click();await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));const button=[...$("water-presets").querySelectorAll("button")].find(b=>b.textContent==="Campden tablet"),b=button.getBoundingClientRect(),g=$("stage-guidance").getBoundingClientRect(),t=$("stage-title").getBoundingClientRect();return {width:innerWidth,content:document.documentElement.scrollWidth,title:{top:t.top},button:{top:b.top,bottom:b.bottom,width:b.width,height:b.height},guidance:{top:g.top,bottom:g.bottom}};})()`);
      check(placement.content <= width + 1 && placement.button.top >= 0 && placement.button.bottom <= 700 &&
        placement.guidance.top >= 0 && placement.guidance.bottom <= 700 &&
        placement.button.width >= 44 && placement.button.height >= 44,
        `Campden and strike-water description do not share the primary viewport at ${width}: ${JSON.stringify(placement)}`);
      views.push(placement); await shot(`strike-water-primary-${width}`);
    }
    await viewport(1280, 900);
    await evaluate('(async()=>{const s=await import("/__tests__/stages.js");await s.chooseWorksheet("mash_start");return true;})()');
    await waitFor('document.getElementById("composer").dataset.context==="manual:mash_start"', "Mash phase did not select");
    const mash = await evaluate('(async()=>{document.getElementById("phase-recording").scrollIntoView({block:"start"});await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));const p=document.getElementById("ph").getBoundingClientRect(),a=document.getElementById("amount").getBoundingClientRect();return {ph:{top:p.top,bottom:p.bottom},amount:{top:a.top,bottom:a.bottom}};})()');
    check(mash.ph.top >= 0 && mash.ph.bottom <= 900 && mash.amount.top >= 0 && mash.amount.bottom <= 900,
      "Mash pH and acid quantity are not visible in the same desktop phase viewport: " + JSON.stringify(mash));
    await shot("mash-ph-and-addition");
    await evaluate('(async()=>{const s=await import("/__tests__/stages.js");await s.chooseWorksheet("strike_water");return true;})()');
    await waitFor('document.getElementById("composer").dataset.context==="manual:strike_water"', "Strike phase did not return");
    await viewport(390, 700);
    const campden = await evaluate('(()=>{const b=[...document.getElementById("water-presets").querySelectorAll("button")].find(b=>b.textContent==="Campden tablet");b.scrollIntoView({block:"center"});const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()');
    await shot("campden-native-selection");
    await click(campden);
    await waitFor('document.activeElement===document.getElementById("amount") && document.getElementById("addition-name").value==="Campden tablet"', "Visible Campden shortcut did not focus its actual quantity");
    check(await evaluate('document.getElementById("amount").value===""'), "Campden shortcut invented a dose");
    await call("Input.insertText", {text: "1/2 tablet"});
    await evaluate('document.getElementById("amount").scrollIntoView({block:"start"});true');
    await shot("campden-native-quantity");
    const save = await evaluate('(()=>{const b=document.getElementById("save-addition").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
    check(await evaluate(`document.elementFromPoint(${save.x},${save.y})===document.getElementById("save-addition") && getComputedStyle(document.getElementById("reading-actions")).position==="static"`),
      "Campden's actual Save is obscured or competes with a pinned Save readings");
    await click(save);
    await waitFor(`(await ${stateExpression}).entries.some(e=>e.kind==="addition"&&e.data.name==="Campden tablet"&&!e.pending) && !(await ${stateExpression}).commands.length`,
      "Native Campden Save did not receive an exact receipt");
    await shot("campden-native-saved");
    result = await evaluate('(async()=>{const suite=await import("/__tests__/additions.js");return suite.runAdditionsCase("next-day");})()');
    const beforeReloadResult = result;
    const ready = await evaluate('navigator.serviceWorker.ready.then(()=>true)');
    check(ready, "New shell did not cache");
    const beforeReload = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${beforeReload} && document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.") && [...document.querySelectorAll("#water-presets button")].some(b=>b.textContent==="Phosphoric acid")`,
      "Next-day ingredient default did not survive a real document reload");
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    const beforeOffline = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${beforeOffline} && [...document.querySelectorAll("#water-presets button")].some(b=>b.textContent==="Phosphoric acid") && !document.getElementById("recording-fields").disabled`,
      "Remembered ingredient default did not reopen offline");
    check(await evaluate('document.getElementById("amount").value==="" && document.getElementById("addition-name").value===""'),
      "Offline reopening invented an actual addition");
    await shot("remembered-phosphoric-offline");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor('document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")', "Additions fixture did not reconnect");
    result = await evaluate('(async()=>{const suite=await import("/__tests__/additions.js");return suite.runAdditionsCase("reset");})()');
    const evidence = {...result, checks: beforeReloadResult.checks + result.checks,
      firstDay: beforeReloadResult.firstDay, passed: true, strikeViews: views, mashViewport: mash,
      nextDay: true, realReload: true, offlineReload: true, nativeCampdenReceipt: true};
    if (output) await writeFile(join(output, "additions-evidence.json"), JSON.stringify(evidence, null, 2));
    console.log(JSON.stringify({phaseAdditions: evidence}));
  } else if (recipeOnly) {
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Recipe app did not load");
    let matrix;
    // Sparge water's form in each state, on a laptop and a phone: nothing runs off the side, the labels, units and
    // buttons keep to one line, the boxes are at least 44 px tall, and the two levels stand side by side only where the
    // group has 340 px for them.
    const spargeLayouts = async () => {
      const lines = {empty: "", "before-only": "Save now and BrewScribe keeps this level until the sparge ends. Then add the level after the sparge here or in Brew Day.",
        both: "Sparge water 5.4 US gal: 10.0 before the sparge less 4.6 after.", error: "", typed: ""};
      const levels = {empty: ["", ""], "before-only": ["10.0", ""], both: ["10.0", "4.6"], error: ["10.0", "10.5"], typed: ["", ""]};
      const views = [];
      for (const [width, height] of [[1366, 768], [390, 844]]) {
        await viewport(width, height);
        for (const [name, [before, after]] of Object.entries(levels)) {
          const view = await evaluate(`(async()=>{const $=id=>document.getElementById(id),shown=id=>$(id).checkVisibility();
            const set=(id,value)=>{$(id).value=value;for(const type of ["input","change"])$(id).dispatchEvent(new Event(type,{bubbles:true}));};
            const typed=${name === "typed"};
            if(typed!==shown("volume-cell"))$(typed?"sparge-type-volume":"sparge-use-levels").click();
            if(!typed){set("level-before",${JSON.stringify(before)});set("level-after",${JSON.stringify(after)});}
            $("volume-group").scrollIntoView({block:"center"});
            await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
            const box=id=>$(id).getBoundingClientRect(),group=$("volume-group"),style=getComputedStyle(group),outer=group.getBoundingClientRect();
            const oneLine=node=>{const s=getComputedStyle(node),line=parseFloat(s.lineHeight)||parseFloat(s.fontSize)*1.3;return node.getBoundingClientRect().height<line*1.6;};
            const visible=selector=>[...group.querySelectorAll(selector)].filter(node=>node.checkVisibility());
            return {width:innerWidth,content:document.documentElement.scrollWidth,
              room:group.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight),
              levels:shown("sparge-levels"),typed:shown("volume-cell"),
              sideBySide:shown("level-before")&&Math.abs(box("level-before").top-box("level-after").top)<1,
              heights:["level-before","level-after","volume"].filter(shown).map(id=>Math.round(box(id).height)),
              oneLine:[...visible(".level-when,.box-unit,#volume-legend,#sparge-level-legend,#volume-number-unit")].every(oneLine),
              buttons:visible(".sparge-mode").map(button=>Math.round(button.getBoundingClientRect().height)),
              buttonLines:visible(".sparge-mode").every(button=>{const s=getComputedStyle(button),line=parseFloat(s.lineHeight)||parseFloat(s.fontSize)*1.3;return button.getBoundingClientRect().height<=Math.max(44,line*1.6+parseFloat(s.paddingTop)+parseFloat(s.paddingBottom))+1;}),
              inside:visible("input,button,label,legend,p,span").filter(node=>!node.closest(".sr-only")).every(node=>{const r=node.getBoundingClientRect();return r.width===0||(r.left>=outer.left-1&&r.right<=outer.right+1);}),
              line:shown("sparge-line")?$("sparge-line").textContent:"",error:shown("level-after-error")?$("level-after-error").textContent:""};})()`);
          check(view.content <= view.width + 1 && view.inside, `Sparge water (${name}) runs off the side at ${width}: ${JSON.stringify(view)}`);
          check(view.heights.length && view.heights.every(h => h >= 44) && view.buttons.every(h => h >= 44),
            `A box or button in Sparge water (${name}) is under 44 px at ${width}: ${JSON.stringify(view)}`);
          check(view.oneLine && view.buttonLines, `A label, unit or button in Sparge water (${name}) wraps at ${width}: ${JSON.stringify(view)}`);
          check(view.levels === (name !== "typed") && view.typed === (name === "typed") &&
            (!view.levels || view.sideBySide === view.room >= 340), `Sparge water (${name}) is laid out wrongly at ${width}: ${JSON.stringify(view)}`);
          check(view.line === lines[name] && (name === "error") === !!view.error, `Sparge water (${name}) says the wrong thing at ${width}: ${JSON.stringify(view)}`);
          views.push({name, ...view});
          await shot(`recipe-sparge-${name}-${width}`);
        }
      }
      await evaluate('(()=>{const $=id=>document.getElementById(id);if($("volume-cell").checkVisibility())$("sparge-use-levels").click();$("clear-readings").click();return true;})()');
      await viewport(1280, 900);
      return views;
    };
    let spargeViews;
    for (const name of ["initial-and-progress", "manual-and-change", "auto-sparge", "reminder-stage-until-next-step", "sparge-held", "loaded-after-start", "brew-again", "brew-again-answered", "prepare-offline"]) {
      matrix = await evaluate(`(async()=>{const suite=await import("/__tests__/recipe.js");return suite.runRecipeCase(${JSON.stringify(name)});})()`);
      await shot(`recipe-${name}`);
      if (name === "sparge-held") spargeViews = await spargeLayouts();
    }
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('document.getElementById("start-form").requestSubmit();true');
    await waitFor(`(await ${stateExpression}).commands.some(c=>c.kind==="recipe-link") && document.getElementById("vessel").value==="recipe-hlt"`,
      "Offline Start did not atomically queue its confirmation");
    const pendingStart = await evaluate(stateExpression);
    const pendingLink = pendingStart.recipeLinks[pendingStart.selected];
    check(pendingStart.commands.map(c => c.kind).join() === "start,recipe-link" && pendingLink.pending,
      "Offline recipe confirmation was not queued immediately after Start");
    const native = [];
    await evaluate(`(()=>{window.brewscribeNativeEvents=[];for(const type of ["pointerdown","pointerup","pointercancel","click","touchstart","touchend","submit"])document.addEventListener(type,e=>window.brewscribeNativeEvents.push({type,target:e.target.id,tag:e.target.tagName,x:e.clientX,y:e.clientY,volume:document.getElementById("volume").value}),{capture:true,passive:true});return true;})()`);
    for (const [width, method] of [[1280, "mouse"], [390, "touch"], [320, "keyboard"]]) {
      await viewport(width, 700);
      await evaluate('document.getElementById("clear-readings").click();document.getElementById("volume-range").scrollIntoView({block:"center"});true');
      const before = await evaluate(stateExpression);
      const point = await evaluate('(()=>{const b=document.getElementById("volume-range").getBoundingClientRect();return {x:b.x+b.width*.7,y:b.y+b.height/2};})()');
      if (method === "keyboard") {
        await evaluate('document.getElementById("volume-range").focus();true');
        await call("Input.dispatchKeyEvent", {type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
        await call("Input.dispatchKeyEvent", {type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
      } else {
        if (method === "touch") {
          await evaluate(`(()=>{window.brewscribeNativeTouch=[];for(const type of ["pointerdown","pointerup","pointercancel","input","touchstart","touchmove","touchend"])document.getElementById("volume-range").addEventListener(type,e=>window.brewscribeNativeTouch.push({type,x:e.clientX,y:e.clientY,value:e.target.value,reading:document.getElementById("volume").value}),{passive:true});return true;})()`);
          await call("Emulation.setTouchEmulationEnabled", {enabled: true});
          await call("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x: point.x, y: point.y}]});
          await call("Input.dispatchTouchEvent", {type: "touchMove", touchPoints: [{x: point.x, y: point.y - 100}]});
          await call("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
          await sleep(100);
          check(await evaluate('document.getElementById("volume").value===""'), "Vertical scrolling entered a reading");
          await evaluate('(async()=>{let previous=scrollY,stable=0;for(let i=0;i<100&&stable<6;i++){await new Promise(r=>setTimeout(r,50));stable=scrollY===previous?stable+1:0;previous=scrollY;}if(stable<6)throw new Error("Private touch scroll did not settle");return true;})()');
          await evaluate('document.getElementById("volume-range").scrollIntoView({block:"center"});true');
          await evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
          const touch = await evaluate('(()=>{const r=document.getElementById("volume-range"),b=r.getBoundingClientRect(),fraction=(Number(r.value)-Number(r.min))/(Number(r.max)-Number(r.min));return {x:b.x+8+(b.width-16)*fraction,y:b.y+b.height/2,end:b.right-12};})()');
          await call("Input.dispatchTouchEvent", {type: "touchStart", touchPoints: [{x: touch.x, y: touch.y}]});
          await call("Input.dispatchTouchEvent", {type: "touchMove", touchPoints: [{x: touch.x + 20, y: touch.y}]});
          await call("Input.dispatchTouchEvent", {type: "touchMove", touchPoints: [{x: Math.min(touch.x + 70, touch.end), y: touch.y}]});
          await call("Input.dispatchTouchEvent", {type: "touchEnd", touchPoints: []});
        } else await click(point);
      }
      const value = await evaluate('document.getElementById("volume").value');
      check(value !== "" && Number.isFinite(Number(value)), `Direct ${method} adjustment needed typed input`);
      check((await evaluate(stateExpression)).commands.length === before.commands.length, "A slider interaction autosaved");
      await evaluate('document.getElementById("save").scrollIntoView({block:"center"});true');
      await evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
      await shot(`recipe-before-save-${method}-${width}`);
      const save = await evaluate('(()=>{const b=document.getElementById("save").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
      check(await evaluate(`document.elementFromPoint(${save.x},${save.y})?.closest("button")===document.getElementById("save")`), "Native Save hit target is obscured");
      if (method === "touch") {
        await evaluate('document.getElementById("volume-range").focus();true');
        await call("Input.dispatchKeyEvent", {type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r", unmodifiedText: "\r"});
        await call("Input.dispatchKeyEvent", {type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13});
      } else await click(save);
      await waitFor(`document.getElementById("volume").value==="" && (await ${stateExpression}).entries.some(e=>e.kind==="volume"&&e.pending&&e.data.value===${Number(value)})`,
        "Direct adjustment could not be saved offline");
      const after = await evaluate(stateExpression);
      if (method === "touch") await call("Emulation.setTouchEmulationEnabled", {enabled: false});
      const fresh = after.entries.filter(e => e.kind === "volume" && !before.entries.some(old => old.entry_id === e.entry_id));
      check(fresh.length === 1 && fresh[0].data.recipe_link_id === pendingLink.entry_id &&
        fresh[0].data.vessel_id === "recipe-hlt" && fresh[0].data.measurement_stage === "strike_water",
        "Offline reading lost its pending confirmed recipe, stage or vessel");
      native.push({width, method, saveMethod: method === "touch" ? "keyboard Enter after native touch drag" : "native mouse", entry: fresh[0]});
      await shot(`recipe-direct-${method}-${width}`);
    }
    const beforeReload = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${beforeReload} && document.getElementById("vessel")?.value==="recipe-hlt" && !document.getElementById("recording-fields").disabled`,
      "Offline reload lost the confirmed recipe worksheet");
    const retained = await evaluate(stateExpression);
    check(retained.recipeLinks[retained.selected].entry_id === pendingLink.entry_id &&
      retained.commands.map(command => command.kind).join() === "start,recipe-link,entries,entries,entries",
      "Offline reload changed stable IDs or confirmation-before-readings ordering");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor(`!(await ${stateExpression}).commands.length && document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")`,
      "Offline recipe confirmation and readings did not reconnect exactly");
    const acknowledged = await evaluate(stateExpression);
    check(!acknowledged.recipeLinks[acknowledged.selected].pending, "Recipe link never received a durable server acknowledgement");
    for (const item of native) {
      const actual = acknowledged.entries.filter(e => e.entry_id === item.entry.entry_id);
      check(actual.length === 1 && !actual[0].pending && isDeepStrictEqual(actual[0].data, item.entry.data),
        "Recipe reconnect changed or duplicated an actual reading");
    }
    const layouts = [];
    for (const width of [1280, 768, 390, 320]) {
      await viewport(width, 900);
      const layout = await evaluate('({width:innerWidth,content:document.documentElement.scrollWidth})');
      check(layout.content <= width + 1, `Recipe controls overflow at ${width}`);
      layouts.push(layout); await shot(`recipe-final-${width}`);
    }
    const evidence = {...matrix, passed: true, native, layouts, spargeViews, offlineReload: true, exactReconnect: true};
    if (output) await writeFile(join(output, "recipe-evidence.json"), JSON.stringify(evidence, null, 2));
    console.log(JSON.stringify({recipeFollowing: {passed: true, checks: matrix.checks, native: native.map(item => item.method), offlineReload: true, exactReconnect: true, layouts}}));
  } else if (kettleOnly) {
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "Kettle app did not load");
    let matrix;
    const finishSizes = [];
    for (const name of ["recipe-free", "recipe-and-overrides", "duplicates", "renames", "finish-dialog", "roles-and-stale"]) {
      matrix = await evaluate(`(async()=>{const suite=await import("/__tests__/kettle.js");return suite.runKettleCase(${JSON.stringify(name)});})()`);
      if (name === "finish-dialog") {
        /* Finish brew day… at its longest, the OG and a note typed but nothing saved, on monitors and on phones, upright
           and sideways. It opens afresh at each size, because where the cursor starts depends on whether the whole
           dialog fits the screen: where it fits, the cursor starts on the blue button; where it's taller, the dialog
           opens at its heading, with the cursor there. On a phone the blue and slate buttons are full width, with Cancel
           centred under them. */
        const reopenFinish = async (width, height) => {
          await evaluate('document.getElementById("finish-cancel").click();true');
          await waitFor('!document.getElementById("finish-dialog").open', "Cancel didn't close Finish brew day…");
          // A phone's scrollbars take no width
          if (Math.min(width, height) <= 540) {
            await call("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 2, mobile: true});
            await evaluate("document.fonts.ready.then(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))");
          } else await viewport(width, height);
          await evaluate('document.getElementById("close").click();true');
          return evaluate(`(()=>{const d=document.getElementById("finish-dialog"),rect=n=>{const b=n.getBoundingClientRect();return {left:b.left,top:b.top,right:b.right,bottom:b.bottom,width:b.width};};
            return {open:d.open,fits:d.scrollHeight<=d.clientHeight,content:d.scrollHeight,room:d.clientHeight,scrollTop:d.scrollTop,
              focus:document.activeElement?.id||"",box:rect(d),title:rect(document.getElementById("finish-title")),
              sideways:document.documentElement.scrollWidth>innerWidth+1,form:rect(d.querySelector("form")),
              record:rect(document.getElementById("finish-record")),confirm:rect(document.getElementById("finish-confirm")),cancel:rect(document.getElementById("finish-cancel"))};})()`);
        };
        const inside = (item, box) => item.top >= box.top && item.bottom <= box.bottom;
        for (const [width, height, fits] of [[1290, 900, true], [800, 900, true], [390, 844, true], [390, 664, false], [360, 640, false], [844, 390, false]]) {
          const view = await reopenFinish(width, height);
          check(view.open && view.fits === fits && view.box.top >= 0 && view.box.bottom <= height && !view.sideways,
            `Finish brew day… at ${width} × ${height} isn't in view, or ${fits ? "doesn't fit" : "fits"}: ${JSON.stringify(view)}`);
          if (fits) {
            // Everything in it, Cancel too, is in view without scrolling, and the cursor starts on the blue button
            check(view.focus === "finish-record" && inside(view.confirm, view.box) && inside(view.cancel, view.box),
              `Finish brew day… at ${width} × ${height} doesn't start on Record them, or a button is out of view: ${JSON.stringify(view)}`);
          } else {
            // It opens at its heading, with the cursor there, so what's missing is read first
            check(view.focus === "finish-title" && view.scrollTop === 0 && inside(view.title, view.box),
              `Finish brew day… at ${width} × ${height} doesn't open at its heading with the cursor there: ${JSON.stringify(view)}`);
          }
          if (width <= 540) {
            const full = box => Math.abs(box.width - view.form.width) < 1, middle = box => (box.left + box.right) / 2;
            check(full(view.record) && full(view.confirm) && !full(view.cancel) && view.cancel.top >= view.confirm.bottom &&
              Math.abs(middle(view.cancel) - middle(view.form)) < 1,
              `On a phone Finish brew day…'s buttons aren't full width with Cancel centred under them: ${JSON.stringify(view)}`);
          }
          await shot(`finish-dialog-${width}x${height}`);
          if (!fits) {
            // From the heading, Tab moves the cursor to Record them and brings it into view
            for (const type of ["keyDown", "keyUp"]) await call("Input.dispatchKeyEvent", {type, key: "Tab", code: "Tab", windowsVirtualKeyCode: 9});
            const tabbed = await evaluate(`(()=>{const box=document.getElementById("finish-dialog").getBoundingClientRect(),record=document.getElementById("finish-record").getBoundingClientRect();
              return {focus:document.activeElement?.id||"",box:{top:box.top,bottom:box.bottom},record:{top:record.top,bottom:record.bottom}};})()`);
            check(tabbed.focus === "finish-record" && inside(tabbed.record, tabbed.box),
              `Finish brew day… at ${width} × ${height}: Tab from the heading doesn't bring the cursor to Record them: ${JSON.stringify(tabbed)}`);
            // Scrolled to its end, Cancel is in view
            const end = await evaluate(`(()=>{const d=document.getElementById("finish-dialog");d.scrollTop=d.scrollHeight;
              const box=d.getBoundingClientRect(),cancel=document.getElementById("finish-cancel").getBoundingClientRect();
              return {box:{top:box.top,bottom:box.bottom},cancel:{top:cancel.top,bottom:cancel.bottom}};})()`);
            check(inside(end.cancel, end.box), `Finish brew day… at ${width} × ${height} doesn't scroll to Cancel: ${JSON.stringify(end)}`);
            await shot(`finish-dialog-${width}x${height}-end`);
          }
          finishSizes.push({width, height, fits: view.fits, content: view.content, room: view.room, focus: view.focus});
        }
        // Opened again where it fits, the cursor still starts on the blue button
        const again = await reopenFinish(1280, 900);
        check(again.open && again.fits && again.focus === "finish-record",
          `Finish brew day… opened again at 1280 × 900 doesn't start on Record them: ${JSON.stringify(again)}`);
        matrix = await evaluate(`(async()=>{const suite=await import("/__tests__/kettle.js");return suite.runKettleCase("finish-dialog-record");})()`);
      }
      await evaluate('document.getElementById("volume-group").scrollIntoView({block:"center"});true');
      await shot(`kettle-${name}`);
    }
    check(matrix.passed && matrix.stageMatrix.length === 10 && matrix.roleMatrix.length === 10, "Incomplete real-browser role matrix");
    // Native incomplete number input must pin the target, even though .value is empty.
    await evaluate('document.getElementById("volume").focus();true');
    await call("Input.insertText", {text: "1e"});
    check(await evaluate('document.getElementById("volume").validity.badInput'), "Native incomplete numeric fixture was not actually badInput");
    await evaluate(`(async()=>{const s=await import("/storage.js"),db=await s.openDatabase("brewscribe:/");try{await s.saveEquipmentRoles(db,{hlt:"role-hlt",mash:"role-mash",boil:"role-hlt"});}finally{db.close();}window.dispatchEvent(new Event("online"));return true;})()`);
    await waitFor(`(await ${stateExpression}).equipmentRoles.boil==="role-hlt" && document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")`, "Role update did not refresh during native incomplete input");
    check(await evaluate('document.getElementById("volume").validity.badInput && document.getElementById("vessel").value==="role-bk"'), "Role refresh moved an unfinished native number");
    await shot("kettle-native-incomplete-draft");
    await evaluate(`(async()=>{document.getElementById("clear-readings").click();const s=await import("/storage.js"),db=await s.openDatabase("brewscribe:/");try{await s.saveEquipmentRoles(db,{hlt:"role-hlt",mash:"role-mash",boil:"role-bk"});}finally{db.close();}window.dispatchEvent(new Event("online"));return true;})()`);
    await waitFor('document.getElementById("vessel").value==="role-bk" && !document.getElementById("volume").validity.badInput', "Clearing incomplete input did not restore fresh role default");
    const beforeReload = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${beforeReload} && document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.") && document.getElementById("vessel").value==="role-bk"`, "Role/context reload failed");
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    const beforeOffline = await evaluate("performance.timeOrigin");
    await call("Page.reload", {ignoreCache: false});
    await waitFor(`performance.timeOrigin!==${beforeOffline} && document.getElementById("vessel")?.value==="role-bk" && !document.getElementById("recording-fields").disabled`, "Offline cached roles/shell did not reopen");
    check(await evaluate('document.getElementById("vessel-status").textContent.includes("saved") && document.getElementById("vessel-status").textContent.includes("last saved") && document.getElementById("error").hidden'),
      "Offline roles lacked honest cached explanation");
    const key = async (name, code) => {
      await call("Input.dispatchKeyEvent", {type: "keyDown", key: name, code: name, windowsVirtualKeyCode: code});
      await call("Input.dispatchKeyEvent", {type: "keyUp", key: name, code: name, windowsVirtualKeyCode: code});
    };
    // An actual keyboard choice overrides the role; transfer still names the measured vessel. The list opens with Change
    // beside Total volume, from the keyboard as from a click.
    await chooseByArrows("transfer");
    await waitFor('document.getElementById("composer").dataset.context==="manual:transfer" && document.getElementById("vessel").value==="role-bk"', "Offline transfer lost its source default");
    check(await evaluate('document.getElementById("vessel-field").hidden && !document.getElementById("transfer-vessel-help").hidden'),
      "Transfer opened the vessel list unasked or hid that its suggested vessel is the source");
    await evaluate('document.getElementById("change-vessel").focus();true');
    await call("Input.dispatchKeyEvent", {type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r", unmodifiedText: "\r"});
    await call("Input.dispatchKeyEvent", {type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13});
    await waitFor('document.activeElement===document.getElementById("vessel") && !document.getElementById("vessel-field").hidden', "Change didn't open the vessel list from the keyboard");
    await key("Home", 36); await key("ArrowDown", 40); await key("ArrowDown", 40);
    await waitFor(`document.getElementById("vessel").value==="role-mash" && (await ${stateExpression}).vesselChoices[JSON.stringify([${JSON.stringify(matrix.offlineExpected.dayId)},"stage:transfer"])]==="role-mash"`,
      "Native keyboard selector override did not persist");
    const offlineReload = await evaluate("performance.timeOrigin");
    await call("Page.reload", {ignoreCache: false});
    await waitFor(`performance.timeOrigin!==${offlineReload} && document.getElementById("vessel")?.value==="role-mash"`, "Explicit offline override did not survive reopening");
    const native = [];
    for (const [index, [width, method]] of [[1280, "mouse"], [768, "touch"], [390, "touch"], [320, "keyboard"]].entries()) {
      await viewport(width, width === 1280 ? 900 : 650);
      check(await evaluate('document.documentElement.scrollWidth<=innerWidth+1'), `Kettle setup overflows at ${width}`);
      await evaluate('document.getElementById("volume-vessel").scrollIntoView({block:"center"});true');
      await shot(`kettle-target-${width}`);
      const before = await evaluate(stateExpression);
      await evaluate('document.getElementById("volume").scrollIntoView({block:"center"});true');
      const point = await evaluate('(()=>{const b=document.getElementById("volume").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
      await click(point, method === "touch");
      await call("Input.insertText", {text: String(11.125 + index)});
      if (method === "keyboard") {
        await call("Input.dispatchKeyEvent", {type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r", unmodifiedText: "\r"});
        await call("Input.dispatchKeyEvent", {type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13});
      } else {
        await evaluate('document.getElementById("save").scrollIntoView({block:"center"});true');
        const save = await evaluate('(()=>{const b=document.getElementById("save").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()');
        await click(save, method === "touch");
      }
      await waitFor(`document.getElementById("volume").value==="" && (await ${stateExpression}).entries.some(e=>e.kind==="volume" && e.pending && e.data.value===${11.125 + index})`, "Native offline Save failed");
      const after = await evaluate(stateExpression);
      const fresh = after.entries.filter(entry => !before.entries.some(old => old.entry_id === entry.entry_id) && entry.kind === "volume");
      check(fresh.length === 1 && fresh[0].data.vessel_id === "role-mash" && fresh[0].data.measurement_stage === "transfer", "Native Save ignored the explicit measured receiver");
      const receipt = await evaluate('(()=>{const n=document.getElementById("save-status-brief");n.scrollIntoView({block:"center"});const b=n.getBoundingClientRect();return {text:n.textContent,top:b.top,bottom:b.bottom,font:parseFloat(getComputedStyle(n).fontSize),height:innerHeight};})()');
      check(receipt.text.includes("Copper B") && receipt.text.includes("on this device") && receipt.text.includes("sends when connected") && receipt.top >= 0 && receipt.bottom <= receipt.height && receipt.font >= 12,
        "Offline receipt is missing, misleading or unreadable");
      await shot(`kettle-receipt-${width}`);
      native.push({width, method, entry: fresh[0], receipt});
    }
    if (output) await writeFile(join(output, "kettle-native-progress.json"), JSON.stringify(native, null, 2));
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor(`!(await ${stateExpression}).commands.length && document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")`, "Native offline queue did not acknowledge exactly");
    const acknowledged = await evaluate(stateExpression);
    for (const item of native) {
      const actual = acknowledged.entries.filter(entry => entry.entry_id === item.entry.entry_id);
      check(actual.length === 1 && !actual[0].pending && isDeepStrictEqual(actual[0].data, item.entry.data) &&
        new Date(actual[0].occurred_at).toISOString() === item.entry.occurred_at,
        "Reconnect changed raw data/IDs/capture instant or duplicated a native receipt");
      item.serverOccurredAt = actual[0].occurred_at;
    }
    for (const original of matrix.protectedEntries) {
      const actual = acknowledged.entries.find(entry => entry.entry_id === original.entry_id);
      check(actual && isDeepStrictEqual(actual.data, original.data) && actual.occurred_at === original.occurred_at, "Later role tests rewrote historical actuals");
    }
    await viewport(1280, 900);
    await evaluate('document.getElementById("close").click();document.getElementById("finish-confirm").click();true');
    await waitFor(`!document.getElementById("start-panel").hidden && document.getElementById("selected-log").hidden && !(await ${stateExpression}).commands.length && (await ${stateExpression}).selected===""`, "Kettle log Finish did not return to a new-day start state");
    const zip = await evaluate(`(async()=>{const r=await fetch("/api/days/${matrix.offlineExpected.dayId}/summary/download?time_zone=America%2FLos_Angeles");if(!r.ok||r.headers.get("Content-Type")!=="application/zip")throw new Error("Kettle ZIP missing");const a=new Uint8Array(await r.arrayBuffer());let s="";for(const b of a)s+=String.fromCharCode(b);return btoa(s);})()`);
    if (output) await writeFile(join(output, "kettle-summary.zip"), Buffer.from(zip, "base64"));
    await shot("kettle-finished");
    const result = {...matrix, passed: true, native, nativeIncompleteDraft: true, offlineReopen: true,
      explicitOfflineReload: true, exactAtomicReconnect: true, finishSizes,
      timestampRepresentation: "Existing server UTC microsecond representation; original queued ISO milliseconds and identical capture instant verified. No timestamp repair or storage change.",
      summaryZip: output ? join(output, "kettle-summary.zip") : "fetched"};
    if (output) await writeFile(join(output, "kettle-evidence.json"), JSON.stringify(result, null, 2));
    console.log(JSON.stringify({kettleDefaults: {passed: true, checks: matrix.checks, cases: matrix.cases,
      defaultStages: matrix.stageMatrix.length, mappedStages: matrix.roleMatrix.length,
      nativeWidths: native.map(item => item.width), finishSizes, offlineReopen: true, exactAtomicReconnect: true, summaryZip: result.summaryZip}}));
  } else {
    await call("Page.navigate", {url: origin + "/"});
    await waitFor('document.getElementById("status")?.textContent.startsWith("BrewScribe server: connected.")', "App did not load");
    const ui = await evaluate(`(async()=>{await import("/__tests__/ui.js");return {passed:document.getElementById("result").dataset.passed,result:document.getElementById("result").textContent,fixture:window.brewscribePrivateTest};})()`);
    check(ui.passed === "true", ui.result);
    console.log(JSON.stringify({ui}));
    const layout = await evaluate(`(async()=>{await import("/__tests__/layout.js");return window.brewscribeLayoutResult;})()`);
    check(layout.passed, layout.error); console.log(JSON.stringify({layout}));
    const density = [];
    for (const width of [320,390,1280]) {
      await viewport(width, 1000);
      density.push(await evaluate(`(()=>{for(const id of ["hops-area","additions-area","more-ingredients","earlier-reminders","recipe-details"])document.getElementById(id).open=false;document.getElementById("composer").scrollIntoView({block:"start"});return {width:innerWidth,pageHeight:document.documentElement.scrollHeight,worksheetHeight:Math.round(document.getElementById("composer").getBoundingClientRect().height),recipeDetailsVisible:document.getElementById("recipe-work").checkVisibility()};})()`));
      await shot(`stage-work-${width}`);
    }
    console.log(JSON.stringify({density}));
    // These are real mouse/touch Save clicks at both narrow widths, not DOM .click() substitutes.
    const native = [];
    for (const width of [320, 390]) {
      await viewport(width, 480);
      for (const kind of ["readings", "addition", "hops", "note"]) {
        await evaluate(`(async()=>{
          const $=id=>document.getElementById(id),set=(id,v)=>{const n=$(id);n.value=v;n.dispatchEvent(new Event("input",{bubbles:true}));n.dispatchEvent(new Event("change",{bubbles:true}));};
          const stages=await import("/__tests__/stages.js");await stages.chooseWorksheet("pre_boil");
          $("clear-readings").click();
          const kind=${JSON.stringify(kind)};
          if(kind==="readings")set("volume","20.125");
          if(kind==="addition"){$("additions-area").open=true;set("addition-name","Lactic acid, strength unknown");set("amount","2.5 mL");}
          if(kind==="hops"){$("hops-area").open=true;set("hop-name","Native packet");set("hop-amount","0.5 oz");}
          if(kind==="note"){set("note","Native phone receipt ${width}");}
          const field=$({readings:"volume",addition:"amount",hops:"hop-amount",note:"note"}[kind]);
          field.scrollIntoView({block:"start",behavior:"instant"});
          await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
          return true;
        })()`);
        const fieldPoint = await evaluate(`(()=>{const n=document.getElementById(${
          JSON.stringify({readings: "volume", addition: "amount", hops: "hop-amount", note: "note"}[kind])});const b=n.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()`);
        await click(fieldPoint);
        await call("Input.dispatchMouseEvent", {type: "mouseWheel", x: fieldPoint.x, y: fieldPoint.y, deltaX: 0, deltaY: 28});
        await sleep(100);
        const placement = await evaluate(`(async()=>{
          const kind=${JSON.stringify(kind)},$=id=>document.getElementById(id),save=$({readings:"save",addition:"save-addition",hops:"save-hops",note:"save-note"}[kind]),field=$({readings:"volume",addition:"amount",hops:"hop-amount",note:"note"}[kind]);
          const b=save.getBoundingClientRect(),f=field.getBoundingClientRect();
          if(b.top<0||b.bottom>innerHeight||f.top<b.bottom+2||f.bottom>innerHeight||document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)!==save)throw new Error("Contextual Save/field unreachable at "+innerWidth+" during "+kind+": "+JSON.stringify({save:[b.top,b.bottom],field:[f.top,f.bottom],row:[save.parentElement.getBoundingClientRect().top,save.parentElement.getBoundingClientRect().bottom],form:[save.form.getBoundingClientRect().top,save.form.getBoundingClientRect().bottom],pos:getComputedStyle(save.parentElement).position,editing:document.body.dataset.editingForm,active:document.activeElement?.id,slot:save.form.closest("details")?.parentElement?.id,rowText:save.parentElement.innerText.slice(0,200),nav:getComputedStyle(document.documentElement).getPropertyValue("--navigation-height"),hit:document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)?.id}));
          if(kind!=="readings"&&getComputedStyle($("reading-actions")).position!=="static")throw new Error("Unrelated reading Save stays pinned");
          const s=await import("/storage.js"),db=await s.openDatabase("brewscribe:/"),state=await s.localState(db);db.close();
          return {x:b.x+b.width/2,y:b.y+b.height/2,before:state.entries.map(e=>e.entry_id),saveTop:b.top,saveBottom:b.bottom};
        })()`);
        await shot(`${kind}-${width}x480`);
        await click({x: placement.x, y: placement.y}, width === 320);
        const receipt = await evaluate(`(async()=>{
          const s=await import("/storage.js"),db=await s.openDatabase("brewscribe:/"),before=${JSON.stringify(placement.before)},kind=${JSON.stringify(kind)},until=Date.now()+20000;
          try{while(Date.now()<until){const state=await s.localState(db),fresh=state.entries.filter(e=>!before.includes(e.entry_id)&&["volume","gravity","ph","addition","note"].includes(e.kind));
            if(fresh.length===1&&!fresh[0].pending&&!state.commands.length){const e=fresh[0];if(e.kind!==({readings:"volume",addition:"addition",hops:"addition",note:"note"}[kind])||e.data.measurement_stage!=="pre_boil"||(kind==="readings"&&e.data.value!==20.125)||(kind==="addition"&&(e.data.amount!==2.5||e.data.unit!=="mL"))||(kind==="hops"&&(e.data.amount!==0.5||e.data.unit!=="oz")))throw new Error("Wrong form/context/actual value was saved");return {kind:e.kind,data:e.data};}
            await new Promise(r=>setTimeout(r,40));}throw new Error("Native Save produced no exact receipt");}finally{db.close();}
        })()`);
        native.push({width, kind, touch: width === 320, saveTop: placement.saveTop, saveBottom: placement.saveBottom, receipt});
      }
    }
    console.log(JSON.stringify({nativeContextualSaves: {passed: true, viewports: [320,390], height: 480, cases: native}}));
    // Native invalid Save must bring the actual field and its alert into view.
    await evaluate(`(()=>{const $=id=>document.getElementById(id);$("ph").value="57";$("ph").dispatchEvent(new Event("input",{bubbles:true}));$("ph").focus({preventScroll:true});$("ph").scrollIntoView({block:"start"});return true;})()`);
    await sleep(100);
    const invalidSave = await evaluate(`(()=>{const b=document.getElementById("save").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()`);
    await click(invalidSave);
    await waitFor('document.getElementById("ph").getAttribute("aria-invalid")==="true"', "Native invalid pH did not focus");
    check(await evaluate(`(()=>{const $=id=>document.getElementById(id),b=$("ph-error").getBoundingClientRect();return document.activeElement===$("ph")&&b.top>=0&&b.bottom<=innerHeight&&$("ph-error").getAttribute("role")==="alert"&&$("error").hidden;})()`), "pH error is offscreen or top-only");
    await shot("invalid-ph-local-390x480");
    await evaluate(`document.getElementById("clear-readings").click();true`);
    // A real keyboard interaction can enter a blank reading without typing first.
    check(await evaluate(`!document.getElementById("volume-range").disabled && document.getElementById("volume").value===""`),
      "Empty reading prevents direct slider adjustment");
    await evaluate(`document.getElementById("volume-range").focus();true`);
    await call("Input.dispatchKeyEvent", {type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
    await call("Input.dispatchKeyEvent", {type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39});
    check(await evaluate(`document.getElementById("volume").value!=="" && Number.isFinite(Number(document.getElementById("volume").value))`), "Keyboard slider did not enter a blank reading");
    await call("Input.dispatchKeyEvent", {type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r", unmodifiedText: "\r"});
    await call("Input.dispatchKeyEvent", {type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13});
    await waitFor('document.getElementById("volume").value==="" && document.activeElement===document.getElementById("volume-range")',
      "Enter from the direct slider lost keyboard focus");
    await evaluate(`document.getElementById("clear-readings").click();true`);
    await call("Input.dispatchKeyEvent", {type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9});
    await call("Input.dispatchKeyEvent", {type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9});
    // Missing remembered linkage is explicit, never silently replaced by today's recipe.
    await evaluate(`(async()=>{const s=await import("/storage.js"),db=await s.openDatabase("brewscribe:/"),state=await s.localState(db);try{await s.rememberContext(db,state.selected,{stage_id:"transfer",prompt_id:"missing-private-reminder"});}finally{db.close();}return true;})()`);
    const beforeMissing = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${beforeMissing} && document.getElementById("recording-context")?.textContent.includes("reminder is missing") && document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")`,
      "Stale remembered recipe context was guessed or hidden");
    await evaluate(`(()=>{const n=document.getElementById("note");n.value="Must not use an unavailable recipe link";n.dispatchEvent(new Event("input",{bubbles:true}));document.getElementById("note-form").requestSubmit();return true;})()`);
    await waitFor('document.getElementById("stage-navigation").getAttribute("aria-invalid")==="true"', "Stale recipe context accepted an implicitly unlinked entry");
    await evaluate(`document.getElementById("note").value="";document.getElementById("note").dispatchEvent(new Event("input",{bubbles:true}));true`);
    // Restore the explicit recipe link, then reload: context persists but draft readings do not.
    const expected = await evaluate(`(async()=>{const $=id=>document.getElementById(id),s=await import("/__tests__/stages.js");await s.chooseWorksheet("mash_start");const until=Date.now()+20000;while(!$("composer").dataset.context.startsWith("recipe:")){if(Date.now()>until)throw new Error("Remembered recipe context missing");await new Promise(r=>setTimeout(r,40));}const c=$("composer").dataset.context;$("note").value="Unsaved reload sentinel";$("note").dispatchEvent(new Event("input",{bubbles:true}));return {context:c,vessel:$("vessel").value};})()`);
    const firstLoad = await evaluate("performance.timeOrigin");
    await call("Page.reload", {ignoreCache: false});
    await waitFor(`performance.timeOrigin!==${firstLoad} && document.getElementById("composer")?.dataset.context===${JSON.stringify(expected.context)} && document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")`, "Reload lost saved stage/recipe context");
    const restored = await evaluate(`({note:document.getElementById("note").value,vessel:document.getElementById("vessel").value,unit:document.getElementById("ph-temperature-unit").value})`);
    check(restored.note === "" && restored.vessel === expected.vessel && restored.unit === "c",
      `Reload invented a saved draft, lost vessel or explicit browser preference: ${JSON.stringify({expected,restored})}`);
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate(`location.hash="history-heading";true`);
    const onlineLoad = await evaluate("performance.timeOrigin");
    const startupObserver = await call("Page.addScriptToEvaluateOnNewDocument", {source:
      'window.brewscribeStartupStatuses=[];new MutationObserver(()=>{const n=document.getElementById("status");if(n&&window.brewscribeStartupStatuses.at(-1)!==n.textContent)window.brewscribeStartupStatuses.push(n.textContent);}).observe(document,{subtree:true,childList:true,characterData:true});'});
    await call("Page.reload", {ignoreCache: false});
    await waitFor(`performance.timeOrigin!==${onlineLoad} && document.getElementById("composer")?.dataset.context===${JSON.stringify(expected.context)} && !document.getElementById("recording-fields").disabled`, "Offline page/context reopening failed");
    check(await evaluate(`document.getElementById("error").hidden&&document.getElementById("vessel").options.length>1`), "Offline reopening lost cached vessels or emitted raw transport alert");
    check(await evaluate(`navigator.onLine===false&&!document.getElementById("sync").hidden&&window.brewscribeStartupStatuses.some(s=>s.startsWith("BrewScribe server: offline"))&&!window.brewscribeStartupStatuses.some(s=>s.startsWith("BrewScribe server: not connected yet."))`),
      "Known-offline startup briefly claimed an unknown connection or hid Retry");
    await call("Page.removeScriptToEvaluateOnNewDocument", {identifier: startupObserver.identifier});
    await shot("offline-reopen-390x480");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate(`window.dispatchEvent(new Event("online"));true`);
    await waitFor('document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")', "Reconnect failed");
    // Explicit HTTP conflict remains actionable instead of being swallowed as offline.
    await evaluate(`(()=>{const f=window.fetch;window.__nativeFetch=f;window.fetch=(url,options)=>String(url).endsWith("/api/clock")?Promise.resolve(new Response(JSON.stringify({error:"Private HTTP conflict"}),{status:409,headers:{"Content-Type":"application/json"}})):f(url,options);window.dispatchEvent(new Event("online"));return true;})()`);
    await waitFor('!document.getElementById("error").hidden && document.getElementById("error").textContent.includes("Private HTTP conflict")', "HTTP conflict was silently hidden");
    await evaluate(`window.fetch=window.__nativeFetch;window.dispatchEvent(new Event("online"));true`);
    await waitFor('document.getElementById("status").textContent.startsWith("BrewScribe server: connected.") && document.getElementById("error").hidden', "Conflict recovery failed");
    await evaluate(`(()=>{const f=window.fetch;window.__nativeFetch=f;window.fetch=(url,options)=>String(url).endsWith("/api/clock")?Promise.resolve(new Response("{",{status:200,headers:{"Content-Type":"application/json"}})):f(url,options);window.dispatchEvent(new Event("online"));return true;})()`);
    await waitFor('!document.getElementById("error").hidden && document.getElementById("error").textContent.includes("invalid JSON") && document.getElementById("error").textContent.includes("retry connection")', "Malformed JSON was hidden or not actionable");
    await evaluate(`window.fetch=window.__nativeFetch;window.dispatchEvent(new Event("online"));true`);
    await waitFor('document.getElementById("status").textContent.startsWith("BrewScribe server: connected.") && document.getElementById("error").hidden', "Protocol recovery failed");
    // Finishing names what's typed but not saved, saves none of it, and says what it leaves running.
    await evaluate(`(()=>{const $=id=>document.getElementById(id);$("note").value="Unsubmitted native finish draft";$("note").dispatchEvent(new Event("input",{bubbles:true}));window.scrollTo({top:0,behavior:"instant"});return true;})()`);
    await sleep(100);
    const finish = await evaluate(`(()=>{const b=document.getElementById("close").getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()`);
    const finishedId = (await evaluate(stateExpression)).selected;
    await click(finish);
    await waitFor('document.getElementById("finish-dialog").open', "Finish brew day… didn't ask first");
    const asked = await evaluate('document.getElementById("finish-dialog").textContent.replace(/\\s+/g," ")');
    // Esc closes it and changes nothing, as Cancel does
    await call("Input.dispatchKeyEvent", {type: "rawKeyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27});
    await call("Input.dispatchKeyEvent", {type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27});
    await waitFor('!document.getElementById("finish-dialog").open', "Esc didn't close Finish brew day…");
    check(await evaluate(`(async()=>!(await ${stateExpression}).commands.length && (await ${stateExpression}).selected===${JSON.stringify(finishedId)} &&
      !document.getElementById("close").disabled && document.getElementById("start-panel").hidden)()`),
      "Cancel Finish changed the selected day or exposed a new-day form");
    await call("Network.emulateNetworkConditions", {offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await click(finish);
    await waitFor('document.getElementById("finish-dialog").open', "Offline Finish brew day… didn't ask first");
    // Taller than this window, the dialog opens at its heading: scroll down to the finish button, as a brewer would
    await click(await evaluate(`(()=>{const button=document.getElementById("finish-confirm");button.scrollIntoView({block:"nearest"});const b=button.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};})()`));
    await waitFor(`!document.getElementById("start-panel").hidden && document.getElementById("selected-log").hidden &&
      !(document.getElementById("finished-day").hidden) && document.getElementById("download-finished").disabled &&
      (await ${stateExpression}).selected===""`, "Offline Finish did not make starting the next day primary");
    check(asked.includes("Typed in this tab but not saved: a note at") && asked.includes("CraftBeerPi and your equipment keep running"),
      "Finish omitted unsaved draft/equipment warning");
    check(!dialogs.some(text => text.includes("Finish")), "Finish used the browser's own dialog");
    check(await evaluate(`document.activeElement===document.getElementById("brew-name") &&
      document.getElementById("brew-workspace").hidden &&
      !location.hash &&
      document.getElementById("finished-state").textContent.includes("is finished") &&
      document.getElementById("finished-detail").textContent.includes("Finished on this device")`),
      "Finishing retained the previous-log heading/worksheet or lost focus on the next-day action");
    await viewport(390, 720);
    await evaluate('document.getElementById("start-panel").scrollIntoView({block:"start"});true');
    await shot("finished-new-day-390");
    const beforeFinishReload = await evaluate("performance.timeOrigin");
    await call("Page.reload");
    await waitFor(`performance.timeOrigin!==${beforeFinishReload} && document.readyState==="complete" &&
      !document.getElementById("start-panel").hidden && !document.getElementById("finished-day").hidden &&
      !document.getElementById("start").disabled && document.getElementById("status").textContent.includes("server: offline")`,
      "Offline reload lost the new-day landing state or finished-day destination");
    check(await evaluate(`(async()=>(await ${stateExpression}).selected==="" && document.getElementById("selected-log").hidden &&
      document.getElementById("brew-workspace").hidden && !document.getElementById("start").disabled)()`),
      "Offline reload automatically reselected the previous finished log");
    await call("Network.emulateNetworkConditions", {offline: false, latency: 0, downloadThroughput: 0, uploadThroughput: 0});
    await evaluate('window.dispatchEvent(new Event("online"));true');
    await waitFor(`document.getElementById("status").textContent.startsWith("BrewScribe server: connected.") &&
      !(await ${stateExpression}).commands.length && !document.getElementById("download-finished").disabled`,
      "Finished-day summary did not become available after queued Finish synchronized");
    check(await evaluate(`document.getElementById("selected-log").hidden &&
      document.getElementById("download-finished").dataset.dayId===${JSON.stringify(finishedId)}`),
      "Sync reopened the previous log or changed its summary destination");
    // Download asks for the browser's named zone, not its current numeric offset.
    const downloadsBefore = requests.length;
    await evaluate(`document.getElementById("download-finished").click();true`);
    const zone = await evaluate(`Intl.DateTimeFormat().resolvedOptions().timeZone`);
    await sleep(500);
    check(requests.slice(downloadsBefore).some(url => url.includes("/summary/download?") && new URL(url).searchParams.get("time_zone") === zone),
      "Summary download did not send browser IANA time_zone");
    await viewport(1280, 1000);
    await evaluate('document.getElementById("start-panel").scrollIntoView({block:"start"});true');
    await shot("finished-new-day-1280");
    await evaluate('document.getElementById("review-finished").click();true');
    await waitFor(`(await ${stateExpression}).selected===${JSON.stringify(finishedId)} &&
      !document.getElementById("selected-log").hidden && document.getElementById("recording-fields").disabled`,
      "Review finished day did not explicitly open the correct read-only history");
    check(await evaluate(`document.getElementById("start-panel").hidden &&
      document.getElementById("log-eyebrow").textContent==="REVIEWING A FINISHED BREW DAY" &&
      document.getElementById("show-brew-days").getAttribute("aria-current")==="page"`),
      "Historical review exposes Start or is labelled as the active brew");
    const finishedSnapshot = await evaluate(`(async()=> (await (await fetch("/api/days/"+${JSON.stringify(finishedId)})).json()))()`);
    check(finishedSnapshot.day.status === "finished" &&
      !finishedSnapshot.entries.some(e => e.kind === "note" && e.data.text === "Unsubmitted native finish draft"),
      "Finishing/reviewing submitted an unsaved note or reopened the old day");
    check(await evaluate(`["save-status","addition-save-status","hops-save-status","note-save-status"].every(id=>!document.getElementById(id).textContent)`),
      "Finishing retained form save messages");
    await evaluate('document.getElementById("show-current-brew").click();true');
    await waitFor('!document.getElementById("start-panel").hidden&&document.getElementById("selected-log").hidden',
      "Current brew did not return to the new-log screen");
    await evaluate('document.getElementById("brew-name").focus();true');
    await call("Input.insertText", {text: "Fresh log after Finish"});
    await call("Input.dispatchKeyEvent", {type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r", unmodifiedText: "\r"});
    await call("Input.dispatchKeyEvent", {type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13});
    await waitFor('document.getElementById("log-title").textContent==="Fresh log after Finish"&&document.getElementById("status").textContent.startsWith("BrewScribe server: connected.")', "Next log did not start");
    check(await evaluate(`["save-status","addition-save-status","hops-save-status","note-save-status"].every(id=>!document.getElementById(id).textContent)&&![...document.querySelectorAll(".field-error")].some(n=>!n.hidden)`),
      "Starting a new log retained old save receipts or field errors");
    const oldSnapshot = await evaluate(`(async()=> (await (await fetch("/api/days/"+${JSON.stringify(finishedId)})).json()))()`);
    check(oldSnapshot.day.status === "finished" && oldSnapshot.entries.length === finishedSnapshot.entries.length,
      "Starting the next day changed the finished log's recorded entries");
    const evidence = {passed: true, ui, layout, density, native, staleContext: true, reloadContext: expected, offlineReopen: true,
      localError: true, httpConflict: true, summaryTimeZone: zone, finishDialogs: dialogs};
    if (output) await writeFile(join(output, "browser-evidence.json"), JSON.stringify(evidence, null, 2));
    console.log(JSON.stringify({acceptance: {passed: true, reloadContext: expected, offlineReopen: true, summaryTimeZone: zone, finishDialogs: dialogs}}));
  }
} catch (error) {
  await shot("failure").catch(() => {});
  const diagnostic = await evaluate(`(async()=>{const f=document.getElementById("finished-report-frame"),s=await import("/storage.js"),db=await s.openDatabase("brewscribe:/"),state=await s.localState(db);db.close();return {phase:window.brewscribeTestPhase,status:document.getElementById("status")?.textContent,result:document.getElementById("result")?.textContent,error:document.getElementById("error")?.textContent,availability:document.getElementById("recording-availability")?.textContent,ready:document.readyState,nativeTouch:window.brewscribeNativeTouch,nativeEvents:window.brewscribeNativeEvents,selected:state.selected,logTitle:document.getElementById("log-title")?.textContent,pastBrews:document.getElementById("brews-body")?.textContent,frame:f?{src:f.src,url:f.contentDocument?.URL,hidden:f.hidden,day:f.contentDocument?.querySelector("main[data-day-id]")?.dataset.dayId,error:document.getElementById("finished-report-error")?.textContent}:null};})()`).catch(() => null);
  if (diagnostic) diagnostic.reportResponses = responses.filter(response => response.url.includes("/summary/view")).map(({url,status,mimeType}) => ({url,status,mimeType}));
  if (diagnostic) diagnostic.networkFailures = networkFailures;
  if (pageErrors.length) console.error(JSON.stringify({pageErrors}));
  if (output && diagnostic) await writeFile(join(output, "failure.json"), JSON.stringify(diagnostic, null, 2));
  if (diagnostic) console.error(JSON.stringify(diagnostic));
  if (pageErrors.length) console.error(JSON.stringify({pageErrors}));
  console.error(error.stack || error.message);
  process.exitCode = 1;
} finally {
  if (output) {
    try {
      const processes = await call("SystemInfo.getProcessInfo", {}, null);
      await writeFile(join(output, "browser-processes.json"), JSON.stringify(processes, null, 2));
    } catch (error) {
      await writeFile(join(output, "browser-processes-error.txt"), error.message);
    }
  }
  await call("Browser.close", {}, null);
  socket.close();
}
