# BrewScribe

Local-first brew-day collection and calculations for CraftBeerPi 4.

**Status: isolated logger preview (`0.1.0.dev41+logger.21`). Do not install into a brewing
controller yet.** The manual browser workflow and optional CraftBeerPi
registration, vessel selection, recipe observation/checkpoints, pH recording,
and unfermented-wort Brix-to-SG estimates are implemented. Automatic brew-day
triggers, hydrometer corrections, full external recipe imports, and calibration workflows remain planned.
The dashboard layout is provisional. There are no hardware-control functions.

A loopback-only development HTTP API is available to exercise the server side
without installing into an existing CraftBeerPi environment.

## Isolated logger redesign

The `impeccable-redesign` branch is a separate review workspace. Laptop/desktop
recording is the priority; phone use is secondary. It uses the actual installed
Impeccable workflow and prior confirmed recording requirements, not the old
screen layout as a blueprint. Post-brew analysis redesign is deliberately
deferred. No merge, installation, or access to real brew records is implied.

The working logger keeps actual readings, their independent sample temperatures,
recipe additions, manual entries, per-stage drafts, and exact offline receipts.
Compact Save feedback distinguishes local storage from server acknowledgement.
Tools and setup are separate from the primary worksheet. Past brews is review-only.
The first review corrections make the primary numeric inputs visible in the
initial laptop view, retain a compact recording destination with scrolled Save,
show exact recorded SG values in activity, and distinguish recipe additions
using their explicit minutes-before-boil-end timing. These timing labels are
recipe information, not a new countdown or reminder.

The second review corrections put independent sample inputs beside their
readings, provide a direct Add note action, and return to pending readings after
a successful note save without exposing the wrong Save while typing another
note. Pause automatic following keeps the confirmed recipe association; unlinking
future entries is a separate, confirmed action. Past brews lists
finished logs only; open logs remain under Current brew.

Acknowledgements must return the original submitted content, source clock,
timestamp instant, identity, and a valid server receipt before an offline retry
is removed. Matching IDs with altered content retain the original entry and retry.
New Whirlfloc/Whirfloc additions must be tablet finings, including submissions
through manual Hops. Exact retries of previously accepted records do not rewrite
or revalidate their historical product classification.

The human-selected recording layout is a chronological journal. Open a step
to record readings, additions and free-form notes; earlier steps retain short
summaries of actual entries. These are recording checkpoints, not claims that
the equipment completed a process. The open step exposes its note box without
a disclosure. "Forgot to add Whirlfloc" is a note, never an ingredient receipt.
Recipe hop and tablet-fining choices are both alongside the readings. Editing
fields removes the prior success feedback without removing the saved entry.

The interaction rationale follows
[Nielsen's visibility, real-world order and recognition principles](https://www.nngroup.com/articles/ten-usability-heuristics/),
[progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/),
and the [W3C accordion and keyboard pattern](https://www.w3.org/WAI/ARIA/apg/patterns/accordion/).
[GOV.UK's warning against hiding essential content](https://design-system.service.gov.uk/components/accordion/)
is why current readings, recipe doses and notes remain exposed. These sources
guide the design; they do not prove a universal best layout or replace human
testing during a brew.

Strike-water ingredient shortcuts and their shared quantity/Save form stay
together. Choosing Gypsum focuses the nearby amount field without centering
the page on a distant form. No dose is supplied automatically, and returning
to another recording step keeps the original shared form and draft behavior.

The water-treatment workflow follows the human's brewing process. Initial
Campden, salts and other water treatments belong to **HLT water preparation**,
using the configured HLT role rather than a recipe's strike-heating kettle.
Explicit vessel choices and historical entries are not overwritten.
Saccharification presents measured pH and local acid-adjustment shortcuts,
not initial HLT salt buttons. Other ingredients remain available through More.

Both preparation and mash adjustment keep shortcuts, amount and Save together.
The mash view has an explicit link to initial HLT treatment, and the HLT form
provides a local Back to mash action. Detailed target/preference explanations
are subordinate to the actual entry controls; notes remain visible.

Temperature-source status is available through the existing protected API at
`GET /api/temperature-status`, optionally with one `day_id`. It checks actual
selected log files and the saved selection for an open day, without creating
an archive or modifying a brew. File availability and new bytes do not claim
that every temperature sample is valid or the entire interval is retained.
Missing sources, uncertain units, and a lost starting segment are explicit.

In the native adapter, an absent `brewscribe.json` sensors setting uses the
sensor IDs explicitly assigned to CraftBeerPi's kettles; this is not a name
guess. Shared sensor IDs are selected once with their kettle names together.
An explicit sensors array, including an empty one, takes precedence. Selection
is frozen when a log starts; later configuration cannot rebind that brew.
No new temperature listener or continuous logger is added.

## Continuing this work

This private repository contains the dev33 source, tests, and design
references, including the stage-aware kettle defaults. Runtime databases,
user records, browser profiles, and session-specific handoffs/worklogs remain
local and are not included in Git.

The design rationale and verified graduate/professional references are in
[DESIGN-REFERENCES.md](DESIGN-REFERENCES.md). The fixed-field stage worksheet
keeps Volume, Gravity, and pH visible together, with independent additions
and notes. The sections below describe the current behavior, limitations,
local development server, and verification commands.

### Saved brew days and the displayed version

The persistent **Past brews** button opens a separate saved-day view without
scrolling through the recording forms. Each choice includes its recorded start
date and time, brew name, and status, newest first. Times are displayed in the
device's time zone without changing the saved timestamps. **Current brew**
returns to the open log (or the new-day screen if none is open). Switching views
does not finish, reopen, or start a brew, and unfinished recording fields stay
with their original log and worksheet.

The **Local pre-alpha** badge includes the installed package version. Both the
standalone server and CraftBeerPi serve that value from the package, rather than
maintaining a separate version string in the page.

### Clear readings and one-click recipe additions (dev29)

The current step is the largest heading in the recording area. Gravity and pH
each keep their own optional sample temperature directly with the reading,
before instrument details. Temperature units come from CraftBeerPi's
`TEMP_UNIT`, not a second browser preference or a unit question at each sample.
Offline, the last verified host setting is used. Without a known host setting,
sample-temperature entry is unavailable with an explanation; no unit is guessed.
If the host setting changes, unfinished samples keep their displayed original
unit and number, while blank samples follow the new setting.

**Total volume** means the measured liquid in the selected vessel, including
initial strike water. **Treatments & additions / Amount added** records later
additions. Optional **Extra water** is under More unless explicitly remembered;
it retains the original canonical ingredient name `Water`. Recording a top-up
does not derive or change a total-volume measurement. Acid-strength guidance
appears only for acid products.

Defaults remain local to the addition: salts use g, acids mL, Campden tablets,
and hops oz unless an explicit recipe amount says otherwise. Entering `1 oz`
for a salt records exactly that amount/unit without changing later g defaults.

The early-mash guidance is separate from the native timed reminder below;
choosing a worksheet or reading that guidance does not start a timer.

### Flexible imported stages and tablet finings (dev33)

The current recipe step keeps its actual name instead of being hidden behind
the generic worksheet title. Explicit Sparge/Sparging, fly or batch sparge,
Lauter/Lautering and Runoff names, plus dedicated sparge step types, select
**First runnings** automatically. A completed sparge selects Last runnings.
MashOut, Mash-out and End of mash select End of mash. Matching ignores case
and common spacing/punctuation; it is not based on a guessed temperature.
Heat-sparge-water and treatment instructions are not mistaken for collection.
Runnings target the receiving recipe boil kettle, not the mash source.

An unfinished sample keeps its original stage, vessel, numbers and recipe
association until saved. An explicit manual worksheet choice still wins over
following. Recipe labels do not establish that wort is physically flowing:
take runnings from the incoming stream only once collection is underway.
Unknown instructions retain their name and manual stage navigation rather
than silently inventing a meaning. Saved readings and old checkpoints are
not relabelled by this interpretation change.

The importer's `Hop_N_text` fields can hold non-hop additions. Known
**Whirlfloc/Whirfloc** instructions are routed to **Treatments & additions**
as finings measured in **tablets**, not through the weight-only hop form.
`1 Whirlfloc Tablet` offers a one-click **Record Whirlfloc · 1 tablet** action.
The existing addition controls also provide a Whirlfloc shortcut with tablets
as its default. Half-tablet/manual counts are supported; an ounce or gram
entry is rejected with a nearby explanation, never converted into tablets.
No tablet mass, amount, alpha acid or dose is guessed.

### Automatic native mash pH reminder (dev30)

With BrewScribe normally installed in a supported CraftBeerPi host, plugin
startup enables its native mash-pH reminder. No brew log or BrewScribe page
needs to be open. The countdown begins only when the brewer genuinely confirms
the built-in MashIn step after adding grain, not at heating start or because
BrewScribe observed an active or completed step.

CraftBeerPi owns the **900 brewing seconds** and shows **Check mash pH** in its
normal notification interface. It uses the host brewing clock, including
accelerated simulations. Acknowledging the pop-up does not save a pH reading,
advance or pause a recipe, or operate equipment. Core owns restart/stop/resume
timing, per-run duplicate prevention, cancellation on reset/import/completion,
and retained questions for late or reconnecting pages.

The adapter calls the synchronous, idempotent
`cbpi.step.enable_mash_ph_reminder()` once at startup and reads
`cbpi.step.mash_ph_reminder_status()`. These are capability-checked; unsupported
hosts or failed registration are logged explicitly and shown as unavailable,
not silently replaced with a browser timer or a guessed mixing timestamp.
Manual recording remains available. Enabling after an earlier unrecorded
confirmation cannot reconstruct it; wait for the next genuine confirmation.

During mash recording, BrewScribe shows the host's waiting, scheduled, shown
or acknowledged state without changing the log or its unfinished fields.
`GET /api/reminder` is status-only; POST and supplied confirmation times are
rejected. The standalone development server proxies the installed adapter's
status with GET only. Starting that server does **not** install the plugin,
enable a remote reminder, or change CraftBeerPi configuration. Install and
start the supported adapter normally in the isolated simulator first.

### All actionable checkpoints in CraftBeerPi (dev33)

The additional checkpoint prompts require the read-only brewing lifecycle
hook first supplied by supported core `4.7.7.post30`. The installed adapter registers
`cbpi.step.add_listener(fn)` and obtains `snapshot()` at startup. It does not
reconstruct short steps from browser polling. Native status transitions are
queued and written in order; their original brewing-clock observation is
kept separately from the server's receipt time. No sensor listener is added.
The standalone development harness still reads the current host recipe once
a real second and its page normally refreshes every 15 seconds; an extremely
short step may not remain on screen there. Native alarm deadlines never come
from that polling. Use the installed adapter for complete lifecycle capture.

Strike-water recording, end-of-mash pH, first/last runnings, before/after-boil
readings and final log review use retained CraftBeerPi notifications.
The end-of-mash pH and last-runnings reminders are scheduled **five brewing
minutes before the actual running timer ends**. Timing begins from the
real `timer_started` event, not while the mash is still heating. Added time
reschedules the deadline. Stop/reset/import cancels stale waits; resumed
timers use the saved remainder, not the recipe's full original duration.
A reminder that is already up stays up through STOP, START and a failed step,
and through NEXT while it still applies (since logger.15); see
[Reminders through STOP and START](#reminders-through-stop-and-start-logger15).
The existing true 15-minute native MashIn reminder remains separate and is
not duplicated. Core's own hop-addition alarms are not duplicated either.

The actual countdown waits with `cbpi.api.clock.sleep_until()`, never a PC
or browser clock. Approaching-time reminders need a real running timer.
Without that timing, the plugin does not invent an earlier deadline: it
uses the native transfer hold or clearly qualified current-stage guidance.
Untimed sparge instructions include both first- and last-runnings checks;
they do not promise an invented collection-end alarm.
If the plugin is installed after mash-out has already begun, no earlier
sample or alert is invented.

**OK** acknowledges only the notification. It never saves a pH/volume reading,
starts or advances a step, pauses the recipe, or operates equipment.
A small plugin-owned `brewscribe/native-checkpoints.json` saves per-run
acknowledgements atomically, so restart/reconnect does not turn answered
questions into new ones. Unanswered relevant questions are restored.
Native failure or invalid saved state is explicitly logged/notified; no
browser-only timer or successful-alarm claim substitutes for unavailable
core support. Manual recording remains available on older hosts.

#### Read-only reminder state without sign-in (dev32)

CraftBeerPi's interface has no brewer-facing sign-in page, so requiring its
short-lived API session for a reminder indicator was not a usable workflow.
The installed adapter now has a separate public
`GET /brewscribe/status/reminder`, returning **exactly** `enabled` and `state`.
It exposes no run/step IDs, timestamps, remaining time, recipe or brew names,
readings, or equipment details. It is `no-store`; queries are rejected and
POST is not supported. Reading it cannot enable, acknowledge or change a timer.

In dev32 the detailed `/brewscribe/api/reminder` and every brew-record API
kept CraftBeerPi's login requirement. logger.17 removes that requirement; see
**No CraftBeerPi login (logger.17)** below.
The standalone recorder gets only the new minimal state over its configured
localhost read-only connection. No sign-in page, password, cookie forwarding
or shared session jar is needed; the superseded dev31 sign-in link is removed.
If the connection fails, **Retry reminder status** preserves unfinished
readings. An inability to read status does not mean the host's alarm stopped.
The host still starts the reminder only from actual mash-in confirmation.

#### No CraftBeerPi login (logger.17)

Up to logger.16, BrewScribe's brew-log API asked for a CraftBeerPi login.
CraftBeerPi's own pages never log in, and its login lasts only 60 seconds, so
on an installed controller every read and save was refused, and the page told
the brewer to "Sign in to CraftBeerPi". Nothing could do that. From logger.17
BrewScribe needs no login, like the rest of CraftBeerPi, but refuses other websites.

- Every `/brewscribe/api/…` route works without a CraftBeerPi login, like
  CraftBeerPi's own `/step2/` and `/kettle/` routes.
- When a browser marks a request as coming from another website
  (`Sec-Fetch-Site: cross-site` or `same-site`, which includes another port on
  the same computer), BrewScribe answers 403: "Only BrewScribe's own page can
  read or change the brew log". BrewScribe's own page (`same-origin`), an
  address typed into the browser (`none`) and tools that send no such header,
  such as curl, are answered.
- Changes still have to be JSON, and when a browser sends an `Origin` it must
  be CraftBeerPi's own address. CraftBeerPi sends no CORS headers, so other
  websites can't read its answers either.
- Accepted risk: anyone who can reach CraftBeerPi on the home network can read
  or add to the brew log, just as they can already start a recipe or switch a
  heater. A browser trick called DNS rebinding could get round the website
  check, as it can for all of CraftBeerPi. Keep CraftBeerPi off the internet.
- The page no longer mentions signing in. If the server refuses a request,
  BrewScribe shows the server's reason and keeps entries on the device to retry.

### One recording stage, with recipe hop expectations

Previous and Next are the recording-stage controls; the duplicate context
dropdown is removed. Opening BrewScribe after an active MashInStep still lets
Previous return to Strike water. Recording earlier work does not rewind or
operate CraftBeerPi, does not move an unfinished sample, and stays selected
during polling/reload until the brewer explicitly follows the live step again.
Old recipe observations and their advanced controls live behind one closed
**Recipe details & history** disclosure after recording, not in front of it.

Hop recording can use the confirmed recipe's explicit `Hop_N_text` additions,
enabled first-wort text, and a named hop notification's unambiguous addition.
For example, `6.00 oz Willamette` and `3.00 oz Citra` appear as choices beside
the fields. The separate `Hop_N` timer value is never treated as a weight.
**Record Calypso · 1.50 oz**, for example, records that actual addition in one
click, with an explicit receipt and a disabled **Recorded** button afterward.
Use **Other** for changed quantities, different hops, packet alpha acid, or an
additional dose; those manual fields still require Save hops. A recipe button
never borrows alpha acid from, or overwrites, an unfinished manual entry.
After-boil hop notifications without a kettle use the recipe's unambiguous boil
vessel; a whirlpool stand's explicit kettle takes priority. Stale or ambiguous
targets still require an actual vessel choice. No equipment is operated.
Unclear weights remain
visible as instructions rather than guessed values; source snapshots are unchanged.
Plans work from the saved offline recipe and do not silently adopt a changed
live recipe definition.

### Review a finished brew day without downloading (dev28)

**Review finished brew day** opens the report directly inside BrewScribe.
Since logger.22 the report is the brew log sheet described in
[The finished-brew report is a log sheet (logger.22)](#the-finished-brew-report-is-a-log-sheet-logger22).
Its readings are the recorded values, not inferred final readings.

**Download summary ZIP** is optional. Its readable filename uses the saved
brew name and the recorded brew start date/time in the requested display
time zone, for example
`West Coast IPA - 2026-11-04 09-30-00 PST - BrewScribe.zip`.
It does not use today's live recipe or the download time. Names are made
safe for filenames without changing the saved brew name; Unicode names are
preserved through the HTTP download header and the browser's Save action.

The report view uses the same archived HTML and original data as the ZIP,
is refused to other websites when hosted in CraftBeerPi, permits no scripts
or external requests (its fonts are inside the page), and is not stored in
the service-worker cache.
If disconnected or still sending the finished day's queued changes, the
page shows the entries saved on this browser and explains why the full
report is unavailable. Reconnection or **Refresh report** opens the report
without requiring a ZIP. Reviewing never reopens or modifies the log.

The optional temperature CSV uses the exact archived bytes and its own readable
recorded-name/date filename. The local JSON backup also has a recorded-name/date
filename, explicitly labelled UTC. When an extreme recorded instant cannot be
represented in the requested display zone, filenames use the same instant in
UTC and say UTC; no record clock is repaired or replaced with the current time.
Unrecorded tab fields are available separately for copying, not silently included
in the finished report. An already loaded report stays visible through a lost
connection, and switching to another offline day shows only that day's cached
entries until its actual report can load.

### Water treatment in the phase view and remembered shortcuts (dev26)

Strike-water guidance now includes visible **Campden tablet** and other
water-treatment shortcuts, not a Campden button hidden in More. The same
shortcut row stays beside the mash guidance when mash adjustments are relevant.
The actual Treatments & additions form appears before the full reading
worksheet on phones, and beside readings on desktop while open. Mash pH is
the first reading group during mash; all Volume, Gravity and pH fields remain
available. The Additions link takes you directly to its actual entry fields.

Choosing an ingredient from **More ingredient shortcuts**, such as phosphoric
acid, promotes it into the primary shortcuts for later brew days and reloads
on this browser, including offline. This remembers a shortcut name only:
it does not prefill a new day's ingredient, quantity, acid concentration, or
sample. Normal unit-change safeguards retain any existing quantity unchanged.
**Reset remembered shortcuts** restores the ordinary list without changing
current fields or recorded additions; strike-water Campden remains primary.
Preferences do not automatically travel to a different browser or device.

Both forms retain separate, contextual Save actions. While editing additions,
the unrelated Save readings row is hidden rather than competing with the
actual Save addition action. Switching to a reading restores its Save.
No record, recipe link, vessel choice, timestamp, or offline queue is rewritten
by layout changes or shortcut preferences.

### Direct readings and confirm-once recipe following (dev25)

Use the slider or −/+ from an empty Volume, Gravity, pH or sample-temperature
field; typing a value first is not required. The initial slider position is
only an adjustment starting point, not a reading. Merely opening a worksheet,
polling, or scrolling vertically records nothing. Choose **Save readings**
to save the values you intentionally entered. Precise typing and unit/scale
confirmation remain available.

When CraftBeerPi has a recipe open, Start displays its name and a checked
**Use the open CraftBeerPi recipe** choice. Starting with that choice confirms
the recipe once for this brew day; uncheck it to brew manually. An already
open day offers the same one-time confirmation. After confirmation,
BrewScribe follows the observed current step, selects the applicable worksheet
and vessel, and associates subsequent readings, additions and notes with that
confirmed recipe. Actual matching reminders are associated automatically:
there is no requirement to link each reminder again. This never starts,
advances or finishes CraftBeerPi, measures a value, or operates equipment.

Unfinished fields stay with their original worksheet and vessel when the
recipe moves on. An explicitly chosen manual worksheet stays selected until
**Follow current recipe step** is chosen. A changed recipe definition needs
a new confirmation; multiple active steps are explained rather than guessed.
Actual MashInStep and unfamiliar step names remain visible without inventing
a completed measurement stage. Stopping following is shared with other
clients, and never rewrites older entries or their recipe associations.

Confirmation is an immutable server receipt shared across clients, not just
a browser preference. Offline Start, confirmation, and dependent readings
are queued in that order, retain their retry IDs through reload, and require
exact acknowledgements. A new confirmation is checked against the actual host
recipe on reconnect. A stale-profile conflict is explicit and retains the
unsent original records for local backup; it does not silently reassign them.
Unsubmitted field drafts remain tab-local and are lost on reload.

Earlier study notes below describe their historical changes. The previous
typing-first and per-reminder-only policies are superseded by this behavior.

### User-directed kettle defaults (dev23; separate requirement gate, not another study cycle)

The brewer requested step-appropriate kettle defaults. Explicit log/stage
choices and unfinished worksheet vessels come first, then an applicable
unambiguous current recipe target, saved browser equipment roles, and finally
one unique conventional configured-name match. Strike uses HLT / Hot Liquor
Tank; legacy/early/end mash uses Mash Tun; first/last runnings uses the
receiving Boil Kettle; before/during/after boil uses Boil Kettle. Direct-heated
recipe targets take priority over those conventions. General entries have no
invented role. Final transfer suggests the Boil Kettle as the **source**;
select the actual measured configured source or receiver, not an assumed
fermentation destination.

The Vessel selector stays visible and directly editable, with the reason
beside it. Duplicate, ambiguous and removed targets require a clear choice,
not a first-in-list guess or rebinding an old name to a new ID. Optional
**Browser setup → Equipment roles** supports unfamiliar names without
requiring setup for obvious conventional vessels. Roles and explicit choices
work with the last saved offline configuration, clearly labelled as cached.
New explicit choices are remembered per log/stage across deliberate recipe
link changes; earlier exact-context choices remain supported. Drafts remain
tab-local and cannot move vessels during polls, even with incomplete numeric
input. Changing defaults never rewrites entries, raw timestamps, captured
names, recipe links, preferences or offline queue payloads.

### Study 12 corrections (dev22)

- Switching a typed reading's unit or scale back to the one it was entered
  under releases its meaning warning. A different unit still needs explicit
  confirmation or a re-entered reading; fine adjustment and stage drafts
  preserve that safeguard. No numbers are converted.
- Enter from a fine-adjustment control returns keyboard focus to its cleared
  reading after Save, rather than losing focus when that control is disabled.
- Every invalid reading identifies its position among the readings needing
  correction. The linked error list remains available; focus still goes to
  the first problem and the whole bundle remains unsaved.
- Finished logs explain that remaining tab-only fields cannot be recorded.
  When another log is open, guidance points to **Return to open log**, not
  the disabled Start action. Recipe-free runnings guidance no longer implies
  an available recipe, and gravity confirmation correctly refers to a scale.
- Close unit misses such as `gm`, `gms`, `grm`, `mls` and `tsp.` suggest an
  explicit correction instead of offering to save them as custom units.
  Commas get decimal-point/no-thousands-separator guidance. Nothing is
  silently corrected; legitimate custom units still require confirmation.

Reloaded stages and browser preferences, existing contextual Save rows,
deliberate vessel/recipe choices, immutable historical records, SQLite
schema, raw times/CSV/checksums/cutoffs and exact offline acknowledgements
are unchanged. Private reproduction did not substantiate the reported
reload or phone Save regressions; no redesign was made for those claims.

### Study 11 corrections (dev21)

- Compatible neighbouring volume readings still show their plain difference
  after a browser reload or on another device. When capture times cannot be
  compared, the worksheet and report say **elapsed time unknown** and
  **compared in receipt order**; neither invents elapsed time or a flow rate.
  Rate-chart lines remain separate across those gaps.
- Gravity instrument and scale choices are remembered on this browser for
  fresh stages and reloads. Stage drafts with typed readings keep their choices
  (since logger.14, a stage with nothing typed uses the latest choice), typed
  readings retain their meaning checks, and per-reading ATC is not remembered.
- Replacing an unfinished addition quantity updates the live guard to the
  current text, without changing its original unit. A rejected quantity has
  one local explanation rather than an identical preview below it. An empty
  offline queue no longer claims anything was just saved.
- Human reports use the same tablet plural as live receipts and show the
  original typed addition quantity beside its normalized amount.

SQLite schema, deliberate recipe links, immutable historical records,
raw timestamps/temperature CSV/checksums/cutoffs, existing preferences,
queue IDs and exact atomic acknowledgements are unchanged.

### Study 10 corrections (dev20)

- **Volume**, **Gravity** and **pH** links below the stage controls go straight
  to that reading, including on short phones. These are navigation shortcuts:
  the separate fields, stage, vessel and deliberate recipe link do not change.
  Active reminders remain visible and field positions stay familiar.
- Save checks every entered reading before recording anything. When several
  readings need correction, each has its own message and a linked error list
  below Save. Focus moves to the first problem; no part of the bundle is saved.
- If changing a unit or gravity scale leaves a typed number outside its
  supported range, the error gives that range and asks you to switch back or
  enter the actual number. It no longer points to a hidden confirmation button.
  No reading is converted or silently relabeled.
- Immediate receipts repeat the actual saved values and units, including
  separate sample temperatures, as well as their stage, vessel and server
  receipts. A later selection cannot change what the receipt confirms.
- Report wording uses **Boil**, plain temperature-archive descriptions and
  unpadded planned pH. Readings are numeric: typed trailing zeros such as
  `5.30` are not retained, and the report now says so rather than promising
  original typed precision. Stored values, historical snapshots and exports
  are not rewritten. Finish describes copying temperatures only if existing
  temperature logs are configured.

SQLite schema, explicit recipe links, immutable historical records, raw
timestamps/temperature CSV/checksums/cutoffs, browser preferences, queue IDs
and exact atomic acknowledgements are unchanged.

### Study 9 corrections (dev19)

- Removing an explicit addition or hop unit no longer silently changes the
  quantity to the displayed default. Include the measured unit, or clear the
  quantity before using that default. The guard follows a stage draft;
  original typed text is retained in a saved entry.
- Since dev29, CraftBeerPi's temperature setting updates empty fields, including
  the current and returning stages. **Clear** also uses that setting.
  Temperatures already typed keep their own units and confirmation checks;
  no sample is converted or relabeled.
- At tablet widths, unit choices line up with their numeric fields rather
  than with the fine-adjustment controls below them.
- Water-dilution errors appear beside the field needing correction, move
  keyboard focus there, and retain your input. Editing clears old advice;
  calculating still does not record an actual addition.
- A report's reminder dismissal identifies the saved reminder's stage and
  observed recipe state. Dismissal is not a measurement response. Saved
  readings cannot be attached to a reminder afterward: link deliberately
  before saving, or add an explanatory note without duplicating a reading.

SQLite schema, recipe associations, historical snapshots, raw times and
exports, browser preferences and atomic offline acknowledgements are unchanged.

### Study 8 corrections (dev18)

- Planned water and grist show the recipe's stated quantity and unit first,
  for example **7.5 US gal (about 28.4 L)**. The worksheet and summary report
  use only that saved recipe's explicit input. Older snapshots without usable
  source units retain their normalized display; original JSON stays unchanged.
- Intervals below one minute stay labeled in seconds, including **about 59 sec**
  at 59.55 seconds. Rate eligibility still uses the exact elapsed time.
- Hop typo guidance lists only weights. Volume units are identified as
  volumes, not as usable hop weights.
- A bare addition quantity remembers its original displayed default through
  ingredient changes and stage navigation. Returning to that same default
  releases the guard; a different default still needs an explicit unit or
  a cleared quantity. A trailing decimal point is unfinished, not a dose.
- Bare `gal`, `gallon` and `gallons` are ambiguous between US and Imperial.
  Their hint asks for **US gal**, or a spelled-out different unit deliberately
  confirmed as custom. They are never silently interpreted or converted.

Separate readings, deliberate vessel/recipe choices, browser preferences,
offline queue identities, historical snapshots and archive cutoffs are unchanged.

### Study 7 corrections (dev17)

- Starting, finishing, opening or returning to a log clears all four forms'
  old save messages and field errors. A receipt from the previous log no
  longer appears to confirm a save in the new log. Saved entries are unchanged.
- **Clear** removes the unsaved readings' errors as well as their values.
  It does not remove recorded entries, addition/note drafts or instrument setup.
- Planned recipe facts include explicitly supplied sparge water, even when
  mash water and grist are unknown. Sparge water is never used to invent a
  mash water/grist ratio.
- When the browser already knows it is offline, the first local-data display
  says so and offers **Retry connection**. Startup still probes the server,
  and automatic upload and exact acknowledgements are unchanged.

Since dev29, sample-temperature units follow CraftBeerPi on fresh stages;
unfinished samples retain their original explicit unit.
Volume units retain their documented last-choice behavior. Plausible numbers
cannot establish a person's intended unit; check the visible unit, and use
CraftBeerPi's temperature setting to change the default.
No historical values or implicit recipe links are changed.

### Study 6 corrections (dev16)

- Each contextual Save row shows its destination stage and actual selected
  vessel, including on a phone while entering a reading. Receipts name the
  destination that was saved, not a later selection. Notes explicitly have
  no vessel. Historical entries remain append-only; a mistaken reading still
  needs an explanatory note, not a silent edit.
- Choose **Open or previous log**, then press **Open log**. Browsing the
  list with arrow keys no longer switches logs or moves keyboard focus.
  Finish and export always apply to the log named in the heading above.
- Instrument, scale and unit choices precede their numeric readings in both
  visual and keyboard order. Changing an already entered number's meaning
  still requires explicit confirmation, with no automatic conversion.
- Confirming a changed gravity scale or sample-temperature unit immediately
  refreshes the SG estimate and its dilution action. Other instrument and
  sample-condition requirements still apply. Confirming a legitimate custom
  quantity unit also clears its old rejection; it does not save the addition.
- Flow warnings identify their particular interval and its two volumes.
  A short earlier interval no longer appears to deny a later valid rate.
  The original readings, capture times and calculation eligibility are unchanged.

### Study 5 corrections (dev15)

- Earlier samples use Notes for their brewer-reported sampling time. The
  reminder and reference guide now explain that the reading's timestamp is
  still when Save was pressed; no archived times are rewritten.
- Correcting hop weight clears the old error, just as water quantities do.
  Switching ingredients with an unfinished quantity gives its correction
  instruction once, without changing the amount or guessing a new unit.
- Offline status distinguishes saved changes from their entries, for example
  **3 saved changes (4 entries) waiting to send**. Queue IDs and atomic uploads
  are unchanged.
- Only the secondary form being used keeps its Save row pinned. An open Hops
  form no longer pins Save hops above a note being written.
- Reports do not pad measured pH with an extra zero. Displayed volume-change
  rates in the worksheet and report are approximate, rounded to two significant
  digits; exact calculations and raw readings remain in the data files.

Rates still use adjacent readings within one vessel/unit/basis/capture session
and require the same stage and at least one minute. Returning to a stage after
an intervening different-stage reading does not establish a continuous interval
in the earlier stage. Vessel choices remain deliberate per stage; unconfigured
transfer vessels and original typed pH trailing-zero precision are not supported.

### Study 4 corrections (dev14)

- Typing a water-addition name updates the usual-unit hint and live preview
  immediately, including before leaving the name field. Save also checks the
  current name. A changed ingredient never reinterprets an existing bare
  quantity: supply its explicit unit or clear it first.
- Changing an entered reading's unit clears the old unit-specific error,
  but still requires confirmation of the number's new meaning. No conversion
  or automatic assumption is made. Since dev29, CraftBeerPi's setting
  controls sample-temperature units on fresh stages.
- Hop quantity errors use weight examples (`1 oz` or `28 g`). `0z` is flagged
  as a possible `oz` typo, not silently corrected.
- Draft notices state that reloads and closing the page lose unsaved fields.
  Recipe-free mash guidance asks for the actual vessel without referring to
  a nonexistent recipe vessel.
- Finished logs label unanswered reminders **unaddressed**, with no linking
  or dismissal actions or instructions to record a new response. Historical
  responses, dismissals and recipe snapshots are unchanged.

### Study 3 safeguards (dev13)

- Fine adjustment never starts an empty measurement: type an actual value
  first, then use its slider or −/+ buttons. Invalid numbers also leave those
  controls disabled. A vertical touch scroll canceled by the browser restores
  the value that was present before the slider gesture.
- An SG-shaped value such as `1.052` entered as Brix needs an explicit
  scale check, without converting or guessing what was measured. Confirmed
  custom units stay visible; likely typos such as `grms` and `ozs` stay blocked.
- Returning to an open log, starting and finishing keep keyboard focus on
  the log heading. Recent activity uses `1.050 SG` and `°Bx`.
- Summary calculations retain every eligible adjacent volume interval per
  vessel/unit/basis/capture session, not only the last pair. Rates still need
  the same stage and at least one minute. Rounded elapsed-time labels do not
  change the original millisecond timing or calculations in `summary.json`.
- Repeated activation of the same recipe step/stage/phase replaces its older
  unanswered reminder in the waiting list. Earlier cards and original recipe
  observations remain available; no existing reading is credited to a new
  reminder, and a new recipe snapshot starts a separate reminder history.

Saved entries are never edited or deleted. Since logger.14, a mistaken entry
is put right by adding a new one: **Undo** (for 10 seconds after a save) and
**Withdraw** add a withdrawal, and **Correct…** adds a replacement that points
at the original. The original receipt stays in the log and the report, marked
as replaced or withdrawn; summaries and the report's figures use the standing
value. See [Critique fixes (logger.14)](#critique-fixes-logger14).

## What exists locally

- A SQLite brew-day record with active, interrupted, and finished states.
- Optional recipe, target, and equipment snapshots; collecting needs none.
- Timestamped entries retaining their original data and source identifier.
- Stable entry IDs for duplicate-free upload retries. Reusing an ID with
  different content raises a conflict; a failed batch writes no new entries.
- Retry-safe brew-day creation with a client-supplied ID and start timestamp.
  A competing day is rejected explicitly instead of silently merging records.
- Delayed entries can sync into a finished day without reopening it or being
  attached to the next day.
- A server-assigned sequence for synchronization, independent of measurement
  and server wall-clock ordering.
- Per-boot monotonic capture times, NTP confidence, and immutable clock
  observations for bad-clock recovery. Raw timestamps are never replaced.
- Separate interruption and finish operations. The core does not pretend
  that opening a database detects a Pi shutdown.
- Explicit-unit calculations for average volume flow, target arrival time,
  extract points, grain potential, efficiency, dilution, boil-off volume,
  and DME mass at a fixed final volume.
- A one-time copy of existing selected temperature logs when closing a day,
  followed by a downloadable ZIP summary. No second live temperature logger.
- A copy of CraftBeerPi's recipe file, kept with each brew as it starts, for
  the finished-brew report's planned values (logger.22).
- A browser dashboard with Start, raw measurements (including pH), additions, notes, Close,
  Download summary ZIP, and a device-local JSON backup.
- A vessel dropdown populated from CraftBeerPi's configured kettles, with an
  offline-cached list. Entries retain both the kettle ID and the name at capture.
- IndexedDB transactions retaining entries and retry commands before reporting
  local save success. Uploads use their original IDs; conflicts stay queued.
- Offline average flow and water dilution calculations, with stated assumptions.
- A cached offline page on localhost or HTTPS. Plain HTTP Pi clients can
  continue on an already-open page but cannot reopen it offline.
- Optional CraftBeerPi registration at `/brewscribe/`, API and download routes
  that need no CraftBeerPi login but refuse other websites (logger.17), and
  existing-log flushing before Start and Close boundaries.

The low-level store keeps raw entry objects. The development API validates
manual volume, gravity, pH, addition, and note entries, including units, timestamps,
and bounded request sizes. It rejects browser attempts to forge automatic
sensor/step events or report a clean Pi shutdown. Missing sample or calibration
temperatures do not prevent saving a raw gravity reading, and no corrected
value is guessed.

## Recording without repeated setup

When no brew day is open, **Start a new brew day** is the first main card,
separate from **Past brews**. **Finish brew day** returns to that start
state instead of leaving the completed day as the current log. A clearly
labelled finished-day confirmation keeps its summary and review actions
available. Offline Finish and reload preserve this state; the summary
becomes available after that device's saved changes synchronize.
The first upgrade from the older finished-log view also starts here; later
deliberate historical selections remain respected.

Opening a saved day is deliberate. A finished day is labelled as a historical,
read-only review, and starting the next day remains above it. Reviewing does
not reopen or change the finished log. With an active day, the new-day form
is hidden; its name, recording fields and Finish action are primary.
Only local backup/export details are secondary.
Only one log can be open; the new-log hint names the log to finish first.
Finishing requires confirmation, warns about unsaved fields, and never
stops CraftBeerPi or equipment. Viewing an older log offers **Return to
open log**; selecting a preset without a quantity does not pretend there
is an unsaved actual addition.

Saved changes upload automatically after Save, when connectivity returns,
and every 15 seconds. There is no routine Sync now button. **Retry connection**
appears only after a connection/update failure and disappears after recovery.
Uploading never submits unsaved fields.

Each recording form keeps its own Save and feedback nearby, including on
short phone screens. Invalid values are marked beside the affected field
with a clear **Not saved** message and correction focus. Expected offline
capture explains local success and retry without a raw browser exception;
storage, HTTP conflict and protocol failures remain explicit.
After synchronization, the nearby Save message names the actual server
receipts instead of continuing to imply that the entry is waiting. Keyboard
Save keeps focus in the form. **Review recent entries** jumps directly to
the latest receipts, with a return link to the worksheet.

The stage worksheet has separate, permanently labelled **Volume**,
**Gravity**, and **pH** fields. There is no entry-type dropdown, radio group,
or tab that changes what a numeric field means. Enter one or several actual
readings, then choose **Save readings**. Blank readings are not invented,
and an invalid filled reading prevents the whole bundle from being saved.
Valid siblings and one retry command commit atomically on this device.

**Previous** and **Next** follow the brew-day sequence, starting
with **Strike water** before Early mash and including **Boil** between
Before boil and After boil; they
never advance CraftBeerPi's recipe, mark missing readings as taken, or
operate equipment. Separate tab-local drafts preserve unfinished work when
you change context. **Clear unsaved readings** affects only the current
worksheet's measurement draft, not saved records, additions, notes or setup.
Drafts alone do not survive reloading the page or closing the tab.
The selected stage and valid recipe link are remembered per log on this
browser across reload and log switching. A missing/stale remembered link
is explained and needs deliberate selection before another capture.
Unaddressed recipe reminders stay visible, even while another reminder
is linked. Step states incorporate the recorded transitions, including in
historical logs; this page refreshes at sync, normally every 15 seconds.
Heat completion does not create another Strike water reminder when the
active reminder already exists. The Recipe finished notice is not counted
as a missing measurement. With a confirmed recipe, an applicable real reminder
is associated automatically. Without that confirmation, **Link this reminder**
still offers an explicit individual association.

The vessel uses an explicit choice, then the applicable recipe,
browser equipment role, or unique conventional configured-name match. Since
logger.19 it is named beside Total volume ("In Mash Tun") and on additions
("Into Mash Tun"), with **Change** to open the Vessel list there; when none of
those can tell the vessel, the list is already open. Explicit choices are remembered for
that log/stage (with earlier log/context choices retained). Ambiguous or removed mappings require a choice.
Runnings use a known receiving boil kettle, never the mash step's kettle.

Numeric reading controls pair sliders with exact entry and fine adjustment.
Sliders and −/+ can enter an empty field directly. Their initial positions
are not readings until intentionally adjusted; they never save automatically
or silently clamp precise typed values. Since logger.19 an empty reading's
handle shows as a hollow ring at that initial position, and tapping it enters
that value.
The normal volume slider spans 0-20 US gallons (or 0-80 liters), with
0.01-gallon fine adjustments; exact typed volumes beyond that range remain supported.
Changing a scale/unit keeps the typed number and explicitly asks you to
confirm its new meaning or re-enter the actual number before Save. Sliders
and nudges do not bypass that decision; past saved readings are unchanged.
The selected volume unit is remembered on this browser across reloads and
fresh stages; returning drafts keep their own unit. This adds a setting,
not a new storage schema or a reinterpretation of old entries.

**Treatments & additions** is one fixed-purpose form, not two competing
routes with different unit defaults. It opens naturally for Strike water
and mash; unused post-mash entry can collapse, preserving explicit choices
and drafts. Ingredient shortcuts
include Calcium chloride, Gypsum, Epsom salt, Water, Baking soda,
Non-iodized salt, Chalk, Pickling lime, Lactic acid, Phosphoric acid and
Campden tablet. These select a name and usual unit, never an amount,
concentration, ion target or recommended dose. Custom product names remain
editable; include actual acid strength when known.

Additions and hops each have one quantity field: `3g`,
`2.5 mL`, `1/2 tablet`, or `1 oz`. Bare numbers use the explicitly shown
default (usually g for salts, mL for acids and oz for hops), and a live
preview shows what will be recorded. Explicit units override that default
without converting the amount. Ingredient changes keep the original text:
valid bare quantities retain their existing unit; incomplete old quantities
cannot adopt a different default until cleared or supplied with an explicit
unit. Invalid quantities stay unsaved with a nearby explanation.
Likely unit typos such as `gg` and `mml` are rejected; legitimate unusual
units have a deliberate confirmation path rather than an unconditional
arbitrary-string save. The original quantity text is retained along with
the parsed amount and unit. Existing entries and queues are not re-parsed.

The presets were checked against
[Bru'n Water's water knowledge](https://www.brunwater.com/water-knowledge)
(hardness, alkalinity, acids and Campden treatment) and
[Brewfather's water calculator documentation](https://docs.brewfather.app/recipes/water-calculator).
This is actual-addition recording, not a water-chemistry or dosing calculator.
No tablet mass, chemical hydration state or acid concentration is guessed.

Hops, other additions, and notes have their own fixed-purpose areas and
Save actions; saving readings does not record an unfinished addition or note.
Recipe hop buttons are explicitly labelled Record and save their stated dose
in one click. The manual **Other** path keeps its separate Save action.
In **Hops**, weight defaults to **oz**
unless you have an unfinished amount with a different unit; typed amounts
are not silently converted. The optional **Alpha acid (%)** field retains
the packet's percentage unchanged, including zero when supplied. It is
cleared after saving so the next hop variety does not inherit it. Other
additions do not show or save hop-only fields. Hop weights also support
g, lb, and kg. This records the actual addition; it does not calculate IBU.

For mash stages, **Treatments & additions** shows the configured mash
target. The ingredient determines a consistent usual unit: Gypsum uses g
and lactic/phosphoric acid use mL at every stage, without converting an
existing typed quantity. Include acid identity and bottle strength in its name, such
as `Lactic acid (88%)`. A contradictory boil-vessel override is flagged
rather than silently recording a mash adjustment there. Hops remains
separate and secondary, not the default mash action.
Hops opens naturally in **Boil**, not just Before boil.

**Instrument setup** is separate from daily capture. Save the refractometer
wort factor, ATC capability, and calibration temperature/unit once on this
browser. Entries retain their effective setup values, including unit
conversion where needed; changing setup does not rewrite history. Sample
temperature and ATC equilibration/range confirmation belong to each reading.
Gravity and pH have separate sample-temperature fields and units; one
sample's temperature is never silently reused for the other.
Sample temperatures outside the broad cooled-sample range of 50-95 F
(10-35 C) require a separate explicit confirmation of the exact value and
unit before Save. This is a unit-slip check, not a required brewing target
or a temperature correction. Changing the number or unit requires checking
again; missing temperatures remain optional. The summary flags out-of-range
actual sample temperatures without replacing them, including older entries.
Unknown setup still allows raw Brix capture, but not corrected dilution
advice. This profile is browser-local, not a cross-device settings service.
Fresh samples use CraftBeerPi's temperature setting. The previous browser
preference is no longer used by the interface; old stored preferences and
historical samples are not rewritten. A returning draft keeps its own unit.
Readable gravity history includes the actual sample temperature, and
dilution SG is shown to four decimals while its unrounded estimate remains
available to the calculation.

Volume entry shows the actual volume change and elapsed capture interval.
Cross-stage spot checks (such as boil-off and transfer) and intervals shorter
than one minute are not presented as runoff rates, in the browser or summary.
A net volume-change rate chart uses compatible readings in the same stage
over at least one minute, including offline entries. Positive averages mean
volume increased; negative averages mean it decreased. They are not
instantaneous pump or runoff rates. The chart follows the selected
vessel/unit, retains supported earlier intervals, and offers a numeric table.
Different stages, short intervals, browser sessions, invalid intervals, or
missing timing are not bridged by rate-chart lines. Plain differences across
reloads or devices use receipt order with elapsed time unknown; receipt order
does not establish the order in which different devices took measurements.
The horizontal axis is reading intervals,
not a claim that uncertain wall-clock timestamps are correct.

The secondary **Open acid calculator** link opens Brewer's Friend in a new
tab without sending recipe/readings, changing a draft, or recording an
addition. API prefill is not implemented: no documented Brewer's Friend
prefill interface was verified. Brewfather has authenticated recipe APIs,
but connecting an account is a separate integration. Record actual acid
identity/concentration, quantity/unit, and measured pH before and after;
calculator suggestions are not actual additions.

The CraftBeerPi adapter needs no CraftBeerPi login, like CraftBeerPi's own
pages (logger.17). Its static page contains no records; the record and download
endpoints refuse requests a browser marks as coming from another website. The
loopback harness is a separate development server, not a way to expose that API
to the network.

The Vessel dropdown uses CraftBeerPi's kettle IDs and names, never a hard-coded
HLT/BK list or a free-text replacement. Sync refreshes the list. Renaming a kettle
does not rewrite old entries; separate kettles with the same name remain distinct
for flow calculations. A removed selection must be chosen again, while pending
offline entries keep their original vessel ID and name and can still upload.
If the host is unreachable, the last saved list remains available. Without any
configured or cached vessels, measurements and additions are unavailable but
notes still work. Empty and invalid lists are reported explicitly.

For the standalone localhost demo, add `--craftbeerpi-url http://127.0.0.1:8000`
to read the existing simulator's configured vessels. This connection issues only
GET requests, never changes configuration, and does not install BrewScribe in
the simulator. Without this option, the demo reports that no host is connected
rather than inventing vessel choices. The installed adapter reads CraftBeerPi's
kettle controller directly, inside CraftBeerPi. The localhost client uses
the canonical `/kettle/` and `/step2/` routes and refuses redirects.

## Recipe checkpoints and manual brewing

### Recipe brewing-water reference values

BrewScribe can retain explicit planned mash-water, grist and water-profile
values supplied by the active recipe. These are recipe references, not
measurements, automatic treatment recommendations, or values inferred from
recorded salt additions. A step-only recipe with just a name, temperatures
and timers does not establish a water/grist ratio or source-water chemistry.

The optional CraftBeerPi recipe metadata contract is
`basic.brewing_reference`:

```json
{
  "basic": {
    "name": "Example recipe metadata, not a dosing recommendation",
    "brewing_reference": {
      "mash_water": {"value": 30, "unit": "l"},
      "sparge_water": {"value": 15, "unit": "l"},
      "grist": {"value": 8, "unit": "kg"},
      "water_ions_ppm": {"chloride": 150, "sulfate": 75, "calcium": 60},
      "mash_ph_target": 5.4
    }
  },
  "steps": []
}
```

Equivalent explicitly named fields directly in `basic` are also accepted.
`grain_weight` is an alias for grist; `chloride_ppm` and `sulfate_ppm` can
be supplied directly. Volumes require explicit L, mL, US gallons or US
quarts; grain masses require explicit kg, g, lb or oz. Unqualified `gal`
is not assumed to be US gallons. The original supplied fields are retained
in `reference_input`; normalized planned values and calculated ratios are
in `reference_values`.

An already specified `water_grist_ratio` can instead be supplied as
`{"value": 1.5, "unit": "US qt/lb"}` (or explicit `L/kg`).
`chloride_sulfate_ratio` can be a finite number or a string such as `2:1`.
These do not invent absolute volumes, weights or concentrations. When
explicit underlying quantities are also supplied, calculations use those
quantities and report disagreement with the specified ratio. A ratio
without both absolute ion concentrations carries that availability warning.

Water/grist uses **mash water only**, not sparge water, total water or batch
volume. It is supplied in both L/kg and US qt/lb. Chloride:sulfate is
chloride divided by sulfate, with both absolute ion concentrations retained
in ppm. A supplied zero is known data, not a missing value; zero sulfate
does not produce a finite target ratio. Missing/invalid values produce
availability explanations rather than guessed numbers.

Recipe-reference changes create immutable recipe observations just like
other definition changes, so an older log must not borrow a later recipe's
water profile. CraftBeerPi's existing basic metadata can hold these values;
BrewScribe does not edit the controller, parse prose, or implement a full
BeerSmith/BeerXML import to invent missing inputs.

A recipe is optional. Start a brew log explicitly, then use **Checkpoint or
stage** for strike water, early mash, end of mash, first runnings, last runnings,
pre-boil, boil, post-boil, and final-volume/transfer readings.
Selecting a stage associates it with the entries you save;
they never claim that a stage or measurement has happened just because a reminder
is shown. pH entries retain the vessel, reading, and optional sample temperature.
There is no guessed universal correction from hot pH to room-temperature pH.

Mash pH has separate `mash_start` and `mash_end` stages. The early reminder
suggests about 15 minutes after mixing grain and water, not immediately at
dough-in. Take the second reading at the end of the mash, before mash-out or
transfer. Cool both samples to 68-77 F (20-25 C), record their actual
temperatures, and wait for a stable meter reading. Calibrate with fresh pH 4
and 7 buffers according to the meter's instructions. ATC compensates for the
electrode response, not the chemical pH difference between hot and cool wort.
Bru'n Water suggests 5.3-5.5 for most mashes; that is guidance, not a universal
recipe target or an automatic acid-addition recommendation.

References: [Bru'n Water's water knowledge](https://www.brunwater.com/water-knowledge)
for temperature, calibration, and pH guidance; [Brulosophy's mash acid trial](https://brulosophy.com/2016/05/09/water-chemistry-pt-4-phosphoric-vs-lactic-acid-for-mash-ph-adjustment-exbeeriment-results/)
for an example of sampling 15 minutes into the mash. The end-of-mash check is
an additional comparison checkpoint, not a claim that every reference requires it.
Earlier entries tagged `mash` remain unchanged and accepted for late offline uploads.

First and last runnings are separate `first_runnings` and `last_runnings`
stages, not synonyms for end-of-mash or mixed-kettle pre-boil readings.
Sample wort flowing from the mash tun toward the boil kettle, before mixing
with collected wort. Use the receiving boil kettle, not the mash step's kettle.
When the recipe identifies that vessel unambiguously, BrewScribe should use
its configured ID rather than asking again. Otherwise a saved browser role
or unique configured Boil Kettle name can suggest the receiving ID; ambiguous
or stale matches require a choice. No fake hard-coded vessel is created. Take the
last sample while wort is still flowing so you can review whether to continue.
Record pH and sample temperature; gravity and notes are also offered.

The guidance calls attention to runoff pH rising toward 6.0, falling runoff
gravity, grain-bed temperature, and sparge-water alkalinity. These are risk
indicators, not proof that tannins have or have not been extracted, and not
universal automatic stop thresholds. The room-temperature sampling and
calibration guidance above applies; meter ATC does not turn a hot reading
into room-temperature pH. See
[Bru'n Water](https://www.brunwater.com/water-knowledge), particularly its
discussion of pH and bicarbonate during sparging.

When connected to CraftBeerPi, BrewScribe observes its **brewing** step controller
once per second on the server, including when every browser is closed. It records
recipe snapshots and changes to active, stopped, done, error, and reset states.
An active or changed step offers volume, gravity, pH, addition, and note
checkpoints using the step's configured kettle ID. Completion offers to close
the log, but never closes it, advances a step, or operates equipment itself.
No fermentation controller is read.

No special BrewScribe recipe step is required. With existing `MashStep` rests,
the first rest becoming active gets the early-mash guidance; completion of
the last rest gets the end-of-mash guidance only when all mash rests are done.
Intermediate rests, pauses, and errors retain generic checkpoints, not a
claim that the whole mash has ended. Resuming a paused first rest does not
repeat the early-mash label. The early reminder is not a timed alarm:
observing an active step does not establish the dough-in time. End reminders
cannot stop a recipe that has already advanced. Unknown/custom step types
stay generic; a mash-out encoded as an ordinary `MashStep` is not inferred
from its name or temperature. Use the manual end-of-mash checkpoint before
that step when necessary. The manual checklist is always available without a recipe.

New end-of-mash recipe checkpoints also carry first- and last-runnings pH
contexts. Selecting either in the single composer preserves both the recipe
checkpoint ID and the specific runnings stage. They stay available offline and share the parent
checkpoint's dismissal. They prepare you for collection; BrewScribe does not
detect actual wort flow or infer collection start/end from a temperature.
Existing checkpoints remain unchanged; their runnings readings can still
be recorded through the manual checklist. No server-core edits, new recipe
step, or equipment controls are required.

Observed times are not exact original transition times. Short intermediate
states between observations may be unavailable; a step seen going from initial
to done is recorded that way, without inventing a start. State and reminders
commit together, survive restarts, and do not duplicate on repeated observations.
No activity is appended to a finished log, and opening BrewScribe never starts
a log automatically. Earlier activity is not reconstructed.

Checkpoints persist across clients. **Dismiss reminder** is shared after sync,
does not fabricate a reading, and can be queued offline. Recording from a
checkpoint retains its ID with the actual entry and addresses that reminder.
It does not dismiss it or claim the whole stage is complete. The API keeps
legacy `pending`/`dismissed` status and supplies actual `recorded_entries`
as response evidence, including late uploads. The current reminder is near
the stage worksheet; earlier/addressed reminders are secondary. The stage
selector remains one ordered list, not duplicated recipe/stage options.
Use **Clear checkpoint** to record independently. The summary warns about
checkpoints with neither a recorded response nor an explicit dismissal;
new receipts/dismissals update its revision. A connection
failure is reported and the last saved recipe/checkpoints remain available.

## Theme and recording-stage navigation

The logger shares Brew Day's dark slate panel palette, black input faces, blue
selection/actions and amber for things that need attention. The same Barlow 400/500/600 and
Barlow Condensed 500/600/700 font files used by Brew Day are bundled locally
and cached for offline use, including Latin, extended Latin and Vietnamese
subsets. No online font request is required. Their copyright notices and SIL
Open Font License 1.1 are included in `cbpi4_BrewScribe/web/fonts/OFL-*.txt`.
Existing standalone reports retain their report styling.

**Previous** and **Next** (screen readers hear "Previous stage" and "Next
stage") stay in the sticky top navigation while
recording, including when scrolled down to notes or history. They navigate
recording worksheets only, preserve each worksheet's draft, and never advance
CraftBeerPi. The current form's Save row stays below the navigation; resizing
the app recalculates that offset. Stage navigation is hidden in saved-day
browsing/review. Since logger.19 they sit together either side of the stage's
name, in the middle of the top bar. At 1000 px wide and narrower the row above
(Current brew, Past brews, Brew Day) scrolls away; on a phone they are arrow
buttons at the edges, either side of the name.

## Brew Day in its own tab (logger.11)

Inside CraftBeerPi, BrewScribe works in its own browser tab beside Brew Day;
showing BrewScribe inside Brew Day is kept for later. BrewScribe only listens to CraftBeerPi here. It never answers
a prompt and never operates equipment.

- **Brew Day**, with Brew Day's box-and-arrow "opens a tab" mark, at the end
  of the top navigation goes to Brew Day. It
  switches to the Brew Day tab when one of the two tabs opened the other. Tabs
  opened on their own, from bookmarks for example, can't find each other, so
  it opens Brew Day in a new tab instead (checked in Edge and Chromium on 11
  November 2026). Its caption says what Brew Day is waiting for: *checking…*,
  *no alarms*, *N waiting* or *not connected*. It turns amber while anything is
  waiting.
- BrewScribe opens a receive-only connection to CraftBeerPi's `/ws`, which
  carries the same messages Brew Day's title bar is built from. When Brew Day
  has an error, a warning or a prompt waiting, a line under the navigation
  shows them one at a time, in the order Brew Day's title bar shows them, with
  Brew Day's bell or triangle icon and a 2 px border. See
  [The alarm line's order](#the-alarm-lines-order-logger16).
  "N more waiting: …" names the rest and opens into a list, each with its own
  buttons. Each new one is announced once to screen readers. Nothing
  disappears on a timer. Plain information messages are not shown.
- For a reminder that asks for a reading, **Record** opens that stage with the
  cursor in the reading. Once that reading is saved, Record becomes "✓ pH 5.42
  recorded 2:28 PM". The prompt stays until it's answered in Brew Day;
  **Answer in Brew Day** switches tabs. **OK** hides an error or warning in
  this tab only. An OK in Brew Day takes an error or warning out of
  BrewScribe too: see
  [Warnings OK'd in Brew Day](#warnings-okd-in-brew-day-logger18). With no
  brew in progress, Record goes to the Start panel and says why.
- A hop alert's **Record** opens Boil (Before boil for first-wort hops) at that
  hop's one-click recipe button. It records nothing by itself.
- Any stage you choose yourself (Record, a stage link, Previous, Next, the step
  list or HLT treatments) stays open until CraftBeerPi moves to its next step,
  then BrewScribe follows the recipe again. An unsaved reading stays put until
  it's saved, as at any step change. **Follow recipe** goes
  back straight away; **Pause automatic following** keeps the stage. If
  BrewScribe already shows that stage, Record only moves the cursor, and a
  pause you made yourself stays a pause.
- Which reminder opens which stage is listed in `REMINDER_TARGETS` in
  `web/alarms.js`. CraftBeerPi's own "Check mash pH" reminder opens Early mash;
  "BrewScribe: Check mash pH before mash-out" opens End of mash. A test fails
  if a BrewScribe checkpoint reminder has no stage there.
- If the connection drops, BrewScribe tries again after 2 seconds, doubling up
  to 30 seconds, and straight away when its tab is shown again or the browser
  comes back online. Meanwhile the line stays, greyed, under "Can't see Brew
  Day's alarms since 2:41 PM", so an old prompt isn't taken for a live one.
- Brew Day's hop alerts and its timers that run out are prompts too (a hop
  alert waits for *Added*; a timer, titled with its name, for *+5 MIN* or
  *OK*), so they show in this line until they're answered on any screen.
  BrewScribe makes no sound for them, and says so under its server status:
  "Sounds come from the Brew Day tab". A
  phone may pause the sounds of a Brew Day tab that isn't in front; the
  brewhouse monitor still rings.

Other pages can open a stage with a link to `/brewscribe/#stage=<id>`, aimed
at the window named `brewscribe`, optionally adding `&focus=ph`, `gravity`,
`volume` or `note`. The stage ids are those in `manualCheckpoints` in
`web/app.js`, for example `mash_start`, `mash_end` and `pre_boil`.
`/brewscribe/#now` just shows BrewScribe. Because only the part after `#`
changes, an open BrewScribe tab does not reload, so unsaved fields are kept.
BrewScribe removes the `#…` once it has followed the link, so the same link
works again. An unknown stage shows an error and changes nothing. A plain
`/brewscribe/` link would reload the tab, so Brew Day should use `#now`.
Like **Brew Day**, the link reaches an open BrewScribe tab only when one of
the two tabs opened the other. Otherwise the browser opens BrewScribe in a new
tab. Unsaved fields stay in the old tab, which asks before it closes while it
has any.

The server tells the page where CraftBeerPi is through two tags.
`<meta name="brewscribe-craftbeerpi">` is `../` inside CraftBeerPi, for `/ws`.
`<meta name="brewscribe-brew-day">` is Brew Day's own page: the address
CraftBeerPi's `/` sends the browser on to, from `index_url` in its
`config.yaml` (normally `/cbpi_ui/static/index.html`). **Brew Day** links to
that page with `#/` added. A link to `/#/` would be a different address from
the open Brew Day tab's, so the browser would reload Brew Day and lose anything
half-typed there. Without `index_url`, the link falls back to `/#/`. The
standalone development server leaves both tags empty, so it shows no Brew Day
link and opens no connection.

Brew Day names its own tab `craftbeerpi` in dashboard builds from 11 November
2026 on. With an older dashboard, BrewScribe names the tab that
opened it `craftbeerpi` when that tab has no name and is on the same site.

Brew Day's **BREWSCRIBE** tab, which the dashboard gained on 11 November 2026,
opens `/brewscribe/#now` in the tab named `brewscribe`. It
appears only where BrewScribe is installed: Brew Day sends `HEAD /brewscribe/`
and counts any answer but 404. CraftBeerPi answers 405 there, because it
registers the dashboard for GET only and has no way to register HEAD. Keep the
dashboard at `/brewscribe/`; `tests/test_cbpi_http.py` checks it.

## Critique fixes (logger.14)

An Impeccable design critique on 12 November 2026 scored the logger 24/40
(`.impeccable/critique/`). logger.14 fixes all five issues and the minor notes,
with **Past brews** for the saved-brews button and a silent BrewScribe that
says "Sounds come from the Brew Day tab". What changed:

- **The open stage comes first.** Earlier stages fold to one line each, showing
  the values saved there with no cap. On load, on `#now` and when following
  the recipe moves to a new step, the page scrolls so the open stage sits just
  under the sticky top. Its title is BrewScribe's stage, "2 · Early mash", with
  "CraftBeerPi step: Saccharification" under it, then "Saved here: pH 5.42,
  2:28 PM. All on the server."
- **Empty boxes are empty.** The example numbers are gone. The usual range is in
  the label ("most mashes 5.3–5.5"), "Last saved here: 5.42, 2:28 PM" sits
  above the boxes, and slider handles appear only once there's a value (since
  logger.19 they show from the start; see
  [Top bar, vessel and sliders](#top-bar-vessel-and-sliders-logger19)). Save
  with every box empty says "Enter a volume, gravity or pH reading first" and
  marks no box.
- **Receipts in words.** A large receipt beside Save, naming the vessel and
  stage: "✓ Saved · pH 5.42 in Mash Tun · Early mash · 2:28 PM · on the
  server", or "◷ Saved on this device · … · sends when connected". Receipt
  numbers appear only in Recent activity. When the server can't be reached, an
  amber bar in the sticky top says so, with **Retry now**.
- **Undo, Correct… and Withdraw.** For 10 seconds after a save, **Undo** takes
  it back and puts the typed values back in their boxes if those are still
  empty; then **Correct…** replaces it. Recent activity offers Correct… on each
  standing entry of an open brew, and its dialog can also **Withdraw** one.
  All of these add entries; nothing saved is edited or deleted. A
  replacement is final: withdrawing a correction doesn't
  bring the original back. **Clear** moved to the far end of the save row; for
  10 seconds after a clear, **Undo clear** takes its place.
- **The alarm line** got Brew Day's icons and colours, an openable "N more
  waiting" list, a greyed state when the link to Brew Day drops, "✓ recorded"
  once a reminder's reading is saved, and Record on hop alerts. See
  [Brew Day in its own tab](#brew-day-in-its-own-tab-logger11).
- **Following the recipe** is said in words with one **Follow recipe** button,
  and any stage you choose yourself is kept until CraftBeerPi's next step. Each
  stage has one worksheet and one draft, however you reach it, including After
  boil. A stage with nothing typed in it uses the gravity instrument and units
  you chose last; typed numbers keep the ones they were typed with.
- **Phones and narrow windows.** The stage's name stays pinned between Previous
  and Next while the row above scrolls away; on a phone they're arrow buttons.
  Buttons and boxes are 56 px tall (about 9 mm) on phones and touch tablets. In
  the mash, pH comes before the acid form at every width. The alarm line is
  compact on a phone, and the pinned Save row keeps to two lines: Save, Undo or
  Correct…, and Clear; then where it goes, or the receipt in at most two lines.
  On a short screen CraftBeerPi's message and that receipt get one line each.
- **Amber means attention.** Guidance boxes, "Server clock not verified" and the
  Finish button are no longer amber; a clock known to be out of sync still is.
- **Smaller fixes:** Brix and Plato no longer show long decimals; recorded
  recipe buttons read "✓ Recorded: …" and keep the cursor after a one-click
  record; the pH sample-temperature label no longer wraps to three lines on a
  monitor; the Bru'n Water source link is a full-size target; the Equipment
  roles choices fit their boxes ("Automatic (no saved role)"); help text says
  plainly what BrewScribe doesn't do ("BrewScribe never guesses a strength or
  dose" rather than "No strength or dose is inferred"); the standalone
  server no longer crashes while logging a request that timed out before it
  was read.

The report-related notes (the Finish confirmation box and the white report
page) waited for the report work. Since logger.22 the report is dark on
screen, like the app.

## Reminders through STOP and START (logger.15)

On the simulators (12 November 2026), testing found that STOP took BrewScribe's
reminders down in Brew Day and START asked them again. Each STOP and START
added a "no longer needed" line, a new amber prompt and two beeps for each
reminder. NEXT from the last rest did the same to "Check mash pH before
mash-out" on its way into Mash Out.

Since logger.15, a reminder that's already up stays up through STOP, START and
a failed step, and through NEXT while it still applies. Nothing new is asked
while the recipe is stopped or a step has failed. A reminder still comes down
when you press its OK, reset the recipe, load another one, or the brew moves
past the stage it belongs to: "Check mash pH before mash-out", for example,
goes when the boil starts. Timed reminders still wait for a counting timer,
as before.

One consequence: after a STOP meant to abandon a brew, BrewScribe's reminders
stay in Brew Day until you press OK on each or reset the recipe.

`tests/test_native_checkpoints_core.py` checks STOP, START and NEXT on
CraftBeerPi's own step controller.

## The alarm line's order (logger.16)

On 12 November 2026 Brew Day's designer changed which question its
title bar shows first: the most urgent, rather than the oldest. BrewScribe's
alarm line follows the same order, so both tabs show the same thing first. It
matters most on a phone, where BrewScribe may be in front and the Brew Day tab
paused and silent: a hop alert or a timer that has run out no longer waits
behind older reminders. The order, oldest first within each:

1. CraftBeerPi's errors.
2. A timer that has run out ("The 10:00 timer has run out.").
3. What the brew waits on: a question CraftBeerPi sends as a warning or an
   error (a hop to add, Resume brew?, the hold before the boil), or the current
   step's own question, titled with the step's name (the sparge's SPARGE
   STARTED, Whirlpool Hop's NEXT STEP).
4. Warnings without buttons.
5. Everything else, which holds nothing up: BrewScribe's reminders, Check mash
   pH, Brewing Complete and other plugins' questions.

The current step is Brew Day's: the one running, else a stopped or failed one,
else the next not started. BrewScribe reads it from the recipe CraftBeerPi
sends on `/ws` as the tab connects, and from its step updates after that.
`tests/alarms.test.mjs` checks the order with the cases seen at the sparge.

## Warnings OK'd in Brew Day (logger.18)

Warnings already OK'd in Brew Day used to stay waiting in BrewScribe. They
still show in BrewScribe, and now an OK in Brew Day clears them there too.
CraftBeerPi's half is a core change that tells every open page when a warning is
OK'd (the `notification_seen` message), on the `brewday-graphs` branch until it
is released:

- Brew Day's **OK** on an error or warning that has no buttons tells
  CraftBeerPi it has been seen. CraftBeerPi tells every open page, naming that
  one and every other copy it still remembers with the same type, title and
  words.
- A page that connects later, such as a phone that was asleep or a tab whose
  link dropped, is told which ones were OK'd since CraftBeerPi started (the
  last 100).

BrewScribe takes those off its alarm line, so a tab that was asleep catches up
when it reconnects. One line stands for every copy in the same words, as in
Brew Day, and one OK answers them all. CraftBeerPi forgets the oldest copies of
a warning that repeats for a long time, so the newest copy decides: the line
goes once that one is OK'd. A copy that arrives after the OK shows again.
Anything nobody OK'd stays. BrewScribe's own **OK** still hides a warning in
its tab only; whether it should clear Brew Day too is for Brew Day's designer
to decide. A CraftBeerPi without that core change (port 8000's, for now) sends
none of this, and BrewScribe behaves as before there.

`tests/alarms.test.mjs` checks these rules. `tests/test_installed_browser.py`
checks them in the real CraftBeerPi, with a tab taken offline; see "Saving in
the real CraftBeerPi" under Local development.

## Top bar, vessel and sliders (logger.19)

The design changes in logger.19:

- **Previous and Next sit together.** "‹ Previous", the stage's name and
  "Next ›" are one group in the middle of the top bar; Next used to sit against
  Brew Day. The name's slot keeps one width, so the buttons stay put from stage
  to stage. On a monitor the slot also says whether the page is following the
  recipe, with **Follow recipe** beside it as an underlined link. On a phone
  they're still arrow buttons at the edges.
- **Brew Day stands out by colour, at the same size.** It is coloured as Brew
  Day's own title bar is: green with a tick and "no alarms" when nothing waits;
  amber with a bell or a triangle and "2 waiting" when something does; red when
  an error comes first; grey with a dashed edge and "not connected" when
  BrewScribe can't see Brew Day. The words and icons say the same without the
  colour. On a phone it takes an equal third of the first row.
- **The vessel shows only where it matters:** beside Total volume and on
  additions, with a Change link; pH and gravity use the stage's vessel. Total
  volume says "In Mash Tun", the addition form "Into Mash Tun", and
  **Change** opens the Vessel list right there. When BrewScribe
  can't tell the stage's vessel (a fresh CraftBeerPi with no equipment roles,
  for example), the list is already open under Total volume. Once you pick from
  it, it stays open for that stage, so the arrow keys can step through it. At
  transfer the suggestion is still the vessel the wort came from, and the note
  says to change it if you measured the one it went into.
- **Slider handles show before there's a reading.** They used to hide until you
  clicked the slider. Now an empty reading shows a hollow ring at the slider's
  starting value (pH 5.4, 68 °F, 5 US gal and so on), and the box stays empty:
  an untouched slider is never a reading. Tap the ring to enter that value, or
  drag it.

`tests/test_installed_browser.py` checks the vessel list, the handle tap and the
Brew Day colours in the real CraftBeerPi; the browser suites check Change from a
click and from the keyboard.

## Choosing a stage during a refresh (logger.20)

Found while testing logger.19 on 13 November 2026: choosing a stage could,
rarely, leave the page on CraftBeerPi's step instead. Choosing a stage
(Previous, Next, the step list, RECORD or a Brew Day link) switches the page,
then writes the choice to the browser's storage. If the 15-second refresh, or a
dropped connection, redrew the page between the two, that redraw still read
"following the recipe" and went back to CraftBeerPi's step. The choice then
arrived and held the page there, under "Here until the recipe moves on", and a
reading saved then went to that stage. It had been possible since stage links
arrived in logger.11.

Now each choice is counted as its write starts, and a redraw that read storage
before the latest choice leaves the stage alone; the redraw after the write
follows the recipe from the chosen stage. Pause automatic following, Unlink
recipe and the return from HLT treatments are counted the same way.

`tests/browser_recipe_checks.js` forces that gap: it takes the page offline,
which redraws at once, and presses Next in the same moment. Without the fix it
fails every time, with the page held on First runnings; with it, Last runnings
stays chosen through the next refresh.

## Finish, the temperature box and a new device (logger.21)

- **Finish brew day…** is a blue action button, so it's easy to spot when the
  brew is over. It still asks first, because a finished brew is read-only. The
  brew's state beside its name is words beside a dot ("● In progress"), not a
  box, so the two no longer look like a pair of buttons.
- **When CraftBeerPi has already deleted the start of a probe's log**, the box
  above the brew says so in plain words: "Temperatures from the start of this
  brew are gone for Mash Tun: CraftBeerPi has already deleted its oldest log
  files. Finish still saves the rest, with all your entries." It isn't amber:
  nothing can be done about it during the brew. Source details lists each probe
  once ("Mash Tun · °F · log file found · start of this brew already
  deleted") and says how to keep more: raise "Old log files kept"
  (`SENSOR_LOG_BACKUP_COUNT`) in CraftBeerPi's settings. The simulators keep
  six files of about 500 KB per probe and run 30 or 60 times faster than real
  time, so they hold only about the last 40 minutes; at real speed the same
  files last many hours.
- **A new device finds an open brew at once.** On first load the page used to
  wait for its offline copy (the service worker) to be ready before asking the
  server anything. Where that never finished, a new device offered "Start a new
  brew day" until the 15-second refresh, though a brew was open, and Start
  could only fail. The first update now goes out straight away; the offline
  copy finishes in its own time.
- Comments in the code say what it does and why, without names or dates.

The real-CraftBeerPi test now opens a second browser of its own while a brew is
open, with an offline copy that never becomes ready: it must show that brew
within 5 seconds. logger.20 fails it.

## The finished-brew report is a log sheet (logger.22)

The finished-brew report, both `summary.html` in the ZIP and **Review finished
brew day** in the app, is now the brewer's brew log sheet, filled in. It is no
longer a list of saves. From top to bottom:

- **Header:** the brew's name, date, recipe, style, method and equipment, when
  the log was open and how long it ran. When CraftBeerPi's clock ran more than
  5 % faster or slower than real time, as on a simulator, a note under the
  header says so and by how much.
- **Targets:** planned beside brewed for the volume before the boil, the volume
  into the fermenter, original gravity, mash pH, the boil, bitterness,
  brewhouse efficiency and the fermentation targets.
- **Timeline and temperatures:** cards for the key readings (stages with a pH
  reading on top, the others below), lines from each card to dots marking when
  its readings were saved, the recipe steps, and one graph per vessel on a
  shared time axis. Each graph has the measured temperature as one continuous
  line, the recipe's targets in green and the boil point dashed. Sentences
  under the graphs say when the start of a log was lost, what was left out and
  what the ≈ marks mean.
- **Malt and adjuncts, Liquor, the mash and boil schedules, Mash readings,
  Kettle boil, Knock out and Notes.** Each recipe step says when it reached its
  target and how long it held it. Each planned addition shows when it was due,
  and is ticked when a saved addition matches it. A stage with nothing saved
  says "Nothing recorded" in its place.
- **About this record** says which clock the times use, where the temperatures
  and the planned values came from, and what the ZIP holds. The **Entry log**
  at the end lists every entry in the order it was saved. It starts closed and
  doesn't print.

On screen the sheet uses BrewScribe's dark look, like the rest of the app.
Printed, it is a white paper sheet with the same layout, on Letter pages, with
the whole timeline on a page of its own. Its backgrounds (the reading dots, the
bars joining them, the shading behind the simulator note) print even with the
browser's "Background graphics" option off, which is its default.

How the sheet works things out:

- Times are h:mm from the start of the log, on CraftBeerPi's clock. BrewScribe
  lines its entries up with that clock using the step changes both saw. The
  date and "Log open" use the viewer's time zone.
- CraftBeerPi writes log times in the machine's local time, without a zone.
  The sheet turns them back into moments with the local time-zone rules of the
  machine making the report, which is always the machine that wrote the logs.
- Each line passes through every logged temperature. Where one screen column
  holds several, its first, lowest, highest and last are drawn. Log rows more
  than 5 minutes apart break the line, and nothing is filled in. The old
  min/max bars are gone.
- A stretch of over 2 hours with nothing recorded, where either no step was
  running or no vessel's temperature moved more than 2 °F, is left out of the
  graphs and hatched, keeping 15 minutes on each side. Setting
  `LEAVE_OUT_QUIET_STRETCHES` in `cbpi4_BrewScribe/report_data.py` to `False`
  shows the whole log instead, with a tick every 1, 2, 3, 6, 12 or 24 hours.
  The other limits are named constants beside it.
- A step reached its target at the first logged temperature within 0.5 °F of
  it. It held the target until the vessel had been more than 2 °F away from it
  for 2 minutes. The boil step counts only the low side: the kettle reached
  the boil at 0.5 °F below the target or above it, and held it until it had
  been more than 2 °F below the target for 2 minutes.
- A corrected entry shows its latest value. A withdrawn one leaves the tables,
  cards and dots; the entry log still lists both.
- A saved addition is matched to a planned one through the recipe link saved
  with it, or else by name, ignoring case. One that matches nothing is listed
  under the boil schedule.
- The sheet names vessels, never sensor IDs. The vessels come from the copied
  logs. Their graphs go in brewing order, by what the recipe steps that
  control them do: the liquor vessel (a sparge step's), then the mash vessel
  (mash-in and mash steps), then the boil vessel (the boil step, and the
  whirlpool and message steps after it), then any others in the order the
  logs were listed. A vessel with more than one of those jobs goes by its
  earliest; two vessels with the same job go in recipe order.
- `summary.json` still keeps its `warnings` list, but the sheet doesn't print
  it. Each warning is said where it applies instead: a sentence under the
  graphs, the ≈ marks, or "Nothing recorded".
- If the sheet can't be drawn from a brew's data, `summary.html` is a short
  page saying so, the ZIP still downloads, and the next download tries again.

The rest of the ZIP is unchanged. The sheet is one file with its styles,
graphs and fonts inside it; it runs no scripts and fetches nothing. The report
view's Content-Security-Policy now also allows `font-src data:`, so those fonts
load. A ZIP that an earlier version already made stays as it was; the first
download after an update makes a new one.

### The recipe file kept with each brew

CraftBeerPi keeps only the last recipe file uploaded to it, at
`config/upload/beer.xml`, so by the time a report is made it may hold another
recipe. When a brew starts, BrewScribe now copies that file into the brew's
folder beside its archived temperatures, as `recipe.xml`. It copies it once: a
retried start doesn't overwrite it, a file over 2 MB is skipped, and a copy
that fails is logged and never stops the brew starting. The copy isn't put in
the brew's database record, because a retried start compares that record.

The sheet's planned values come from `recipe.xml` when its recipe name matches
the recipe BrewScribe saw during the brew. A brew started before logger.22 has
no copy, so the sheet uses CraftBeerPi's current file when its recipe has the
same name, and says so under About. Otherwise each planned value reads "Not in
the recipe file". The sheet never shows the file's BREWER field. The
standalone development server takes the file's path with `--recipe-file`.

### Not done in logger.22

- Recording CraftBeerPi's UTC offset with each brew. It isn't needed while the
  report is made on the machine that wrote the logs.
- Protecting the start of the logs during the brew, by copying new rows as the
  brew goes or by checking "Old log files kept" at Start.
- Marking entries saved offline, whose times come from a device's own clock, so
  the sheet could print "about" before them. Every browser entry is stored as
  "client_reported", so the sheet can't tell which were saved offline, and
  prints no "about".
- Working out brewhouse efficiency. The sheet shows the planned value and "Not
  worked out".

`tests/test_report_rendering.py` checks the sheet's rules with small made-up
brews, and `tests/test_summary.py` and `tests/test_bridge.py` check the recipe
copy. `temperature_graphs.py` and its tests went with the old report.

## Linked SG, Brix and Plato entry

The gravity group shows editable **SG**, **°Bx** and **°P** fields together.
Typing any of them updates the other two. One gravity slider and its fine-adjustment
buttons update all three; **Slider scale** chooses the slider's increments.
Save records one gravity observation with the original entered scale, value,
instrument and optional sample temperature. The two calculated fields are not
stored as additional measurements. Existing records are not rewritten.
Calculated SG and SG slider adjustments use three decimal places, for example
`1.053`. The original precision of a manually entered observation and the
internal conversion/calculator values are retained.

The linked fields use the uncorrected sucrose-reference relation below and its
inverse, over 0-40 °Bx/°P. Brix and Plato have the same displayed extract value
on this reference basis. These are related scales, not equal-number scales or
interchangeable instruments. The linked display applies no wort factor, alcohol
or temperature correction. Readings outside that conversion interval can still
be saved within the raw validation range; calculated equivalents remain blank.
Any instrument-specific corrected refractometer estimate is displayed separately.

## Refractometer Brix readings

Selecting **Refractometer** defaults the scale to **Brix** and previews an SG
estimate offline. The original Brix and supplied instrument/temperature metadata
are saved unchanged. Reports recompute a separately labeled estimate using
`unfermented_brix_to_sg_v1`:
`SG = 1 + B / (258.6 - (B / 258.2) * 227.1)`, for 0-40 Brix.
Here `B` is displayed Brix divided by the user's measured wort correction factor.
The factor is defined as displayed Brix / reference Brix; no default such as
1.04 is assumed. Without it, the displayed sugar-solution estimate is explicitly
uncorrected. Higher raw readings can still be saved, without extrapolating SG.

Save automatic temperature compensation (ATC) capability in instrument setup.
For each applicable reading, confirm that the
sample and prism have equalized and are within **your meter's** rated ATC range,
or supply equalized sample/prism temperature using the saved calibration temperature. Different
temperatures require cooling to calibration temperature or instrument-specific
correction guidance; BrewScribe does not invent a universal refractometer
temperature curve or apply an extra adjustment to an already compensated reading.
**Use SG in dilution calculator** is enabled only with a supplied wort factor and
confirmed temperature conditions. This fills the calculator, not an actual
addition. These estimates are for unfermented wort, not alcohol-containing beer.

Instrument-specific ATC ranges matter: for example, Hanna's
[HI96841 documentation](https://hannainst.com/hi96841-digital-refractometer-for-beer.html)
distinguishes its measurement-temperature range from its narrower ATC range.
This is a reference example, not an assumption about the user's meter.

## Power loss and incorrect time

The Pi's displayed time is not proof that its clock is correct. Each new entry
keeps its raw timestamp and receipt sequence, plus the server's boot ID,
monotonic milliseconds, and synchronization state. Linux uses its OS boot ID;
platforms without that facility use a process-specific clock ID.

The time probe only reads the local host's NTP status, with a bounded timeout.
It does not contact a time server or change the system clock. Unsupported or
failed checks mean `unknown`, not synchronized. Simulation clocks are not
declared synchronized merely because the host is.

Clock steps and synchronization changes are recorded separately. A wall-clock
step invalidates cached synchronization confidence. Once a later reading is
known synchronized, earlier times in that same boot can receive an explicitly
labeled estimate based on monotonic elapsed time. Original timestamps and
measurements remain unchanged. No estimate crosses a reboot or process-only
clock boundary, and outage duration is not invented.

Browser entries may supply `source_clock` with a runtime UUID `clock_id` and
integer `monotonic_ms`. Preserve that context in the upload queue. It refers to
when the measurement was captured, not when it was uploaded. Do not attach a
current capture time to a manually backdated measurement. A browser cannot
declare its clock NTP-synchronized or gain server trust by copying a clock ID.

`flow_from_timed_readings` uses monotonic elapsed time in one clock domain.
It refuses to calculate across different boots or browser runtimes. A phone
that stays running during a Pi reboot can still measure its own interval.

API entries expose clock provenance and `estimated_*` fields under `timing`.
The original top-level timestamps remain raw, including day start/finish times.
History is ordered by receipt sequence, not by potentially incorrect dates.
Legacy entries without timing provenance remain explicitly unqualified.

`GET /api/clock` returns current confidence and recent clock observations.
Day snapshots include `clock_revision`: when it changes, a client must re-fetch
the full day to refresh estimated-time views even if `last_sequence` did not
change. Clock observations do not create fake measurement entries.

This metadata does not retroactively fix CraftBeerPi's existing temperature
logs, which lack these per-reading boot and monotonic stamps. Their original
timestamps and source order must be retained, and ambiguous timing called out.
The dashboard polls clock confidence and refreshes the selected day's timing
views. Original and estimated event times are labeled separately. OS shutdown
detection is not wired; opening the database alone is not a shutdown detector.

## Closing and downloading a brew log

Use **Finish brew day** on the dashboard, confirm, then select **Download summary
ZIP**. A disconnected close stays queued on that device. The final summary
download waits until that device's entries and close request are acknowledged.
**Download local backup** works without the server and includes pending
operations as well as that device's cached entries.

At Start, BrewScribe saves file identities, sizes, and small fingerprints,
not temperature points. At Close, it records the closing file boundaries
in the same SQLite transaction as the finished state, then copies that
interval once. It uses file order and offsets rather than comparing wall
timestamps, so a Pi returning to 1970 does not reorder or silently exclude
readings. A start requested while disconnected cannot backdate these server
boundaries or recover earlier temperature points.

The downloadable ZIP contains:

- `summary.html`: the brew log sheet (logger.22), one standalone page with
  its styles, temperature graphs and fonts inside it; no scripts, internet
  connection, or chart service.
- `summary.json`: the day, raw manual entries, timing metadata, available
  flow calculations with their assumptions, and the clock and temperature-log
  warnings.
- `events.csv`: manual entries and lifecycle/activity events.
- `temperatures.csv`: the selected temperature points in source order.
- `clock-observations.json`: all stored clock observations for the server
  clock domains represented in the day, not just the latest 200 observations.

The sheet names stages, vessels, ingredients and recipe steps, never codes or
sensor IDs. Original precision, timestamps, entries and clock records remain
in the downloadable data. The sheet's entry log lists every entry in the order
it was saved, with corrections and withdrawals marked.

The browser can request its IANA time zone with
`GET /api/days/{id}/summary/download?time_zone=America%2FLos_Angeles`.
Direct API requests without a zone use explicitly labeled UTC. Time-zone
conversion does not repair an uncertain clock or assign a zone to a
timestamp that lacks one. Named-zone display uses Python `zoneinfo` and
the declared `tzdata` dependency, including daylight-saving rules; each
requested display zone has its own safe summary cache variant. Already
downloaded ZIPs and archived temperatures are not rewritten.

The sheet draws only the frozen, integrity-checked `temperatures.csv`, never
rereads live source logs to draw a graph, and never starts another logger. It
reads the CSV a row at a time. Each vessel has its own graph, and all of them
share one time axis: CraftBeerPi's clock, from the start of the log. The
sheet turns each logged time back into a moment with the local time-zone
rules of the machine making the report, which is the machine that wrote the
logs. Rows in another unit than their vessel's, and values that aren't finite
numbers, are left out of the graphs.

Each line passes through every logged reading. Where one screen column holds
several, its first, lowest, highest and last are drawn. Log rows more than 5
minutes apart break the line, and the gap is shaded "No log"; nothing is
filled in between. Missing data is shaded grey, never an invented curve. The
graphs shrink to fit narrow screens, and nothing on the sheet scrolls sideways,
down to a 320 px phone showing it inside the app.

In `temperatures.csv`, temperature units are declared `c`, `f`, or `unknown`;
they are not guessed. Temperature timestamps remain exactly as logged, with no
invented time zone, boot identity, or correction. CSV text beginning with
spreadsheet formula characters is prefixed with an apostrophe; the separate
numeric temperature column remains numeric. Invalid, nonfinite, and partial
source rows remain visible but do not count as valid numeric temperature
points. Invalid UTF-8 is explicitly flagged and displayed with replacement
characters.

Missing or rotated-away segments, detected rewrites/truncation, and uncertain
timing produce explicit warnings in `summary.json`. The sheet says in plain
words when the start of a vessel's log was lost. The copy can contain only
readings already written to the retained CraftBeerPi files. The CraftBeerPi
adapter flushes the existing log handlers before capturing Start and Close
boundaries; the standalone harness cannot flush another process's buffers.
Data lost before the original logger wrote it cannot be reconstructed.

If copying fails, the day and closing boundary remain saved. Retrying, even
after a process restart, uses the original cutoff rather than including later
readings. A completed CSV recovered without its manifest is labeled
`recovered_unverified`; a missing durable closing boundary is marked unavailable,
not guessed. Cached temperature data is checked against its SHA-256 checksum.

Downloads remain available after the original source logs have disappeared.
Late client uploads rebuild the event summary without recopying temperatures.
Each event/clock revision has its own ZIP file, so an updated summary does not
overwrite an older download already open on Windows. The sheet's About
section says which entries it includes; download again after remaining
clients sync.
ZIP container dates are fixed to a valid date independent of the Pi's clock.

## Calculation assumptions

Volume units are `us_gal` or `l`; an ambiguous `gal` is rejected. Flow uses
readings of the same vessel on the same temperature basis and is an average,
not an instantaneous sensor reading. Target arrival assumes that rate
continues. If flow is zero or away from the target, no arrival time is returned.

Extract calculations use corrected SG and compatible reference-temperature
volumes. Grain yields and DME yield must be supplied, not guessed. Efficiency
above 100 percent remains visible for the dashboard to flag. Water and boil-off
recommendations assume conservation of extract. The DME calculation assumes
a fixed final volume, not that powder adds zero volume.

Hydrometer temperature correction, hot-volume correction, and instrument-specific
refractometer temperature curves remain unimplemented. Brix conversion has explicit
wort-factor and temperature checks rather than inventing those corrections.

## Agreed product behavior still to wire

- Further worksheet refinement after a real brew-day walkthrough; automated
  checks do not establish whether the interaction feels natural to a brewer.
- Recipe inputs from BeerSmith, CraftBeerPi, manual entry, or no recipe/targets.
- Selected sensors displayed from CraftBeerPi's existing readings and history,
  not copied into a second continuous temperature log. BrewScribe adds manual
  measurements, additions, notes, and brewing-step/equipment events. Clock
  observations are timing metadata, not copies of sensor readings.
- Direct event-driven step capture beyond the implemented one-second observations,
  and equipment activity collection when the dashboard is closed.
- Complete guided instrument calibration and correction workflows beyond the
  implemented Brix conversion and explicit temperature-condition checks.
- Explicit Start; recipe start automatically creates a record with notice and
  Undo; manual HLT activation offers to start one if none is open.
- Shared suppression of repeated HLT prompts across browser clients. Four
  hours was proposed, not agreed as the final quiet period.
- Explicit Finish, inactivity reminders, and a finish prompt at recipe
  completion. Automatic sensor activity must not suppress inactivity reminders.
- Clean Pi shutdown finishes the record; unexpected power loss leaves it open
  for resumption. Server restart, Pi shutdown, and browser network loss must be
  distinguished rather than treated as the same event.
- Suggested corrections show assumptions and never operate equipment.
  Suggestions are not logged as completed actions.
- Guided boil-off, dead-space, and transfer-loss calibration, with review before
  saving equipment values. New calibration must not alter past batch snapshots.

Each device has its own queue. Clearing site data, private-browser cleanup,
or losing the device can remove unsynchronized records; download local backups
when needed. There is no promise that private browsing provides durable storage.
Conflicting starts or reused IDs are reported without moving entries into a
different batch. Other batches can still sync. Manual conflict resolution is
not yet a guided workflow.

Offline page reopening uses a service worker that caches only the page,
styles, and scripts, never API responses or downloads. It requires a secure
browser context: HTTPS, or localhost for local development. The interface
states that limitation when opened through a plain HTTP Pi address.

## Local development

Python 3.9 or newer; the core tests use only the standard library. The optional
host HTTP tests use the dependencies already supplied by CraftBeerPi.

```powershell
py -3.12 -m unittest discover -s tests -v
node --test .\tests\browser_math.test.mjs .\tests\service_worker.test.mjs .\tests\vessels.test.mjs .\tests\recipe_follow.test.mjs .\tests\alarms.test.mjs
```

For real-browser IndexedDB regression checks, run the following and open its
printed localhost URL. The page reports PASS or FAIL and removes only its own
temporary test database:

```powershell
py -3.12 .\tests\browser_runner.py --artifacts .\browser-check-artifacts
```

For the complete dashboard checks, open the printed root URL in a fresh test
origin and run `await import("/__tests__/ui.js")` in the browser console.
This also runs the IndexedDB regressions, then exercises the actual vessel
dropdown, manual and recipe-linked pH, Brix conversion, offline retry,
checkpoint dismissal, and summary download. It uses only an isolated temporary
database and fake host fixtures; it never connects to a real CraftBeerPi server.
Restart the runner for a fresh origin before rerunning a partially completed
dashboard check.

The separate user-directed kettle-default regression uses another fresh
private fixture/profile, not the normal suite's already populated log.
It exercises recipe-free stage defaults, recipe/direct-heated precedence,
explicit choices and tab drafts, duplicate/renamed/removed vessels, optional
browser roles, genuine offline reopening/retry, and native mouse/touch/keyboard
Save interactions at desktop, tablet and phone-sized viewports:

```powershell
node .\tests\browser_headless.mjs --kettle-defaults <private-fixture-url> <private-profile-DevToolsActivePort> <owned-artifact-directory>
```

The confirm-once workflow has its own fresh-origin suite:

```powershell
node .\tests\browser_headless.mjs --recipe-follow <private-fixture-url> <private-profile-DevToolsActivePort> <owned-artifact-directory>
```

The phase-additions check uses another fresh fixture/profile:

```powershell
node .\tests\browser_headless.mjs --additions <private-fixture-url> <private-profile-DevToolsActivePort> <owned-artifact-directory>
```

The same fresh-fixture runner also supports `--navigation` for the started-recipe/
earlier-strike/arrow-boundary proofread and `--hops` for expected versus actual hop
amounts, changed recipes, unfinished fields and offline capture. For
`--finished-review`, start `browser_runner.py` with `--temperature-fixture` to
exercise only synthetic retained log segments. That suite checks actual Review
without a download/ZIP request, optional Unicode CSV/ZIP/JSON filenames, report
resizing, exact archived CSV, wrong-day/error rejection and offline recovery.

It measures Campden beside the strike description at 1280/768/390/320 widths,
mash pH beside acid quantity at 1280x900, native Campden recording, promotion
from More without unit reinterpretation, the next actual brew day, real
document/offline reload, and resetting shortcuts without changing records.
Launch Windows test processes with `-WindowStyle Hidden` and Edge with
`--headless=new`; helpers must not open windows or take desktop typing focus.

It checks Start/existing-day confirmation, real step progression, manual
overrides and unfinished samples, profile changes, unfamiliar/multiple active
steps, stopping following, all manual entry kinds, and ordered offline
confirmation/readings through reload and exact reconnect. Native blank-slider
mouse, touch-drag, keyboard and vertical-scroll cancellation are included.

Use the existing headless runner with a newly launched private browser's
loopback debugging port and a dedicated profile. Its evidence includes the
role matrix, screenshots, exact offline receipts and downloaded synthetic ZIP.
Viewport emulation does not establish physical-phone, human-use or complete
accessibility conformance.

For real responsive viewports, also run
`await import("/__tests__/layout.js")` on that root page and inspect
`window.brewscribeLayoutResult`. The isolated fixture checks 320, 390, 768,
and 1280 pixel viewports; production anti-framing headers are unchanged.

`tests/test_cbpi_http.py` also runs BrewScribe behind CraftBeerPi's real login
layer, checking that it works without a login and refuses other websites, plus
subapp routes and a ZIP response. Run it with the existing CraftBeerPi environment;
the standard-library run explicitly skips it if the host libraries are absent.

#### Saving in the real CraftBeerPi (`tests/test_installed_browser.py`)

The browser checks above run BrewScribe on its own stand-in server, which has
no CraftBeerPi login layer, and the host tests sign in through a route made
for them, so neither sees what a brewer's browser sees in an installed
CraftBeerPi. Saving is BrewScribe's main job, so this test does what a brewer
does, in the real CraftBeerPi and a real browser:

1. `cbpi setup` makes a fresh config folder with HLT, Mash Tun and Boil Kettle,
   in Fahrenheit. `cbpi start` runs it on a free port that only this computer
   can reach (never 8000, 8002, 8012 or 8100). CraftBeerPi loads the BrewScribe
   under test the way it loads every plugin, and the page's version badge must
   show that build.
2. Headless Edge opens `/brewscribe/` without logging in, once at 1366x768
   with a mouse and once at 390x844 with a finger.
3. It clicks **Current brew** and starts a brew. A fresh CraftBeerPi has no
   equipment roles, so the Vessel list must already be open under Total volume;
   it chooses Mash Tun there (on the laptop with the arrow keys, and the list
   must stay open while they step through it). It types 20 US gal and pH 5.11
   and clicks **Save readings**. Then it records a 1.050 SG hydrometer reading:
   it taps the sample-temperature slider's handle where it rests, which must
   enter 68 °F, drags it, and saves again.
   Clicks land where the control is on the screen, after it stops moving, and
   fail if anything covers it.
4. Once the brew is open, a second browser with storage of its own, as on
   another device, opens BrewScribe while its offline copy never becomes ready:
   within 5 seconds it must show the open brew, not offer to start another.
5. A reading counts as saved only when the receipt says "on the server" and
   BrewScribe's server returns it with the right value, unit and vessel. After
   a reload, Recent activity must show all three on the server.
6. It also fails on any mention of signing in, any refused `/brewscribe/api`
   request, a "Leave site?" warning, or a script error. Every failed check is
   listed in plain words, so one run shows everything a brewer would hit.

Against logger.16 it lists every problem that build had: the sign-in message, no
vessel to choose, Save greyed out with 20 US gal typed in, "(unit unavailable)"
with the temperature slider switched off, and no readings saved. logger.17
passed it as it was then. Today's version also fails logger.18 on the slider
handle: a tap where it rests entered nothing. With only logger.19's fix for the
vessel list taken out, it fails because the list closes after one arrow key on
the laptop, or one choice on the phone. It takes about 30 seconds and runs with
the rest of the suite.

A third test checks that a warning OK'd in Brew Day leaves BrewScribe (see
[Warnings OK'd in Brew Day](#warnings-okd-in-brew-day-logger18)). A small
test-only plugin raises two copies of a warning, and an error, the way a sensor
or a kettle does. First the Brew Day button must be green with a tick and "no
alarms", then red with a triangle and "2 waiting" once the error comes. The
test OKs the warning as Brew Day's OK does, and checks it
leaves BrewScribe within 5 seconds while the error stays. Then it takes the tab
offline, as a phone is when it sleeps, has CraftBeerPi drop its link, OKs a
later warning and brings the tab back online: that warning must go once
BrewScribe reconnects. logger.17 fails both checks. With only the reconnect
handling removed, it fails the second alone, so the offline tab really misses
the live message. It needs a CraftBeerPi that tells pages when a warning is
OK'd; with any other it is skipped and says why.

It needs the CraftBeerPi environment on `PYTHONPATH`, like the host tests, and
Microsoft Edge or Chrome. Without them it is skipped and says why, unless
`BREWSCRIBE_REQUIRE_BROWSER_TEST=1`. `BREWSCRIBE_BUILD_UNDER_TEST` names a wheel
or folder to test instead of this checkout. `BREWSCRIBE_TEST_CRAFTBEERPI` names
the CraftBeerPi checkout all three tests run instead of the one on the path, for
example `C:\src\personal\craftbeerpi4-graphs`. `BREWSCRIBE_TEST_ARTIFACTS` keeps
screenshots and CraftBeerPi's logs. Release packaging runs it against each new
wheel on both cores the simulators run, master (8000) and
`brewday-graphs` (8012), and stops if any test fails or the warning test
doesn't run on `brewday-graphs`.

Use temporary test databases, not a running controller's configuration.
No existing plugin, simulator, controller, or equipment configuration is changed
by these tests.

To run the local dashboard and API, using a database of your choice:

```powershell
py -3.12 -m cbpi4_BrewScribe --database .\local.sqlite3 --port 8010
```

Open `http://127.0.0.1:8010/`. Starting this server does not install a plugin or
change an existing controller.

To copy selected existing logs at close, point the harness at a local log
directory and declare the sensor IDs and their units:

```powershell
py -3.12 -m cbpi4_BrewScribe --database .\local.sqlite3 --port 8010 `
  --temperature-logs .\existing-logs --sensor BK --sensor HLT --temperature-unit f
```

Selections are snapshotted for each day. Changing the command later does not
change the source selection for a day already started. Runtime copies and
summaries are stored beside the database in its `.archives` directory; they
are not source files.

It binds only to `127.0.0.1`, not to the brewery network, and rejects unrelated
Host and Origin headers. Incomplete requests time out instead of holding a
server thread open indefinitely. Stop it with Ctrl+C. Stopping this development harness
does not claim that a Pi has shut down and does not finish an open brew day.

The API currently supports:

- `GET /api/health`
- `GET /api/clock`
- `GET /api/vessels` for configured kettle IDs and names
- `GET /api/recipe` for the latest observed brewing recipe and recording-day ID
- `GET /api/days`
- `POST /api/days` with a UUID `day_id` and time-zone-qualified `started_at`;
  optional `name`, `recipe`, `targets`, and `equipment`
- `GET /api/days/{day_id}?after_sequence=0`
- `POST /api/days/{day_id}/recipe-link` with stable UUID `entry_id` and the
  normalized `GET /api/recipe` snapshot in `recipe`, or `null` to stop following.
  Returns the exact immutable `recipe_link` receipt; day snapshots include
  the latest receipt even with incremental cursors. New confirmations check
  the host definition; exact accepted retries do not need a live profile.
- `POST /api/days/{day_id}/entries` with an `entries` array, up to 200 at once
- `POST /api/days/{day_id}/finish` with an optional confirmed finish `reason`
- `POST /api/days/{day_id}/resume` with an empty object
- `GET /api/days/{day_id}/prompts` for shared recipe checkpoints
- `POST /api/days/{day_id}/prompts` with `prompt_id` to dismiss a reminder
- `GET /api/days/{day_id}/summary` after close, returning archive status/warnings
- `GET /api/days/{day_id}/summary/view?time_zone=<IANA>` after close, returning
  the exact archived script-free HTML with scoped same-origin framing and no-store
- `GET /api/days/{day_id}/summary/temperatures.csv?time_zone=<IANA>` after close,
  returning the exact archived CSV as an optional meaningfully named download
- `GET /api/days/{day_id}/summary/download` after close, returning the ZIP attachment

Each entry carries `entry_id`, `kind`, `occurred_at`, `source_id`, and `data`.
Manual `data.recipe_link_id` optionally references an accepted same-day
confirmation, including a historical confirmation retained after unlink.
It never reassigns older entries; queued confirmation must upload first.
A volume, gravity, pH, addition or note entry may carry `data.replaces`: the
`entry_id` of an earlier entry of the same kind in the same brew log, which it
corrects. A `withdrawal` entry takes entries back with `data.withdraws`, a list
of 1 to 100 distinct entry IDs of readings, additions or notes in the same log,
and an optional `data.reason`. Both are checked when stored; neither changes
the earlier entries, which stay in the log and the report.
An HTTP acknowledgement means the whole batch was committed. Clients must
retain their queue until acknowledgement and reuse the original IDs on retry.
Conflicts return HTTP 409; clients must preserve the conflicting local entries
and ask for resolution, not discard or reassign them.

## Optional CraftBeerPi connection

The package exports the standard `setup(cbpi)` entry point. In an isolated test
CraftBeerPi environment, a normal package installation allows its plugin loader
to discover BrewScribe. Do not install into a brewing controller yet, and do
not rely on an editable installation being discovered.

The extension reads an optional `brewscribe.json` in the host's configuration
folder. It never overwrites that file or the host's settings. Select only the
brewing temperature series to archive, for example:

```json
{
  "sensors": [
    {"sensor_id": "BK", "label": "Boil kettle", "unit": "f"},
    {"sensor_id": "HLT", "label": "Hot liquor tank", "unit": "f"}
  ]
}
```

An omitted unit uses the host's declared `TEMP_UNIT`, or `unknown` if not
recognized. With no selection, manual recording still works and downloads
explicitly state that temperatures were not configured. Invalid configuration
fails visibly rather than silently dropping the selection.

Records live under `brewscribe/brewday.sqlite3` inside that configuration folder.
The extension registers no sensor listener and issues no equipment commands.
In the browser, the dashboard listens to CraftBeerPi's `/ws` to show what Brew
Day is waiting for (see *Brew Day in its own tab*); it sends nothing on it.
The extension reads CraftBeerPi's `index_url` setting only to link to Brew Day.
It reuses the host's log-flush helper, or existing handlers on older hosts.
The host logger may itself report a failed flush without raising an error;
such readings remain unrecoverable and must not be assumed present.
The dashboard is `/brewscribe/`; API paths use the `/brewscribe/api/` prefix.
HTTP host integration tests use temporary configuration and real session
middleware, not a running controller or rig.

## Publication boundary

Development remains local pre-alpha. The source repository is private; do
not make it public or install it on a brewing controller without approval.

Do not inherit an unrelated checkout's commit identity. Before the first commit,
verify the intended personal author and committer settings. Before any public
release, review the complete history, commit messages, package metadata,
documentation, and artifacts for unintended work-account identifiers. No
personal account details belong in generated source or test fixtures.
