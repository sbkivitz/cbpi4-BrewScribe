# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

A homebrewer recording a brew day beside CraftBeerPi, using a desktop or phone.
The confirmed primary job is capturing measurements, additions, and observations
while brewing. The primary device is not yet confirmed.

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

- Start the redesign from the user's jobs, not assumptions about the old UI.
- Current brew handles current/new brewing; Brew days is strictly for review.
- Show meaningful temperature-versus-time graphs for each kettle and other
  meaningful recorded brew-day information.
- Use the actual installed Impeccable skill, not a substitute.
- Show mockups for approval before implementing the redesign.
- Equipment control and actionable reminders belong to CraftBeerPi.
- Temperature units follow CraftBeerPi. Do not mix units, incompatible volume
  bases, or uncertain clocks when plotting or calculating.
- No fermentation features, invented measurements, automatic log start/finish,
  or duplicate continuous temperature logger.
- The requested redesign is a mockup for approval, not authorization to change
  the installed plugin. Illustrative data must be labelled as such.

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

## Open Decisions

The user's priority jobs and the resulting feature scope must be discussed.
The user selected "Help me record during the brew" as the primary starting goal
in the installed Impeccable discovery panel.
The earlier assumption to retain every current feature was explicitly withdrawn
when the user requested a fresh, sensible, organized, easy-to-use design.
