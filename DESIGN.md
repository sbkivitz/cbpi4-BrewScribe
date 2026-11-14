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
  Brew Day's running green `run`), edged in `ok-line`. Nothing else is green.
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
