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

This document describes how BrewScribe looks and behaves: its colours, type,
layout, components and states, the finished-brew report, and the rules behind
the report's derived numbers. The design tokens above are the source values;
the page's styles are in `cbpi4_BrewScribe/web/style.css` and the report's in
`cbpi4_BrewScribe/report.css`.

## Overview

BrewScribe is a working journal for a brew day. The brew's stages run down the
page in brewing order, and one stage is open at a time. Its readings, recipe
quantities and notes are the working content; there are no equipment controls
and no decorative statistics.

BrewScribe runs in its own browser tab beside Brew Day, a dashboard page for
CraftBeerPi's web interface (see the README), and shares its dark theme: slate
panels, black input faces, blue actions, amber for attention and red for
errors.

**Key characteristics:**
- Familiar step names and recognisable summaries of what was recorded.
- Readable numbers with explicit units.
- Unsaved, saved-on-this-device and saved-on-the-server states that never look
  alike.
- Setup and long explanations kept below the recording controls.

**Core behaviour:**
- The saved-brews view is **Past brews**.
- BrewScribe makes no sounds, and says so: "Sounds come from the Brew Day tab".
- A stage you choose yourself (Previous, Next, the step list, HLT treatments,
  RECORD or a stage link) stays open until CraftBeerPi moves to its next step;
  then the recipe is followed again.
- Saved entries are never edited or deleted. Undo, Correct… and Withdraw add
  new entries that point at the old one; the report and summaries use the
  value that stands.
- Previous and Next sit together, either side of the stage's name, in the
  middle of the top bar, away from the Brew Day button.
- The Brew Day button is the same size as the buttons beside it and stands
  out by colour: its colour says what is waiting in Brew Day.
- The vessel shows only where it matters: beside Total volume and on
  additions, each with **Change**. pH and gravity are saved in the stage's
  vessel.
- Slider handles show before there's a reading.
- The finished-brew report is a brew log sheet, filled in, never a list of
  saves. It is dark on screen and white paper when printed.

## Colors

The palette shares Brew Day's slate surfaces, blue selection and action
colours, black input faces, amber for attention and red for errors.

### Primary

- **Blue:** selected navigation, save actions, links and focus indicators.
  Filled actions use white text (`action`, lighter `action-hover` on hover);
  links and focus use the lighter blue `accent`.

### Neutral

- **Off-white:** ordinary text, readings and headings.
- **Slate-tinted secondary text:** supporting labels and summaries of recorded
  entries. Placeholder text, where any remains, uses the dimmer `placeholder`
  grey.
- **Dark canvas, raised slate panels and black faces:** the page, the working
  surfaces and the editable fields. Secondary buttons and the step list lift
  to `surface-hover` on hover.
- **Slate rules:** separate the stages and related groups of fields.
- **Guidance boxes:** raised slate with a thin slate border, and no coloured
  stripe down one side. Stage guidance, the note that the pH reminder is off,
  "Server clock not verified", the Start panel's explanation and "Start a brew
  log above" use it.

### State

- **Amber is for things that need you:** a prompt or alarm waiting in Brew Day
  (in the alarm line and on the Brew Day button), BrewScribe's server out of
  reach (the offline bar), unsaved fields and other drafts, entries waiting to
  send, a recipe not being followed, a server clock known to be out of sync, a
  reminder status that can't be read, the wrong-vessel warning, and another
  brew begun in a log that already holds one. Text is
  light amber (`amber`) on dark amber (`amber-soft`), edged in `amber-line`.
  Guidance, "clock not verified", the Finish button and a probe whose oldest
  readings CraftBeerPi has already deleted are not amber: amber used for
  routine things stops meaning "look now".
- **Light red on dark red:** actual errors, with text that says how to put
  them right, edged in `error-line`. A Brew Day error in the alarm line, and
  the Brew Day button while an error comes first there, use Brew Day's own
  `alarm-red` with white text.
- **Green only means "nothing waiting in Brew Day":** the Brew Day button with
  no alarms, in Brew Day's all-clear colours (`ok-bg`, `ok-ink`, its tick in
  Brew Day's running green `run`), edged in `ok-line`. Nothing else is green,
  except the recipe targets in the finished-brew report's graphs and key.
- **Grey with a dashed edge means "can't see Brew Day":** the Brew Day button
  on Brew Day's unlit-lamp grey (`lamp-off`), edged in its `stale` grey.
- Every colour comes with words and a shape, for colour-blind eyes and glare.
- Readings typed by hand never borrow the dashboard's colours for measured
  (red) and target (green) temperatures. BrewScribe does not operate the
  brewing equipment.

## Typography

Barlow is used for body text, and Barlow Condensed for headings and buttons,
as in Brew Day. The font files are bundled in `web/fonts`, with their
copyright notices and SIL Open Font License, and cached for offline use.
Segoe UI and Arial Narrow are fallbacks while they load. No font is loaded
from the internet. Step titles are bold and larger than field-group labels.
Numbers use tabular figures.

On a monitor, readings are larger than body text, and the separate sample
temperatures stay visually secondary. On narrow screens readings are larger
still (1.75rem). Supporting text uses the smaller body size; interactive
controls never shrink with it.

`style.css` uses these sizes, by role:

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

## Layout

The page is at most `1440px` wide, or `1848px` from `1600px` up, where the
brew log takes a `24rem` column beside the worksheet (see Brew log). The
stages run down the page in order; the
open stage holds a single shared recording form. Other stages fold to one line
each, showing every value saved there (no count, no cap) and never a
completion state that wasn't recorded.

The open stage is the first thing seen: on load, on `#now`, and when the page
follows the recipe to a new step, it scrolls to sit just under the sticky top,
with the stage before it as one line of context. Its title is BrewScribe's
stage ("2 · Early mash"), with "CraftBeerPi step: Saccharification" under it,
then "Saved here: pH 5.42, 2:28 PM. All on the server." when anything is saved
there.

At `1001px` and wider, the three reading groups take the left of a
`2.2fr / 1fr` grid. The right holds the recipe's additions, a visible note
form, and manual additions. Routine guidance follows the fields; HLT water
prep and mash pH adjustment each keep their shortcuts beside their shared
amount and Save form. Initial salts are not offered as mash adjustments. The
HLT form has a link back to the stage you came from. Preferences and target
explanations stay inside More, below the entry controls.

Below that width the work stacks in the same reading order as on a monitor:
stage notices, the shortcuts to each reading, the readings, the note, then
additions. In the mash that puts pH before the acid form ("Mash pH first, then
acid actually added"). HLT water prep keeps its treatments first, since they
are that stage's main work.

At `1000px` and narrower, the top's first row (Current brew, Past brews, and
Brew Day at the far right) scrolls away. The stage row under it stays: ‹
Previous, the stage's name and Next › as one group in the middle. At `540px`
and narrower, Brew Day takes an equal third of the first row, and Previous and
Next become arrow buttons at the row's edges, either side of the name (their
words stay for screen readers); the alarm line becomes compact (see below).
The pinned Save row keeps to two lines: Save, its Undo or Correct…, and Clear
(or Undo clear) at the far end; then where it goes, or the receipt in at most
two lines. On a screen less than `560px` tall, such as a phone on its side,
CraftBeerPi's alarm message and that receipt get one line each.

**The current-work rule:** make the open stage recognisable and keep its real
controls in view. Never hide essential controls inside a closed disclosure
just to make the page shorter.

## Elevation and depth

This is a flat working interface. Slate surfaces, spacing and thin rules
separate the work; there are no decorative shadows. The sticky navigation and
the active form's Save row have stacking levels because they stay on screen.
Only the form being edited gets the sticky Save row; Save readings then stops
sticking but stays in place, with no blank band. The navigation keeps Previous
and Next visible while scrolling. The offline bar and the alarm line stick
with the navigation as one block. That block's measured height, less the first
row that scrolls away on narrow screens, sets the Save row's offset.

## Shapes

Controls have gently rounded corners; notices and secondary containers have
their own corner sizes (see `rounded` above). The stages are separated by
rules, not by nested cards. Interactive targets are at least `44px` tall on a
monitor. On phones and touch tablets they are `56px`, about 9 mm, for wet
fingers.

## Components

### Buttons

Primary save actions are blue with white text. Secondary choices use raised
slate faces with light text. Quiet actions use underlined light-blue text,
never unlabelled icons: **Follow recipe** in the top bar, **Change** beside a
vessel's name, Add note, Clear. Previous and Next carry an arrow beside their
word; on a phone only the arrows show, either side of the stage name they move
between. Hover and visible keyboard focus keep actions distinct from
supporting text.

**Finish brew day…** is a blue action button, so it's easy to find when the
brew is over. It sits in the brew's header, well away from Save. It opens
BrewScribe's own dialog, because a finished brew is read-only. When the volume
in the boil kettle or the OG isn't saved at Final volume / transfer, an amber
notice lists what's missing, the OG first, with what the report will do
without it, and anything typed but not saved; the blue button records them,
with the cursor in the first missing box, the slate one finishes without them,
and a quiet Cancel changes nothing. When both are saved, the dialog shows
them, the blue button finishes, and the cursor starts on Keep recording. When
the dialog is taller than the screen, it opens at its heading, with the cursor
there, so what's missing is read first. It always says that finishing closes
the log for good. On a phone the blue and slate buttons are full width, with
Cancel centred under them. Withdraw, inside the Correct dialog, has an amber
outline.

A recipe addition already recorded reads "✓ Recorded: Magnum · 1.00 oz",
greyed but focusable; pressing it again does nothing. After a one-click record
the cursor stays on that button.

### Reading inputs

Group labels name volume, gravity and pH. Units stay beside the numbers; each
sample-temperature field stays with its own reading. Fine adjustments follow
the fields for direct entry.

Empty boxes stay empty: no example numbers that could pass for readings. A
usual range goes in the label instead ("pH · most mashes 5.3–5.5", Bru'n
Water's figure), or the brew's own target when it has one ("pH · recipe
target 5.2", the `mash_ph_target` of CraftBeerPi's recipe; never the recipe
file's mash pH, which is BeerSmith's mash profile's), and "Last saved here:
5.42, 2:28 PM" sits above the boxes. At Final volume / transfer the Gravity
label carries the recipe's planned OG ("planned OG 1.049"), a muted line under
it says to take the OG from the cooled wort going into the fermenter, and once
an OG is saved, Last saved here gains a second line in the report's words: "4
points over the planned 1.049". That stage's guidance box lists the recipe
file's yeasts, one to a line, in the report's words without the attenuation:
"Yeast: Cablecar (Imperial Yeast L05): liquid, 2.0 pkg, ferments 55–65 °F".
It's the ordinary guidance box, with no colour or control of its own; with no
recipe file, or no yeast in it, the stage shows no box.

Slider handles show from the start. Before there's a reading the handle is a
hollow ring resting at the slider's usual starting value (pH 5.4, 68 °F,
5 US gal and so on), and the box stays empty: an untouched slider is never a
reading. Tapping the ring enters that starting value; dragging enters wherever
it stops. Once there's a value the ring fills. Where a reading group has less
than about 340px (a third of a monitor), the sample temperature goes under its
reading rather than squeezing its label.

Gravity shows SG, Brix and Plato in that order, on screen and for the
keyboard, with matching input sizes and one shared slider. The status beside
it names the value and scale entered; the calculated equivalents are display
only. Longer conversion notes are in a disclosure. An error in a linked field
spans the whole gravity group rather than wrapping inside a narrow column.
Calculated SG has exactly three decimal places; calculated Brix and Plato up
to three, without trailing zeros. Typed values keep their own precision.
Save with every box empty marks no box; it says "Enter a volume, gravity or
pH reading first" and puts the cursor in the stage's first reading.

#### Sparge water

At Sparge water the volume group asks for the sparge water, not a vessel's
total: its legend reads "Sparge water" and its vessel row "From HLT". The
HLT's two levels come first, in a group of their own with a short legend,
"HLT level": **Before the sparge** and **After the sparge**. Each label is
whole on its own for screen readers that never read the legend ("HLT level
before the sparge (US gal)"), and the unit sits beside each box. The two stand
side by side where the group has about 340px, one under the other where it
hasn't, as sample temperatures do. The boxes are at least 44px tall, have no
sliders and stay empty. The stage's Volume unit applies to both and to the
result.

A live line under the levels, in the calculation style, works out the sparge
water as it's typed: "Sparge water 5.4 US gal: 10.0 before the sparge less 4.6
after." The levels show as typed, and the result has as many decimals as the
more precise of them. A level after that isn't lower is said at its box once a
level box is left (or at Save), never while it's still being typed, and it
goes as soon as the levels are put right: "The level after the sparge should
be lower than before it. If water went into the HLT during the sparge, type
the sparge volume instead."

The two levels come at different moments, so the level before can be given on
its own, here or in Brew Day's box on the "HLT level before the sparge"
reminder, and BrewScribe's server keeps it until the level after:

- With only the level before typed, the line says what Save does: "Save now and
  BrewScribe keeps this level until the sparge ends. Then add the level after
  the sparge here or in Brew Day." Save keeps it and saves the stage's other
  readings; the receipt beside Save reads "✓ Kept · HLT 10.0 US gal before the
  sparge · Sparge water · 12:40 PM · on the server", short enough for a
  phone's two lines, with no Undo, as a new level replaces it.
- A kept level shows in the Before box, in its own unit, whenever nothing is
  typed there, on every device. It's drawn in as the page is drawn, and a new
  kept level replaces the one shown, but never one the brewer has emptied
  while the cursor is still in the box. It isn't an unsaved field, so it never
  holds the page at Sparge water or appears in the unsaved lists. The line
  under the levels says "BrewScribe kept this level at 12:40 PM. Add the level
  after the sparge here or in Brew Day when the sparge ends." Typing over it
  gives a new level; emptying it brings it back as the box is left.
- In another unit the box stays empty, and the line says how to use it:
  "BrewScribe is keeping a level before the sparge of 10 L. Choose Liters as
  the volume unit to use it here."
- Save with the kept level and nothing after it saves nothing, and says at the
  After box, where the cursor goes: "BrewScribe is already keeping the level
  before the sparge. Add the level after the sparge, then save."
- Without the server, the level before stays in this tab as an unsaved field,
  as any reading does, and the line says so: "BrewScribe's server can't be
  reached, so this level stays in this tab until you save. Add the level after
  the sparge, then save." Save with only that level says why it wasn't kept at
  the After box.
- **Finish brew day…** adds a notice when a level is kept but the sparge water
  isn't saved: "The sparge water isn't saved: BrewScribe has the HLT's level
  before the sparge (10 US gal, 12:40 PM) but not the level after. Finishing
  won't save it."
- The reminder line's "HLT level before the sparge" says "✓ HLT 10 US gal kept
  12:40 PM" once a level is kept, and both sparge reminders' **Record** open
  Sparge water at their level, showing the levels if the sparge volume was
  being typed.

Under the levels, a quiet "Type the sparge volume instead" swaps them for one
box, "Sparge water into the mash tun", with a quiet "Work it out from the
HLT's levels" under it to go back. Which one shows stays with the stage's
unsaved fields; the other keeps what was typed in it, and saving the sparge
water empties both. At this stage "Volume or an addition?" says what sparge
water is, the volume-change rate is hidden (it follows one vessel's total over
time), and the pH label has no mash pH target. Last saved here gives the
levels: "5.4 US gal (HLT 10.0 → 4.6), 1:05 PM".

### Vessel

Each stage has one vessel, and every reading and addition saved there goes in
it. It is named only where it matters: under **Total volume** ("In Mash Tun")
and in the addition form ("Into Mash Tun"), each with **Change**. At Sparge
water the volume group names where the water came from ("From HLT"). Change
opens the vessel list in that place, with the cursor in it. pH and gravity have
no vessel control of their own.

When BrewScribe can't tell the stage's vessel (no equipment roles, no recipe
kettle, or two vessels with one name), the list is already open under Total
volume and additions say "No vessel chosen yet". Once a vessel is picked from
the list, the list stays open for the rest of that stage, so the arrow keys
can move through it; on another stage it closes if that stage's vessel is
known. At Final volume / transfer the suggestion is the Boil Kettle, and the
note under Total volume says to read its volume before the wort leaves.
BrewScribe has no fermenter vessel: it works out the volume into the fermenter
from the kettle's volume, less the trub and chiller loss in the recipe file.

### Step navigation

Each closed stage has a heading button that works from the keyboard, with an
associated panel and an explicit expanded state. Opening a stage shows the
same working form, never a duplicate set of controls; each stage keeps one
worksheet and one draft, however it was reached. Previous and Next live in the
sticky top bar, outside the long worksheet, as one group in the middle:
‹ Previous, the stage's name, Next ›, with Brew Day apart at the right end. The
name's slot keeps one width, so the buttons stay put from stage to stage; on a
monitor the slot also says whether the page is following the recipe. The group
disappears while browsing or reviewing saved brews, keeps each stage's draft,
and never advances CraftBeerPi. Whether the page is following the recipe is
said in words ("● Following the recipe", "Here until the recipe moves on",
"Not following the recipe"), with one **Follow recipe** button to go back to
it.

### Brew Day button and alarm line

BrewScribe runs in its own browser tab beside Brew Day. **Brew Day**, with
Brew Day's box-and-arrow "opens a tab" mark, ends the navigation as a link the
same size as the buttons beside it, with a small icon and caption under its
name. It stands out by colour, as Brew Day's own title bar does, and the icon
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
most urgent first, in the order Brew Day's title bar uses: errors (Brew Day's
red); then, in amber, a timer that has run out; what the brew waits on (a
question sent as a warning, such as a hop to add, or the current step's own
question); warnings without buttons; and last whatever holds nothing up,
BrewScribe's reminders among them. Oldest first within each. Both tabs show
the same thing first, and a hop alert never waits behind a reminder. Each item
has Brew Day's icon (a bell for a prompt, a triangle for a warning) and a 2px
border. The title is in the heading face, in capitals with "pH" kept
lower-case, then the message in body text. Actions sit at the right on a
monitor and share the full width on phones.

- **Record**, with the stage name beneath it, appears for reminders that ask
  for a reading. A reminder that asks for several readings, such as the last
  one (Record final volume and OG), puts the cursor in the first not yet saved
  and ticks only when all are saved, listing them: "✓ 11.4 US gal · 1.053 SG
  recorded 2:59 PM". Once that reading is saved it becomes "✓ pH 5.42 recorded
  2:28 PM": the prompt still waits in Brew Day, but there's nothing left to
  record. With no brew in progress, Record goes to the Start panel and says
  why.
- **Record** on a hop alert opens Boil (Before boil for first-wort hops) at
  that hop's recipe button. It records nothing by itself.
- **OK** hides an error or warning in this tab only. Where CraftBeerPi reports
  warnings OK'd in Brew Day, those leave BrewScribe too, with every copy in
  the same words, even in a tab that was asleep when the OK came.
- **Answer in Brew Day** switches tabs; BrewScribe answers nothing itself.
- "N more waiting: titles" is a full-width toggle that opens the list, each
  item with its own Record or OK.
- If the link to Brew Day drops, what was showing stays, greyed, under "Can't
  see Brew Day's alarms since 2:41 PM", so an old prompt isn't taken for a
  live one.

The line is announced once and never disappears on a timer. Hop alerts and
timers that run out arrive as prompts and show here the same way. The line is
silent; the status line under the server's says "Sounds come from the Brew
Day tab". On a phone the icon shrinks and CraftBeerPi's message is cut to
three lines (one on a short screen); Brew Day shows all of it.

BrewScribe's own reminders in Brew Day (titles starting "BrewScribe: ") stay
up through STOP, START and a failed step, and through NEXT while they still
apply, so they are never withdrawn and asked again. Their OK, a reset, another
recipe, or the brew moving past their stage takes them down.

### Tab and home-screen icon

BrewScribe's icon is a white fountain-pen nib on a blue tile (`action-hover`).
It shows on BrewScribe's browser tab, on the finished-brew report's tab and on
a phone's home screen.

- It differs from CraftBeerPi's lime hop in colour, lightness and outline at
  once, so BrewScribe's tab is found at a glance in a light or dark tab strip,
  even by someone who can't tell some colours apart.
- The nib says "scribe", the part of the name the hop doesn't. Blue ink suits
  a log whose saved entries are never rubbed out.
- One drawing serves light and dark browser themes. It never changes colour:
  green, amber, red and grey belong to the Brew Day button and the alarm line.
- `icon.svg` is drawn on a 16-unit grid to read at 16 to 32 pixels, using fill
  colours only, because the report carries it inside the page. The larger
  icons add the nib's collar and a finer slit.
- The iPhone icon and Android's maskable icon are square and opaque, because
  each phone cuts its own shape: iPhones round the corners, and Android crops
  the maskable icon, so the nib stays inside the central circle.

### Offline bar

When BrewScribe's server can't be reached, an amber bar in the sticky top says
so, with **Retry now**: a save made then stays on this device until the
server is back, and isn't taken for one on the server.

### Brew header

The brew's name, then its state in words beside a dot, not in a box: blue
"● In progress", amber "● Interrupted" (it needs resuming), grey otherwise.
**Finish brew day…** is the blue button at the right, or under the name on a
phone.

### Temperature logs

One line above the brew says whether CraftBeerPi's temperature logs are being
saved for this brew. CraftBeerPi keeps only the newest log files for each
probe, so on a long brew, or a simulated brew running faster than real time,
the start of a probe's log can be deleted before Finish copies it. Then the
line says so plainly, "Temperatures from the start of this brew are gone…",
and that Finish still saves the rest with every entry. It isn't amber: nothing
can bring those readings back, and nothing needs doing now. Anything else
wrong with the logs (no log file, an unknown unit) stays amber. **Source
details** lists each probe once, with everything known about it ("Mash Tun ·
°F · log file found · start of this brew already deleted"), and says how to
keep more: raise "Old log files kept" (`SENSOR_LOG_BACKUP_COUNT`) in
CraftBeerPi's settings. The finished-brew report uses the same words in the
past tense, with each log's start time.

### Notes

The open stage has a visible note box with its own Save. A note doesn't need a
vessel. An unsaved note has a warning beside it; a success receipt never stays
beside newly typed text.

### Receipts

A large receipt sits beside Save, in words, naming the vessel, stage and time:
"✓ Saved · pH 5.42 in Mash Tun · Early mash · 2:28 PM · on the server", or
"◷ Saved on this device · pH 5.42 in Mash Tun · Early mash · 2:28 PM · sends
when connected". For 10 seconds **Undo** sits beside it (it withdraws the
entry and puts the typed values back if their boxes are still empty), then
**Correct…**. Receipt numbers appear only in the brew log, where each
standing entry of an open brew opens to Correct…, and replaced and withdrawn
ones are marked. **Clear** sits at the far end of the Save row, away from
Save. For 10 seconds after a clear, **Undo clear** takes its place: there's
nothing left to clear, and typing again brings Clear back. Short phone
layouts keep these states whole rather than breaking inside a word.

### Brew log

Every entry in the brew, in the order the server received them: oldest
first, the newest at the bottom like a paper log, then any still waiting on
this device in the order they were saved. A date line starts each day and
stays at the top of the box while that day scrolls by. Each row is the time,
as CraftBeerPi's clock setting writes it, then what was saved in the same
words as before ("Mash Tun: pH 5.40 at 68 F") with its stage under it ("Early
mash, during Protein Rest"). CraftBeerPi's steps and BrewScribe's own records
are one quieter line ("Whirlpool done"). A step starting is bold with a rule
above it, so readings group under their step. Replaced and withdrawn entries
stay, struck through, with what happened to them. Entries waiting to send are
tinted amber and say "◷ Waiting to send". Rows are at least 44px tall.

Any row opens for the recipe and stage in full, **Correct…** while the brew
is open, its receipt and its record. Opened rows stay open across redraws.
The log scrolls in its own box and keeps to the newest entry. Scrolled up, it
stays put, and a blue button at its foot counts what came in below ("↓ 2 new
entries") and goes down to them. The heading's count says "41 entries, all
on the server" or "41 entries, 3 waiting to send".

From `1600px` it's a `24rem` column beside the worksheet, pinned under the
sticky top and as tall as the window allows. The page widens by the column
(`1848px`), so the worksheet keeps its width on a 1920 monitor, and Past
brews widens with it so the top buttons don't move between views. The
worksheet's **Brew log** link and the log's **Return to worksheet** are
hidden there. Narrower, it sits under the stages in a box at most 70% of the
screen tall.

### Another brew in the open log

When a step runs again after the open log's recipe ran to the end in it, an
amber box under the stage's title asks, in a few sentences, whether this is a
new brew: what ran to the end and when, what **Start a new log** does (it
finishes this log and opens one named after the recipe and the date), and how
many entries saved since stay in this log. **Start a new log** is blue, and
**Keep using this log** secondary. BrewScribe never starts or finishes a log
by itself. Something typed and not saved holds **Start a new log** back, with
a reason in the box. Answered, the box goes and the cursor goes to the stage's
title.

### Past brews

Past brews compares finished brews. Each brew shows its brewhouse efficiency,
boil-off per hour and mash efficiency, worked out on the server by the
report's own code, so the two never disagree.

- The For BeerSmith lines and the table of brews, newest first, inside the
  Past brews card. No boxes inside the card, and no big-number dashboard.
- For BeerSmith gives Brewhouse Efficiency and Boil Off, the two numbers to
  type into BeerSmith's equipment profile, each with a note: the value it
  replaces, how many brews and their range, and which are rough. Mash
  efficiency is greyed below them, for comparison only.
- Figures not counted are in `placeholder` grey.
- ≈ marks a rough figure, explained once under the table.
- At 700px and narrower each brew becomes a block whose three figures line up.
- Leave out… opens in place, never a dialog: a row under the brew with an
  optional note and what leaving it out changes. Count it again puts the brew
  back. A status line under the table says what changed.
- A link to a brew BrewScribe doesn't have (`#brew=<day_id>`) opens Past
  brews with one line under its heading saying so, whether or not there are
  finished brews to list.
- Blue is only for the brew names and the two buttons.

### Finished-brew report

The report is a brew log sheet, filled in: planned beside brewed, a timeline
of the key readings over continuous vessel temperature lines, then the rest in
brewing order. It is one HTML file with its styles, graphs and fonts inside
it, and no scripts (`cbpi4_BrewScribe/report.py`, styles in `report.css`). On
screen it uses the dark palette below, like the rest of the app. Printed, it
is always the white paper sheet, whichever screen it was printed from. Layout,
type and wording are the same in both; only the colours change.

**Page order:** the header's form fields; the clock note (only when
CraftBeerPi's clock ran more than 5 % faster or slower than real time);
**Targets**; **Timeline and temperatures**; **Malt and adjuncts**, **Liquor**,
**Mash and sparge schedule**, **Mash readings**; **Boil schedule**, **Kettle
boil**, **Knock out**, **Fermentation and packaging** (on screen; printed,
it's the last box, after About this record, with room to write); **Notes**;
**About this record**, ending with the
collapsed entry log, with "BrewScribe <version>" as its heading aside. There's
no footer line. Wider than
1100px, malt, liquor, the mash schedule and mash readings interlock in two
columns, and so do the boil schedule, kettle boil, knock out and fermentation
and packaging. Targets has
ten cells: wider than 1100px, two rows of four, then Bitterness and After
fermentation, each two columns wide. At 1100px and narrower everything is one
column, and the targets go 2 across. At 760px and narrower the header goes 2
across and step names leave the ribbon. At 640px and narrower (phones) the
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
| Grey text: units, the time of day, a header value's grey suffix, "Not recorded" | `placeholder` #8b9cad | #5a6774 |
| Box rules (1.5px) and card edges | `control-line` #6f8194 | #2b3a48 |
| Table rules | `line` #2a3b4b | #b4bec8 |
| Faint rules | `faint-line` #223140 | #dfe5ea |
| Box heading bars | `surface-muted` #1e2b37 | #e4eaf0 |
| Table header rows | `surface` #17212b | #eef2f6 |
| Cards | `surface` #17212b | #ffffff |
| Shading behind the clock note and step boxes | `surface` #17212b | #f5f7f9, every other step box #eef2f6 |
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
  each on a ruled line, as on a paper brew sheet: Name, Date, Brewer (the
  assistant in small grey after the name), Log open and
  Length, then from the recipe file Recipe (its method in small grey after the
  name), Style (its ranges in smaller type after it), Yeast (its details after
  it) and Equipment (a grey pointer to its numbers). Details break only
  between items, and a grey suffix moves to the next line whole. Wider than
  760px, Brewer sits beside Date and Name takes two of the four columns. At
  760px and narrower the header has seven rows. In print it keeps five: Name
  shares a row with Date, Brewer with Log open, Length with Recipe, and Yeast
  with Equipment. A printed name longer than about 22 characters is set
  smaller, down to 1.3rem, so it stays on one line. Log open's times never
  break inside, unless a column is too narrow to hold one.
- **The recipe file further down:** the brewed OG's place in the style's OG
  range is the OG cell's second line, judged on the OG as printed. The water
  profile opens the Liquor box. About this record names the recipe file, then
  lists the equipment profile's numbers and BeerSmith's measured values with
  their calories, labelled as saved before the brew. The Fermentation and
  packaging box, after Knock out, lists BeerSmith's plan, each fermentation
  stage, packaging with its carbonation, then ageing, with dates counted from
  knock out. Dates never break inside. Notes ends with BeerSmith's recipe
  notes, taste notes and taste rating, ruled off under a grey caption saying
  they were saved before the brew.
- **Room to write:** printed only: on screen a box with nothing to type into
  would invite clicks. Each box is white inside a 1px `--ink-3` line and sized
  by the ABS forms design standard: 4mm of width for each character expected
  (a gravity 20mm, a date 24mm, a score 12mm) and 8mm of height. Its label
  goes before it in small capitals and its unit after it. Several lines are
  one box with dotted guide lines 8mm apart. In Targets, After fermentation
  has a Brewed side with an FG box, and Original gravity has a box whenever no
  OG was saved at Final volume / transfer: as the Brewed value when there's no
  gravity at all, or after an After boil gravity as Into the fermenter. The
  printed Fermentation and packaging box is the sheet's last box: each step of
  BeerSmith's plan beside boxes for when it happened (pitched, racked with its
  gravity, packaged), then the tasting with its score out of 50, and taste
  notes.
- **Graphs** go in brewing order, by the role of the recipe steps that control
  each vessel: the liquor vessel (a sparge step's), the mash vessel (mash-in
  and mash steps), the boil vessel (the boil step, and the whirlpool and
  message steps after it), then any others in the order the logs were listed.
  For a typical three-vessel brewery that is HLT, Mash Tun, Boil Kettle.
- **Hatched** means "Left out": a quiet stretch taken out of the graphs.
  **Grey** means "No log": no log rows there.
- **≈** marks an SG worked out from refractometer Brix, explained once under
  the graphs. In Targets it marks a rough figure, and the cell's last sentence
  says why.
- **Times** are h:mm since the start of the log, on CraftBeerPi's clock,
  rounded down to the minute, and time columns are headed "Since start". On a
  real brew every point in time printed, sentences included, is followed by
  the time of day in brackets, in the units' small grey: "1:23 (3:30 PM)". A
  later day leads with the weekday, "17:05 (Sat 7:12 AM)", and a range shares
  one bracket, "1:23–1:41 (3:30–3:48 PM)". Nothing breaks inside the brackets;
  in cards, and in time columns at 640px and narrower, they take their own
  line. A simulator's clock runs fast, so a simulator brew has no time of day
  anywhere. The axis ticks, the axis's Close label and the step ribbon are
  h:mm alone. Because the timeline starts its own page in print, its aside
  says where 0:00 is, "h:mm since the start at 2:07 PM · °F", or how fast a
  simulator's clock ran, "h:mm since the start · CraftBeerPi's clock ran 60×
  faster · °F". The entry log gives Since start and Your clock on every brew.
  Times of day, here and on the page, follow CraftBeerPi's clock setting. The
  examples above are its 12-hour form; in its 24-hour form they're "1:23
  (15:30)", "17:05 (Sat 07:12)", "1:23–1:41 (15:30–15:48)" and "h:mm since
  the start at 14:07".
- **"Nothing recorded"** stands in place, in grey, wherever a stage or step
  has nothing saved, so the gap shows where it happened. Sparge water is the
  exception in the readings tables: it shows only once a brew has one, since
  brews logged before it was a stage couldn't, and the Liquor box already says
  "Not recorded" for a sparge with none.
- **Type:** Barlow for text, Barlow Condensed for labels, headings and
  figures, embedded as `data:` URLs, as is the tab icon (the page's policy is
  `default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src
  data:`). Figures use tabular numbers. The smallest text is .75rem on screen
  and 7.5pt in print.
- **Print:** Letter, 12mm margins, root font 13.5px, the one-column layout.
  Page 1 holds the header and the whole Targets box. The one known exception
  is a simulator brew whose recipe names its style and has two yeasts: its
  last row of Targets moves to page 2.
  The timeline starts a new page and its cards, graphs and axis never split;
  headings stay with what follows; small boxes don't split; schedules split
  only between rows. The entry log is hidden. `html` gets
  `print-color-adjust: exact` (and `-webkit-print-color-adjust: exact`), which
  every element inherits, so a printout looks the same whatever the browser's
  "Background graphics" setting.
  A line added to a box must not add a printed page. Boxes that don't split
  move whole to the next page and leave a gap, so check the page count of
  whole printouts, not just page 1. In print the Water line appears only when
  it lists a water profile, and About's Download line is left out (both carry
  `screen-only`). The version is About this record's heading aside, never a
  line of its own. The screen's Fermentation and packaging box and an empty
  Notes box carry `screen-only`. The printed plan box doesn't split, so it
  moves whole to a new page when the last page hasn't room for it; that adds a
  page to most printouts.
- **Quiet stretches:** one setting, `LEAVE_OUT_QUIET_STRETCHES` in
  `report_data.py`. On, the default, quiet stretches are left out and hatched.
  Off, the graphs show the whole log on one scale, with nothing hatched.

#### How the derived numbers are worked out

These rules keep the numbers the same from build to build:

- Reached means within 0.5 °F of the target.
- Held means within 2 °F, until the vessel has been outside that range for 2
  minutes. For the boil only the low side counts.
- Quiet stretches over 2 hours are left out and hatched, keeping 15 minutes on
  each side. One setting shows the whole log instead.
- Times are rounded down to the minute, and durations are differences of those
  times.
- A time of day is the log's start, rounded down to the minute, plus the
  printed h:mm, added to the start's instant and shown in the viewer's time
  zone. So 0:00 matches Log open, each pair adds up, and a change to or from
  daylight saving time is handled.
- The malt's potential is pounds × (POTENTIAL − 1) × 1000 for each mashed
  fermentable in the recipe file, or YIELD % × 46.21 ÷ 100 points a pound
  without a POTENTIAL. Sugars and extracts in the boil count at 100 % and come
  off the wort's points; anything added after the boil is left out.
- Only the boil step's kettle's readings count: Before boil (or else Last
  runnings) for mash efficiency, the first After boil volume for boil-off, and
  Final volume / transfer (or else After boil) for the original gravity.
- The volume into the fermenter is the Boil Kettle's volume at Final volume /
  transfer, at 68 °F, less the recipe file's trub and chiller loss.
- Sugar is counted at 68 °F and boil-off at boiling, from water's density at
  the kettle temperature logged with each volume.
- A figure is rough (≈) when it rests on Brix with no wort correction factor, a
  volume with no logged kettle temperature, or a boil timed by the recipe's
  timer.
- A figure over 100 %, or at 0 % or below, is never shown as a number.

## Do's and don'ts

### Do:
- **Do** keep actual quantities, units and destinations recognisable.
- **Do** distinguish current work from earlier recorded entries.
- **Do** keep free-form notes visible in the open stage.
- **Do** keep uncertainty visible without making every explanation primary.
- **Do** keep amber for what needs attention.

### Don't:
- **Don't** give unsaved fields a saved look.
- **Don't** suggest that something physically happened because a recording
  stage was reached.
- **Don't** replace explicit recipe quantities with decorative metrics.
- **Don't** hide the current form's essential controls to make the page denser.
- **Don't** answer or retire a Brew Day prompt from BrewScribe; only Brew Day
  does.
- **Don't** put example numbers in empty reading boxes.
- **Don't** edit or delete a saved entry; add a correction or a withdrawal.
