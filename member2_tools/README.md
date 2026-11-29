# member 2 - api testing and automated test data generation

everything member 2 added lives in two places, so nothing of other members is touched:

- `member2_tools/`  specs, generator, decision tables, state model, defect register, docs
- `tests/member2/`  the pytest files

full explanation for the viva: `member2_tools/docs/MEMBER2_GUIDE.md`

## setup (once)

the specs are yaml, so the generator needs pyyaml:

    pip install pyyaml
    (team install: py -m pipenv install --dev pyyaml   <- changes Pipfile and Pipfile.lock, tell member 1)

## commands (run from the repository root)

generate test data from the original spec:

    python -m member2_tools.generator generate --spec member2_tools/specs/transfer_api.yaml --out member2_tools/generated/cases_original.json

generate from the modified spec (min 2, max 50):

    python -m member2_tools.generator generate --spec member2_tools/specs/transfer_api_modified.yaml --out member2_tools/generated/cases_modified.json

compare before and after:

    python -m member2_tools.generator compare --before member2_tools/generated/cases_original.json --after member2_tools/generated/cases_modified.json --md-out member2_tools/generated/comparison.md --json-out member2_tools/generated/comparison.json

all three in one go:

    python -m member2_tools.generator demo

re-render the tables in docs/:

    python -m member2_tools.decision_tables --write member2_tools/docs/DECISION_TABLES.md
    python -m member2_tools.state_model --write member2_tools/docs/STATE_TRANSITIONS_TABLE.md
    python -m member2_tools.defects --write member2_tools/docs/DEFECT_REGISTER.md

on windows with pipenv put `py -m pipenv run` in front of `python`.

## run the tests

    python -m pytest tests/member2 -q                  # member 2 only
    python -m pytest tests/member2/test_m2_generator_unit.py -q   # generator unit tests only (no database)
    python -m pytest -q --ignore=tests/e2e             # whole regression suite plus member 2
    python -m pytest tests/member2 -q -rx              # also list the expected failures (xfail) with reasons
