"""Test package. Makes the suite independent of the developer's local settings.

`engine.config` loads `<repo>/.env` at import, and real environment variables win over
that file. Pin the settings that change behaviour before any test module imports the bot,
so a local `.env` (for example `COC_DEFAULT_RULESET=pulp`) cannot change test results.
Tests that exercise these settings patch `os.environ` themselves.
"""
import os

import cocbot  # Offer this game before a test imports settings or texts directly.

os.environ["COC_DEFAULT_RULESET"] = "coc7e"
os.environ["COC_OCCUPATIONS_PATH"] = ""
os.environ["COC_PULP_OCCUPATIONS_PATH"] = ""
os.environ.pop("COC_DB_PATH", None)
