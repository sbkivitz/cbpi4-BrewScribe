---
target: BrewScribe brew-day logger (cbpi4_BrewScribe/web/index.html)
total_score: 24
max_score: 40
na_heuristics: 
p0_count: 0
p1_count: 3
timestamp: 2026-11-12T19-10-55Z
slug: cbpi4-brewscribe-web-index-html
---
Method: dual-agent (A: adf644df · B: 5c4ea03f)

**BrewScribe knows brewing. From a step away, though, it doesn't yet answer three quick questions: where am I, did my reading save, and is anything waiting? Score 24/40 (Acceptable).**

Target: `cbpi4_BrewScribe/web/index.html` (logger.13, branch `impeccable-redesign`, commit `6fe0b19`). Checked at 1920×940, 1440×900, 1366×768, 1024×768, 900×700 and 390×844 on private copies, not on the 8100 demo. "Shot 12" means `12-*.png` in the review's screenshot folder, `critique-a\` in the design agent's session files.

## Design health score

Nielsen's 10 usability rules of thumb, 0–4 each (4 = excellent; most real apps land between 20 and 32 out of 40).

| Rule | Score | Main problem |
|---|---|---|
| 1 · Shows what's happening | 2 | At laptop size the stage being recorded sits below the window; a lost alarm feed still looks live |
| 2 · Speaks the brewer's language | 2 | Brewing words are excellent; software words leak in: "contexts", "server receipts #5", "temperature-log bytes" |
| 3 · Undo and ways back | 2 | A saved reading can't be undone or corrected; "Clear" has no undo |
| 4 · Consistency | 2 | One button, four names: "Follow", "Follow Boil", "Back to mash", "Follow current recipe step" |
| 5 · Prevents mistakes | 3 | Good range checks and per-stage drafts; "Clear" sits 8 px from "Save readings" |
| 6 · Shows rather than makes you remember | 3 | Recipe buttons show hop, amount and timing; the open stage shows counts ("pH (1)"), not values |
| 7 · Fast for an expert | 2 | 27 Tab presses to reach pH; the jump links to each reading are hidden on wide screens |
| 8 · Only what's needed | 2 | Standing notices above the work; 14 controls in Gravity; help lines up to 190 characters wide |
| 9 · Helps fix errors | 3 | Errors are specific and keep what you typed; none suggests the fix ("pH 45: did you mean 4.5?") |
| 10 · Help where it's needed | 3 | Help sits beside the fields and cites sources, but runs long and technical |
| **Total** | **24/40** | **Acceptable:** real improvements needed before it feels easy on brew day |

Mental load: 5 of the 8 checks fail (single focus, small groups, clear hierarchy, few choices, nothing to remember). The busiest spots: the sticky top bar during a prompt has 7 buttons; the mash stage has 9 actions plus 12 −/+ buttons; Gravity alone has 14 controls; the boil additions offer 9 choices.

## Does it feel made for BrewScribe?

**Design review:** the words and shortcuts are made for brewing; the layout and status signals are not.
- Made for brewing: the stages follow a real brew (HLT water prep → Early mash → End of mash → runnings → Boil → After boil). Recipe buttons read "Record Magnum · 1.00 oz · Recipe: 60 min before boil ends". Salts go to the HLT and acid to the mash. Whirlfloc is "Tablets, not hops". Colours and fonts are exactly Brew Day's.
- Generic: a long stack of web-form cards; save confirmations are sentences in small link-blue text; the alarm line is a plain coloured strip with no icon; nothing is sized to read from a step away. Any data-entry app could use this layout unchanged, though not its content.

**Automated scan (Impeccable's detector):**
- `index.html`: 1 finding, "aphoristic cadence": six short "X. No Y." sentences such as "No recipe or targets required." (line 113). Mostly a false alarm, since each states a real limit. The footer "Built for brew day. No fermentation features." (line 556) does read like a slogan.
- Whole `web` folder: 47 findings. 45 are font sizes DESIGN.md doesn't list: `style.css` uses 15 sizes where DESIGN.md documents 4, and .8, .85, .875 and .9rem are within 1.6 px of each other. One is an 8 px corner (`style.css:257`) on a 4/5/6 px scale. The scanner can't see markup that `app.js` builds.
- Run inside Edge at 1920, 1366 and 390 wide: 44 distinct items, 10 on visible elements. Real: help and status lines 160–190 characters wide at 1366–1920 (`index.html:77, 115, 439`). False alarms: capitals on the alarm title (deliberate, matching Brew Day), "cramped" stage buttons (they're 44 px tall), text "covered" inside closed fold-outs, and disabled buttons' contrast.
- Clean: every text colour pair measured passes contrast, with no failing text found in any view; nothing scrolls sideways at any size; nothing in normal use is under 44 px tall; the bundled Barlow fonts load.
- Where the two agree: the scanner flagged the alarm title's capitals as a style choice; the design review found the real cost, which is that capitals turn "pH" into "PH". Both found the small status text: the "Synced" tag is .8rem (12.8 px), one of the off-scale sizes.
- Scanner caveats: on this machine its scan of a web address reports "clean" without scanning anything, because a browser library (Puppeteer) isn't installed. Given a browser, its contrast step crashes on BrewScribe's security policy. The results above come from running the scanner's own code directly in Edge.

**Visual overlays:** none. BrewScribe's security policy (`script-src 'self'`) blocked the overlay script, and the runs were headless, so there's nothing to see in a browser tab.

## Overall impression

The foundations are good: it records the right things, in brewing words, and never pretends something happened. But it's built like a form read up close, and the brewer uses it from a step away with wet hands while watching a kettle. The biggest win is to make the open stage the anchor of the screen: scroll to it, show its saved values at the top, and fold earlier stages to one line each.

## What's working

1. **One-click recipe records.** "Record Magnum · 1.00 oz · Recipe: 60 min before boil ends" turns into "Recorded: Magnum" and locks, so it can't be logged twice (shot 35; `app.js:305, 312`). You pick the right button by recognising it, and the result shows on the button you pressed.
2. **RECORD from a Brew Day reminder.** One press opens End of mash with the cursor in pH, and following the recipe resumes by itself when CraftBeerPi moves on (shots 44 → 48; `alarms.js:7–16`). "Answer in Brew Day ↗" switched to the open Brew Day tab without reloading it.
3. **Honest about data, and technically sound.** Drafts are kept per stage; offline saves say "Saved locally", then "Synced"; errors keep what you typed; HLT salts and mash acid are separate jobs. Contrast, sideways scrolling and button heights all pass.

## Priority issues

P1 = major: fix before the next brew with it. P2 = minor: annoying, but there's a way round it.

### 🔴 1. [P1] The stage you're recording is often off the screen, and it doesn't show its own saved values
- **What:** earlier stages stack above the open one and nothing scrolls to it. At 1366×768, after the recipe moved to Boil, the Boil heading was at y=823 in a 768-px-tall window (shot 51). At 1920×940 it's at about y=817 by the boil, so only its title shows (shot 42). On a phone at the start of the mash, the open stage's title is on the 2nd screen, Save readings and pH on the 3rd, gravity on the 4th and the note box on the 5th. Only RECORD scrolls; a reload, `#now` (`app.js:3177`) or the recipe moving on don't. Inside the stage you get counts ("Recorded here: pH (1)."), and earlier stages list at most 3 entries (`app.js:525`), so "Early mash · 4 recorded entries" silently leaves out pH 5.42 (shot 51). The heading also switches names: while following the recipe it shows CraftBeerPi's step ("Saccharification"), with "CURRENT RECIPE STEP · Early mash" under it (`app.js:438–440`), which labels BrewScribe's stage as the recipe step.
- **Why it matters:** the brewer glances over from the kettle and sees what he already did, not where he is, then has to scroll with wet hands.
- **Fix:** fold earlier stages to one line each, e.g. "✓ 2 Early mash · pH 5.42 · 7.5 gal · 12.8 °Bx · lactic 2 mL" (no 3-entry cap, or "+1 more"). Scroll the open stage's heading to just under the top bar on load, on `#now` and whenever following moves. Title it with BrewScribe's name and number ("2 · Early mash"), with "CraftBeerPi step: Saccharification" under it. Start the stage with "Saved here: pH 5.42 at 72 °F · 11:42 · on server".
- **Command:** `/impeccable layout`

### 🔴 2. [P1] Grey example numbers in empty boxes look like real readings
- **What:** empty boxes show example numbers: pH "5.35" (`index.html:336`), SG "1.050", °Bx and °P "12" (`index.html:296`; `app.js:999, 1056`). They're 24 px digits in a grey bright enough to read as data (7.2:1 contrast on the black box; `style.css:155`). Right after pH 5.42 was saved, the box shows "5.35" (shot 12). The sliders also sit at made-up positions (pH 5.4, 5 gal, 12 °Bx), only dimmed (`style.css:268`).
- **Why it matters:** at a glance a box that looks filled says "done", and seeing 5.35 right after saving 5.42 makes you doubt the save.
- **Fix:** leave the boxes empty and put the range in the label: "pH reading (mash usually 5.2–5.6)". After a save, show "Last saved: 5.42 at 11:42" beside the label. Hide each slider's handle until there's a number.
- **Command:** `/impeccable clarify`

### 🔴 3. [P1] The alarm line can hide the urgent alarm, and doesn't show when it has gone stale
- **What:** it shows one item at a time (`alarms.js:104–110`), and "3 more waiting" is plain text you can't open (`index.html:42`), so a hop alert sat hidden behind two pH reminders (shots 41, 42). BrewScribe never answers prompts, so after pH 5.31 was saved to End of mash the line still offered "Record End of mash", even at Whirlpool Hop (shots 47, 58). When the link to Brew Day drops, the old prompt stays in full colour; only the small caption under "Brew Day ↗" changes to "not connected", while the status line says "Connected." (which means BrewScribe's own server; `app.js:3194–3231`, shot 58). There's no icon.
- **Why it matters:** a realistic chain: the brewer records pH in BrewScribe and forgets to answer the reminder in Brew Day. During the boil, BrewScribe's line shows that old pH reminder and hides the hop alert. A line that looks live when it isn't is worse than no line.
- **Fix:** make "3 more waiting" a button that opens the list ("Hop alert · Please add Hop 1 · 12:31"). When the link drops, replace the line with "Can't see Brew Day's alarms since 12:31. Check the Brew Day tab." and grey out what was there. Rename the status line "BrewScribe server: connected". Once a reminder's reading is saved, swap Record for "✓ pH 5.31 recorded 11:52" and leave "Answer in Brew Day ↗". Add Brew Day's bell and warning-triangle icons and its 2 px border.
- **Command:** `/impeccable harden`

### 🟡 4. [P2] "Following the recipe" is a hidden setting, and one stage can have two worksheets
- **What:** Previous stage, Next stage, the stage list and HLT treatments pause following with no end ("Automatic following is paused. Use the Follow button…", `app.js:1544`), while RECORD's pause ends at CraftBeerPi's next step (`app.js:1538–1543`). The button that resumes it is called "Follow Boil", "Follow Whirlpool Hop" or "Back to mash" (`app.js:1596`). Previous then Next from Whirlpool Hop landed on a separate "After boil · STAGE 8 OF 9" worksheet; the 6.2 gal typed there seemed lost, with only "2 other contexts have unsaved drafts; return there to continue" as a clue (`app.js:412`; shots 53, 54).
- **Why it matters:** a mode you can't see invites slips. A reading typed while paused lands in the stage on screen, not the step CraftBeerPi is running.
- **Fix:** one rule for every manual stage change, the same as RECORD: follow again when CraftBeerPi moves to its next step. Show the state in the top bar: "Following · Boil" or "Paused on End of mash · Follow Boil". One button name everywhere. One After boil worksheet however you get there. Name drafts by place: "Unsaved: 6.2 gal in After boil · Go there".
- **Command:** `/impeccable shape`

### 🟡 5. [P2] "Did it save?" is answered in the smallest text on screen, and a mistake can't be corrected
- **What:** the receipt is a sentence, "Synced to BrewScribe (server receipts #5)" (`app.js:1944–1947`), with a 12.8 px "Synced" tag (`style.css:292`). "Saved locally" and "Synced" look the same apart from the word, and being offline doesn't show in the top bar (shot 55). Saved readings can't be edited or voided yet (`README.md:638`); the only way round it is a note. "Clear" is an underlined word 8 px from "Save readings", with no undo.
- **Why it matters:** from 1.2 m on a 24-inch 1080p monitor, 12.8 px text is less than half the size reading-at-a-glance guidance asks for: about 29 px is the minimum and 36 px comfortable. A mistyped 5.24 stays in the log.
- **Fix:** a large receipt beside Save: "✓ Saved · pH 5.42 · 11:42 · on server", or "◷ Saved on this laptop · sending when connected" (shape and words, not colour alone). Receipt numbers only in Recent activity. Offline shown in the top bar. A 10-second Undo, and "Correct…", which adds a new entry marking the old one replaced, so the log stays unchangeable. Move Clear away from Save.
- **Command:** `/impeccable clarify`, then `/impeccable harden` for Undo and Correct

## Persona red flags

- **The brewer mid-brew** (laptop beside the kettle, wet hands, about 1.2 m away, also watching Brew Day's tab): status text too small to read from there; the open stage off the screen at 1366×768 after a reload; "5.35" looks recorded; a trackpad slip onto Clear loses typed readings; a mistyped pH can't be fixed; a hop alert can hide behind a pH reminder he forgot to answer in Brew Day.
- **Jordan, first-time user:** can't tell "Brew days" from "Brew Day ↗", which are equal neighbours at 900 px (shot 74); reads "Use the Follow button" but finds "Follow Boil"; meets "contexts", "server receipts", "temperature-log bytes" and "ATC range".
- **Sam, keyboard and screen-reader user:** 27 Tab presses to reach pH (shot 65). After a one-click Record the button disables and focus drops to the page body (`app.js:312`), so the next Tab starts at the top. Saving an empty form marks Volume as wrong (`app.js:2514`). Can't open "3 more waiting". Good: focus is always visible, and each new alarm is read out once.
- **Casey, phone user:** the top bar plus an alarm takes 279 of 844 px, a third of the screen; the note box is on the 5th screen. Between 541 and 1000 px wide, the acid form comes before the pH box (shots 75, 76). 46 px buttons are about 7 mm on a phone; wet fingers want 9–10 mm.

## Matches and drifts from Brew Day

- **Matches:** every colour (`style.css:3–23` vs `brew-day.css:2–6`), both fonts, the 3 px light-blue focus ring, the prompt text colour. "Answer in Brew Day ↗" deliberately isn't Brew Day's white answer button, which is right, because BrewScribe answers nothing.
- **Drifts, all in the alarm line:** the error line uses #2b1315, which Brew Day keeps for hovering over ALL OFF, instead of its alarm red #6e1414 with a 2 px red border and white text (`style.css:22, 53` vs `brew-day.css:5, 43`). Prompts get a 1 px line along the bottom (`style.css:52`); Brew Day uses 2 px all round. No bell or triangle icon. Title 18.4 px vs Brew Day's 20 px. A lost link changes a small caption, where Brew Day says "No connection" and blinks a hollow red ring. Brew Day pulses a run-out timer; BrewScribe doesn't. The "other tab" sign is a text arrow, where Brew Day's BREWSCRIBE tab uses a box-and-arrow icon.

## Minor observations

- **Brix shows 15 digits:** typing SG 1.048 fills °Bx with "11.909979308868657" (`app.js:1036` rounds SG only; shot 13).
- **"Open" badge** beside "Finish brew day…" is a status but reads like a button (`app.js:1919`). "In progress" says it plainly.
- **Two "Brew Day ↗" links** show during an error: the top bar's and the alarm line's (shot 42).
- **Amber is used for routine things** (the clock notice, the Finish outline, guidance boxes), so it stops meaning "look now". The "Server clock not verified" box shows whenever the server's clock isn't synchronised (`app.js:2232`): all day in the demo, maybe never on the rig.
- **"Recent entries"** jumps to a heading called "Recent activity" (`index.html:179, 436`), and the list mixes in system events.
- **Hop alerts get no Record button**, though BrewScribe knows Hop 1 is Magnum, 1.00 oz (shot 74).
- **Recorded recipe buttons** go dim grey with no tick, so they look unavailable rather than done (shot 35).
- **A blank band** stays where "Save readings" hides while you type a note (`style.css:302`; shots 22, 25).
- **Squeezed text:** the pH "Sample temperature (°F) (optional)" label wraps to 3 lines in a 113–128 px column on desktop; Tools & setup's Equipment roles dropdowns cut off "No saved role — use recipe or unique conventional name" (`index.html:519–521`); the "Source: Bru'n Water…" link is 19 px tall on desktop, under BrewScribe's own 44 px rule (`index.html:460`).
- **Style record out of date:** DESIGN.md lists 4 font sizes where `style.css` uses 15, leaves out 5 colours in use (amber line #ffb21e, error line #ff4a4a, two hover colours, placeholder grey), and still points at `craftbeerpi4-ui-impeccable` (line 89) instead of `craftbeerpi4-ui-graphs`.
- **Wording:** "Volume must be nonnegative." (`app.js:2369`) would read better as "Volume can't be negative."
- **For later, with the report:** Finish uses the browser's own confirm box, about 330 characters with OK as the default (`app.js:2623`), then shows a white report page inside the dark app (shot 68).

## The two open questions

**"Brew Day ↗" next to "Brew days."** They differ by one letter and a small arrow, and at 900 px they're equal buttons side by side (shot 74).
- Rename "Brew days" to **"Past brews"**: it pairs with "Current brew" and shares no word with Brew Day.
- Keep **"Brew Day"** for the link, at the far right, with the box-and-arrow icon Brew Day's own BREWSCRIBE tab uses. At 1000 px and narrower, don't make it an equal cell beside "Past brews".
- Change the new-brew name example from "Brew day" (`index.html:88`) to something like "Example IPA · 14 Nov".
- If the brewer wants to keep "Brew days", call the link "Go to Brew Day ↗".

**Sound: keep BrewScribe silent, and say so.**
- Brew Day already beeps for everything BrewScribe can show, in the pattern settled on 12 Nov: three beeps every 3 s for a run-out timer, two beeps for other alerts. A second tab beeping the same alarm slightly out of step doubles the noise and adds nothing.
- Sound belongs where the alarm can be answered, and BrewScribe can't answer. Quietening a beep must never look like answering.
- Add one line where it shows "no alarms": "Sounds come from the Brew Day tab". Make a lost link obvious (issue 3). Optional: copy Brew Day's single slow pulse for a run-out timer, still silent.

## The brewer's decisions

Every one looks right. The pushback is only on how they're carried out:
- **Chronological journal:** keep it, but don't let earlier stages push the open one off the screen (issue 1).
- **RECORD stays until CraftBeerPi moves on:** works well. The same rule for Previous, Next and the stage list (issue 4) would extend his decision, so it's his call.
- **Never answer Brew Day's prompts:** right; BrewScribe should then show when a reminder's reading is already recorded (issue 3).
- **Laptop first:** right, and 1366×768 is exactly where the open stage falls off the screen, so fix that size first.

## Questions to consider

- What if this page were designed to be read from 1.2 m first, and typed into second?
- The hop alert says "Please add Hop 1", and BrewScribe knows that's Magnum, 1.00 oz. Should the alarm line offer "Record Magnum" right there?
- On a laptop, do the sliders and −/+ buttons (12 in the mash stage alone) earn their space?
- On the 1920 monitor, would the brewer rather snap BrewScribe beside Brew Day than switch tabs? Then the 900–1000 px layout, where the acid form currently comes before pH, becomes a main size.
- Should following the recipe be a visible switch rather than a sentence you have to read?
