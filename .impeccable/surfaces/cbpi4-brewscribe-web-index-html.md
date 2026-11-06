---
version: 1
slug: "cbpi4-brewscribe-web-index-html"
primary_target: "cbpi4_BrewScribe/web/index.html"
related_targets: []
---

# Desktop-first brew-day logger

Mode: Operate. Scope: the current/new brew-day recording workflow, not a new
post-brew analysis interface.

The primary job confirmed by the user is recording measurements, additions,
and observations during brewing. Laptop/desktop is primary; phone is a distant
second. Current brew handles starting and recording. Brew days stays read-only.
The user authorized implementation on an isolated side branch and delegated
design guidance to their prior answers; merge and installation are not approved.

Use the actual installed Impeccable 4.0.3 workflow. Its direction seed f38db544
assigned candidate 3, Kitchen prep sheet: clear working columns, real units,
and phase additions alongside readings. The direction is provisional for
later human review, not a claim of approved visual fidelity.

Prior confirmed needs: explicit one-click recipe additions with manual Other;
Whirlfloc as tablets, not hops; independent gravity/pH sample temperatures;
correct configured-vessel identity; robust recipe following without moving
drafts; explicit local versus server receipt status; retry-safe offline saves;
all actionable reminders in CraftBeerPi; no equipment operation, fermentation,
automatic brew start/finish, invented data, or second continuous temperature logger.

Show temperature-log file availability and retained selection honestly before
relying on a final archive. File data is not proof of valid sensor samples.
Historical temperature recovery and new review graphs are deliberately deferred.

Review process: once demo-ready, run three independent parallel reviewers with
isolated test data. Evaluate and accept or decline their findings with reasons.
Repeat three bounded rounds, then present the working branch for human review,
including any remaining issues. Passing tests or AI reviews are not perfection
or human usability approval.
