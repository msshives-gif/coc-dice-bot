# Closing review B of lanes Kv2 and Hr: what each person sees, by running it

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py
2.7.1, SQLite, pytest running unittest-style tests). Two pieces of work, in one frozen copy:
- "Lane Kv": a player with an active investigator in a campaign (a participant) can no longer hide
  a `/check` in that campaign's channels; the campaign rule that made rolls private is retired;
  `/pulp heal` is posted for participants; and after a roll's commit nothing may read as a refusal.
  It was built, reviewed once by two reviewers, and repaired in a fix round, "Kv2". This is the
  CLOSING review of the repaired code.
- "Lane Kv3", small and not yet reviewed: after the first reviews the owner decided that
  `/roll hidden:true` (the plain dice roller) by a participant in a campaign's channel is refused
  too, by the same decision as `/check`.
- "Lane Hr", small and not yet reviewed: at `/character create`, a `ruleset` option the chosen
  campaign does not accept no longer refuses; the investigator is made with the campaign's ruleset
  and the message after creation says so.
You are a fresh reviewer: you wrote neither earlier review. Work ONLY in `<scratch>/rv19`:
- `src/`: a frozen copy of the code (commit f080ccb; not a git repository);
- `papers/lane-brief.md`: what lane Kv was asked to build; `papers/review-a.md`,
  `papers/review-b.md`: the first reviews; `papers/fix-brief.md`: what the fix round was asked to
  do (Z1-Z5); `papers/hr-brief.md`: what lane Hr was asked to build (H1-H3); `papers/kv3-brief.md`: what
  lane Kv3 was asked to build (R1-R2);
- `papers/kv2.diff`: the fix round's change; `papers/hr.diff`: lane Hr's change; `papers/kv3.diff`: lane Kv3's change;
  `papers/kv-whole.diff`: everything since the commit before lane Kv (5afbf6a): lanes Kv, Kv2, Hr and
  Kv3 together;
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builders' reports are deliberately not given to you. Do not read the real repository or any
other folder under <home> (running the Python interpreter named below is fine).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 135 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord: drive
  commands and views the way the tests do (fake interactions; see tests/test_lane_kv.py,
  tests/test_lane_hr.py and tests/helpers.py).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## The verdict asked of you

This is a closing review after a fix round, so the bar is stated. THE GATE PASSES when (1) every
finding of the first reviews in your lens is closed when its own sequence is replayed, (2) nothing
that the first reviews found working is broken, and (3) no new BLOCKER or MAJOR is found in the
work under review (lane Kv with its fix round; lane Kv3; lane Hr). A BLOCKER or MAJOR is something that:
lets a participant's `/check`, `/roll` or Pulp action in a campaign's channel be shown only to the
player;
refuses, exposes or changes a Keeper's or assistant's own hidden roll or a hidden roll outside a
campaign; breaks a roll stored private before the change; gives a wrong roll, loses or duplicates
a roll; makes an investigator with a ruleset other than the one the rules above give, or refuses a
creation that should open; or stops play.
Bounds, decided and not yours to reopen:
- One older behaviour both first reviews raised is decided by the owner and will be built later,
  so it is OUT of scope: a participant's private edits to their sheet (`/character skill`, the
  sheet editor). Do not report it again. (The other one they raised, `/roll hidden:true`, is lane
  Kv3 and IS in scope.)
- Failures after a roll's commit are judged against the written fault model at the top of
  `tests/test_lane_tk.py` (F1-F4). A failure inside that model that breaks an invariant is a
  finding; one that needs something outside the model is a NOTE.
- What a real Discord client displays, and whether Discord ever delivers one interaction twice,
  cannot be seen from here: NOTE at most.
A newly imagined edge case that does none of the BLOCKER or MAJOR things is a MINOR or a NOTE and
does not fail the gate; say so plainly and do not inflate it.

## Report (your final message, plain text)

Start with the line `AUDIT KV2-B`. Then `THE GATE: PASSED` or `THE GATE: FAILED` with the reason
in one line; a table of the first-round findings in your lens, each CLOSED / NOT CLOSED / NOT
COVERED with what you ran and what came out; new findings ranked BLOCKER / MAJOR / MINOR / NOTE,
each with file:line, the exact sequence, what you ran and what each person would see ("by reading"
where you could not run it); what you did not cover; every denial. Do not propose designs; say
what is wrong.

## Your lens (fake interactions for a player, a second player, the Keeper, an assistant, a server
member with no investigator in the campaign, someone outside any campaign, a direct message; quote
text exactly as shown)

1. REPLAY REVIEW A's findings by their own sequences on `src`: MINOR 1 (the manual's Luck line),
   MINOR 2 (the Keeper's hidden step in the two-account section), MINOR 3 (the two docs on a new
   history line for a talent applied to an old private roll: which is now said, and is it what the
   code does), NOTE 4 (the heal step and a Pulp campaign). Then follow the whole two-account
   section of `src/docs/MANUAL_TESTING.md` from its first step to its last in order, and every
   other manual step the two diffs changed (including the `/character create` step), through the
   fake-interaction layer; report every step where the bot does something else.
2. THE TABLE AGAIN, by your own script, written from `papers/lane-brief.md` before reading the
   tests: a participant, the Keeper, an assistant, a member with no active hero, an outsider, and
   someone outside a campaign x a stored public and a stored private rule x hidden (false, true) x
   `/check`, `/roll`, a Keeper-picks request and its roll, the Luck button on a roll, a Pulp Luck spend,
   `/pulp table`, every kind and option of `/pulp heal`, a talent change, `/keeper luck_recovery`:
   public, shown only to the caller, or refused with which message; what is stored; whether a
   history line is written. The participant's rows in two channels linked to the same campaign.
   Compare with review A's lens 1 results: anything that changed.
   For `/roll hidden:true` by a participant: the refusal's text in English, Chinese and both, that
   no dice were rolled, and what a bad dice expression with `hidden:true` gets.
3. A STORED ROLL THAT COULD NOT BE READ BACK (review B's MINOR 1), as the person sees it: an
   ordinary `/check`, the after-roll talent button, and both roll buttons of a Keeper-picks
   request, with an error raised once at the read after the commit: what the roller sees, what
   the table sees, in English, Chinese and both (each language once in bilingual mode); what
   `/rolls` then shows; a second press.
4. OLD ROWS still work: make, without a command, a participant's roll stored private (see
   tests/helpers.py): its Luck prompt and outcome, a talent applied to it, `/rolls`, the Keeper's
   history with its talent detail; a campaign whose stored rule says private: `/keeper rules`,
   `/campaign info`, the Keeper panel never say private.
5. LANE HR as a player, through the command and the form. In a 7e campaign's channel:
   `/character create ruleset:Pulp Cthulhu`: the form that opens, the investigator made, the whole
   message after creation in English, Chinese and both (the note once per language; within
   Discord's limits with an 80-character campaign name). The same in a Pulp campaign asking for
   7e. With other rulesets allowed: the option is kept and there is no note. With `campaign:` No
   campaign: the option is kept, no note. No option: the campaign's ruleset, no note. The campaign
   archived, and deleted, between the command and the form: the investigator's ruleset, the
   message, and the control the note names: does that control exist on that draft under that
   name, and does it do what the note says? Then carry on with the draft the override made: does
   the rest of creation (the steps, the Campaign screen, Finish, joining the campaign) work as for
   any draft made for that campaign?
6. THE DOCS A KEEPER READS: `src/docs/CAMPAIGNS.md` "Rolls are open to the Keeper; private
   channels" and the Keeper bullet of `src/README.md`: is every sentence true against what you ran
   (what is open, what can still be hidden)? `src/docs/PULP.md` "Making a character for a
   campaign": true against lens 5?
7. The whole suite on `src`: counts and seconds.
