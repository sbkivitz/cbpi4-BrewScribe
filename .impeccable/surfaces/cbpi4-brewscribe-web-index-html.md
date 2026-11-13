---
version: 1
slug: "cbpi4-brewscribe-web-index-html"
primary_target: "cbpi4_BrewScribe/web/index.html"
related_targets: []
---

# Chronological brew-day journal

Water preparation and mash pH adjustment follow distinct physical jobs.
Initial salts target the HLT role; mash acid adjustments follow measured pH
and target the mash. Both keep shortcuts, amount and Save together, with
nearest scrolling only if necessary. A local return action avoids scrolling
back from HLT treatment to the mash view. Other ingredients stay available
without crowding the default mash-acid choices.

Mode: Operate. Desktop/laptop first; phone secondary. Scope is current/new
recording, not post-brew analysis or equipment operation.

The human selected steps stacked down one page, with the current recording
step expanded. Keep earlier actual entries recognizable in their step
summaries; opening another step preserves drafts and never changes CraftBeerPi.
The step order describes recording checkpoints, not proof of physical progress.

The open step exposes actual volume/gravity/pH with independent samples,
both recipe hop and tablet-fining choices, and a visible free-form note box.
Gravity keeps SG, Brix and Plato visible and editable together, with one shared
slider. Preserve the entered scale and number; label the other two as calculated
views of that observation, with uncorrected reference assumptions in a disclosure.
"Forgot to add Whirlfloc" is a note, not a fining receipt. Planned dose buttons
record only explicit clicks; no reminder implies an ingredient was added.

The chronological structure was selected in the Kitchen prep sheet exploration,
seed f38db544. On 10 November the brewer requested the actual Brew Day dashboard theme:
slate canvas and panels, black input faces, blue selection/actions, clear amber
warnings and condensed heading/button font choices. Its references are the
dashboard worktree's DESIGN.md and proposal/brew-day.css. Keep the logger's
workflow rather than copying equipment-control semantics or a new page layout.
Previous and Next recording stage belong in the sticky app navigation; the
active save row uses its measured height, including the two-row narrow layout.
The working UI still needs human review. No approved visual comp or chosen
QUALITY BAR card is claimed.

HCI rationale: familiar process order and recognition instead of recall;
nearby unsaved/local/server feedback; progressive disclosure only for details,
not essential current controls; keyboard-operable step headings with explicit
expanded state. See Nielsen's heuristics, W3C accordion/form grouping, and
GOV.UK's cautions about hidden content. Research guides decisions, not a claim
of a universally best layout or verified human usability.

Preserve configured vessel IDs, independent host-unit samples, recipe/manual
choices and drafts, exact offline retries, manual start/finish, and read-only
saved-day selection with date/time. Keep source-byte availability distinct
from complete validated temperature data. No fermentation, second logger,
inferred measurements, new analysis, merge or installation.
