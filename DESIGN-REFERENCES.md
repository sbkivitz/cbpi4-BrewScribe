# Design references

These are the references behind BrewScribe's design, grouped by topic, with
the principles each one supports. They inform design judgement; they don't
prove that a particular arrangement is best without watching it used during a
real brew. The principles under each topic are BrewScribe's application of the
references, not quotations from them.

## Courses and books

### MIT 6.831 / 6.813: User Interface Design and Implementation

- [Course](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/)
  and [lecture notes](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/pages/lecture-notes/)
  (Spring 2011 edition).
- [Errors and user control](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/resources/mit6_831s11_lec05/)
  and its [in-class activity](https://ocw.mit.edu/courses/6-831-user-interface-design-and-implementation-spring-2011/pages/in-class-activities/errors-and-user-control/).
- Relevant topics: usability, learnability, visibility, errors and user
  control, task analysis, layout, user testing and heuristic evaluation.
- Start from the brewer's actual tasks and evaluate the resulting workflow,
  rather than starting from a preferred widget or form.

### Georgia Tech CS 6750: Human-Computer Interaction

- [Course page](https://omscs.gatech.edu/cs-6750-human-computer-interaction).
- Covers interaction principles, understanding people's needs, prototyping,
  evaluation, and iterating on feedback from the people who use the design.

### Rogers, Sharp and Preece: Interaction Design, sixth edition

- [Companion resources](https://www.id-book.com/).
- Treats requirements, cognition, prototyping and evaluation as one design
  process, rather than as a collection of visual rules.

### Don Norman: The Design of Everyday Things, revised edition

- [Overview and contents](https://jnd.org/books/the-design-of-everyday-things-revised-and-expanded-edition/).
- Relevant ideas: understandable controls, the relationship between a control
  and its effect, feedback, conceptual models, and errors caused by working in
  the wrong mode.
- A field that is always "pH" has a stable meaning. Making someone choose what
  a general field currently means adds a mode they have to keep track of, which
  matters most when several readings belong to one stage.

## Recording readings

References:
[Recognition rather than recall](https://www.nngroup.com/articles/recognition-and-recall/)
(Nielsen Norman Group),
[Grouping form controls](https://www.w3.org/WAI/tutorials/forms/grouping/)
(W3C WAI), and Norman's points on modes above.

- Each stage has one worksheet with separate, permanently labelled Volume,
  Gravity and pH fields. There is no entry-type selector, radio group or tab
  that changes what a number means. (A menu is itself recognition-based; the
  reason to avoid one here is that a stage often has several readings at once.)
- One **Save readings** records whichever readings were entered. A missing
  reading is never invented, and if one entered reading is invalid, none of
  them is saved.
- pH and gravity keep separate sample temperatures: they may be different
  samples, taken under different conditions.
- Hops, other additions and notes have their own clearly named areas, with
  fields whose purpose never changes.
- Related fields are grouped visually and in the markup (fieldsets and
  legends), and every field has a label that explains itself.
- Known context (stage, vessel, instrument setup) is reused; the meaning of a
  number is never inferred. Explicit choices and unfinished work are kept.
- Volume history sits with Volume, Brix interpretation with Gravity, and
  cooled-sample and runnings guidance with pH.

## What stays visible, and what is tucked away

References:
[Ten usability heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/)
and [Progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/)
(Nielsen Norman Group),
[Visual hierarchy](https://www.nngroup.com/articles/visual-hierarchy-ux-definition/)
(Nielsen Norman Group), Apple's Human Interface Guidelines on
[Layout](https://developer.apple.com/design/human-interface-guidelines/layout) and
[Disclosure controls](https://developer.apple.com/design/human-interface-guidelines/disclosure-controls),
the [GOV.UK accordion guidance](https://design-system.service.gov.uk/components/accordion/)
and the [W3C accordion pattern](https://www.w3.org/WAI/ARIA/apg/patterns/accordion/).

- Frequent actions are up front: choosing a brew, Start, Finish and the
  finished brew's report. Disclosure is for things used rarely, such as
  instrument setup and equipment roles.
- Essential content isn't hidden to make the page shorter: the current
  readings, the recipe's doses and the note box stay in view, and so do
  warnings about units, vessels, the connection and the recipe.
- The open stage's heading is the most prominent heading in the recording
  area; the stages follow the order of a brew day.
- Earlier recipe observations and their less common actions are secondary to
  the current stage's fields and its Save.
- Grouping and relative importance come from the references, not their
  platforms' visual styles.
- Stage headings are keyboard-operable buttons with an expanded state, as in
  the accordion pattern.

## Errors, feedback and recovery

References:
[Error-message guidelines](https://www.nngroup.com/articles/error-message-guidelines/)
(Nielsen Norman Group),
[Form notifications](https://www.w3.org/WAI/tutorials/forms/notifications/)
(W3C WAI), and MIT's errors and user control material above.

- An error appears beside the field that needs correcting, says what to do,
  and keeps what was typed. Focus moves to the first problem, and a linked
  list names the rest.
- Feedback after Save says what was saved, where, and whether it has reached
  the server, in words.
- Entered work is protected: a slip can be undone, and a saved entry can be
  corrected or withdrawn without editing history.
- Status wording is truthful. A retained selection is not taken as a fact
  about the sample, and a value that can't be worked out says so instead of
  showing a guess.

## Direct adjustment and sliders

References: the [W3C slider pattern](https://www.w3.org/WAI/ARIA/apg/patterns/slider/)
and the user control and efficiency heuristics above.

- Sliders and −/+ buttons work from an empty field, by mouse, touch and
  keyboard. An untouched slider position is never a reading.
- A vertical touch scroll stays a scroll, and Save is always a deliberate
  action.
- Precise typing stays available alongside the slider.

## Following the recipe and reminders

References: the visibility of system status, user control and freedom, and
recognition heuristics above.

- The loaded recipe's name and a single confirmation appear at Start. After
  that, following the recipe's steps is the normal way of working, not
  something to confirm reminder by reminder.
- Manual stage choices, unfinished samples and explicit vessel choices stay
  under the brewer's control. Settings changed during the brew leave it the
  same recipe. A different recipe needs a new confirmation once a step of the
  followed one has run or a reading names it; before that, the page follows
  the newly loaded recipe and says so. Several active steps are explained
  rather than guessed.
- Reminders come from CraftBeerPi, timed on its brewing clock. Acknowledging
  one is not a reading and never operates equipment.
- The page always says whether it is following the recipe, in words.

## Saved brews and history

References: recognition rather than recall, and visibility of system status,
above.

- Saved brews are in a separate view reached by persistent, named navigation,
  not below the recording worksheet.
- Each saved brew shows its recorded start date and time, so repeated recipe
  names can be told apart. An empty history says so.
- Browsing history never touches the current brew or its unfinished fields,
  and a finished brew opens read-only.

## Narrow screens, touch and the report

References:
[Understanding Reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)
and [Understanding Target Size (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)
(WCAG 2.2).

- Text reflows at narrow widths instead of scrolling sideways. The report's
  graphs shrink to fit a phone while keeping a readable minimum text size.
- Targets are at least 44px tall on a monitor and 56px on phones and touch
  tablets, for wet fingers. A checkbox's label counts as part of its target.
- Browser checks measure the rendered layout; they are not a full WCAG audit.

## Water treatment and brewing measurements

References:
[Bru'n Water's water knowledge](https://www.brunwater.com/water-knowledge)
(hardness, alkalinity, acids, Campden treatment, and pH measurement),
[Brewfather's water calculator documentation](https://docs.brewfather.app/recipes/water-calculator),
[Brulosophy's phosphoric versus lactic acid trial](https://brulosophy.com/2016/05/09/water-chemistry-pt-4-phosphoric-vs-lactic-acid-for-mash-ph-adjustment-exbeeriment-results/)
(an example of sampling mash pH 15 minutes into the mash), and
[Hanna's HI96841 refractometer documentation](https://hannainst.com/hi96841-digital-refractometer-for-beer.html)
(an example of a meter whose automatic temperature compensation range is
narrower than its measuring range).

- Initial water treatments belong to HLT water prep; mash adjustments are
  separate. Ingredient shortcuts choose a name and a usual unit, never a dose.
  BrewScribe records actual additions; it is not a water-chemistry calculator.
- Mash pH is checked about 15 minutes after mixing grain and water, and again
  before mash-out. Samples are cooled to 20–25 °C (68–77 °F) and recorded with
  their actual temperature. Automatic temperature compensation corrects the
  electrode's response, not the chemical difference between hot and cool
  wort. 5.3–5.5 is guidance for most mashes, not a universal target.
- Rising runoff pH, falling runoff gravity, grain-bed temperature and sparge
  water alkalinity are signs to watch, not automatic stop thresholds.
- Refractometer temperature compensation depends on the meter; BrewScribe
  never assumes a range or applies a generic temperature curve.

## Evaluating the design

Use real brewing tasks: record a 20-gallon HLT volume, record mash gravity and
pH, add hops with an ounce weight and the packet's alpha acid, and review the
volume changes during collection.

Watch whether someone can do these without instruction, without choosing an
entry mode, re-entering known setup, losing unsaved work, or recording a value
under the wrong field or vessel. Look at task completion, avoidable actions,
errors, recovery and the person's confidence.

Automated tests establish data integrity and interaction behaviour. On their
own, they don't show that a design is easy to use during a brew.
