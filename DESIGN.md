---
name: BrewScribe
description: A clear working journal for actual brew-day observations.
colors:
  ink: "#202d24"
  muted: "#536157"
  accent: "#365b40"
  paper: "#f3f6f2"
  surface: "#ffffff"
  surface-muted: "#edf2eb"
  line: "#d3ddd2"
  amber: "#70480f"
  amber-soft: "#fff6e6"
typography:
  display:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif'
    fontSize: "2rem"
    fontWeight: 700
    lineHeight: 1.2
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif'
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
  control: "6px"
  notice: "5px"
  container: "9px"
spacing:
  tight: ".25rem"
  small: ".5rem"
  group: ".75rem"
  section: "1rem"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.surface}"
    rounded: "{rounded.control}"
    padding: ".65rem .75rem"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.accent}"
    rounded: "{rounded.control}"
    padding: ".65rem .75rem"
  reading-input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.reading}"
    rounded: "{rounded.control}"
    height: "48px"
---

# Design System: BrewScribe

## Overview

**Creative North Star: "Kitchen prep sheet"**

Green ink, white working surfaces and clearly grouped observations make this a
tool for recording beside the brewing equipment. The chronology is visible;
one recording step is open at a time. Its readings, recipe quantities and notes
are the working content, not decorative statistics.

This document records the implemented isolated preview. The human selected
the chronological structure; visual details remain provisional for human review.
It does not authorize installation or claim an approved visual composition.

**Key Characteristics:**
- Familiar step names and recognizable recorded-entry summaries.
- Readable numeric values with explicit units.
- Distinct unsaved, local-save and server-receipt states.
- Detailed setup and explanations subordinate to recording controls.

## Colors

The palette uses one restrained green accent against light working surfaces.

### Primary

- **Working green:** actions, links, selected navigation and focus indicators.

### Neutral

- **Green-black ink:** ordinary text and headings.
- **Muted green-gray:** supporting labels and recorded-entry summaries.
- **Light paper and white:** the page and its working surfaces.
- **Green-gray rules:** separate chronological steps and related field groups.

### State

- **Amber ink and pale amber:** uncertainty, unrecorded fields and warnings.
  Warning styling does not look like a successful receipt.

## Typography

The system font stack keeps labels and actions familiar on the user's desktop.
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

This is a flat working interface. White surfaces, spacing and thin rules
separate the work; decorative shadows are not part of its vocabulary.
Sticky navigation and the active form's save row have functional stacking
levels. Only the form being edited receives the sticky secondary save action.

## Shapes

Controls use gently curved corners. Notices and secondary containers retain
their own established corner sizes. The chronological list is separated by
rules rather than a collection of nested cards. All visible interactive
targets retain at least a `44px` height.

## Components

### Buttons

Primary save actions are filled green. Secondary choices are white with green
text and borders. Quiet actions use underlined text, not unlabeled icons.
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
editor without duplicating form controls. Previous/Next remains available.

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
