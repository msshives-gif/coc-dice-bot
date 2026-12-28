# How the Pulp Cthulhu work was built and checked

This page summarises the working papers written while this fork gained Pulp Cthulhu and, after it,
most of what a table uses in play. The papers themselves (99 briefs, 96 reports and review threads,
eight code traces and maps, and one comparison script) are no longer in the public tree. They remain
in the repository's history: commit 988ccb6b is the last one that contains them (read them with
`git show 988ccb6b:docs/audit/README.md` or restore the folder with `git checkout 988ccb6b -- docs/audit`),
and the owner keeps a private copy outside the public tree.

The rules readings the bot takes are in [`docs/PULP.md`](../PULP.md) and [`docs/ROLLS.md`](../ROLLS.md);
the accepted known limits are in section 7 of `docs/PULP.md`.

## Period and scope

The papers cover 2026-12-14 to 2026-12-20, from the upstream bot at 28dc1fe to the batches that
followed the Pulp support. What was looked at, in plain words:

- **The game data:** the Pulp archetypes, talents and occupations, the insane talents and the two bout
  tables, compared entry by entry with an independent second transcription (for the failed-casting
  table the comparison script checked only the number of entries). The standard occupations, and the
  tables again, were compared by script against the books in the later sweeps.
- **Making a character:** characteristics, archetypes and talents, occupations and skill points,
  specialisations, experience packages, age, quick fire and point buy, the creation screens, import.
- **Play:** checks, Luck, pushed, opposed and combined rolls, talents in play, which rolls the Keeper
  sees; Sanity, wounds and healing in both rulesets; weapons, damage, armour, range and ammunition.
- **Campaigns and the Keeper's tools:** one set of HP, MP, Sanity and Luck per investigator, history
  and revert, per-campaign rules, the Keeper Console and what is waiting on the Keeper.
- **Around the rules:** out-of-date screens, restarts, two presses at once, Discord's limits, English,
  Chinese and bilingual text, the sheet PDF, `/report`, the test suite's speed, the code's shape.

## How the work was checked

The usual process: each piece was built by an agent from a written brief and then read by fresh
reviewers from at least two model families, each starting without the others' findings; their findings
went to a fix run and then to a closing or light review. A small last fix after the light review was
often not reviewed again and was left for the next batch's review. Until 2026-12-18 every brief and
report was filed; from then on a batch of several pieces got one two-family review and usually one fix
run, and only the outcome was recorded.

The papers record exceptions. One builder's report (the creation-flow piece) was lost; its brief and
reviews were kept. The test-suite speed change touched only test files and had one reviewer. Four fix
runs went live after only the dispatcher had read them and run the suite; one reviewer read each of
the four afterwards, and all four needed further repairs. One fix of the Keeper-picks work was
deployed at the owner's instruction before its confirmation review finished; that review found one
case inside its model, which the next commit made impossible. In the fifth sweep one reviewer ran out
of its allowance, and sessions of the builders' own model family took its seat.

Six sweeps also read the whole bot against the rulebooks; in the later ones reviewers went heading by
heading and also played whole table flows or the newest batch. A scripted replay through the tests'
fake Discord layer (987 sequences, later 1,764) was used to check that the consolidation and renaming
steps kept behaviour; the later restart work added 712 sequences with a restart cut in, which found
nine places a restart stranded a button or a question. The replay shows behaviour only where its
sequences reach: the review of the consolidation found the sheet-editor forms failing for every
finished investigator, which no sequence submitted.

## What was found and fixed

The first three review rounds produced 16, 16 and 10 fix items. Later stages give their own counts: 65
items from the second sweep, about 45 plain fixes and 16 questions for the owner from the closing
sweep, 30 plain faults from the fourth sweep, 20 faults or decisions built only in part and 15
readings for the owner from the fifth, and light reviews that confirmed, for example, 41 of 43, 39 of
46 and 27 of 28 repairs. Grouped by kind:

- **Rules not enforced at the right point.** A Pulp hero could finish without an archetype, talents or
  an occupation; switching ruleset kept the other ruleset's state; skills and limits were checked by
  whether a field existed, not by where its value came from.
- **One action counted twice.** One prompt could spend Luck twice; a damage reduction could be entered
  twice; one attack could deal its damage twice. Each confirmation is now keyed on the prompt shown.
- **A screen or button acting on something other than what it showed.** A form saved over another
  panel's newer changes (now one revision number per investigator); a button acted on "whatever is
  current" after a switch, a revert or a changed set of shots; a cost changed after it was shown.
- **Restarts and order of events.** For a long time no button survived a restart; recovery was built,
  and the replay and later reviews found and closed places where a recovered question could be a
  different one. Hits reverted out of order could leave a hero dying at full hit points; presses on
  one request could overtake each other; a write split around a Discord call could leave Luck spent
  for nothing.
- **Joins between pieces built apart.** Most late findings sat where several commands each kept their
  own copy of one decision; the consolidation made one place each for a roll's final result, a hit on
  a hero and a waiting question, and one announcer for sheet changes.
- **Readings of the books.** The sweeps found wrong or missing rules in creation, combat, Sanity and
  healing. From the fourth sweep on the papers record that each fault was reproduced before it was
  changed; a few claimed faults did not reproduce, or were dropped after checking the page.
- **Text, privacy and tests.** Messages cut at Discord's limits, bilingual lines repeated or left in
  English, about 65 trip-ups from a played evening (nearly all wording); a warning or report file that
  could reveal a secret roll; tests that passed in one running order only or took their expected value
  from the code under test, rewritten and shown to fail on a planted mistake.

Where repairs kept producing new cases of the same kind, the approach was changed instead of patched
again: presses on one request are taken strictly in order and the request closes whenever the bot
cannot tell what Discord applied (checked over 97,858 generated cases); a hit is reverted only when
nothing later stands on it; one repair whose inputs the stored history could not tell apart was
removed and replaced by an instruction to the Keeper.

Many batches, from migration 108 on, record that their migrations (and later the whole start-up with
the new code) were rehearsed on a copy of the live database before release; the papers do not
establish this for every batch.

## Accepted as known limits

The main gameplay limits that were accepted are in section 7 of `docs/PULP.md` (a few in
`docs/ROLLS.md`). In kind: enemies are not tracked, so damage to them is shown and not applied; some
rare Keeper corrections (an older insanity after its loss is reduced, a revert behind a later change)
are left for the Keeper to settle by hand; some posts' buttons expire; the sheet PDF has no portrait
and the blank official sheets are not in the repository. The papers in the history record other
leftovers not listed there, such as gaps in the test helpers and in the tests of bilingual text.

The reviewers worked from the code, the tests and the fake Discord layer; none had systematic coverage
in a real Discord client. The one real-client report recorded is the owner's: after a letter or a
search the occupation step looked as if it had failed, and it now says what it found.

## Decisions the owner made

Recorded in the papers, in short (the rules readings themselves are in `docs/PULP.md`):

- The Pulp Laborer's and Tribe Member's skill points are read as EDU x 2 plus either DEX x 2 or STR x
  2.
- Points go into a psychic skill only with the Psychic Power talent; a roll changed by Luck earns no
  improvement tick; where the two standard books list an occupation differently, the Investigator
  Handbook is followed.
- Luck is offered on every roll the books do not exclude; Sanity and Luck rolls take no typed bonus or
  penalty dice, and typed dice stop at two either way.
- The cap of 80 on a starting skill is on by default in both rulesets.
- Every change to a finished sheet posts one short line in the channel where it was made; `quiet:` is
  the only way to keep a change from the table.
- A few optional rules are not built (Pulp's critical-success benefits, the transferable benefit
  between specialisations, a rule for POW reaching 0).
- The fork no longer aims to stay mergeable with upstream, its code is shared under the MIT License as
  an unofficial fan project, and the code is to be organised so other game systems can be added. 
