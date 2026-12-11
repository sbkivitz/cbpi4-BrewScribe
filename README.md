# BrewScribe

BrewScribe is a brew-day logger for [CraftBeerPi 4](https://github.com/PiBrewing/craftbeerpi4).
It adds a page to CraftBeerPi where you record what actually happens during a
brew: volumes, gravity and pH readings, water treatments, hop additions and
notes, each saved against the stage of the brew it belongs to. It can follow
the recipe CraftBeerPi is running, and it shows what CraftBeerPi is waiting
for. When the brew is over, BrewScribe copies the brew's part of CraftBeerPi's
temperature logs and makes a finished-brew report: a brew log sheet, filled in.

BrewScribe only records. It never switches heaters or pumps, never starts,
pauses or advances a recipe, and never answers CraftBeerPi's questions for you.
Everything it saves stays on the machine that runs CraftBeerPi, and it needs no
internet connection.

BrewScribe is pre-release software. This README describes version
`0.1.0.dev70`; the badge at the top of BrewScribe's page shows the
version you have installed.

## Features

- **Readings by stage.** Total volume, gravity and pH, each with its own
  optional sample temperature, saved against a stage of the brew: HLT water
  prep, Early mash, End of mash, Sparge water, First runnings, Last runnings,
  Before boil, Boil, After boil, and Final volume / transfer. At Sparge water
  the volume is the water that went into the mash tun, worked out from the
  HLT's level before and after the sparge.
- **Gravity in SG, Brix or Plato.** Type any of the three and the other two
  follow. A refractometer reading also gets an SG estimate, corrected with
  your instrument's wort correction factor if you've saved one.
- **Additions and notes.** Water treatments, acids, finings and hops are saved
  with the amount and unit you type. The recipe's hop additions can be recorded
  with one click. Notes take anything else, in your own words.
- **Recipe following.** Confirm the recipe CraftBeerPi has open, and BrewScribe
  opens the stage that matches the running step and suggests the vessel.
- **What CraftBeerPi is waiting for.** A line under BrewScribe's top bar shows
  CraftBeerPi's errors, warnings and questions, such as a hop to add.
  **Record** opens the stage a reminder asks about.
- **Nothing saved is edited or deleted.** **Undo**, **Correct…** and
  **Withdraw** add new entries that point at the old one, and the report uses
  the value that stands.
- **Keeps working when the connection drops.** Entries are saved in the
  browser first and sent to CraftBeerPi when it can be reached. Several
  devices can record into the same brew.
- **A finished-brew report.** One self-contained page: planned beside brewed,
  a timeline of the readings over each vessel's temperature graph, the
  recipe's schedules, BeerSmith's fermentation and packaging plan, and every
  entry. It prints on Letter paper, with boxes to write in what you measure
  after brew day, and downloads as a ZIP with the data behind it.
- **Brew history.** Past brews lists every finished brew with its brewhouse
  efficiency, boil-off per hour and mash efficiency, and gives the two numbers
  to type into BeerSmith's equipment profile, averaged over your latest real
  brews.

## Requirements

- **CraftBeerPi 4.** BrewScribe is a CraftBeerPi plugin and runs inside
  CraftBeerPi's server. It works with stock CraftBeerPi 4; recording has been
  checked with CraftBeerPi 4.7.7. A few features need CraftBeerPi capabilities
  that stock CraftBeerPi doesn't have: see
  [Optional CraftBeerPi capabilities](#optional-craftbeerpi-capabilities).
- **Python 3.9 or newer**: the Python that runs CraftBeerPi. BrewScribe's only
  other dependency is `tzdata` (time-zone rules), which pip installs with it.
- **CraftBeerPi's sensor log files**, if you want temperatures in the report.
  BrewScribe copies them from CraftBeerPi's `logs` folder. CraftBeerPi writes
  them while its `CSVLOGFILES` setting is `Yes`, which is the default.
- **A current web browser** on a laptop, tablet or phone. To reopen
  BrewScribe's page while the connection to CraftBeerPi is down, the page has
  to come over HTTPS or from `localhost`. Over plain HTTP, keep the page open:
  it carries on working and sends what you saved once it can.

### Optional CraftBeerPi capabilities

Recording, recipe following, the temperature logs and the report all work with
the stock CraftBeerPi 4 release. A few features use additions to CraftBeerPi
that aren't in an upstream CraftBeerPi 4 release yet. BrewScribe uses each one
where it's there, and carries on without it.

**Brew Day.** BrewScribe's page refers throughout to Brew Day. Brew Day is a
dashboard page for CraftBeerPi's web interface, for running a brew from one
screen: the brewery's vessels and their controls, the recipe's steps, and a
title bar that shows what CraftBeerPi is waiting for, with alarm sounds. Where
it's installed, it's the web interface's start page. It isn't part of the
stock CraftBeerPi 4 web interface. BrewScribe is made to run in its own browser
tab beside it:

- Brew Day's **BREWSCRIBE** tab opens BrewScribe (`/brewscribe/#now`) in a
  browser tab named `brewscribe`, and Brew Day names its own browser tab
  `craftbeerpi`, so the two tabs switch to each other instead of opening new
  ones.
- Brew Day shows CraftBeerPi's notifications, BrewScribe's reminders among
  them, and plays their sounds. BrewScribe's alarm line shows the same items
  in the same order, without sound.

Without Brew Day, open `/brewscribe/` yourself, for example from a bookmark.
BrewScribe's **Brew Day** button then opens the web interface's usual start
page, in a new tab unless BrewScribe was opened from it. Wherever BrewScribe's
page says Brew Day, such as "Answer in Brew Day", read it as CraftBeerPi's own
web interface.

**Step changes and checkpoint reminders.** These need three things in
CraftBeerPi's core:

- the step listener hook, which tells plugins about every recipe step change
  (`cbpi.step.add_listener()`, `cbpi.step.remove_listener()` and
  `cbpi.step.snapshot()`);
- notifications that stay up until the plugin that raised them takes them down
  (`cbpi.notify(..., keep=True)` returning an ID, and
  `cbpi.notification.retire()`);
- the simulated-time clock: one clock that plugins can wait on, which can also
  run faster than real time to simulate a brew (`cbpi.api.clock`, with
  `sleep_until()`).

With them, BrewScribe records each step change the moment it happens, with
CraftBeerPi's own time, and raises checkpoint reminders as CraftBeerPi
notifications: "BrewScribe: Record strike water", "Check mash pH before
mash-out", "HLT level before the sparge", "Check first runnings", "Check last
runnings", "HLT level after the sparge", "Record before-boil readings",
"Record after-boil readings" and "Record final volume and OG". "Record strike
water" comes with the first step that prepares the strike water before the
first mash rest (BrewStart, a heating step or MashIn), and stays up through the
others until it's answered. It asks for all the water in the HLT once it's
filled, before any goes to the mash tun, not just the strike. "Check mash pH
before mash-out" comes five brewing minutes before the last mash rest's timer
runs out. "HLT level before the sparge" comes as the sparge step starts, just
before "Check first runnings", and asks for the HLT's level before the sparge
pump starts. "Check last runnings" comes five minutes before the sparge step's
timer runs out. "HLT level after the sparge" comes once the sparge step is
done, before "Record before-boil readings", and asks for the HLT's level
again. "Record final volume and OG" comes when every recipe
step is done, while the wort is still in the kettle: it asks for the kettle's
volume, then the OG from the cooled wort going into the fermenter (or in the
fermenter, once the recipe's top-up water is mixed in), and gives the recipe's
planned OG. Pressing **OK** on a reminder only dismisses it: it
never saves a reading or moves the recipe on. BrewScribe remembers which
reminders have been dismissed, so restarting CraftBeerPi doesn't ask them
again.

Without them, BrewScribe follows the recipe by reading CraftBeerPi's steps once
a second, so a step that lasts less than that can be missed. BrewScribe's own
page still shows its step reminders, but none appear in CraftBeerPi. When
CraftBeerPi starts, BrewScribe logs and sends a notification, "BrewScribe
reminder warning", saying "This CraftBeerPi version can't show all of
BrewScribe's reminders."

**The mash pH reminder.** With `cbpi.step.enable_mash_ph_reminder()` and
`cbpi.step.mash_ph_reminder_status()`, BrewScribe switches on CraftBeerPi's
"Check mash pH" reminder when it starts. CraftBeerPi then raises it 15 brewing
minutes after you confirm mash-in, and BrewScribe's Early mash stage shows
whether it is waiting for mash-in, counting down, showing or answered. Without
them, BrewScribe's page says the reminder isn't available: check pH yourself
about 15 minutes after mixing grain and water.

**Knowing what has been answered or OK'd.** BrewScribe's alarm line listens to
CraftBeerPi's `/ws` messages. Stock CraftBeerPi announces each new error,
warning and question there, but doesn't say when one has been answered. A
CraftBeerPi core that also sends these messages keeps BrewScribe's line in
step with Brew Day:

- `notification_retired`: a question has been answered or is no longer
  needed, or a warning has been OK'd;
- `notification_seen`: the warnings already OK'd, sent to a page as it
  connects, so a tab that was asleep catches up;
- `notification_waiting`: the questions still waiting, sent to a page as it
  connects, along with the questions themselves.

Without them, a question answered in CraftBeerPi stays in BrewScribe's line
until you reload BrewScribe's page, a warning OK'd in CraftBeerPi stays until
you press **OK** in BrewScribe as well, and a question raised before
BrewScribe's page connected doesn't show there.

**Writing out the sensor logs.** At Start and Finish, BrewScribe asks
CraftBeerPi to write out the sensor log rows it is holding in memory, with
`cbpi.log._flush_datalogger()`. Without that helper, BrewScribe flushes
CraftBeerPi's sensor loggers itself, with the same result.

## Install

Install BrewScribe into the Python environment CraftBeerPi runs in. CraftBeerPi
4 is usually installed with pipx, under the name `cbpi4`. Either install
straight from this repository's URL:

```sh
pipx runpip cbpi4 install git+<this repository's URL>
```

or clone the repository and install from the folder:

```sh
git clone <this repository's URL> cbpi4-BrewScribe
cd cbpi4-BrewScribe
pipx runpip cbpi4 install .
```

If CraftBeerPi runs in an ordinary virtual environment, use that environment's
pip instead, for example `/path/to/craftbeerpi-venv/bin/pip install .`

Install it normally, not as an editable (`-e`) install. CraftBeerPi finds
plugins by listing the installed top-level Python modules whose names start
with `cbpi`, and BrewScribe's module is `cbpi4_BrewScribe`; an editable install
may not be listed.

Then restart CraftBeerPi. The plugin loads by itself, and nothing goes in
`config.yaml`. `cbpi plugins` lists the installed plugins, and should now
include `cbpi4-BrewScribe`.

To update, install again with `--upgrade` and restart CraftBeerPi. To remove
it, run `pipx runpip cbpi4 uninstall cbpi4-BrewScribe`. Your brews stay in
CraftBeerPi's config folder (see [Data and privacy](#data-and-privacy)).

## Using BrewScribe

### Opening the page

Open CraftBeerPi's address followed by `/brewscribe/`, for example
`http://raspberrypi.local:8000/brewscribe/`. No CraftBeerPi login is needed,
as for CraftBeerPi's own pages. The page works on a laptop beside the kettle
and on a phone.

The browser tab shows BrewScribe's own icon, a pen nib on a blue tile, so
it's easy to find beside CraftBeerPi's. A phone can also add BrewScribe to
its home screen with the same icon, from the browser's menu or share button.
On an iPhone, switch off **Open as Web App** when adding it: BrewScribe then
opens in a Safari tab and can still switch to CraftBeerPi's.

The **Brew Day** button at the right of the top bar goes to
[Brew Day](#optional-craftbeerpi-capabilities), or to CraftBeerPi's usual
start page where there's no Brew Day. Its colour and caption say whether
CraftBeerPi is waiting for anything: green with "no alarms", amber with
"N waiting", red when an error comes first, and grey with "not connected" when
BrewScribe can't see CraftBeerPi's messages.

### Starting a brew

Under **Current brew**, the **Start a new brew day** panel asks for an
optional name; left blank, the brew is named after the recipe (or just "Brew")
and the date. If CraftBeerPi has a recipe open, a ticked box offers to use it:
leave it ticked to have BrewScribe follow the recipe, or untick it to record by
hand. Then choose **Start brew day**. Only one brew can be open at a time.
Finished brews are under **Past brews**.

Opening BrewScribe never starts a brew by itself, and BrewScribe records
CraftBeerPi's step changes only while a brew is open.

### Recording

The brew's stages run down the page in brewing order. One stage is open at a
time; **‹ Previous** and **Next ›** in the top bar move between them, and the
other stages fold to one line showing what was saved there. Without a recipe
or a chosen stage, readings go under General observations.

In the open stage:

- **Readings.** Total volume, Gravity and pH each have their own boxes and
  their own optional sample temperature. Type a value, or use the slider and
  the − and + buttons; an untouched slider is never a reading. Enter one
  reading or several, then choose **Save readings**. Empty boxes are never
  saved, and if one reading is invalid, nothing is saved and the problem is
  marked beside it.
- **Gravity** can be typed as SG, °Bx (Brix) or °P (Plato). Choose
  Hydrometer or Refractometer as the instrument. The empty SG box starts with
  `1.0` when you click into it, grey and slanted, so you type the rest: `40`
  for 1.040. Typing the whole figure also works. To change a figure, select it
  and type the new one, `52` or `1.052`, or delete back to `1.0` and type
  `52`. `1.0` on its own is never saved; type `1.000` for an SG of 1.000.
- **Treatments & additions** takes salts, acids, Campden tablets, finings and
  extra water, each with an amount and unit such as `3 g`, `2.5 mL` or
  `1 tablet`. Shortcuts fill in the name and the usual unit, never an amount.
  A bare number uses the unit shown beside the box, and a unit you type is
  kept as typed.
- **Hops.** The recipe's hop additions appear as **Record** buttons that save
  the stated amount in one click. **Other** takes a different hop, amount or
  alpha acid.
- **Notes** take anything else. A note doesn't need a vessel.

After each save, a receipt beside the Save button says what was saved, in
which vessel and stage, at what time, and whether it has reached CraftBeerPi
("on the server") or is waiting on this device.

The **Brew log** lists every entry in the brew: yours, and the steps
CraftBeerPi ran. It runs oldest first with the newest at the bottom, like a
paper log, and stays at the newest unless you scroll up to read; then a
button counts what came in below. Select an entry for its details, or to
correct it. On a screen 1600 pixels or wider it has its own column beside the
worksheet; on narrower screens it's under the stages.

Sample temperatures use CraftBeerPi's temperature unit setting. Volumes can be
US gallons or liters; the browser remembers your choice.

### Vessels

Readings and additions are saved against one of CraftBeerPi's kettles. The
vessel is named beside Total volume ("In Mash Tun") and on the additions form,
with **Change** to pick another. At Sparge water it's the vessel the water
came from ("From HLT"). Unless you've chosen one yourself for that stage,
BrewScribe suggests it in this order:

1. the kettle the recipe's step uses, except at HLT water prep and Sparge
   water, whose water comes from the HLT whichever kettle the recipe heats;
2. a role you saved under **Tools & setup → Equipment roles** (HLT, Mash Tun,
   Boil Kettle), which is remembered by this browser;
3. the only kettle with the stage's usual name: HLT or Hot Liquor Tank for HLT
   water prep and Sparge water, Mash Tun for the mash, Boil Kettle from first
   runnings on.

If none of these settles it, the vessel list is open for you to choose. At
Final volume / transfer, the suggestion is the Boil Kettle: read the volume
there before the wort leaves. BrewScribe has no fermenter vessel; it works out
the volume into the fermenter from the kettle's volume (see
[Calculations and assumptions](#calculations-and-assumptions)).

Final volume / transfer is also where the brew's OG is saved. Its Gravity
heading gives the recipe's planned OG ("planned OG 1.049"), a line under it
says to take the OG from the cooled wort going into the fermenter (or in the
fermenter, once the recipe's top-up water is mixed in), and once an OG is
saved, Last saved here says how far it is from the plan, in the report's
words: "4 points over the planned 1.049".

It's also when the yeast is pitched, so the stage lists each yeast in the
recipe file, one to a line, in the report's words without the attenuation:
"Yeast: Cablecar (Imperial Yeast L05): liquid, 2.0 pkg, ferments 55–65 °F".
A yeast the recipe adds in the secondary ends with "added in secondary".
Temperatures are in the unit the report will use. With no recipe file for the
brew, or no yeast in it, the stage lists none.

### Sparge water

Sparge water records how much hot water went from the HLT into the mash tun
for the sparge. It's the stage between End of mash and First runnings.

Where other stages ask for a vessel's total volume, Sparge water asks for the
HLT's level twice, side by side where there's room: **Before the sparge** and
**After the sparge**, both in the stage's volume unit. Read the first before
the sparge pump starts and the second when the sparge ends. As you type, a
line under the boxes works out the difference: "Sparge water 5.4 US gal: 10.0
before the sparge less 4.6 after." That difference is the reading saved, with
the two levels beside it. The level after the sparge has to be lower than the
level before.

The two levels come at different moments, and BrewScribe's reminders in
CraftBeerPi ask for each: "HLT level before the sparge" as the sparge step
starts, and "HLT level after the sparge" once it's done. You can give either
level here or in Brew Day's box on the reminder, and each screen shows a level
given on the other.

- **Save readings** with only the level before keeps it in BrewScribe until
  the level after, and says so: "✓ Kept · HLT 10.0 US gal before the sparge".
  BrewScribe's server keeps it for the open brew, through restarts. With
  nothing typed there, the Before box shows it on every device, in its own
  unit, and the line under the boxes says when it was kept. A new level before
  replaces it.
- With the level after too, **Save readings** saves the sparge water worked
  out from both, as above. A sparge water saved any way, here or in Brew Day,
  uses up the kept level, and so does finishing the brew. The kept level is
  never an entry on its own, so it isn't in the log, the report or the
  downloads.
- A level before that isn't kept yet, because it hasn't been saved or the
  server couldn't be reached when it was, stays in this browser tab as an
  unsaved field. If you move on to First runnings, or the recipe moves on
  while Sparge water is open, it stays at Sparge water: other stages name it
  ("Unsaved in Sparge water: HLT level before the sparge, 10.0 US gal") with
  **Go there**, and **Finish brew day…** lists it. As with any unsaved field,
  reloading or closing the tab loses it.
- **Finish brew day…** also says when BrewScribe is keeping a level before the
  sparge but the sparge water isn't saved.

If you'd rather type the volume itself, for example because water went into
the HLT during the sparge, choose **Type the sparge volume instead** and type
the sparge water into the mash tun. **Work it out from the HLT's levels**
goes back to the two levels.

The sparge water is never taken for what the HLT holds: it isn't compared
with the HLT's volumes, and the report gives it as the sparge liquor brewed,
beside the planned sparge water.

### Following the recipe

Once you've confirmed the recipe, BrewScribe follows it: as CraftBeerPi moves
from step to step, BrewScribe opens the matching stage and links what you save
to the recipe. It recognises stages from the steps' types and names. For
example, a step named Sparge, Lauter or Runoff opens Sparge water while it
runs, so the HLT's level can be read before the sparge pump starts; First
runnings and Last runnings are the next stages, and Last runnings opens once
the step is done. Mash out opens End of mash. A step it doesn't recognise
keeps its own name.

A stage you choose yourself (with Previous, Next, the stage list or a Record
button) stays open until CraftBeerPi moves to its next step; then BrewScribe
follows the recipe again. **Follow recipe** goes back at once, and **Pause
automatic following** stays where you are. Unsaved fields stay with their own
stage.

Changing a step's settings in CraftBeerPi while you brew, such as the strike
temperature in Brew Day or BrewStart's start time, leaves it the same recipe:
BrewScribe keeps following it and doesn't ask its reminders again. A recipe
with another name, or with steps added, removed, renamed or loaded again, is a
different recipe.

If CraftBeerPi loads a different recipe before anything has happened with the
one the brew follows (none of its steps has run since the brew started, and
nothing has been saved against it), BrewScribe follows the new one by itself.
So you can start the brew day first and load the recipe after. Otherwise
BrewScribe asks you to confirm the different recipe before following it.

### Reminders and CraftBeerPi's alarms

A line under the top bar shows what CraftBeerPi is waiting for, one item at a
time and the most urgent first: errors, then a timer that has run out, then
what the brew is waiting on (a hop to add, a question from the current step),
then warnings, then everything else. "N more waiting" opens the rest.

- **Record**, on a reminder that asks for a reading, opens that stage with the
  cursor in that reading's box. Once the reading is saved, it says so ("✓ pH
  5.42 recorded"). A reminder that asks for two readings, such as "Record final
  volume and OG", puts the cursor in the first one not yet saved, and says so
  only once both are saved ("✓ 11.4 US gal · 1.053 SG recorded"). "HLT level
  before the sparge" and "HLT level after the sparge" open Sparge water at the
  HLT's level before or after the sparge; the first says "✓ HLT 10 US gal
  kept" once BrewScribe keeps that level. A reading saved in Brew Day's box on
  a reminder shows here like any other.
- **Record** on a hop alert opens Boil (Before boil for first-wort hops) at
  that hop's recipe button. It records nothing by itself.
- In a Brew Day version that supports the addition box, **Record** on a
  boil, first-wort or whirlpool reminder opens the box there. Check the
  actual amount, edit it if needed, and choose **Save** to record it in the
  open BrewScribe log. Hop alpha acid is optional; it is never copied from
  the recipe as an actual reading. Dismissing a reminder does not record an
  addition, and saving never starts equipment or advances a recipe step.
- **Answer in Brew Day** switches to Brew Day, or to CraftBeerPi's usual start
  page where there's no Brew Day. BrewScribe never answers a question itself.
- **OK** hides an error or warning in BrewScribe's tab only.

If the connection to CraftBeerPi's messages drops, BrewScribe keeps trying,
and the line stays, greyed, so an old question isn't taken for a live one.
BrewScribe makes no sounds itself.

Other pages can open a stage with a link to `/brewscribe/#stage=<id>`, aimed at
the browser tab named `brewscribe`, optionally followed by `&focus=ph`,
`gravity`, `volume`, `level-before`, `level-after` or `note`.
`level-before` and `level-after` are Sparge water's boxes for the HLT's level
before and after the sparge. The stage IDs are `strike_water`, `mash_start`,
`mash_end`, `sparge_water`, `first_runnings`, `last_runnings`, `pre_boil`,
`boil`, `post_boil` and `transfer`. `/brewscribe/#now` just shows BrewScribe,
with the open brew at its open stage. `/brewscribe/#past` opens Past brews, and
`/brewscribe/#brew=<day_id>` opens one brew: a finished brew as clicking it in
Past brews does, and the open brew as `#now` does. The ID can be in capitals
or small letters. A link to a brew BrewScribe doesn't have opens Past brews
and says so. Only the part after `#` changes, so an open BrewScribe tab
doesn't reload and keeps anything typed.

### Undo, Correct and Withdraw

Nothing saved is ever edited or deleted. For 10 seconds after a save, **Undo**
takes it back and puts the typed values back in their boxes, if they're still
empty. After that, **Correct…** saves a replacement, and **Withdraw** (inside
Correct…) takes an entry back. Both are new entries that point at the
original. The original stays in the log and the report, marked as replaced or
withdrawn, and calculations and the report's figures use the value that
stands.

### Working without a connection

Every entry is saved in the browser before it is sent. When CraftBeerPi can't
be reached, an amber bar says so, entries wait on the device, and they're sent
automatically when the connection comes back (BrewScribe also tries every 15
seconds, and **Retry now** tries at once). Each device keeps its own queue, so
clearing the browser's site data, or losing the device, loses anything not yet
sent. **Download local backup** saves this browser's entries and queued
changes as a JSON file.

Unsaved fields belong to the browser tab: reloading or closing the tab loses
them, and BrewScribe asks before the tab closes while it has any.

When connected, BrewScribe checks the server for its page files instead of
keeping an older interface indefinitely. Offline, it uses a complete cached
copy. An open tab shows **Reload BrewScribe** when its offline copy updates;
save or clear unfinished fields first. Saved entries and queued sends stay
on this device across the reload.

### Finishing a brew

The amber **Finish brew day…** button sits in the top navigation beside
**Current brew** and **Past brews**. It asks first because a finished
brew is read-only. When the Boil Kettle's volume or the OG isn't saved at
Final volume / transfer, it lists what's missing and what the report will do
without it, along with anything typed but not saved. **Record them** (or
**Record the OG**, **Record the volume**) opens Final volume / transfer with
the cursor in the first missing box, **Finish without them** finishes anyway,
and **Cancel** changes nothing. With both saved, it shows them, against the
planned OG, and the cursor starts on **Keep recording**. On a screen too small
for the whole box, it opens at its heading instead, so you read what's missing
first. Finishing never stops CraftBeerPi or any equipment. When you finish,
BrewScribe copies the brew's part of CraftBeerPi's temperature logs: from the
point the logs had reached when the brew started to the point they've reached
when it finishes. Entries that a disconnected device sends later still join
the finished brew. After that, BrewScribe records nothing more for the brew:
the printed report has boxes to write in what you measure later.

If an After boil gravity is already saved and no transfer gravity is saved,
**Use After boil gravity and finish** closes the log in one confirmation.
The report uses that original reading as its OG source; no duplicate is
created. A typed but unsaved gravity is still listed as unsaved.

On simulators, recorded clock-move markers keep temperature curves and step
events aligned after a speed change. The archived timestamps and raw rows
are preserved unchanged; only the report's time mapping is adjusted.

If a recipe that already ran to the end in the open log is started again, or
another one is, BrewScribe asks under the stage's title whether this is a new
brew. **Start a new log** finishes the open log and starts another, named
after the recipe and the date and following it. **Keep using this log**
carries on as before and isn't asked again for that brew. Entries never move
between logs, so anything saved before you answer stays in the open log, and
the question says how many there are. Something typed and not saved holds
**Start a new log** back until it's saved or cleared.

### The finished-brew report

**Review finished brew day** shows the report inside BrewScribe; it's the same
page as `summary.html` in the ZIP. From top to bottom:

- **Header:** the brew's name and date, when the log was open and for how
  long, then what the recipe file says: the brewer, with the assistant brewer
  after the name, the recipe with its method, the style with its ranges (OG,
  FG, colour, IBU, ABV and carbonation), the yeast with its form, amount,
  attenuation and fermentation temperatures (and "added in secondary" for a
  yeast the recipe adds there), and the equipment profile's name.
- **Targets:** planned beside brewed for the volume before the boil, the volume
  into the fermenter, original gravity, mash pH, mash efficiency, brewhouse
  efficiency, the boil, boil-off, bitterness and fermentation. Mash
  efficiency, brewhouse efficiency and boil-off each end with the arithmetic
  behind them, or say what's missing. The original gravity also says where it
  sits in the style's OG range: "within the style's 1.045–1.060", or how many
  points above or below it.
- **Timeline and temperatures:** cards for the key readings, the recipe's
  steps, and one temperature graph per vessel, all on one time axis. The
  measured temperature is red, the recipe's targets green, and the boil point
  a dashed grey line.
- **Malt and adjuncts, Liquor, the mash and boil schedules, Mash readings,
  Kettle boil, Knock out, Fermentation and packaging, and Notes.** The Liquor
  box opens with the recipe file's water profile: its amount, its calcium,
  magnesium, sodium, sulfate, chloride and bicarbonate in ppm, and its pH. A
  printout leaves that line out when the file has no water profile. Its sparge
  liquor's brewed volume is the sparge water saved at Sparge water (the latest
  one standing), with the HLT's levels before and after the sparge when it was
  worked out from them, and when it was saved. Its last line sets the water
  treatment the recipe file plans beside what was saved, counting what
  CraftBeerPi's dough-in and sparge reminders count as water salts and acids:
  BeerSmith's water agents, and anything named as an acid except acid malt.
  Each recipe step says when it reached its target and how long it held it.
  Each planned addition shows when it was due, ticked when a saved addition
  matches it. A stage with nothing saved says "Nothing recorded", except
  Sparge water, which shows only once the brew has one. Fermentation and
  packaging gives BeerSmith's plan after knock out: each fermentation stage
  with its days and temperature, packaging with its carbonation, and ageing,
  each with its dates, counted from the day the log closed. Notes ends with
  BeerSmith's recipe notes, taste notes and taste rating, under a line saying
  they were saved before the brew; a printout leaves Notes out when it has
  nothing in it.
- **About this record:** which clock the times use, where the temperatures
  came from, which recipe file the report used, the equipment profile's
  numbers (mash tun, lauter dead space, boil-off, cooling shrinkage, trub and
  chiller loss, top-up water), BeerSmith's measured values with the calories it
  works out from them, and what the ZIP holds. Its heading shows the
  BrewScribe version that made the report. The **Entry log** at the end lists
  every entry in the order it was saved. Neither the entry log nor the line
  about the ZIP prints.

Times are h:mm since the log opened, on CraftBeerPi's clock, so they line up
with the timeline; time columns are headed "Since start". On a real brew each
time is followed by the time of day in brackets, for example "1:23 (3:30 PM)",
or "1:23 (15:30)" with CraftBeerPi's 24-hour clock (see
[Clock format](#clock-format)), led by the weekday on a later day. It's worked
out from the start, rounded down to the minute, so 0:00 matches Log open and
each pair adds up. On a simulator brew, whose clock runs fast, only the h:mm is
shown; the note under the header and the timeline's heading say how fast the
clock ran. The timeline's axis and step boxes always show h:mm alone.

On screen the report uses BrewScribe's dark colours. Printed, it's a white
paper sheet on Letter pages, with the timeline on a page of its own; its
shading prints even when the browser's "Background graphics" option is off.
The report is one file with its styles, graphs, fonts and icon inside it. It
runs no scripts and loads nothing from anywhere else.

Printed, the report also has boxes to write in what you measure after brew
day, as BrewScribe records nothing once the log is closed. In Targets, After
fermentation has a box for the FG, and Original gravity has one for the OG
whenever none was saved at Final volume / transfer: as the brewed value when
there's no gravity at all, or after an After boil gravity, as "Into the
fermenter". The sheet's last box is BeerSmith's fermentation and packaging
plan again, with a box beside each step for when it happened (pitched, racked
with its gravity, packaged), then the tasting with its score out of 50, and
room for taste notes. With no plan, it has the usual steps. The boxes never
show on screen, as there's nothing to type into there.

Planned values, the style, yeast, water profile, equipment profile and
fermentation plan come from the recipe file BrewScribe copied for the brew
(see [The recipe file](#the-recipe-file)). BeerSmith keeps the
measured values you type in after a brew (OG and FG, and the ABV, brewhouse
efficiency and calories it works out from them) in the recipe. About this
record shows them from that copy only, labelled as saved in BeerSmith before
the brew started: they aren't this brew's. With no recipe file for the brew,
the header and the Liquor box say "No recipe file for this brew", and so do
the Targets figures that can't be worked out without one. If CraftBeerPi's
clock ran more than 5 % faster or slower than real time, as in a speeded-up
simulation, a note under the header says by how much.

### Past brews

**Past brews** lists every finished brew, newest first, with three figures
worked out from its readings: brewhouse efficiency, boil-off per hour and mash
efficiency. A brew's name opens its report. A figure that can't be worked out
says what's missing instead, for example "Needs a Before boil gravity", and ≈
marks a rough one.

**For BeerSmith**, at the top, gives the two numbers to type into BeerSmith's
equipment profile: Brewhouse Efficiency and Boil Off. Each is the average of
your 5 latest real brews that aren't left out. Its note says which value in
your latest recipe file it replaces, how many brews it comes from and their
range, and which of them are rough. Mash efficiency is greyed: it isn't in the
equipment profile, but you can compare it with BeerSmith's Est Mash
Efficiency. BrewScribe never writes a BeerSmith file; you type the numbers in.

Brews on a simulator, where CraftBeerPi's clock ran more than 5 % fast or slow,
are listed but never counted. The table's last column says whether each brew
counts, and why not.

**Leave out…** takes a counted brew out of the BeerSmith figures, with an
optional note on why, such as a stuck sparge; the next older brew takes its
place. **Count it again** puts it back. Both are saved as new entries on the
finished brew, so nothing is edited or deleted, and neither changes the brew's
report.

The figures come from BrewScribe's server. Without a connection, Past brews
still lists the brews this device has saved and opens them from the device.

To get all three figures from a brew, record in the Boil Kettle:

- at **Before boil**, the volume and the gravity (if you don't read a volume
  there, the last volume at Last runnings is used);
- at **After boil**, the volume, as soon as the boil ends;
- at **Final volume / transfer**, once the wort is chilled and before it
  leaves the kettle, the volume and the original gravity.

Brewhouse efficiency also needs the trub and chiller loss from your BeerSmith
equipment profile, which BeerSmith saves in the recipe file.

### Downloads

**Download summary ZIP (optional)** saves the report and its data, named from
the brew's name and start time, for example
`West Coast IPA - 2026-11-04 09-30-00 PST - BrewScribe.zip`. It contains:

- `summary.html`: the report;
- `summary.json`: the brew, every entry with its original timestamps and
  timing details, the calculations with their assumptions, and the warnings;
- `events.csv`: every entry and recorded step change, one per row;
- `temperatures.csv`: the copied temperature rows, in the order CraftBeerPi
  logged them;
- `clock-observations.json`: the server's clock checks for the brew.

The temperature CSV can also be downloaded on its own. A ZIP made before a
late entry arrived stays as it was; download again for the latest.

## Configuration

BrewScribe needs no configuration. These settings change what it records.

### Temperature logs: `brewscribe.json`

By default, BrewScribe copies the logs of the temperature sensors assigned to
CraftBeerPi's kettles, labelled with the kettles' names. To choose the sensors
yourself, put a `brewscribe.json` file in CraftBeerPi's config folder:

```json
{
  "sensors": [
    {"sensor_id": "BK", "label": "Boil kettle", "unit": "f"},
    {"sensor_id": "HLT", "label": "Hot liquor tank", "unit": "f"}
  ]
}
```

- `sensor_id` is CraftBeerPi's sensor ID: the `<id>` in `logs/sensor_<id>.log`.
- `label` (optional) is the name the report uses.
- `unit` (optional) is `c`, `f` or `unknown`. It defaults to CraftBeerPi's
  temperature unit setting.

An empty `sensors` list switches temperature copying off. The file may contain
only `sensors`. BrewScribe reads it when CraftBeerPi starts and never writes to
it. If it isn't valid, BrewScribe doesn't load, and CraftBeerPi's log says
why. Each brew keeps the selection it started with.

### Temperature unit

Sample temperatures follow CraftBeerPi's `TEMP_UNIT` setting (°C or °F). If the
setting changes during a brew, temperatures already typed keep their own unit;
new ones use the new setting. BrewScribe never converts a recorded number.

### Clock format

Every time of day BrewScribe shows, on its page and in the report, follows
CraftBeerPi's `CLOCK_FORMAT` setting: "12-hour" shows "2:41 PM" and "7:00 AM",
and "24-hour" shows "14:41" and "07:00". BrewScribe reads the setting as
CraftBeerPi does: only exactly "12-hour" gives 12-hour times, so any other
value, even "12-HOUR", and a CraftBeerPi without the setting give 24-hour
times. The 12-hour form always uses AM and PM, whatever language your browser
or CraftBeerPi's computer is set to.

A change of the setting reaches the page the next time it checks with
BrewScribe's server, normally within 15 seconds, without a reload. Offline, and
after a reload until it has checked again, the page keeps the setting it last
read. A report follows the setting as it is when you open or download it. Only
the times you read change: the times BrewScribe saves, the data files in the
ZIP, the download's file name, and lengths of time such as "1:23" since the
start stay as they are.

### Log retention: `SENSOR_LOG_BACKUP_COUNT`

BrewScribe doesn't record temperatures itself: it copies CraftBeerPi's sensor
logs when the brew finishes. CraftBeerPi keeps only the newest few log files
for each sensor and deletes older ones, so if a brew outlasts them, the start
of the brew's temperatures is gone before BrewScribe can copy it. The report
then says so, and its graphs start late.

Each sensor's log holds about `(SENSOR_LOG_BACKUP_COUNT + 1) ×
SENSOR_LOG_MAX_BYTES` bytes, and each reading takes about 30 bytes. With
CraftBeerPi's defaults (3 old files of 100,000 bytes each) and a sensor that
logs once a second, that's only the last 3 to 4 hours. Raise
`SENSOR_LOG_BACKUP_COUNT` ("Max. number of backup logs" in CraftBeerPi's
settings) so the logs hold your longest brew day with time to spare: 12, for
example, keeps about 12 hours at one reading a second. Restart CraftBeerPi
after changing it. While a brew is open, the temperature box above it says if
the start of a sensor's log has already been deleted.

### The recipe file

CraftBeerPi keeps only the last BeerXML file uploaded to it, at
`config/upload/beer.xml`, so by the time a report is made it may hold another
recipe. Where CraftBeerPi's Recipe Book also keeps each recipe imported from
BeerXML in a file of its own, `config/recipes/<id>.xml` (an addition that
isn't in an upstream CraftBeerPi 4 release yet), a recipe loaded from the book
tells BrewScribe which file that is and what the recipe is called in it.
CraftBeerPi deletes that file when you delete the recipe from the book, which
you can do mid-brew.

So when a brew's log opens, BrewScribe copies the brew's recipe file into the
brew's folder as `recipe.xml`, and notes in `recipe.json` beside it which file
it copied:

- the recipe's own file from the Recipe Book, when CraftBeerPi's brew steps
  name one that's still there and holds their recipe;
- else beer.xml, but only when it holds a recipe with the brew's recipe name:
  the name the recipe was imported with when the steps name its own file
  (renaming the recipe in CraftBeerPi doesn't change it), else the steps'
  name. Otherwise beer.xml holds another recipe, and nothing is copied.

If no recipe is loaded when the log opens, or nothing could be copied then,
BrewScribe tries again when it first sees the recipe. A copy of the recipe's
own file is never replaced. A copy of beer.xml is replaced by the recipe's own
file once BrewScribe sees brew steps that name one. A file over 2 MB isn't
copied, and a copy that fails is logged and never stops the brew starting.

The report takes its planned values, style, yeast, water profile, equipment
profile and BeerSmith's measured values from that copy when its recipe name
matches the recipe BrewScribe saw during the brew. Without a copy, it uses the
recipe's own file as it is now, if it's still there and holds the recipe,
else CraftBeerPi's current beer.xml if it has a recipe of the same name.
About this record names the file it used and says whether it's the copy. With
a file as it is now, the report leaves out BeerSmith's measured values,
because they may come from another brew of the recipe. Otherwise each planned
value reads "Not in the recipe file", and the header and the Liquor box say
"No recipe file for this brew". The report also shows the file's brewer and
assistant brewer, BeerSmith's fermentation and packaging plan with dates
counted from knock out, and BeerSmith's recipe notes, taste notes, taste
rating and calories, labelled as saved before the brew. The assistant brewer,
notes, tasting and calories come only from the copy kept with the brew.
Values that are still BeerSmith's starting values, a taste rating of 30 and a
measured OG of 1.046 with an FG of 1.010, are left out (set
`LEAVE_OUT_BEERSMITH_STARTING_VALUES` in `cbpi4_BrewScribe/report_data.py` to
`False` to show them). Printed, the report has boxes to write in what's
measured after brew day: the FG, the OG when none was saved at Final volume /
transfer, and beside BeerSmith's plan, the dates, the gravity when racking,
and the taste score and notes. A style BeerSmith calls just "Style" is its
placeholder for no style, so the report says the style isn't named and leaves
out the placeholder's ranges.

A recipe in the file is the brew's when its name is the one CraftBeerPi has
for the recipe, ignoring accents, letter case and extra spaces: "Kölsch" in
the file matches "Kolsch" or "KÖLSCH " in CraftBeerPi. When two recipes in
the file have names that differ only in those ways, the one whose name is
exactly the same wins. A file is read even when its characters aren't in the
encoding it declares, as when a program saves "ö" in Windows' own encoding in
a file that says it's UTF-8. A file that says it's ISO-8859-1 (Latin-1) is
read in Windows' own encoding (Windows-1252), as web browsers and CraftBeerPi
read it: BeerSmith on Windows says ISO-8859-1 but writes its curly apostrophe
(’) the way Windows' encoding does, which ISO-8859-1 would read as an
invisible control character. BrewScribe still doesn't read a file over 2 MB,
or one with a document type or entity declaration (`<!DOCTYPE`, `<!ENTITY`),
which no recipe file needs.

While the brew is open, Final volume / transfer on BrewScribe's page takes
the planned OG, the top-up water and the yeasts from the file the report will
use. The yeasts' temperatures are in the unit the report will use: that of
the brew's temperature logs, else the one the file shows its mash steps in,
else °C.

BeerSmith leaves the recipe's target mash pH out of its BeerXML export. The
mash pH the file does have (MASH/PH) is the pH of BeerSmith's mash profile,
5.4 in its stock profiles, so BrewScribe doesn't use it. A mash pH target
comes only from the `mash_ph_target` of CraftBeerPi's recipe (see the next
section): the recipe the brew follows, else the one CraftBeerPi has loaded.
The report, made later, takes the recipe the brew followed, else the last one
CraftBeerPi had loaded during the brew. With a target, the report prints it as
the planned mash pH, BrewScribe's page shows it beside its pH box in the mash
("recipe target 5.2"), and Brew Day's pH box shows it too. With none, the page
says where most mashes land ("most mashes 5.3–5.5"), Brew Day's box shows no
target, and the report's planned mash pH reads "No target".

### Recipe water and grist values (optional)

A recipe in CraftBeerPi can carry planned water and grist values in its basic
data, under `brewing_reference`. BrewScribe shows them beside the readings as
the recipe's plan, never as measurements or dosing advice:

```json
{
  "basic": {
    "name": "Example recipe",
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

Volumes need an explicit unit: `l`, `ml`, `us_gal` or `us_qt` (a bare `gal`
isn't accepted, because US and imperial gallons differ). Weights take `kg`,
`g`, `lb` or `oz`. `water_grist_ratio` (in `L/kg` or `US qt/lb`) and
`chloride_sulfate_ratio` (a number or text such as `2:1`) can be given
instead of the amounts. BrewScribe works out the water-to-grist ratio from
the mash water only, and the chloride-to-sulfate ratio from the two ion
concentrations. A missing or invalid value gets a short explanation, never a
guess. `mash_ph_target` is the only mash pH target BrewScribe uses: a mash pH
in the recipe file is BeerSmith's mash profile's, not a target (see The
recipe file).

## Data and privacy

Everything BrewScribe saves stays on the machine that runs CraftBeerPi, in a
`brewscribe` folder inside CraftBeerPi's config folder:

- `brewday.sqlite3` (with its `-wal` and `-shm` files while CraftBeerPi runs):
  every brew, entry, recipe step change, reminder and clock check, and the
  HLT's level before the sparge while BrewScribe keeps it;
- `brewday.archives/<brew ID>/`: each finished brew's copied temperatures
  (`temperatures.csv`, with a manifest and checksum in `temperatures.json`),
  its `recipe.xml` with `recipe.json`, which says which file it's a copy of,
  its figures for Past brews (`figures.json`, worked out
  again whenever the brew changes), and the ZIPs made for it;
- `native-checkpoints.json`: which of BrewScribe's reminders in CraftBeerPi
  have been dismissed (only with the optional capabilities above).

Each browser also keeps its own copy of the brews it has opened, its queue of
unsent changes and its settings (instrument setup, equipment roles, remembered
shortcuts) in the browser's storage, plus BrewScribe's page files for offline
use. BrewScribe sends nothing anywhere else: the page loads nothing from other
websites, and the two outside links in **Tools & setup** (Bru'n Water's water
guide and Brewer's Friend's acid calculator) only open in a new tab when you
choose them.

BrewScribe needs no CraftBeerPi login, like the rest of CraftBeerPi. Its API
refuses requests that a browser marks as coming from another website. Changes
must be sent as JSON, and when a browser says which page a change comes from
(its `Origin` header), that page must be on CraftBeerPi's own address. Anyone
who can reach CraftBeerPi on your network can still read or add to the brew
log, just as they can start a recipe or switch a heater. Keep CraftBeerPi off
the internet.

## Calculations and assumptions

- **Linked SG, Brix and Plato** use the standard unfermented, sucrose-based
  relation `SG = 1 + E / (258.6 − (E / 258.2) × 227.1)`, where `E` is Brix or
  Plato, over 0 to 40. Brix and Plato show the same number on that basis.
  Only the scale you typed is saved; the other two are display only. No wort,
  alcohol or temperature correction is applied.
- **Refractometer estimates** use the same relation with `E` = displayed Brix
  divided by your measured wort correction factor (displayed Brix ÷ reference
  Brix). No default factor is assumed; without one, the estimate is labelled
  uncorrected. The estimate can fill in the water dilution calculator only
  with a measured factor, and only when you've confirmed the sample and prism
  were within your meter's automatic temperature compensation range, or at its
  calibration temperature. It is for unfermented wort only.
- **Sample temperatures** outside 50–95 °F (10–35 °C) need a second
  confirmation, to catch a slip of unit. BrewScribe doesn't correct pH or
  gravity for temperature: record the sample's actual temperature with it.
  Hydrometer temperature correction isn't implemented.
- **Volume changes** compare readings of the same vessel, unit and stage. A
  per-minute rate is shown only for readings at least one minute apart, taken
  in the same browser session, so their capture times can be compared. Rates
  are averages, not pump or runoff speeds. Readings from different devices or
  after a reload are compared in the order they arrived, with the elapsed time
  marked unknown. Sparge water is left out, on the page and in the download:
  it's the water that went into the mash tun, not what the HLT holds.
- **Water dilution** suggests the water to add to reach a target SG, assuming
  no extract is lost. It is advice only and records nothing.
- **Units** are never guessed. A bare `gal` is rejected, a likely typo such as
  `gms` or `0z` is flagged, and an unusual unit needs confirming before it is
  saved.
- **The report's derived numbers:** a recipe step reached its target at the
  first logged temperature within 0.5 °F of it, and held it until the vessel
  had been more than 2 °F away for 2 minutes. For the boil only the low side
  counts. Log rows more than 5 minutes apart break the graph line, and the gap
  is shaded "No log". A stretch over 2 hours with nothing recorded, where no
  step ran or no vessel moved more than 2 °F, is left out of the graphs and
  hatched, keeping 15 minutes on each side; set `LEAVE_OUT_QUIET_STRETCHES` in
  `cbpi4_BrewScribe/report_data.py` to `False` to show the whole log instead.
  Times are rounded down to the minute. A saved addition matches a planned one
  through its recipe link, or else by name, ignoring case. The original
  gravity is compared with the style's OG range as printed, to 3 decimals, so
  the words agree with the number: 1.0604 prints as 1.060, within 1.045–1.060.
- **The OG against the plan**, at Final volume / transfer and in the report,
  is (SG − planned OG) × 1000 points, from the unrounded SG; a refractometer's
  Brix reading gives its SG as above and is marked rough. Halves round to
  even, the same on the page and in the report.
- **BeerSmith's fermentation plan** is dated from the day the log closed, in
  your time zone: each stage runs from the end of the one before, packaging is
  the day the last stage ends, and ageing runs from there. The dates stop at
  the first stage the file gives no days for. FERMENTATION_STAGES says how many
  stages the plan uses (BeerSmith keeps an unused stage's values);
  FORCED_CARBONATION isn't used, as BeerSmith writes it TRUE for bottled beer.

The report's Targets box and Past brews share three figures, worked out on
BrewScribe's server from the brew's readings, its temperature logs and the
recipe file kept with it:

- **The malt's potential** is the sum, over the recipe file's mashed
  fermentables (grain and adjuncts), of pounds × (POTENTIAL − 1) × 1000. A
  fermentable with no POTENTIAL uses its YIELD instead: YIELD % × 46.21 ÷ 100
  points per pound per gallon, 46.21 being sucrose's. Sugars and extracts
  boiled with the wort count at 100 %; their points are taken off the wort's
  before brewhouse efficiency is worked out. Anything added after the boil
  (ADD_AFTER_BOIL) is in neither reading, so it's left out.
- **The kettle** is the vessel of the recipe's boil step, and only its
  volumes count. Each volume is corrected with water's density at the kettle
  temperature BrewScribe logged when the volume was saved: wort shrinks about
  4 % from boiling to 68 °F. With no logged temperature, the volume is used as
  read.
- **Mash efficiency** = (Before boil SG − 1) × 1000 × the Before boil volume
  in gallons at 68 °F ÷ the malt's potential. The volume is the last one at
  Before boil, or else the last at Last runnings; the gravity is the last at
  Before boil.
- **The volume into the fermenter** is the Boil Kettle's last volume at Final
  volume / transfer, at 68 °F, less the trub and chiller loss in the recipe
  file's equipment profile (TRUB_CHILLER_LOSS), as BeerSmith works out its
  batch volume. BrewScribe has no fermenter vessel. With no trub and chiller
  loss in the recipe file, neither this nor brewhouse efficiency is worked
  out; a loss of 0 counts the whole kettle.
- **Brewhouse efficiency** = ((OG − 1) × 1000 × the volume into the fermenter
  − the boil's sugar points) ÷ the malt's potential. OG is the last gravity at
  Final volume / transfer, or else the last at After boil. If the recipe adds
  water in the fermenter (TOP_UP_WATER), only the After boil gravity is used,
  since it goes with the kettle's volume.
- **Boil-off per hour** = (the kettle's volume before the boil − its first
  volume at After boil) ÷ the boil's hours, with both volumes as they'd read
  at boiling, which is how BeerSmith defines boil-off. The boil lasts as long
  as the kettle held its boil (the hold rule above), or else as long as the
  boil step's timer. The equipment profile's EVAP_RATE (a percent of the boil
  size an hour) gives the planned figure. An After boil volume read 5 minutes
  or more after the boil ended is named, since it may include steam from
  cooling.
- **Rough (≈)** figures rest on a Brix reading with no wort correction factor,
  a volume with no logged kettle temperature, or a boil timed by the recipe's
  timer. Each says why.
- A figure that works out over 100 %, or at 0 % or below, is never shown as a
  number: the report says which readings to check.
- **For BeerSmith** averages each figure over the 5 latest real brews that
  aren't left out; a brew without the figure says so in the note. A brew
  whose clock ran more than 5 % fast or slow is a simulator brew and is never
  counted. An average is marked ≈ only when every brew behind it is rough.

## Power loss and incorrect clocks

A Raspberry Pi without a network connection may start with the wrong time, so
BrewScribe doesn't trust a displayed time as proof of anything.

- Every entry keeps its original timestamp, the order in which the server
  received it, and the server's boot ID, its monotonic clock reading (a
  counter that only goes forward while the machine runs) and whether the system
  clock was synchronised. Linux supplies the boot ID; elsewhere BrewScribe uses
  an ID for its own process.
- BrewScribe checks the system clock's synchronisation (NTP) status locally,
  with a short timeout. It never contacts a time server or changes the clock.
  A check that fails or isn't supported counts as "unknown", not synchronised.
- Once a later reading is known to be synchronised, earlier entries from the
  same boot get an estimated time worked out from the monotonic clock, labelled
  as an estimate. Original timestamps are never replaced, and no estimate
  crosses a reboot.
- BrewScribe orders entries by when the server received them, not by their
  dates.
- Browser entries carry their own capture clock, so a phone that stays on
  while the Pi reboots can still measure its own intervals. A browser can't
  claim its clock is synchronised.
- At Start and Finish, BrewScribe notes where each sensor log file had got to
  by file position and size, not by timestamp, so a Pi that thinks it is 1970
  doesn't reorder or drop temperature rows. The copied rows keep their
  original timestamps.
- A sudden power cut leaves the brew open; it carries on when CraftBeerPi comes
  back. At Start and Finish, BrewScribe has CraftBeerPi write out the log rows
  it is holding in memory before noting where the logs had got to, but
  readings lost before CraftBeerPi wrote them can't be recovered. If copying
  the temperatures fails at Finish, the brew still finishes, and the next
  attempt (when you open the report or download the ZIP) copies exactly the
  same stretch.
- ZIP file dates are fixed, so they don't depend on the Pi's clock.

## Development and tests

Apart from `tzdata`, BrewScribe uses only Python's standard library. The tests
that run BrewScribe inside CraftBeerPi need CraftBeerPi's Python environment.

### Development server

BrewScribe has a standalone development server, so you can work on it without
installing it into CraftBeerPi:

```sh
python -m cbpi4_BrewScribe --database ./local.sqlite3 --port 8010
```

Then open `http://127.0.0.1:8010/`. The server listens on `127.0.0.1` only,
accepts only `localhost` requests, and stops with Ctrl+C. Its arguments:

- `--database PATH` (required): the SQLite file to use. Copied temperatures
  and reports go in a folder beside it (`local.archives` for
  `local.sqlite3`).
- `--port N`: the port to listen on (default 8010).
- `--temperature-logs FOLDER`, `--sensor ID` (repeatable) and
  `--temperature-unit c|f|unknown`: copy these sensor logs from that folder
  at Finish.
- `--craftbeerpi-url URL`: read vessels, the recipe, the temperature unit and
  the reminder status from a CraftBeerPi on this computer, for example
  `http://127.0.0.1:8000`. It sends only GET requests and never changes
  CraftBeerPi. CraftBeerPi's clock setting is read from there too. Without
  this option, the server has no vessels or recipe, and its times of day are
  24-hour.
- `--recipe-file PATH`: a BeerXML file to use as CraftBeerPi's
  `config/upload/beer.xml`; a brew keeps a copy of it when it holds the
  brew's recipe. The development server doesn't read the Recipe Book's own
  recipe files.

The development server doesn't install anything into CraftBeerPi. Run it with
your own database, not a running controller's.

### Python tests

Install `tzdata` first (`python -m pip install tzdata`). BrewScribe needs it
for named time zones on systems without their own time-zone database, such as
Windows, and the time-zone tests fail without it. Then run:

```sh
python -m unittest discover -s tests
```

Without CraftBeerPi, the tests that run BrewScribe inside it are skipped and
say why. To run them too, put CraftBeerPi and its dependencies on
`PYTHONPATH`, for example:

```sh
PYTHONPATH=/path/to/craftbeerpi4:/path/to/craftbeerpi4-venv/lib/python3.12/site-packages \
  python -m unittest discover -s tests
```

Tests that need one of the
[optional CraftBeerPi capabilities](#optional-craftbeerpi-capabilities) skip
on a CraftBeerPi without it, such as stock CraftBeerPi 4, and name what is
missing. `tests/test_cbpi_http.py` and `tests/test_native_checkpoints.py` need
the simulated-time clock (`cbpi.api.clock`);
`tests/test_native_checkpoints_core.py` also needs the step listener hook.
`tests/test_reminder_readings.py` reads the page's own list of reminders with
Node.js, and skips that check without it.

### Node tests

The browser-side logic (unit conversions, vessel suggestions, recipe following,
the alarm line, the offline cache and Past brews' wording) has tests for Node's
built-in test runner:

```sh
node --test tests/*.test.mjs
```

In PowerShell, which doesn't expand the `*`, use
`node --test (Get-ChildItem tests\*.test.mjs)`.

### Browser tests

`tests/browser_runner.py` serves BrewScribe with fake vessels, a fake recipe and
a throwaway database; a check can also give it a made-up recipe file:

```sh
python tests/browser_runner.py --artifacts ./browser-check-artifacts
```

In place of CraftBeerPi's settings it gives °F and no clock setting, so its
times are 24-hour until a check sets one; `tests/browser_headless.mjs` below
starts every suite with 12-hour, CraftBeerPi's own default.

It prints two addresses. The first (`/__tests__/`) runs the browser-storage
checks and reports PASS or FAIL. For the full page checks, open the root
address in a fresh browser profile and run `await import("/__tests__/ui.js")`
in the browser's console, or `await import("/__tests__/layout.js")` for
layouts at 320, 390, 768 and 1280 pixels wide. `--temperature-fixture` adds
made-up temperature logs for the finished-report checks. Restart the runner
before running the page checks again.

`tests/browser_headless.mjs` runs the same checks in a headless Edge or Chrome
that you start with `--remote-debugging-port=0` and a throwaway
`--user-data-dir`:

```sh
node tests/browser_headless.mjs [--kettle-defaults|--recipe-follow|--additions|--navigation|--hops|--finished-review|--reminder|--logger] \
  <fixture URL> <profile folder>/DevToolsActivePort <output folder>
```

With no option it runs the main page and layout checks; each option runs one
focused suite, each needing a fresh runner and profile. `--report` checks a
saved report file instead, given by its full path in place of the URL, and
records how many Letter pages it prints on.
Screenshots, downloads and a JSON record of the results go in the output
folder.

### Test in a real CraftBeerPi

`tests/test_installed_browser.py` runs BrewScribe in a real CraftBeerPi and a
real browser. It creates a fresh CraftBeerPi config folder (`cbpi setup`) with
three vessels in °F, starts CraftBeerPi on a free port that only this computer
can reach (never CraftBeerPi's usual port 8000), and opens BrewScribe in
headless Edge or Chrome, once at laptop size with a mouse and once at phone
size with taps. It starts a brew, chooses a vessel, saves readings, and checks
that they reach BrewScribe's server. A second browser checks that a new device
finds the open brew. A third test raises warnings in CraftBeerPi, OKs one, and
checks that it leaves BrewScribe, even from a tab that was offline; it runs
only with a CraftBeerPi that sends `notification_seen`.

It needs CraftBeerPi on `PYTHONPATH` and Microsoft Edge or Chrome, and is
skipped otherwise. These environment variables change what it does:

- `BREWSCRIBE_REQUIRE_BROWSER_TEST=1`: fail instead of skipping when something
  it needs is missing.
- `BREWSCRIBE_BUILD_UNDER_TEST`: a wheel or folder to test instead of this
  checkout.
- `BREWSCRIBE_TEST_CRAFTBEERPI`: the folder of a CraftBeerPi checkout to run
  instead of the one on `PYTHONPATH`, for example `/path/to/craftbeerpi4`.
- `BREWSCRIBE_TEST_ARTIFACTS`: a folder to keep screenshots and CraftBeerPi's
  logs in.
- `BREWSCRIBE_TEST_BROWSER`: the browser program to use.

The brew walk-through runs on stock CraftBeerPi 4 too. There, BrewScribe
answers its mash pH reminder status (`/brewscribe/api/reminder`) with 503,
because CraftBeerPi has no mash pH reminder of its own, and the test expects
that. The warning test is skipped.

### HTTP API

Inside CraftBeerPi, BrewScribe's page is at `/brewscribe/` and its API under
`/brewscribe/api/`. The development server serves the same API under `/api/`.

- `GET /api/days`, `POST /api/days`: list brews, or start one with a
  client-chosen UUID `day_id` and a `started_at` time with a time zone.
- `GET /api/days/{day_id}?after_sequence=N`: a brew and its entries received
  after sequence `N`. For a brew that isn't finished, `recipe_plan` gives its
  recipe file's planned OG (`og`, or `null`), whether its equipment profile
  adds top-up water (`top_up`), its boil volume (`boil_litres`) and its sparge
  water (`sparge_litres`), both in litres or `null`, and its `yeasts`, from
  the recipe file the report uses (see [The recipe file](#the-recipe-file));
  it's `null` with no recipe file for the brew. `yeasts` lists the file's
  yeasts in its order (`[]` with none), each with `name`, `laboratory`,
  `product_id`, `form` and `amount_text` as the file gives them (`""` when it
  doesn't), its fermentation temperatures `min_c` and `max_c` in °C (or
  `null`), `add_to_secondary` (`true` when the recipe adds it in the
  secondary), and `text`, what Final volume / transfer shows after "Yeast:",
  in the report's words and temperature unit but without the attenuation:
  "Cablecar (Imperial Yeast L05): liquid, 2.0 pkg, ferments 55–65 °F".
  `kept_level` is the HLT's level before the sparge that BrewScribe is keeping
  for the brew (see [Sparge water](#sparge-water)), with `entry_id`, `value`,
  `unit`, `vessel`, `vessel_id`, `source_id` and `given_at`, the time
  BrewScribe was given it; or `null`.
- `POST /api/days/{day_id}/entries`: save 1 to 200 entries at once.
- `POST /api/days/{day_id}/kept-level`: keep the HLT's level before the sparge
  for the open brew, as BrewScribe's page does when it's saved on its own:
  `entry_id` (a UUID chosen by the client), `value`, `unit` (`us_gal` or `l`),
  `vessel`, `vessel_id` and `source_id`. It answers with `kept_level`, as
  above. A new level replaces the one kept, and sending the same one again is
  safe. A brew that isn't open returns 409 Conflict.
- `POST /api/days/{day_id}/recipe-link`: confirm the open recipe, or stop
  following it. The recipe sent must be the one CraftBeerPi has open, though
  its settings may have changed since (the link keeps them as they are now);
  another recipe returns 409 Conflict.
- `GET /api/days/{day_id}/prompts`, `POST /api/days/{day_id}/prompts`: the
  brew's recipe reminders, or dismiss one.
- `POST /api/days/{day_id}/finish`, `POST /api/days/{day_id}/resume`.
- `GET /api/days/{day_id}/summary`, and `/summary/view`, `/summary/download`
  and `/summary/temperatures.csv` with an optional `time_zone` such as
  `America/Los_Angeles` (UTC otherwise). The report's times of day follow
  CraftBeerPi's clock setting as it is when the report is asked for.
- `GET /api/history`: Past brews. Every finished brew, newest first, with its
  three figures, whether it counts in the BeerSmith figures, and the BeerSmith
  figures. BrewScribe works out a few brews' figures at each request and keeps
  them; until every brew is done, `complete` is `false` and the rest are
  `pending`, so ask again.
- `POST /api/days/{day_id}/history`: leave a finished brew out of the
  BeerSmith figures, or count it again, with `entry_id` (a UUID chosen by the
  client), `action` (`leave_out` or `count_again`) and, for `leave_out`, an
  optional `reason` of up to 200 characters. It answers with the saved entry
  and Past brews worked out again. Sending the same `entry_id` again is safe;
  a brew that isn't finished, or is already in that state, returns 409
  Conflict.
- `GET /api/vessels`, `/api/recipe`, `/api/settings`, `/api/clock`,
  `/api/reminder` and `/api/temperature-status`: what BrewScribe knows about
  CraftBeerPi and the server. A recipe loaded from CraftBeerPi's Recipe Book
  has `source_xml` and `source_xml_recipe` in `/api/recipe`: its own BeerXML
  file, in CraftBeerPi's config folder, and the recipe's name in it.
  `/api/settings` gives CraftBeerPi's `temperature_unit` (`c` or `f`) and its
  `clock_format`, `12-hour` or `24-hour` (`24-hour` unless CraftBeerPi's
  setting is exactly `12-hour`).
- `GET /api/brew-day/readings`: the reminders whose readings Brew Day's box
  on a reminder can save here: every one that asks for a reading, from
  CraftBeerPi's `Check mash pH` and `BrewScribe: Record strike water` to
  `BrewScribe: Record final volume and OG`, and `BrewScribe: Review the
  finished brew`, an older BrewScribe's title for that last one. `log` is the
  open brew (`day_id` and `name`), or `null` with `why_not`, a sentence for
  the brewer. `temperature_unit` is CraftBeerPi's setting, `c` or `f` (`null`
  if it can't be read). `volume_unit` is `us_gal` or `l`, with `volume_label`
  `gal` or `L`: every volume, level and sparge water in the answer is in it,
  and Brew Day sends them in it. It's the unit most used by the open brew's
  volume readings, else by the newest brew with any, else US gallons when
  CraftBeerPi uses °F and litres when it uses °C, else `null`.
  - Each of `reminders` gives its `title`, `stage` and `stage_name`, the
    `vessel` BrewScribe would save its readings against or `vessel_problem`
    saying why it can't tell ("BrewScribe can't tell which kettle: none is
    called Mash Tun."), a `page` link to that stage on BrewScribe's page
    with the cursor in its first reading, and its `readings`, in the order the
    reminder asks for them.
  - Each reading has its `kind` (`ph`, `gravity`, `volume`, `level` or
    `sparge_water`), `label`, and `asked`: `true` when the reminder's words
    ask for it, `false` when it's only offered. Nothing is ever required.
    `usual` is the range BrewScribe's sliders cover and where they start
    (`min`, `max` and `start`); a reading outside it is still taken.
    `sample_temperature` is `asked`, `optional` or `none`, and `sample_usual`
    is the range of cooled sample temperatures BrewScribe's page takes without
    asking you to check them, as `min` and `max` in `temperature_unit` (`null`
    without a unit or a sample). `target` is what the recipe plans, with
    `text` to show, or `null`. `saved` is the reading standing in that stage
    now, with its `text`, or `null`.
  - A pH has `min` 0, `max` 14 and `decimals` 2, the fewest decimals
    BrewScribe writes it with: a pH of 5.4 is "pH 5.40". Its sample
    temperature is asked at End of mash and After boil. Its `target`, in the
    two mash stages, is the brew's mash pH target as a number: the
    `mash_ph_target` of the recipe the brew follows, else of the one
    CraftBeerPi has loaded, or `null` when that recipe has none. A mash pH in
    the recipe file is never a target (see
    [The recipe file](#the-recipe-file)).
  - Gravity has `choices`: SG and °P on a hydrometer and °Bx on a
    refractometer, each with its own `min`, `max`, `decimals`, `usual` and
    `sample_temperature`. A hydrometer's sample temperature is asked; °Bx's is
    optional, or asked when your refractometer has no temperature
    compensation. `chosen` is the instrument and scale of the newest gravity
    reading in this brew, else in the newest brew with one, else SG.
    `refractometer` is your refractometer setup from the newest °Bx reading
    saved with a wort correction factor, from any brew: the factor, its
    temperature compensation, and its calibration temperature with that
    temperature's unit; or `null`. Its `target` is the recipe's OG, at Final
    volume / transfer and, when the recipe adds no top-up water, at After
    boil.
  - A volume, level or sparge water has `unit` (`volume_unit`), `min` 0, `max`
    `null` and `decimals` 2 in US gallons or 1 in litres, and no sample
    temperature. A volume's `target` is the recipe file's boil volume, at
    Before boil and at Last runnings. A level's `saved` is the level
    BrewScribe is keeping before the sparge, else the level before of the
    sparge water saved. A sparge water also has `level_before`, the level
    BrewScribe is keeping, when it's in `volume_unit`; its `target` is the
    recipe file's sparge water.
  - `vessel_volumes` is the newest volume read in each vessel that still
    stands in the open brew, newest first, for Brew Day to show in place of
    CraftBeerPi's worked-out level: `[]` with no open brew, or nothing read.
    Each has the kettle's `vessel_id` (`null` for a reading saved without one,
    which counts by its name) and `vessel`; `value`, `unit` and `text` in
    `volume_unit` (in its own unit when that's `null`), and `typed`, the
    `value` and `unit` as saved; `read_at`, when it was read; the `stage` and
    `stage_name` it was read in; `title`, the BrewScribe reminder that asks
    for that volume, or `null`; `entry_id`; `corrected`, `true` for a
    correction; and `source`, `brew_day` or `page`. Its `reading` is `volume`,
    `level_before` (the HLT's level BrewScribe is keeping before the sparge)
    or `level_after` (the HLT's level after the sparge, from a sparge water
    worked out from its two levels). A sparge water typed as one volume is the
    water used, so it never counts, and nor does a reference volume. A
    correction keeps the time of the reading it corrects. A withdrawn reading
    drops out, and the vessel's previous one, if any, takes its place.
- `POST /api/brew-day/readings`: save readings from one reminder: the open
  brew's `day_id`, the reminder's `title`, and `readings`, at most one of
  each kind that reminder takes, each with its own `entry_id` (a UUID chosen
  by the client).
  - A pH sends `value` and, if wanted, `temperature` with `temperature_unit`.
    Gravity sends `value`, `instrument` and `scale`, a pair from `choices`,
    and a temperature in the same way. A volume or a level sends `value` and
    `unit`. A sparge water sends `unit` and either `level_after`, with
    `level_before` too when BrewScribe isn't keeping one or to replace it, or
    `value`, the sparge volume typed instead; never both.
  - They're saved all together or not at all, in the open brew, as
    BrewScribe's page saves them at that stage after **Record** on that
    reminder, timed when they arrive, with the `source_id` `brew-day`. A °Bx
    reading is saved with the refractometer setup the GET gives. A level isn't
    saved: BrewScribe keeps it as the HLT's level before the sparge. A sparge
    water from the levels has its `value` worked out as before less after, in
    exact decimals, and `level_before_at` when it used the kept level.
  - It answers 201 with `day_id`, `stage`, `vessel`, `saved` (each reading's
    `entry_id`, `kind` and `text`) and `text`, a sentence for Brew Day. The
    same body sent again gets 200 and the same answer.
  - A single pH sent with `entry_id`, `kind` (`ph`), `value` and the
    temperature at the top, instead of in `readings`, is saved in the same way
    and answered with `entry_id`, `day_id`, `stage`, `vessel` and `text`.
  - Something wrong in the body returns 400 with a sentence for the brewer,
    such as "The HLT's level after the sparge should be lower than before
    it.", "Give the HLT's level before the sparge too.", "Send the HLT's level
    after the sparge or the sparge volume, not both." or "Choose SG, °Bx or
    °P." Readings that can't be saved as asked return 409 with a `reason`:
    `no_open_log`, `log_changed`, `entry_id_reused` (an ID already saved with
    different content) or `vessel_unknown`, and an `error` sentence.
- `GET /brewscribe/status/reminder` (inside CraftBeerPi only): just whether
  CraftBeerPi's mash pH reminder is enabled, and its state.

Each entry has an `entry_id` (a UUID chosen by the client), a `kind` (`volume`,
`gravity`, `ph`, `addition`, `note` or `withdrawal`), an `occurred_at` time,
a `source_id` and `data`. A correction carries `data.replaces`, the ID of the
entry it corrects; a withdrawal carries `data.withdraws`, a list of 1 to 100
entry IDs. A batch is saved whole or not at all. Sending the same entry again
is safe; reusing an ID with different content returns 409 Conflict. Leaving a
brew out and counting it again are `history` entries, which only
`/api/days/{day_id}/history` adds.

An entry saved in a stage carries that stage's ID in `data.measurement_stage`:
one of the IDs listed under
[Reminders and CraftBeerPi's alarms](#reminders-and-craftbeerpis-alarms),
`sparge_water` among them. A `volume` entry at `sparge_water` is the sparge
water, the water that went from the HLT into the mash tun, not what the HLT
holds. When it was worked out from the HLT's levels, it also carries
`data.level_before` and `data.level_after`, the HLT's levels before and after
the sparge in the entry's `unit`, as they were typed. The two come together or
not at all, only at `sparge_water`; neither can be negative, the level after
must be lower than the level before, and `value` must be the level before less
the level after. A sparge volume typed as it is has `value` alone. A sparge
water worked out from a level BrewScribe kept may also carry
`data.level_before_at`, the time the level before was given; it comes only
with the two levels.

## Fonts

BrewScribe's page and report use the Barlow and Barlow Condensed typefaces,
bundled so that nothing is loaded from the internet. They are licensed under
the SIL Open Font License 1.1; the license texts are in
`cbpi4_BrewScribe/web/fonts/OFL-Barlow.txt` and
`cbpi4_BrewScribe/web/fonts/OFL-BarlowCondensed.txt`.

## License

BrewScribe is licensed under the GNU General Public License v3.0 (see
[LICENSE](LICENSE)). The bundled Barlow fonts are under the SIL Open Font
License 1.1.
