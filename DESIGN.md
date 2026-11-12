---
name: BrewScribe
description: A clear working journal for actual brew-day observations.
colors:
  ink: "#e8eef3"
  muted: "#b6c3cf"
  accent: "#8cc2ff"
  action: "#1c5796"
  on-action: "#ffffff"
  paper: "#0f161d"
  bar: "#0a1016"
  surface: "#17212b"
  surface-muted: "#1e2b37"
  face: "#030609"
  line: "#2a3b4b"
  control-line: "#6f8194"
  amber: "#fff1d2"
  amber-soft: "#3a2a06"
  error: "#ffc9c4"
  error-soft: "#2b1315"
typography:
  display:
    fontFamily: '"Barlow Condensed", "Roboto Condensed", "Arial Narrow", "Segoe UI", sans-serif'
    fontSize: "2rem"
    fontWeight: 700
    lineHeight: 1.2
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
rounded:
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
    rounded: "{rounded.control}"
    padding: ".3rem .9rem"
    height: "46px"
  alarm-line:
    backgroundColor: "{colors.amber-soft}"
    textColor: "{colors.amber}"
    padding: ".5rem 2rem"
---

# Design System: BrewScribe

## Overview

**Creative North Star: "Brew Day panel journal"**

Dark slate panels, black input faces, blue actions and clear warning states
connect the journal to the Brew Day dashboard. The chronology remains visible;
one recording step is open at a time. Its readings, recipe quantities and notes
remain the working content, not equipment controls or decorative statistics.

Scott requested the shared theme on 10 November 2026. Its actual reference is
`C:\src\personal\craftbeerpi4-ui-impeccable\DESIGN.md` and
`proposal\brew-day.css`, rather than the older light worksheet proposal.

This document records the implemented isolated preview. The human selected
the chronological structure; visual details remain provisional for human review.
It does not authorize installation or claim an approved visual composition.

**Key Characteristics:**
- Familiar step names and recognizable recorded-entry summaries.
- Readable numeric values with explicit units.
- Distinct unsaved, local-save and server-receipt states.
- Detailed setup and explanations subordinate to recording controls.

## Colors

The palette shares Brew Day's slate surfaces, blue selection/action family,
black input faces and amber warnings.

### Primary

- **Blue:** selected navigation, save actions, links and focus indicators.
  Filled actions use white text; links and focus use the lighter blue.

### Neutral

- **Off-white:** ordinary text, readings and headings.
- **Slate-tinted secondary text:** supporting labels and recorded-entry summaries.
- **Dark canvas, raised slate panels and black faces:** separate page, working
  surfaces and editable observations.
- **Slate rules:** separate chronological steps and related field groups.

### State

- **Light amber on dark amber:** uncertainty, unrecorded fields and warnings.
  Warning styling does not look like a successful receipt.
- **Light red on dark red:** actual errors, with explicit corrective text.
- Do not borrow the dashboard's red PV / green SV semantics for manual pH,
  gravity or volume entry. BrewScribe does not operate the brewing equipment.

## Typography

The family choices follow Brew Day: Barlow for body copy and Barlow Condensed
for headings and buttons. Brew Day's licensed font files are bundled under
`web/fonts`, including their copyright and SIL Open Font License notices, and
cached by the offline shell. Segoe UI / Arial Narrow remain loading fallbacks.
The logger does not require a Google Fonts request or a live network.
Step titles are bold and larger than field-group labels. Actual numbers use
tabular numerals; display examples are short enough to fit the paired inputs.

The desktop reading scale is larger than body text, while independent sample
temperatures remain visually secondary. Narrow-screen values retain the
larger existing scale. Supporting copy uses the smaller body variant, not
smaller interactive controls.

## Layout

The page is bounded by a maximum width of `1440px`. Ordered step headings run
vertically; an open panel contains a single shared recording editor. Earlier
steps show short summaries of actual entries, not invented completion states.

At `1001px` and above, three reading groups occupy the left of a `2.2fr / 1fr`
working grid. The right contains explicit recipe additions, a visible note
form, and manual additions. Routine guidance follows the actual input fields;
HLT preparation and mash pH adjustment each keep shortcuts and their shared
amount/Save form together. Initial salts are not promoted as mash adjustments.
The HLT form has a local return-to-mash action. Detailed preferences and target
explanations remain inside More rather than above the entry controls.

Below the desktop boundary the work stacks vertically. The vessel and input
jumps precede support material. At the `540px` boundary, compact navigation
and intact short receipt labels accommodate the secondary phone use.

**The Current Work Rule.** Make the open step recognizable and keep its real
controls exposed. Do not place essential current controls inside a closed
disclosure merely to reduce the page height.

## Elevation & Depth

This is a flat working interface. Slate surfaces, spacing and thin rules
separate the work; decorative shadows are not part of its vocabulary.
Sticky navigation and the active form's save row have functional stacking
levels. Only the form being edited receives the sticky secondary save action.
The navigation keeps Previous stage and Next stage visible while scrolling.
When the Brew Day alarm line shows, it sticks with the navigation as one block.
That block's measured height controls the save-row offset, including the
two-row narrow-screen navigation.

## Shapes

Controls use gently curved corners. Notices and secondary containers retain
their own established corner sizes. The chronological list is separated by
rules rather than a collection of nested cards. All visible interactive
targets retain at least a `44px` height.

## Components

### Buttons

Primary save actions are blue with white text. Secondary choices use raised
slate faces with light text. Quiet actions use underlined light-blue text,
not unlabeled icons.
Hover and visible keyboard focus preserve the distinction between an action
and supporting text.

### Reading inputs

Group labels identify volume, gravity and pH. Units stay beside the numeric
fields; independent sample-temperature fields remain associated with their
own readings. Fine adjustments follow the direct-entry inputs.
Gravity exposes SG, Brix and Plato in that keyboard and visual order, with
consistent input sizes and one shared slider. The nearby status identifies the
entered value and scale; calculated equivalents remain display-only. Longer
conversion assumptions are available in a disclosure. An error in a linked
field spans the gravity group rather than wrapping inside a narrow input column.
Calculated SG uses exactly three decimal places. Manually entered originals
retain their precision; formatting does not rewrite observations.

### Step navigation

Each closed step has a keyboard-operable heading button with an associated
panel and explicit expanded state. Opening a step exposes the same working
editor without duplicating form controls. Previous/Next lives in the sticky
app navigation, outside the long worksheet. It disappears while browsing or
reviewing saved days, preserves per-stage drafts, and never advances CraftBeerPi.

### Brew Day link and alarm line

BrewScribe runs in its own tab beside Brew Day. **Brew Day ↗** ends the
navigation as a secondary-button link, with a small caption under its name:
checking…, no alarms, N waiting or not connected. It turns amber while anything
is waiting. Name and caption take two lines, never three. It sits beside
**Brew days**, the saved-day review; the arrow and caption carry the
difference, and the shared word is provisional.

The alarm line sits directly under the navigation and shows one item at a time,
in Brew Day's title-bar order: errors (red), then warnings and prompts (amber),
followed by "N more waiting". The title is in the heading face, in capitals,
then the message in body text. Actions sit at the right on desktop and share
the full width on phones. **Record**, with the stage name beneath it, appears
only for reminders that ask for a reading. **OK** hides an error or warning in
this tab only. **Answer in Brew Day ↗** switches tabs; BrewScribe answers
nothing itself. The line is announced once and never disappears on a timer.
Hop alerts and Brew Day timers that run out arrive as prompts and show here
the same way. The line is silent: Brew Day and the brewhouse monitor make the
sounds.

### Notes

The open step has a visible textarea and its own save action. A note does not
require a vessel. An unsaved note has nearby warning text; a success receipt
does not remain beside newly typed content.

### Receipts

The compact state stays near the action, with the actual destination retained.
Longer receipt details are ordinary readable text outside the sticky row.
Short phone states remain intact rather than breaking inside a word.

## Do's and Don'ts

### Do:
- **Do** keep actual quantities, units and destinations recognizable.
- **Do** distinguish current work from earlier recorded entries.
- **Do** keep free-form notes visible in the open step.
- **Do** keep uncertainty visible without making every explanation primary.

### Don't:
- **Don't** use a saved-state appearance for unrecorded fields.
- **Don't** imply physical completion from a recording checkpoint.
- **Don't** replace explicit recipe quantities with decorative metrics.
- **Don't** hide the current form's essential controls to achieve density.
- **Don't** answer or retire a Brew Day prompt from BrewScribe; only Brew Day does.
