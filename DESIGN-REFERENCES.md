# Human-centered design references and BrewScribe decisions

## Discoverable saved-brew review and recorded dates

Revisited the MIT 6.831 lecture index, Georgia Tech CS 6750 overview, Norman's
public contents, Interaction Design companion overview, NN/g's recognition
versus recall article, and WAI form-grouping guidance before this change.
These are focused public references, not claims to have read entire courses.

Saved brew days belong in a separate view reached through persistent named
navigation, not below the entire recording worksheet. Include the recorded
start date and time in each choice so repeated recipe names are distinguishable.
Keep the current log and its unfinished fields intact when browsing history.
An empty history has an explicit empty state; opening a finished log remains
read-only. This navigation repair does not select one of the layout mockups.
The installed version beside Local pre-alpha identifies the actual package
being used and is not another hand-maintained UI version.

## Robust recipe interpretation, not a layout redesign (dev33)

The user explicitly reported that an imported Sparge MashStep never reached
First runnings, that Whirlfloc was incorrectly treated as hops, and that all
actionable reminders should appear in CraftBeerPi. Keep actual step names
prominent and infer a worksheet only from explicit supported name/type cues,
not temperature or guessed physical flow. Preserve unfinished samples,
manual choices, vessel IDs, saved recipe links and historical entries.

Whirlfloc belongs in the existing additions surface in tablets; reuse that
form and its one-click recipe action rather than adding a second competing
quantity route. This is classification/behavior repair, not adoption of one
of the three layout mockups. Those alternatives remain separate artifacts.

Read-only lifecycle events and actual brewing-clock timer deadlines provide
native checkpoint reminders before transitions. Polling a page or discovering
Mash Out after it started cannot substitute for a pre-end-of-rest reminder.
Acknowledgement is not a measured reading or an equipment action.

## Minimal reminder state, not an unavailable sign-in page (dev32)

The dev31 session-forwarding path worked technically, but Brett confirmed
that CraftBeerPi has no human sign-in page and its API tickets last 60 seconds.
Replace that dead-end action with a separate read-only minimal public state:
enabled/state only, no identifiers, clocks, recipe names, measurements or
equipment data. dev32 kept the login on detailed reminder and record APIs;
logger.17 removes it (next section).
No new password/session configuration, timer, or acknowledgement action is
introduced. Keep an explicit retry for connection failures without clearing
drafts or claiming that the host's alarm stopped.

## No CraftBeerPi login (logger.17)

On the simulators every BrewScribe read and save was refused, because its API
asked for a CraftBeerPi login that nothing provides: CraftBeerPi's own pages
never log in, and its login lasts 60 seconds. The brewer chose on 13 Nov 2026:
"No login, like the rest of CraftBeerPi, but refuse other websites". The API
needs no login; requests a browser marks as cross-site or same-site get 403,
and changes still need JSON and CraftBeerPi's own `Origin`. Never tell the
brewer to sign in; show the server's reason and keep entries on the device.
Accepted risk: anyone on the home network can read or add to the log, as they
can already control CraftBeerPi; DNS rebinding could get round the check.

## Native mash pH reminder state (dev30)

The brewer explicitly requested a CraftBeerPi pop-up on every brew, 15 minutes
after confirmed mash-in. Keep the actual timing and retained question in the
host, using its acknowledgement event and brewing clock. Do not add a competing
browser timer, another mixing-time question, a pH auto-save, or equipment
controls. Show one contextual status near mash guidance; make unavailable or
disabled support explicit rather than implying an alarm is armed.
Waiting, pending, shown and acknowledged status must not overwrite readings,
move their vessel, or change recipe progress. A status-only browser fixture
is not proof of actual native pop-up delivery; verify the installed host
integration separately.

## Reading hierarchy and direct recording (dev29)

Revisited the MIT 6.831 lecture index, Georgia Tech CS 6750 overview,
Norman's *Design of Everyday Things* overview, and Interaction Design companion
resources before this design change. Applied these focused references:

- https://www.nngroup.com/articles/visual-hierarchy-ux-definition/
- https://www.w3.org/WAI/tutorials/forms/grouping/

The user could not distinguish MashIn from surrounding text. Increase the
single current-step heading to 28.8-40px rather than adding another banner or
selector. Put each actual sample-temperature field with its gravity/pH entry,
before secondary instrument information. Use the existing CraftBeerPi unit
setting, retain units with unfinished values, and explain unavailable settings
instead of introducing another choice or guessing Fahrenheit.

Distinguish total vessel volume from a top-up amount in labels and contextual
help. Extra water remains available without competing with initial strike
volume; hide acid-strength guidance when it does not apply.

The user explicitly changed the recipe-hop action from fill-then-Save to
one-click recording. Label buttons Record, show a durable Recorded state,
preserve unrelated drafts, and put the less common manual path under Other.
These are real saved additions, not an automatic claim that a recipe instruction
was followed. Validate their actual configured vessel before committing.

## Navigation and primary-screen simplification (dev28)

The user rejected the duplicated context dropdown and a primary screen filled
with old recipe observations and Link/Dismiss actions. Read Apple's actual
HIG Layout and Disclosure controls text via their official Markdown endpoints,
plus NN/g progressive-disclosure guidance before revising the page:

- https://developer.apple.com/design/human-interface-guidelines/layout.md
- https://developer.apple.com/design/human-interface-guidelines/disclosure-controls.md
- https://www.nngroup.com/articles/progressive-disclosure/

Apply their principles of relative importance, grouping related controls and
deferring rare details—not an imitation of a platform-specific visual material.
One recording heading and arrow control replace the duplicate selector.
Recipe history is secondary; current phase fields and their actual Save are
primary. Critical unit/vessel/connection/context warnings are not hidden.
The user will see actual private desktop/phone screenshots before publication;
test results alone are not proof that the design is naturally intuitive.

The combined report keeps last received readings near the top, with recorded
start/clock quality still visible. Detailed archive/provenance information is
available on demand; actual warnings are not hidden. Optional report/CSV/backup
downloads are named from stored metadata, not current recipe or export time.
Expected hop choices come from explicit recipe fields and remain distinct from
actual additions. As explicitly changed by the user in dev29, Record buttons
now save the stated dose in one click; Other retains manual entry and Save.

## Phase-local water additions and learned shortcuts (2026-11-04)

The brewer found the additions form too low, and specifically needed Campden
in the primary strike-water view. Reviewed the MIT lecture index, Georgia Tech
CS6750 overview, Norman's public contents/synopsis, Interaction Design companion
overview, NN/g heuristics and WAI form-grouping guidance before choosing this
layout. These public overviews are not claims to have read entire courses/books.
Bru'n Water's water-knowledge material was accessible; both Electric Brewery
water-adjustment URLs failed to load and are not claimed as consulted content.

Water-treatment shortcuts now sit with strike/mash guidance, with Campden
primary during strike water. The actual additions form precedes the long
reading worksheet on phones and sits beside phase readings on desktop.
Mash pH comes first during mash without hiding the other reading fields.
The same form/controls are retained rather than duplicated or nested.
Only the currently relevant Save remains actionable in its editing view.

Selecting from More remembers the ingredient as a primary shortcut on this
browser, not as a dose, product strength, completed action or new-day record.
The finite known ingredient list avoids an arbitrary favorites cap; an explicit
reset permits undoing customization without changing entries or current fields.
Real viewport checks require Campden and strike guidance together at 700px
height, and mash pH/acid quantity together on a 1280x900 desktop. Emulated
viewports are not physical-phone, human-use or complete accessibility studies.

## Direct adjustment and confirm-once recipe following (2026-11-03)

The brewer rejected typing as a prerequisite for sliders and repeatedly
linking reminders after choosing a recipe. Reread NN/g's user control,
recognition rather than recall and efficiency heuristics, plus W3C WAI's
Slider Pattern, before changing these interactions. Direct mouse, keyboard,
touch-drag and fine adjustment now work from empty fields; an untouched
position is not a recorded reading. Vertical touch scrolling remains a scroll,
and Save remains an explicit action.

The loaded recipe's name and once-per-day confirmation are visible at Start
and on existing open days. Following steps after that confirmation is the
normal workflow, not an unsafe exception requiring repeated reminder links.
Manual worksheet choices, unfinished samples and explicit vessel choices
remain under the brewer's control. Recipe changes require another confirmation;
multiple active steps are not guessed. Private real-Edge regression checks
exercise these behaviors; they are not physical-phone or human usability studies.

## Finish-to-start follow-up (2026-11-03)

The brewer found Start below the previous log title confusing after Finish.
Reread NN/g's visibility of system status, natural ordering and progressive
disclosure guidance before changing the layout. Finishing now atomically
keeps the queued close, clears the current selection and retains the finished
summary destination. A separate new-day card becomes primary; saved-day
review is deliberate, read-only and labelled as history. This does not imply
that a closed log or the brewer's unsaved fields were deleted or submitted.
Actual phone/desktop lifecycle checks, not just DOM ordering, cover the
transition, cancellation, offline reload and starting the next day.

Reviewed 2026-10-30. These references inform design judgment; they do not
prove that a particular arrangement is best without observing its use.

The user explicitly made this a standing preference **across all projects**:
begin design work by reading relevant available material from these
references, before selecting controls or layout. This preference was saved
in user-scoped memory. Do not substitute listing citations afterward for
reviewing their applicable guidance, or claim to have read unavailable books.

## Graduate teaching

### MIT 6.831 / 6.813: User Interface Design and Implementation

- [Course](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/)
- [Public lecture notes](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/pages/lecture-notes/)
- The course explicitly distinguishes its graduate version with additional
  literature and assignments. This is the Spring 2011 edition, not a claim
  about current frontend technology.
- Relevant lectures: usability, learnability, visibility, errors and user
  control, task analysis, layout, user testing, and heuristic evaluation.
- Use it to start from the brewer's actual tasks and evaluate the resulting
  workflow, instead of beginning with a preferred widget or form abstraction.
- Reviewed the public course overview and lecture index; the linked PDFs
  have not all been read.

### Georgia Tech CS 6750: Human-Computer Interaction

- [Official graduate-program course page](https://omscs.gatech.edu/cs-6750-human-computer-interaction)
- Covers interaction principles, understanding user needs, prototyping,
  evaluation, and iteration from user feedback.
- It is an introductory HCI course within a graduate program, not an
  assumption that the reader already knows psychology or interaction design.
- The overview is openly readable. Its public course-content route requires
  an Ed Lessons account; do not describe all course content as anonymous access.

## Textbooks and professional guidance

### Rogers, Sharp and Preece: Interaction Design, sixth edition

- [Official companion resources](https://www.id-book.com/)
- The companion site identifies the sixth edition and provides chapter
  slides, activity commentary, interviews, and supplementary resources.
- Useful for requirements, cognition, prototyping, and evaluation as a
  complete design process rather than a collection of visual rules.
- The resources are public; the full textbook is not being reproduced here.

### Don Norman: The Design of Everyday Things, revised edition (2013)

- [Author's overview and contents](https://jnd.org/books/the-design-of-everyday-things-revised-and-expanded-edition/)
- Relevant concepts include understandable controls, the relationship
  between a control and its effect, feedback, conceptual models, and errors
  caused by operating in the wrong mode.
- A persistent "pH" field has a stable meaning. Requiring a person to choose
  what a general form currently means introduces a state they must track.
  That is especially questionable when several readings belong to one stage.
- Reviewed the public overview/contents, not a claim to have acquired or read
  the entire copyrighted book during this task.

### Nielsen Norman Group: usability heuristics and recognition

- [Ten usability heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/)
- [Recognition rather than recall](https://www.nngroup.com/articles/recognition-and-recall/)
- [Progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/)
- Apply familiar task language, visible state, consistency, error prevention,
  recovery, and relevant information.
- Recognition guidance is not a blanket prohibition on menus; the article
  itself describes menus as recognition-based. The reason to remove the
  entry-type selector is this brewer's repeated multi-reading workflow and
  observed confusion, not a universal rule that dropdowns are bad.
- Keep rare configuration out of daily recording without hiding frequently
  needed measurement fields.

### W3C WAI: grouping form controls

- [Grouping controls](https://www.w3.org/WAI/tutorials/forms/grouping/)
- Group related fields visually and programmatically, give each field a
  self-explanatory label, and use short group headings.
- Provides concrete implementation guidance for accessible fieldsets,
  legends, labels, and related controls. It does not prescribe a visual theme.

### W3C WAI: readable narrow-screen reports

- [Understanding Reflow, WCAG 2.2](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)
- Read during offline-chart acceptance. Surrounding text should reflow
  at narrow widths. Diagrams that require a two-dimensional layout can
  have their own scroller; this is not permission for page-wide overflow.
- BrewScribe retains readable axis labels in a locally scrollable graph
  rather than shrinking the entire chart until labels are tiny. Its
  browser checks measure the rendered text and report width. The chosen
  minimum text size is a project acceptance check, not a W3C-prescribed
  minimum font size or a claim of complete WCAG conformance.

## Decisions for the next BrewScribe worksheet

These are project-specific recommendations, not quotations or guarantees
from the references.

1. Use a stage worksheet with separate Volume, Gravity, and pH fields.
   Do not replace the entry-type dropdown with radio buttons, tabs, or another
   mode selector. The field labels and meanings stay stable.
2. One "Save readings" action records whichever actual readings were entered.
   A person may save one reading immediately or several together. Missing
   readings are not fabricated; an invalid entered reading must not produce
   a partially saved bundle.
3. Keep pH and gravity sample temperatures separate. They may be different
   samples or require different conditions.
4. Give hops, other additions, and notes their own clearly named areas.
   Their fields have fixed purposes; secondary areas may be disclosed without
   repurposing the measurement form.
5. Reuse known stage/vessel context and saved instrument setup, not the
   meaning of a numeric field. Preserve explicit overrides and unfinished work.
6. Put flow history in the Volume area. Put Brix interpretation in Gravity
   and cooled-sample/runnings guidance in pH.
7. Preserve precise entry, slider fine adjustment, offline queues,
   immutable historical data, and the separation between suggestions and
   actual additions.

## New user-directed kettle defaults (2026-11-02, dev23)

The brewer's new request supersedes the earlier recipe-free empty-vessel
recommendation. Reread MIT's selection-preservation prose, Georgia Tech's
task/directness questions, Norman's public overview, the Interaction Design
requirements introduction, NN/g's visible-state/control guidance and WAI form
instructions before this change. Public resource access does not imply the
full books or authenticated course lessons were read.

Keep the everyday Vessel selector visible with its reason. Reuse an explicit
choice or unfinished worksheet first, then an applicable recipe target, an
optional saved browser role, and one unique conventional configured-name
match. Put unfamiliar-name role setup in Browser setup, not a mandatory
wizard. A suggestion must never move entered readings on a poll. Runnings
identify the receiving kettle; final transfer distinguishes a suggested source
from the actually measured receiver. Test real brewing sequences and data
protection; automated browser evidence is not a claim of human usability.

## Follow-up from the brewer's actual use

The user could not find Finish inside Logs & exports and challenged a
routine Sync now button despite automatic upload. Reread NN/g's
progressive-disclosure guidance before changing these controls: primary
frequent actions belong up front; disclosure is for secondary functions.
Dev10 therefore keeps log choice, Start, Finish and finished-log summary
visible. Upload remains automatic with a failure-only Retry connection.

The user also requested Strike water, common water-addition shortcuts and
a single quantity/unit field. Keep a dedicated Water additions form and
stable-purpose fields, not another entry-mode selector. Show defaults and
the parsed quantity, retain original input, and prevent an ingredient
change from silently turning grams into milliliters. Presets provide
names/units only; they do not choose chemical doses or concentrations.
The user was unavailable to answer the unit-default question, so the
displayed-default/live-preview choice remains open to later human feedback.

## How to judge the result

Use real brewing tasks: record a 20-gallon HLT volume, record mash gravity
and pH, add hops with ounce weight and packet alpha acid, and review flow
changes during collection.

Observe whether the person can do this without instruction, choosing an
entry mode, reentering known setup, losing drafts, or recording a value
under the wrong field/vessel. Evaluate task completion, avoidable actions,
errors, recovery, and the person's confidence.

Automated tests establish data integrity and interaction behavior. They do
not, by themselves, establish that a design is intuitive to a human.

## Study 11 review (2026-11-02)

Reread the MIT lecture index and readable speaker-note excerpts from
[Errors and user control](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/resources/mit6_831s11_lec05/),
the Georgia Tech overview, Norman overview/contents and Interaction Design
companion overview above. Also read
[NN/g's error-message guidelines](https://www.nngroup.com/articles/error-message-guidelines/)
and [W3C WAI's form notifications](https://www.w3.org/WAI/tutorials/forms/notifications/).
Relevant lessons: make meaning/state visible, protect entered work, and
give concise, local, actionable feedback. A computer retaining a selection
does not establish the brewer's sample facts.

Applied these to truthful volume comparisons with unknown timing,
browser-local gravity choices and current, nonduplicated quantity guidance.
No layout redesign was justified by the ordinary preferences reported.
The MIT PDF's custom-encoded slide text was not fully readable with the
available extraction; the speaker notes were. Georgia Tech lessons require
an account, and the books were not read in full. An older MIT route and an
Interaction Design chapter route returned 404; only accessible material is
counted here.

## Study 12 review (2026-11-02)

Reread the public overviews/index, NN/g error-message guidance and WAI form
notifications above, plus MIT's readable
[Errors and user control activity](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/pages/in-class-activities/errors-and-user-control/)
(recovered previous state and visible feedback), and
[Understanding Target Size (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html).
The latter includes equivalent-target and spacing exceptions; a checkbox's
glyph alone is not its associated clickable label. No full WCAG audit is
claimed. This turn's MIT resource extraction exposed navigation/footer, not
readable PDF slides; Georgia Tech lessons and the full books were not read.

Applied this to original-unit recovery, keyboard focus after Save, truthful
status wording and local error counts. Kept first-invalid-field focus,
atomic recording, deliberate vessel/recipe choices and the existing
contextual Save rows. Independent reproduction did not substantiate the
reported reload or phone Save regressions; ordinary worksheet-density and
vessel-selection preferences did not justify redesign.
