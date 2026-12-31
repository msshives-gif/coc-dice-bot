# Record the full reference

Run from the repository root with the test environment's Python. Give the
run a new directory. Keep the checkout and dependencies fixed until it ends.

```
python -W ignore tools/proof/record_all.py . .replay/reference
```

The runner discovers the original replay cases and all case modules,
including the language example. It builds the inventory, records consecutive
ranges of up to 420 scenarios (90 for Mothership, set by the adapter's
`PART_SIZE` for its longer setups), plays each part once with exact comparison,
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
