# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

A homebrewer recording a brew day beside CraftBeerPi, using a desktop or phone.
The confirmed primary job is capturing measurements, additions, and observations
while brewing. Laptop/desktop is the confirmed primary use case. Phone use is
a distant second. Design the working logger for desktop first without making
the secondary phone interface unusable.

## Product Purpose

BrewScribe is a local-first brew-day recording and review companion. It keeps
actual measurements, additions, notes, recipe context, and archived temperatures
together without operating equipment.

## Operating Context

Current brew is for starting a log and recording the current brew. Brew days is
strictly for browsing and reviewing saved days, identified by date and start
time as well as name. Reviewing history must not expose a new-brew form or
change the active log. Reduce unnecessary scrolling, especially on phones.

## Existing Implementation: Background, Not a Redesign Blueprint

The existing code supports volume, gravity, pH, independent sample temperatures,
additions, notes, recipe association, offline recording, and saved records.
These are evidence about the current product, not an instruction to preserve
its screens, organization, or entire feature list in the redesign.

## Confirmed Constraints

- Get the logger right before beginning the post-brew analysis portion.
- Match the Brew Day dashboard's dark slate theme, typography choices and
  blue control styling while preserving the chronological recording workflow.
- Keep Previous stage and Next stage visible in the sticky app navigation
  rather than at the bottom of the worksheet. They preserve per-stage drafts
  and do not operate CraftBeerPi's recipe.
- Keep the latest user-facing BrewScribe demo at `http://127.0.0.1:8100/`
  across updates and restarts. Other ports are for internal checks, not new
  addresses for the user to track. Preserve the demo's saved records on updates.
- Use prior confirmed answers instead of repeating settled discovery questions.
- Once demo-ready, run three independent agents in parallel, evaluate their
  findings, implement justified changes, and repeat a few bounded rounds before
  presenting the result for human review.
- Implement only in the isolated impeccable-redesign worktree. No overwrite of
  the original checkout, merge, installation, or use of real brew data without
  approval.
- Start the redesign from the user's jobs, not assumptions about the old UI.
- Current brew handles current/new brewing; Brew days is strictly for review.
- Provide a visible free-form note box in every recording step. An observation
  such as "Forgot to add Whirlfloc" is a note for that step, not proof of an
  ingredient addition.
- Initial water additions are made in the HLT, not in the mash. Later lactic
  acid adjustment is made in the mash after measuring pH. Keep these jobs and
  vessel targets distinct, with local quantity/Save/receipt controls and no
  trips to a distant section.
- The human selected steps stacked chronologically down one page, with the
  current recording step expanded and earlier records available. Follow
  established human-computer interaction guidance rather than visual trends
  alone; make the result natural and intuitive through human review.
- Show meaningful temperature-versus-time graphs for each kettle and other
  meaningful recorded brew-day information.
- Use the actual installed Impeccable skill, not a substitute.
- Show mockups for approval before implementing the redesign.
- Equipment control and actionable reminders belong to CraftBeerPi.
- Temperature units follow CraftBeerPi. Do not mix units, incompatible volume
  bases, or uncertain clocks when plotting or calculating.
- Show SG, Brix and Plato together, with editable values and one shared slider.
  Keep the originally entered observation rather than recording its calculated
  equivalents as additional measurements.
- No fermentation features, invented measurements, automatic log start/finish,
  or duplicate continuous temperature logger.
- The requested redesign is a mockup for approval, not authorization to change
  the installed plugin. Illustrative data must be labelled as such.
- Report times are on CraftBeerPi's clock, as h:mm from the start of the log
  (the brewer's choice).
- Report targets come from the recipe's BeerXML EST_* and mash values (the
  brewer's direction).
- Each vessel's temperature is one continuous line, never min/max bars (the
  brewer's choice).
- On screen the report uses BrewScribe's dark look, like the rest of the app;
  printed, it is a white paper sheet with the same layout (the brewer's
  choice).
- Neither the brewer's name nor the paper sheets' branding appears on the
  report.

## Evidence on Hand

Existing plugin source and prior desktop/phone evaluations are available.
The earlier actual-brew report had empty temperature archives. A chart drawn
for a mockup is not evidence that these temperatures were captured or recovered.
Saved reports and original archive bytes must be preserved.

## Product Principles

- Separate recording from read-only review.
- Make the current task and its save action obvious without obscuring inputs.
- Show meaningful recorded trends with readable axes, units, and time quality.
- Preserve drafts and explicitly distinguish planned, recorded, and unsaved data.
- Keep detailed provenance and optional exports available without overwhelming
  the main workflow.

## Current Work

The user selected "Help me record during the brew" in the installed Impeccable
discovery panel, then explicitly directed a desktop-first, logger-first
implementation guided by prior answers. Recipe following with manual entry
available, one-click explicit recipe additions, tablet finings, independent
sample temperatures, preserved drafts, and reliable offline receipt handling
are confirmed prior requirements, not a reason to copy the old layout.
The finished-brew report is the brewer's log sheet, filled in. It follows his
two paper sheets: planned beside brewed; a timeline calling out the key
readings over continuous vessel temperature lines, pH above all (early in the
mash, end of the mash, in the boil, going into the fermenter); then malt,
liquor, schedules, readings and notes in brewing order. It is not a list of
saves. The save-order entry log stays collapsed at the end. Fermentation
appears only as the recipe's targets, and iodine isn't used.
The visual implementation remains provisional for human review.
