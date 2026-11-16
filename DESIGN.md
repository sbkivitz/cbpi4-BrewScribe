---
name: BrewScribe
description: A clear working journal for actual brew-day observations.
colors:
  ink: "#e8eef3"
  muted: "#b6c3cf"
  placeholder: "#8b9cad"
  accent: "#8cc2ff"
  action: "#1c5796"
  action-hover: "#2a6fc0"
  on-action: "#ffffff"
  paper: "#0f161d"
  bar: "#0a1016"
  surface: "#17212b"
  surface-muted: "#1e2b37"
  surface-hover: "#253545"
  face: "#030609"
  line: "#2a3b4b"
  control-line: "#6f8194"
  amber: "#fff1d2"
  amber-soft: "#3a2a06"
  amber-line: "#ffb21e"
  error: "#ffc9c4"
  error-soft: "#2b1315"
  error-line: "#ff4a4a"
  alarm-red: "#6e1414"
  ok-bg: "#11331f"
  ok-ink: "#c9f2d6"
  ok-line: "#34804f"
  run: "#3ddc6f"
  lamp-off: "#3a4856"
  stale: "#6b7785"
  faint-line: "#223140"
  graph-edge: "#1a2530"
  grid: "#16202a"
  measured: "#ff4b3e"
  no-log: "#22303d"
  hatch-dark: "#0b1117"
  hatch-light: "#1b2733"
typography:
  display:
    fontFamily: '"Barlow Condensed", "Roboto Condensed", "Arial Narrow", "Segoe UI", sans-serif'
    fontSize: "2rem"
    fontWeight: 700
    lineHeight: 1.2
  alarm-title:
    fontFamily: "{typography.display.fontFamily}"
    fontSize: "1.25rem"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: ".06em"
  body:
    fontFamily: '"Barlow", "Segoe UI", system-ui, sans-serif'
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.45
  label:
    fontSize: "1rem"
    fontWeight: 600
  reading:
    fontSize: "1.5rem"
    fontWeight: 600
    lineHeight: 1.2
  receipt:
    fontSize: "1.1rem"
    fontWeight: 600
    lineHeight: 1.3
  small:
    fontSize: ".875rem"
  caption:
    fontSize: ".8rem"
  scale:
    eyebrow: ".75rem"
    caption: ".8rem"
    small-tight: ".85rem"
    small: ".875rem"
    guidance: ".9rem"
    body: "1rem"
    step-list: "1.05rem"
    receipt: "1.1rem"
    stage-name-bar: "1.15rem"
    sample: "1.2rem"
    alarm-title: "1.25rem"
    nudge: "1.35rem"
    heading: "1.4rem"
    reading-monitor: "1.5rem"
    title-phone: "1.65rem"
    reading: "1.75rem"
    display: "2rem"
rounded:
  track: "3px"
  control: "4px"
  notice: "5px"
  container: "6px"
spacing:
  tight: ".25rem"
  small: ".5rem"
  group: ".75rem"
  section: "1rem"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.on-action}"
    rounded: "{rounded.control}"
    padding: ".65rem .75rem"
    height: "46px; 56px on phones and touch tablets"
  button-secondary:
    backgroundColor: "{colors.surface-muted}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: ".65rem .75rem"
  reading-input:
    backgroundColor: "{colors.face}"
    textColor: "{colors.ink}"
    typography: "{typography.reading}"
    rounded: "{rounded.control}"
    height: "48px"
  brew-day-link:
    backgroundColor: "{colors.surface-muted}"
    textColor: "{colors.ink}"
    border: "2px solid {colors.control-line}"
    rounded: "{rounded.control}"
    padding: ".2rem .9rem"
    width: "10rem; a third of the row on phones"
    height: "46px; 56px on phones and touch tablets"
  brew-day-link-clear:
    backgroundColor: "{colors.ok-bg}"
    textColor: "{colors.ok-ink}"
    border: "2px solid {colors.ok-line}"
  brew-day-link-waiting:
    backgroundColor: "{colors.amber-soft}"
    textColor: "{colors.amber}"
    border: "2px solid {colors.amber-line}"
  brew-day-link-error:
    backgroundColor: "{colors.alarm-red}"
    textColor: "#ffffff"
    border: "2px solid {colors.error-line}"
  brew-day-link-not-connected:
    backgroundColor: "{colors.lamp-off}"
    textColor: "{colors.ink}"
    border: "2px dashed {colors.stale}"
  alarm-line:
    backgroundColor: "{colors.amber-soft}"
    textColor: "{colors.amber}"
    border: "2px solid {colors.amber-line}"
    padding: ".45rem 2rem"
  alarm-line-error:
    backgroundColor: "{colors.alarm-red}"
    textColor: "#ffffff"
    border: "2px solid {colors.error-line}"
  offline-bar:
    backgroundColor: "{colors.amber-soft}"
    textColor: "{colors.amber}"
    border: "0 0 2px {colors.amber-line}"
  guidance:
    backgroundColor: "{colors.surface-muted}"
    textColor: "{colors.ink}"
    border: "1px {colors.line}"
    rounded: "{rounded.notice}"
  receipt:
    typography: "{typography.receipt}"
    textColor: "{colors.accent}"
---

# Design System: BrewScribe

## Overview

**Creative North Star: "Brew Day panel journal"**

Dark slate panels, black input faces, blue actions and clear warning states
connect the journal to the Brew Day dashboard. The chronology remains visible;
one recording step is open at a time. Its readings, recipe quantities and notes
remain the working content, not equipment controls or decorative statistics.

The theme is Brew Day's. Its reference is Brew Day's current design record,
`C:\src\personal\craftbeerpi4-ui-graphs\design\brewday\DESIGN.md`, with
`brew-day.css` beside it (branch `brewday-graphs`). `craftbeerpi4-ui-impeccable`
holds an older copy; don't use it.

This document records the implemented isolated preview. The human selected
the chronological structure; visual details remain provisional for human review.
It does not authorize installation or claim an approved visual composition.

**Key Characteristics:**
- Familiar step names and recognizable recorded-entry summaries.
- Readable numeric values with explicit units.
- Distinct unsaved, local-save and server-receipt states.
- Detailed setup and explanations subordinate to recording controls.

**Settled decisions** (change these only with the brewer's agreement):
- The saved-brews button is **Past brews**.
- BrewScribe makes no sounds. It says so: "Sounds come from the Brew Day tab".
- A stage you choose yourself (Previous, Next, the step list, HLT treatments,
  RECORD or a Brew Day link) is kept until CraftBeerPi moves to its next step;
  then the recipe is followed again.
- Saved entries are never edited or deleted. Undo, Correct… and Withdraw add
  new entries that point at the old one; the report and summaries use the
  latest standing value.
- Previous and Next sit together, either side of the stage's name, in the
  middle of the top bar, away from Brew Day.
- Brew Day stays the same size as the buttons beside it and stands out by
  colour: its colour says what's waiting in Brew Day.
- The vessel shows only where it matters: beside Total volume and on
  additions, each with **Change**. pH and gravity are saved in the stage's
  vessel.
- Slider handles show before there's a reading, not only after a click.
- The finished-brew report is the brewer's log sheet, filled in, never a list
  of saves. It is dark on screen and white paper when printed.

## Colors

The palette shares Brew Day's slate surfaces, blue selection/action family,
black input faces, amber for attention and red for errors.

### Primary

- **Blue:** selected navigation, save actions, links and focus indicators.
  Filled actions use white text (`action`, lighter `action-hover` on hover);
  links and focus use the lighter blue `accent`.

### Neutral

- **Off-white:** ordinary text, readings and headings.
- **Slate-tinted secondary text:** supporting labels and recorded-entry summaries.
  Placeholder text, where any remains, uses the dimmer `placeholder` grey.
- **Dark canvas, raised slate panels and black faces:** separate page, working
  surfaces and editable observations. Secondary buttons and the step list lift
  to `surface-hover` on hover.
- **Slate rules:** separate chronological steps and related field groups.
- **Guidance boxes:** raised slate with a thin slate border, and no coloured
  stripe down one side. Stage guidance, the
  pH-reminder-is-off note, "Server clock not verified", the Start panel's
  explanation and "Start a brew log above" use it.

### State

- **Amber is for things that need you:** a prompt or alarm waiting in Brew Day
  (in the alarm line and on the Brew Day button),
  BrewScribe's server out of reach (the offline bar), unsaved fields and other
  drafts, entries waiting to send, a recipe not being followed, a server clock
  known to be out of sync, a reminder status that can't be read, and the
  wrong-vessel warning. Text is light amber (`amber`) on dark amber
  (`amber-soft`), edged in `amber-line`. Guidance, "clock not verified", the
  Finish button and a probe whose oldest readings CraftBeerPi has already
  deleted are not amber (the critique: amber everywhere stops meaning
  anything).
- **Light red on dark red:** actual errors, with explicit corrective text, edged
  in `error-line`. A Brew Day error in the alarm line, and the Brew Day button
  while an error comes first there, use Brew Day's own `alarm-red` with white
  text.
- **Green only means "nothing waiting in Brew Day":** the Brew Day button with
  no alarms, in Brew Day's all-clear colours (`ok-bg`, `ok-ink`, its tick in
  Brew Day's running green `run`), edged in `ok-line`. Nothing else is green,
  except the recipe targets in the finished-brew report's graphs and key.
- **Grey with a dashed edge means "can't see Brew Day":** the Brew Day button
  on Brew Day's unlit-lamp grey (`lamp-off`), edged in its `stale` grey.
- Every colour has words and a shape with it, for colour-blind eyes and glare.
- Do not borrow the dashboard's red PV / green SV semantics for manual pH,
  gravity or volume entry. BrewScribe does not operate the brewing equipment.

## Typography

The family choices follow Brew Day: Barlow for body copy and Barlow Condensed
for headings and buttons. Brew Day's licensed font files are bundled under
`web/fonts`, including their copyright and SIL Open Font License notices, and
cached by the offline shell. Segoe UI / Arial Narrow remain loading fallbacks.
The logger does not require a Google Fonts request or a live network.
Step titles are bold and larger than field-group labels. Actual numbers use
tabular numerals.

The desktop reading scale is larger than body text, while independent sample
temperatures remain visually secondary. Narrow-screen values use a larger
scale still (1.75rem). Supporting copy uses the smaller body variant, not
smaller interactive controls.

`style.css` uses 17 sizes. By role:

| Role | Sizes |
| --- | --- |
| Stage title, page title | 2rem; 1.75rem (1.65rem on phones) |
| Reading boxes | 1.75rem (1.5rem on a monitor); sample temperatures 1.2rem (1.1rem) |
| Section headings | 1.4rem (h2); 1.2rem (reading-group legends) |
| Alarm title | 1.25rem, capitals, `pH` kept lower-case |
| Receipt, step list, stage name in the top bar | 1.1rem; 1.05–1.15rem |
| Body, labels, buttons | 1rem; slider nudges 1.35rem |
| Small text: guidance, errors, captions | .9rem, .875rem, .85rem |
| Badges and tiny captions | .8rem; eyebrow .75rem |

That is more sizes than a tight scale needs; merging .85/.875/.9rem and
1.05/1.1/1.15rem is a later tidy-up, not a rule.

## Layout

The page is bounded by a maximum width of `1440px`. Ordered step headings run
vertically; an open panel contains a single shared recording editor. Earlier
steps fold to one line each, with the values saved there (no count, no cap), not
invented completion states.

The open stage is the first thing seen: on load, on `#now`, and when the page
follows the recipe to a new step, it scrolls to sit just under the sticky top,
with the step before it as one line of context. Its title is BrewScribe's stage
("2 · Early mash"), with "CraftBeerPi step: Saccharification" under it, then
"Saved here: pH 5.42, 2:28 PM. All on the server." when anything is saved there.

At `1001px` and above, three reading groups occupy the left of a `2.2fr / 1fr`
working grid. The right contains explicit recipe additions, a visible note
form, and manual additions. Routine guidance follows the actual input fields;
HLT preparation and mash pH adjustment each keep shortcuts and their shared
amount/Save form together. Initial salts are not promoted as mash adjustments.
The HLT form has a local return to the stage you came from. Detailed preferences
and target explanations remain inside More rather than above the entry controls.

Below the desktop boundary the work stacks in the same reading order as a
monitor: stage notices, the shortcuts to each reading, the readings, the note,
then additions. In the mash that puts pH before the acid form ("Mash pH first, then
acid actually added"). HLT preparation keeps its treatments first, since they
are that stage's main work.

At `1000px` and below, the top's first row (Current brew, Past brews, and
Brew Day at the far right) scrolls away. The stage row under it stays: ‹
Previous, the stage's name and Next › as one group in the middle.
At `540px` and below, Brew Day takes an equal third of the first row, and
Previous and Next become arrow buttons at the row's edges, either side of the
name (their words stay for screen readers); the alarm line compacts (see
below). The pinned Save row keeps to two lines: Save, its Undo or Correct…, and
Clear (or Undo clear) at the far end; then where it goes, or the receipt in at
most two lines. On a screen under `560px` tall, such as a phone on its side,
CraftBeerPi's alarm message and that receipt get one line each.

**The Current Work Rule.** Make the open step recognizable and keep its real
controls exposed. Do not place essential current controls inside a closed
disclosure merely to reduce the page height.

## Elevation & Depth

This is a flat working interface. Slate surfaces, spacing and thin rules
separate the work; decorative shadows are not part of its vocabulary.
Sticky navigation and the active form's save row have functional stacking
levels. Only the form being edited receives the sticky secondary save action;
Save readings then stops sticking but stays in place (no blank band).
The navigation keeps Previous and Next visible while scrolling.
The offline bar and the Brew Day alarm line stick with the navigation as one
block. That block's measured height, less the first row that scrolls away on
narrow screens, sets the save row's offset.

## Shapes

Controls use gently curved corners. Notices and secondary containers retain
their own established corner sizes. The chronological list is separated by
rules rather than a collection of nested cards. Visible interactive targets are
at least `44px` tall on a monitor. On phones and touch tablets they are `56px`,
about 9 mm, for wet fingers (46px is about 7 mm on a phone).

## Components

### Buttons

Primary save actions are blue with white text. Secondary choices use raised
slate faces with light text. Quiet actions use underlined light-blue text,
not unlabeled icons: **Follow recipe** in the top bar, **Change** beside a
vessel's name, Add note, Clear. Previous and Next carry an arrow beside their
word; on a phone only the arrows show, either side of the stage name they move
between.
Hover and visible keyboard focus preserve the distinction between an action
and supporting text. **Finish brew day…** is a blue action button, so it's easy
to spot when the brew is over. It sits in the brew's header, well away from
Save, and still asks before finishing, because a finished brew is read-only.
Withdraw, inside the Correct dialog, keeps an amber outline.

A recipe addition already recorded reads "✓ Recorded: Magnum · 1.00 oz",
greyed but focusable; pressing it again does nothing. After a one-click record
the cursor stays on that button.

### Reading inputs

Group labels identify volume, gravity and pH. Units stay beside the numeric
fields; independent sample-temperature fields remain associated with their
own readings. Fine adjustments follow the direct-entry inputs.
Empty boxes stay empty: no example numbers that could pass for readings. A
usual range goes in the label instead ("pH · most mashes 5.3–5.5", Bru'n
Water's figure), and "Last saved here: 5.42, 2:28 PM" sits above the boxes.
Slider handles show from the start. Before there's a
reading the handle is a hollow ring resting at the slider's usual starting
value (pH 5.4, 68 °F, 5 US gal and so on), and the box stays empty: an
untouched slider is never a reading. Tapping the ring enters that starting
value; dragging enters wherever it stops. Once there's a value the ring fills.
Where a reading group has less than about 340px (each third of a monitor), the
sample temperature goes under its reading rather than squeezing its label.
Gravity exposes SG, Brix and Plato in that keyboard and visual order, with
consistent input sizes and one shared slider. The nearby status identifies the
entered value and scale; calculated equivalents remain display-only. Longer
conversion assumptions are available in a disclosure. An error in a linked
field spans the gravity group rather than wrapping inside a narrow input column.
Calculated SG uses exactly three decimal places; calculated Brix and Plato up
to three, without trailing zeros.
Manually entered originals retain their precision; formatting does not rewrite
observations. Save with every box empty marks no box; it says "Enter a volume,
gravity or pH reading first" and puts the cursor in the stage's first reading.

### Vessel

Each stage has one vessel, and every reading and addition saved there goes in
it. It is named only where it matters: under **Total
volume** ("In Mash Tun") and in the addition form ("Into Mash Tun"), each with
**Change**. Change opens the Vessel list in that place, with the cursor in it.
pH and gravity have no vessel control of their own.

When BrewScribe can't tell the stage's vessel (no equipment roles, no recipe
kettle, or two vessels with one name), the list is already open under Total
volume and additions say "No vessel chosen yet". Once a vessel is picked from
the list, the list stays open for the rest of that stage, so the arrow keys
can move through it; on another stage it closes if that stage's vessel is
known. At transfer, the suggestion is the vessel the wort came from, and the
note under Total volume says to change it if you measured the one it went
into: BrewScribe doesn't guess where the wort went.

### Step navigation

Each closed step has a keyboard-operable heading button with an associated
panel and explicit expanded state. Opening a step exposes the same working
editor without duplicating form controls; each stage keeps one worksheet and
one draft, however it was reached. Previous and Next live in the sticky app
navigation, outside the long worksheet, as one group in the middle: ‹
Previous, the stage's name, Next ›, with Brew Day
apart at the right end. The name's slot keeps one width, so the buttons stay
put from stage to stage; on a monitor the slot also says whether the page is
following the recipe. The group disappears while browsing or
reviewing saved days, preserves per-stage drafts, and never advances
CraftBeerPi. Whether the page is following the recipe is said in words ("●
Following the recipe", "Here until the recipe moves on", "Not following the
recipe"), with one **Follow recipe** button to go back to it.

### Brew Day link and alarm line

BrewScribe runs in its own tab beside Brew Day. **Brew Day**, with Brew Day's
own box-and-arrow "opens a tab" mark, ends the navigation as a link the same
size as the buttons beside it, with a small icon and caption under its name.
It stands out by colour, coloured as Brew Day's own title bar is, and the icon
and caption say the same thing without colour:

- green with a tick, "no alarms": nothing waiting in Brew Day;
- amber, "2 waiting": something waits there, with the first item's icon (a
  bell for a prompt, a triangle for a warning);
- red with white text and a triangle, "2 waiting": an error comes first;
- grey with a dashed edge, "not connected": BrewScribe can't see Brew Day's
  alarms;
- slate, "checking…": while it first looks.

Name and caption take two lines, never three. It sits at the far right, apart
from Previous and Next; on a phone it takes an equal third of the first row.

The alarm line sits directly under the navigation and shows one item at a time,
in Brew Day's title-bar order, the most urgent first: errors (Brew Day's red);
then, in amber, a
timer that has run out; what the brew waits on, a question sent as a warning
(a hop to add, Resume brew?, the hold before the boil) or the current step's
own question (the sparge's, a NotificationStep's); warnings without buttons;
and last whatever holds nothing up, BrewScribe's reminders among them. Oldest
first within each. So the two tabs show the same thing first, and a hop alert
never waits behind a reminder. Each has Brew Day's icon (a bell for a prompt, a
triangle for a warning) and a 2px border. The title is in the heading face, in
capitals with "pH" kept lower-case, then the message in body text. Actions sit
at the right on desktop and share the full width on phones.

- **Record**, with the stage name beneath it, appears for reminders that ask
  for a reading. Once that reading is saved it becomes "✓ pH 5.42 recorded
  2:28 PM": the prompt still waits in Brew Day, but there's nothing left to
  record. With no brew in progress, Record goes to the Start panel and says why.
- **Record** on a hop alert opens Boil (Before boil for first-wort hops) at that
  hop's recipe button. It records nothing by itself.
- **OK** hides an error or warning in this tab only. An OK in Brew Day takes
  it, and its copies in the same words, out of BrewScribe too, even from a tab
  that was asleep when the OK came (logger.18).
- **Answer in Brew Day** switches tabs; BrewScribe answers nothing itself.
- "N more waiting: titles" is a full-width toggle that opens the list, each
  item with its own Record or OK.
- If the link to Brew Day drops, what was showing stays, greyed, under "Can't
  see Brew Day's alarms since 2:41 PM", so an old prompt isn't taken for live.

The line is announced once and never disappears on a timer. Hop alerts and
Brew Day timers that run out arrive as prompts and show here the same way.
The line is silent: Brew Day and the brewhouse monitor make the sounds, and the
status line under the server's says "Sounds come from the Brew Day tab". On a
phone the icon shrinks and CraftBeerPi's message is cut to three lines (one on
a short screen); Brew Day shows all of it.

BrewScribe's own reminders in Brew Day (titles starting "BrewScribe: ") stay
up through STOP, START and a failed step, and through NEXT while they still
apply, so they are never withdrawn and asked again. Their OK, a reset, another
recipe, or the brew moving past their stage takes them down (logger.15).

### Offline bar

When BrewScribe's server can't be reached, an amber bar in the sticky top says
so, with **Retry now**: a save made then stays on this device until it's back,
and isn't taken for one on the server.

### Brew header

The brew's name, then its state in words beside a dot, not in a box: blue
"● In progress", amber "● Interrupted" (it needs resuming), grey otherwise.
**Finish brew day…** is the blue button at the right, or under the name on a
phone.

### Temperature logs

One line above the brew says whether CraftBeerPi's temperature logs are being
saved for this brew. CraftBeerPi keeps only the newest log files for each
probe, so on a long brew, or a simulator running faster than real time, the
start of a probe's log can be deleted before Finish copies it. Then the line
says so plainly, "Temperatures from the start of this brew are gone…", and
that Finish still saves the rest with every entry. It isn't amber: nothing
can bring those readings back, and nothing needs doing now. Anything else
wrong with the logs (no log file, an unknown unit) stays amber.
**Source details** lists each probe once, with everything known about it
("Mash Tun · °F · log file found · start of this brew already deleted"), and
says how to keep more: raise "Old log files kept" (SENSOR_LOG_BACKUP_COUNT) in
CraftBeerPi's settings.
The finished-brew report uses the same words in the past tense, with each
log's start time.

### Notes

The open step has a visible textarea and its own save action. A note does not
require a vessel. An unsaved note has nearby warning text; a success receipt
does not remain beside newly typed content.

### Receipts

A large receipt sits beside Save, in words, naming the vessel, stage and time:
"✓ Saved · pH 5.42 in Mash Tun · Early mash · 2:28 PM · on the server", or
"◷ Saved on this device · pH 5.42 in Mash Tun · Early mash · 2:28 PM · sends
when connected".
For 10 seconds **Undo** sits beside it (it withdraws the entry and puts the
typed values back if their boxes are still empty), then **Correct…**. Receipt
numbers appear only in Recent activity, which also offers Correct… on each
standing entry of an open brew and marks replaced and withdrawn ones. **Clear**
sits at the far end of the save row, away from Save. For 10 seconds after a
clear, **Undo clear** takes its place: there's nothing left to clear, and typing
again brings Clear back. Short phone states remain intact rather than breaking
inside a word.

### Finished-brew report

The report is the brewer's brew log sheet, filled in: planned beside brewed, a
timeline of the key readings over continuous vessel temperature lines, then
the rest in brewing order. It is one HTML file with its styles, graphs and
fonts inside it, and no scripts (`cbpi4_BrewScribe/report.py`, styles in
`report.css`). On screen it uses the dark palette below, like the rest of the
app. Printed, it is always the white paper sheet, whichever screen it was
printed from. Layout, type and wording are the same in both; only the colours
change.

**Page order:** the header's form fields; the simulator note (only when
CraftBeerPi's clock ran more than 5 % off real time); **Targets**; **Timeline
and temperatures**; **Malt and adjuncts**, **Liquor**, **Mash and sparge
schedule**, **Mash readings**; **Boil schedule**, **Kettle boil**, **Knock
out**; **Notes**; **About this record**, ending with the collapsed entry log;
the footer "BrewScribe <version> · brew log". Wider than 1100px, malt, liquor,
the mash schedule and mash readings interlock in two columns, and so do the
boil schedule, kettle boil and knock out. At 1100px and narrower everything is
one column, and the targets go 2 across. At 760px and narrower the header goes
2 across and step names leave the ribbon. At 640px and narrower (phones) the
targets stack Planned above Brewed, cards go two across without leaders,
schedules become short lines, graphs are 6.5rem tall and the axis shows every
other tick. Nothing scrolls sideways from 334px up.

**Colours.** The paper colours are the defaults; the dark ones replace them
only inside `@media screen`, so a printout never sees them. The seven palette
colours from `faint-line` to `hatch-light` exist for the report.

| What | Screen (dark) | Print (paper) |
| --- | --- | --- |
| Page | `paper` #0f161d | #ffffff |
| Text | `ink` #e8eef3 | #14202b |
| Secondary text | `muted` #b6c3cf | #3d4a57 |
| Grey text: units, "Not recorded" | `placeholder` #8b9cad | #5a6774 |
| Box rules (1.5px) and card edges | `control-line` #6f8194 | #2b3a48 |
| Table rules | `line` #2a3b4b | #b4bec8 |
| Faint rules | `faint-line` #223140 | #dfe5ea |
| Box heading bars | `surface-muted` #1e2b37 | #e4eaf0 |
| Table header rows | `surface` #17212b | #eef2f6 |
| Cards | `surface` #17212b | #ffffff |
| Shading behind the simulator note and step boxes | `surface` #17212b | #f5f7f9, every other step box #eef2f6 |
| Graph windows | `face` #030609 | #ffffff |
| Graph window edge | `graph-edge` #1a2530 | #8d99a6 |
| Grid lines | `grid` #16202a | #e3e8ed |
| Measured temperature | `measured` #ff4b3e | #c62828 |
| Recipe target | `run` #3ddc6f | #2e7d32 |
| Boil point, dashed | `placeholder` #8b9cad | #5a6774 |
| Step lines, dashed | `control-line` #6f8194 | #9aa6b2 |
| Leaders from cards | `placeholder` #8b9cad | #3d4a57 |
| Reading dots | `ink` #e8eef3 | #14202b |
| "No log" | `no-log` #22303d | #e6eaee |
| "Left out" hatching | `hatch-dark` #0b1117 and `hatch-light` #1b2733 | #ffffff and #dde3e9 |
| Entry log link | `accent` #8cc2ff | none: the entry log doesn't print |

The dark measured red and target green are the red and green CraftBeerPi's
brew-day screen uses for measured and set temperatures.

- **Red for measured, green for targets,** in the graphs and the key only,
  with a grey dashed line for the boil point. Differences ("7.1 gal under") are
  in the ordinary text colour. Nothing on the report is amber: nothing needs
  doing once the brew is finished. The only blue is the entry log link.
- **Boxes:** a 1.5px rule all round and a shaded heading bar in Barlow
  Condensed 700 capitals (1.05rem, letter-spacing .08em), with an optional
  plain aside on the right. No side stripes, and no small label above a
  heading.
- **Header:** form fields, small capital labels left of the filled-in values,
  each on a ruled line, as on the paper sheets.
- **Graphs** go in brewing order, by the role of the recipe steps that control
  each vessel: the liquor vessel (a sparge step's), the mash vessel (mash-in
  and mash steps), the boil vessel (the boil step, and the whirlpool and
  message steps after it), then any others in the manifest's order. On the
  simulators that is HLT, Mash Tun, Boil Kettle.
- **Hatched** means "Left out": a quiet stretch taken out of the graphs. **Grey**
  means "No log": no log rows there.
- **≈** marks an SG worked out from refractometer Brix, explained once under
  the graphs.
- **"Nothing recorded"** stands in place, in grey, wherever a stage or step
  has nothing saved, so the gap shows where it happened.
- **Type:** Barlow for text, Barlow Condensed for labels, headings and figures,
  embedded as `data:` URLs (the page's policy is `default-src 'none';
  style-src 'unsafe-inline'; font-src data:`). Figures use tabular numbers.
  The smallest text is .75rem on screen and 7.5pt in print.
- **Print:** Letter, 12mm margins, root font 13.5px, the one-column layout.
  The timeline starts a new page and its cards, graphs and axis never split;
  headings stay with what follows; small boxes don't split; schedules split
  only between rows. The entry log is hidden. `html` gets
  `print-color-adjust: exact` (and `-webkit-print-color-adjust: exact`), which
  every element inherits, so a printout looks the same whatever the browser's
  "Background graphics" setting.
- **Quiet stretches:** one setting, `LEAVE_OUT_QUIET_STRETCHES` in
  `report_data.py`. On, the default, quiet stretches are left out and hatched.
  Off, the graphs show the whole log on one scale, with nothing hatched.

#### How the derived numbers are worked out

These rules keep the numbers the same from build to build:

- Reached means within 0.5 °F of the target.
- Held means within 2 °F, until the vessel has been outside that range for 2
  minutes.
- Quiet stretches over 2 hours are left out and hatched, keeping 15 minutes on
  each side. One setting shows the whole log instead.
- Times are rounded down to the minute, and durations are differences of those
  times.

## Do's and Don'ts

### Do:
- **Do** keep actual quantities, units and destinations recognizable.
- **Do** distinguish current work from earlier recorded entries.
- **Do** keep free-form notes visible in the open step.
- **Do** keep uncertainty visible without making every explanation primary.
- **Do** keep amber for what needs attention.

### Don't:
- **Don't** use a saved-state appearance for unrecorded fields.
- **Don't** imply physical completion from a recording checkpoint.
- **Don't** replace explicit recipe quantities with decorative metrics.
- **Don't** hide the current form's essential controls to achieve density.
- **Don't** answer or retire a Brew Day prompt from BrewScribe; only Brew Day does.
- **Don't** put example numbers in empty reading boxes.
- **Don't** edit or delete a saved entry; add a correction or a withdrawal.
