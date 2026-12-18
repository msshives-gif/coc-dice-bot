# Lane Hr: at /character create the campaign's ruleset wins

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head 8ccf773, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.
The dispatcher runs the final suite, commits, and sends your work to independent reviewers. Before
any edit, send a short repair statement to `main` with SendMessage (what changes, where, which
check catches it), then carry on without waiting for an answer.

## Why

The owner asked: "Should the campaign selection override the ruleset selection in /character
create?" and, to the dispatcher's recommendation (yes: the campaign's ruleset overrides a
conflicting `ruleset` option, with a note, except where the campaign allows other rulesets),
answered "Yes".

## Today (verify; a wrong line is a finding to report)

- `cocbot/campaigns/creation.py` `plan_creation` decides the campaign (option, else the channel's,
  else the player's only choosable one, else none) and the ruleset (the `ruleset` option, else the
  campaign's, else None = the default). When the option names a ruleset the campaign does not
  accept (`CreationCampaign.accepts`: another ruleset, and `allow_other_ruleset` off) it raises
  `ValidationError(Msg("ha_create_mismatch", ...))`: no form opens, nothing is created.
- `apps/discord_bot/characters_cog.py` `create` calls it and opens `BioModal`
  (`apps/discord_bot/views.py`) with `ruleset=plan.ruleset` and the campaign; the message after
  the form is sent carries one campaign line (`created_campaign_line`,
  `apps/discord_bot/campaign_choice_views.py`; or `ha_created_gone` when the campaign was archived
  or deleted before the form came back, in which case the draft is made for no campaign).
- Test: `tests/test_lane_ha.py` `test_create_refuses_a_ruleset_the_campaign_does_not_take`.
  Docs: `docs/PULP.md` "Making a character for a campaign" (the sentence on a ruleset the campaign
  does not take).

## What to build (each item whole, or untouched and reported)

### H1. The override
When `/character create` is given a `ruleset` the chosen campaign does not accept, the form opens
and the investigator is made with the CAMPAIGN's ruleset, for that campaign. Nothing is refused.
`plan_creation` stays the one place that decides, and its result says that an override happened
and which ruleset was asked for (a field on `CreationPlan`; None when there was no override).
Unchanged: a campaign that allows other rulesets keeps the player's option; an option equal to the
campaign's; no option; no campaign (including the "No campaign" entry, which is how a player gets
the other ruleset); the refusal of a campaign that cannot be chosen here.

### H2. The note
The message after the form is sent says, in one added line, that the ruleset asked for was replaced:
the campaign's name, the ruleset it plays and so the investigator uses, the ruleset that was asked
for, and how to get an investigator of that ruleset (create one with No campaign, or for another
campaign). English and Chinese; in bilingual mode each language once; within Discord's limits with
a campaign name of the longest length a campaign may have. The line appears only when an override
happened.
The ruleset is decided when the command is used, as today. If the campaign is archived or deleted
before the form comes back (today: the draft is made for no campaign and the message says so), the
investigator keeps the ruleset decided at the command, and the message still tells the player the
ruleset asked for was replaced and that the **Rules** / **Switch** control on the draft changes it
(verify that control exists on a draft and name it as the screens name it; if it does not exist,
stop and report).

### H3. Words and docs
- `ha_create_mismatch` is removed if no code uses it any more.
- The `ruleset` option's description on `/character create` is made true (at most 100 characters).
- `docs/PULP.md` (the sentence above and anything else there that says the option is refused),
  `docs/MANUAL_TESTING.md` (a step a person can follow: a 7e campaign, `/character create
  ruleset:Pulp Cthulhu` in its channel, the form opens, the investigator is 7e, the note is shown;
  then the same with `campaign:` No campaign gives a Pulp investigator), `README.md` only if it
  says something now false. No rulebook wording.

## Invariants and the checks that pin them (build the checks with the code)

Expected values are written by hand from this brief, in `tests/test_lane_ha.py` (the existing
refusal test is replaced; say so) or a new `tests/test_lane_hr.py`.
1. The table, authored, driven through the command and the form: the campaign's ruleset (7e, Pulp)
   x other rulesets (off, on) x the `ruleset` option (none, 7e, Pulp) x where the campaign comes
   from (the campaign option; the channel; the player's only campaign; "No campaign"; no campaign
   at all): the stored investigator's ruleset, the campaign it is made for, and whether the note is
   in the message (and that it names the right two rulesets).
2. The note in English, Chinese and both, within limits, each language once.
3. The campaign gone before the form comes back, after an override: the stored ruleset and the
   message, as H2 says.
4. Nothing else of lane Ha changes: `tests/test_lane_ha.py` passes whole apart from the replaced
   test; `tests/test_lane_r.py` passes whole.
For at least three of these, a planted mistake in a scratch copy that makes the test fail.
Then say plainly which claims NO test reaches (an UNCOVERED list).

## Stop and report (do not improvise past these)

- An item needs a mechanism this brief did not name (a migration, a new screen, a confirmation
  step before the form).
- A fix needs a second condition at the decision point in `plan_creation`, or changes what the
  draft's Campaign screen does (it changes no ruleset; that stays).
- You are about to add a check, helper or tool nobody asked for.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). The full
  suite takes about 130 s:
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree. Any job you had to run longer or in the background is listed in your report
  with why it could not be split.
- Do not check or estimate the time to pace yourself; the item list is the bound.
- The suite has a time budget of 150 s and now takes about 125 s: keep new tests cheap (share
  set-up; no sleeps), and report the seconds `tests/test_lane_ha.py` (or your new file) takes
  before and after.
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/hr-pins`.
- Do not commit. Do not edit anything outside the worktree and that scratch folder. Never name
  the git-excluded working-papers folder of the owner's clone in any repo file.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE HR`)

1. Per item H1-H3: done / partly / not done, with files and functions.
2. What you verified of "Today"; anything in it that was wrong.
3. Design decisions you took that this brief left open, each in one line; the exact new strings.
4. Invariants 1-4: the test names that pin each; the planted mistakes and failing counts.
5. Existing tests changed, each with the reason. The suite result: counts and seconds.
6. Upstream files touched: file, lines changed, why it could not be smaller.
7. UNCOVERED claims, limits written to docs, every denial, every long-running job.
