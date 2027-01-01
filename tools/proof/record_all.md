# Record the full reference

Run from the repository root with the test environment's Python. Give the
run a new directory. Keep the checkout and dependencies fixed until it ends.

```
python -W ignore tools/proof/record_all.py . .replay/reference
```

The runner discovers the original replay cases and all case modules,
including the language example. It builds the inventory, records consecutive
ranges of up to 420 scenarios (or the adapter’s smaller `PART_SIZE`),
plays each part once with exact comparison,
joins them and checks the resulting names against discovery. It then runs
coverage, audits balances and replays the joined tape with shifted numbers
in the same ranges. Each subprocess has a 235-second limit. Only one
recorder runs at a time. A failure stops the run. Keep the logs for diagnosis
and use a new destination for another run.

For the second game add `--game im`, which every stage that loads a game receives.
Its balances stage checks Fate and Wounds; it has no earlier maxima.

Each stage prints a summary. A successful run ends with scenarios, steps,
compressed bytes, elapsed seconds and the SHA-256 of `reference.gz`.
Keep the joined file, `inventory.json`, `coverage.gz` and the logs.
Look at any missing catalogue warnings and receipts showing an earlier
maximum. The runner prints each of these even on a successful comparison.

For CoC the runner passes `--require-groups coc` to coverage. Pass it
also when checking a complete recording by hand. It checks rolls, Luck,
combat, wounds, Pulp, tables, campaigns, Keeper screens, waiting, lists
and transfers, restored copies, sheet editing, creation and help. The
group check rejects any unclassified live control and any missing attempt
without a matching finding or a retired address in `cases/coc_other.tsv`.
It reports command routes from the recorded inputs and counts a replacement
command separately. The paths in `cases/coc_prior_directions.txt` exercise
the actual return command or receipt. A manual or expired offer and a
synthetic page require an exact reviewed reason in `cases/coc_other.tsv`.
They receive no automatic recovery credit. Legacy-only addresses need
a dead press. The group gate is distinct from whole-game strict mode.
Each declared case needs
its own used and fresh branches, plus the alternate branch where another
actor may act. The recorder checks outcomes, and coverage checks the
attempts at the published addresses. New live captions need cases.
Keep the required rules and language fixtures in `cases/play_variants.tsv`
and `cases/table_variants.tsv`. Sheet and creation cases use
`cases/editor_variants.tsv`, `cases/creation_std.tsv` and
`cases/creation_pulp.tsv`. Each row names the expected effect, publication
story and step, starting rules and language, editor subject where needed,
handler and caption. The story may switch the draft's rules. A `via.` story
starts at another creation case and follows its owner presses. Help cases
in `cases/_coc_help.py` leave each fresh address enabled on its own post.
The named `superseded` probes deliberately target an earlier edition.
The `still_displayed` probes check the current enabled component ID.
The gate runs `cases/coc_findings.tsv` separately and requires the stated
failure and step. A passing case or a different failure stops the check.
Its fourth column separates PLAYER-FACING failures from SYNTHETIC
callback probes. A finding in either class withholds full credit.
The Keeper Rules screen and visibility checks live in
`cases/_coc_keeper_rules.py`. A wire-only edit has no live callback.
An `unbound` press delivers its stamped ID through the router before
the next client replacement. A dead press delivers it after replacement.
Keep the checks in place when investigating a failure.

The repeat calls the callback on the original copy. This is stricter
than a live client on a view that stops itself. Discord drops subsequent
presses on that stopped view. Two presses already dispatched before it
stops can still race. Private presses by a different actor test defence
in depth. Discord delivers private components and forms only to their
recipient.

## Independent checks

To check the scenario list of a completed tape, run

```
python -W ignore tools/proof/record_all.py . --check .replay/reference/reference.gz
```

The command prints every missing or extra name and returns 1 for a mismatch.
For a deliberately smaller set, pass one `--exclude` per exact scenario
name to both commands, for example `--exclude language.restart`. Unknown
exclusions fail. Without exclusions every discovered case is required.

To repeat the numbering check alone in one interpreter, run

```
python -W ignore tools/proof/renumber.py . .replay/reference/reference.gz
```

For shorter processes use consecutive `--skip N --limit K` ranges or run
on individual parts. The full runner already covers the entire joined file.
No intended differences apply to this check.

The check changes the starting numbers in a private in-memory database,
including the seeded catalogues. Empty tables that normally allocate a
plain SQLite rowid use a sequence for this run. Keys inherited from another
table follow that table. The hero sequence crosses a decimal boundary at
the same position as the fixture. This matters because blast receipts
iterate hero IDs in string order. To test what happens when that ordering
also changes, add `--uniform-width`. The comparison keeps every displayed
line in order and reports any rearrangement.
