# member 2 guide: api testing and automated test data generation

written so you can explain every part in a viva. the repository is
`Asifa-Minahil011/simple-stock-management`, branch `baseline`, verified against commit `c84a15c` (28 nov 2026).
the application code (`stock_manager/`) is identical to upstream commit `ce90315`. no application file was changed.

---------------------------------------------------------------------------------------------

## 1. the big picture in five sentences

1. an **openapi spec** describes what the transfer api accepts and returns, written from the real code.
2. a **generator** reads that spec and creates test values automatically (valid, invalid, and boundary values).
3. **pytest tests** feed those values to the real api and check both the response and the database.
4. **decision tables** and a **state model** cover the business rules and the life of a transfer.
5. where the api breaks a rule, the problem is written down as a **defect** and reproduced by a test, but not fixed.

## 2. words you will be asked about

| term | plain meaning | example here |
|---|---|---|
| equivalence partition (EP) | split all possible inputs into groups that the program treats the same way; test one value per group | for quantity: "valid whole number", "text", "null", "below range" |
| boundary value analysis (BVA) | bugs hide at the edges, so test at the edges | quantity minimum is 1, so test 0, 1, 2 |
| three-point BVA | for each edge test one value **below**, **at** and **above** it | 0 / 1 / 2 and stock-1 / stock / stock+1 |
| decision table | every combination of conditions with the expected outcome | actor x maintenance mode for rule 1 |
| state transition testing | list the states and test every allowed and disallowed move | pending -> ordered is allowed, ordered -> amended is not |
| characterization test | a test that records what the code does **now**, even if that is wrong | "dispatch with no transfer returns 200" |
| desired-behaviour test | a test of what the rule says **should** happen | "dispatch with no transfer must be rejected" |
| xfail (strict) | "expected to fail"; if it ever passes, the suite fails so someone notices the fix | all 19 desired-behaviour tests |

## 3. what was created (all new files, nothing modified)

    member2_tools/
      specs/transfer_api.yaml            original openapi 3.0.3 spec (7 endpoints)
      specs/transfer_api_modified.yaml   same spec with the two changed constraints (demonstration only)
      generator/core.py                  reads a spec, produces EP and three-point BVA cases
      generator/compare.py               compares two generated reports
      generator/cli.py, __main__.py      the command line (generate / compare / demo)
      decision_tables.py                 decision tables for the four rules (data, also used by the tests)
      state_model.py                     20 transitions with "design says" and "api does" columns
      defects.py                         defect register D1 to D13
      generated/                         cases_original.json, cases_modified.json, comparison.json, comparison.md
      docs/                              this guide and rendered tables
      README.md                          commands
    tests/member2/
      helpers.py, conftest.py            small helpers and fixtures (the shared fixtures are reused, not copied)
      test_m2_generator_unit.py          37 tests, generator only, no database
      test_m2_spec_structure.py          8 tests on the two spec files
      test_m2_api_ep_bva.py              69 tests, values come from the generator
      test_m2_decision_tables.py         37 tests, one per decision table row
      test_m2_state_transitions.py       21 tests, states reached through the api
      test_m2_duplicates_readback.py     14 tests, duplicates, GET read-back, consistency
      test_m2_defects_characterization.py  26 tests, defects as they behave today
      test_m2_defects_desired.py         19 tests (xfail), defects as they should behave
      test_m2_constraint_change.py       16 tests, the two-constraint demonstration

## 4. how the generator works

1. `load_spec` reads the yaml and checks it is openapi 3.
2. for every operation with a json body it lists the fields (name, type, required, limits).
   shared parts such as `TransferQuantity` are followed through `$ref`.
3. per field type it applies rules:
   - **integer**: with a minimum m it adds m-1 (invalid), m, m+1; with a maximum M it adds M-1, M, M+1 (M+1 invalid);
     plus a normal value, a value far outside the range, wrong types (text, decimal, boolean, null, array, object), and "field missing".
   - **string**: length boundaries if `minLength`/`maxLength` exist; for an enum every member (valid) and non-members; for a reference (an existing sku) an existing one and an unknown one.
   - **boolean**: true, false, and wrong types.
4. every case is a dictionary with `value`, `validity`, `technique` (EP or BVA), `partition`, `expected_status` and a plain-english `explanation`.
5. output is json, so any other tool or test can read it.

the generator never calls the api and never imports django. it only reads the spec, which is why it has its own unit tests.

**custom keywords** (start with `x-`) carry facts that plain openapi cannot say:
`x-dynamic-maximum` (the upper limit is live warehouse stock, so the generator emits "stock-1, stock, stock+1" and the test fills in the number),
`x-invalid-status` (which http code a bad value gets: 404 for sku, 400 for quantity),
`x-enforced: false` (the contract says so but the code does not check it: the `cancel` flag),
`x-numeric-string-accepted`, `x-reference`, `x-required-when`.

### example: `transfer_quantity` (original spec)

| value | partition | technique | verdict | http |
|---|---|---|---|---|
| 0 | below minimum | BVA | invalid | 400 |
| 1 | at minimum | BVA | valid | 200 |
| 2 | just above minimum | BVA | valid | 200 |
| stock-1 / stock / stock+1 | around the warehouse stock | BVA | valid / valid / **invalid** | 200 / 200 / 400 |
| 5 | typical valid | EP | valid | 200 |
| "5" | numeric string (the code does `int(str(x))`) | EP | valid | 200 |
| -4 | far below range | EP | invalid | 400 |
| "abc", 1.5, true, null, [], {} | wrong types | EP | invalid | 400 |
| (field left out) | required field missing | EP | invalid | 400 |

more tables: `docs/EP_BVA_EXAMPLES.md`. 16 cases for this field, 77 in total across all fields.

## 5. the four business rules, verified against the code

| rule | verified? | where in `views.py` |
|---|---|---|
| 1. only shop users request transfers | yes | `transfer_item`: group check `shop_users`; maintenance mode is checked **first** |
| 2. quantity positive and not above warehouse stock | yes | integer parse, `> 0`, then `item.quantity < transfer_quantity` |
| 3. ordered transfers cannot be amended | yes, for requests | `transfer_to_shop` raises when the existing row has `ordered=True` |
| 4. only managers dispatch; shop users cancel only their own | yes | `complete_transfer` permission block |

the decision tables (`docs/DECISION_TABLES.md`) have 8 + 9 + 7 + 12 = 36 rows, all executed (plus one test that table and test stay in step).

## 6. results

all numbers below were measured on a fresh clone of the `baseline` branch at commit `c84a15c` with the member 2 files copied in (python 3.12).

| run | result |
|---|---|
| existing suite without member 2 files (`--ignore=tests/e2e --ignore=tests/member2`) | 312 passed, 3 skipped |
| member 2 tests alone (`tests/member2`) | 228 passed, 19 xfailed |
| everything together (`--ignore=tests/e2e`) | 540 passed, 3 skipped, 19 xfailed, 0 failed |
| member 1's ci scope (`tests/team`) with member 2 files present | 58 passed |

the 3 skips need a gitignored converter file. the 19 xfailed are the desired-behaviour tests (expected, see section 8).
the e2e browser tests were not run. an earlier clone of the branch (before member 1's mutation-testing commits) showed
299 passed and 1 failed; that failure was member 1's deliberate defect-probe test, which has since been removed from the branch.

checks that the new tests can really fail:
- feeding the EP/BVA test the *modified* spec data makes exactly three cases fail (values 1, 51, 60). so the tests are sensitive.
- in a throw-away copy the defects D1 to D9 were fixed; all 19 desired-behaviour tests then flipped from xfail to a strict failure. so they are not vacuous.
- regenerating the generated json files gives byte-identical output (the up-to-date test relies on this).

## 7. two-constraint demonstration (minimum 1 -> 2, new maximum 50)

the application was **not** changed. the demonstration works on the specification and the generator:
`TransferQuantity` is one shared schema, so editing it changes both quantity fields.

| what | before | after |
|---|---|---|
| lower boundary values | 0, 1, 2 | 1, 2, 3 |
| upper boundary values | none (only stock-dependent) | 49, 50, 51 |
| typical valid value | 5 | 26 |
| far below range | -4 | -3 |
| far above range (new) | none | 60 |
| value 1 | **valid** | **invalid** |
| generated cases | 77 | 85 |

summary from the comparison tool: 8 new partitions, 12 re-valued partitions, 65 unchanged, 0 removed, 2 verdict flips (value 1 on each quantity field).
full tables: `generated/comparison.md`.

**clear distinction (part B of `test_m2_constraint_change.py`):** the modified spec values were also sent to the real api.
it still follows the original rule: 1 is accepted (200), 51 is accepted (200) when stock allows.
these tests assert that gap on purpose. nothing in the application enforces the new limits.
if the team implements them, those tests must be rewritten.

## 8. defects found (none fixed)

| id | summary |
|---|---|
| D1 | manager can dispatch when no transfer exists |
| D2 | manager can dispatch a transfer that was never submitted |
| D3 | dispatched quantity may differ from the requested quantity |
| D4 | cancel flag: json `true`, `"TRUE"` and any other value silently dispatch instead of cancelling |
| D5 | dispatch to users outside `shop_users` (manager account, no-group account) |
| D6 | same transfer can be dispatched twice while stock lasts |
| D7 | cancelling a missing transfer returns the generic "unexpected error" message |
| D8 | inactive (soft-deleted) items can be requested and dispatched |
| D9 | maintenance toggle returns http 500 for non-boolean values like `"abc"` |
| D10 | no stock reservation: two shops can both request 8 of 10 units |
| D11 | lenient parsing accepts `"+5"`, `" 5 "`, `"1_0"` |
| D12 | open question: shop user can cancel an already ordered transfer |
| D13 | no database uniqueness on transfer rows; one row per (user, item) relies on the view only |

D1 to D5 were in the brief; D6 to D13 were found while testing. details, current vs desired behaviour: `docs/DEFECT_REGISTER.md`.
D1, D2, D3, D5 and D6 are the ones most worth explaining: they let stock move without a valid transfer.

## 9. known limitations (be honest about these in the viva)

- the generator reads **json request bodies** only. query parameters (search, page) are documented in the spec but not generated.
- supported field types are integer, string, boolean. other types raise a clear error rather than being guessed.
- the stock-dependent boundary is symbolic: the generator cannot know the stock, the test supplies it.
- tests use `force_authenticate`, so real session login and csrf are not exercised.
- there is no concurrency test (sqlite test database, single thread); D13 is shown by creating duplicate rows directly.
- the 500 response of D9 is observed with `raise_request_exception=False`, and the test clears the broken test transaction with `transaction.set_rollback(False)` to read the database afterwards.
- email sending on submit is not re-tested (existing tests already cover it).
- run on python 3.12 here; the project asks for 3.13, which was not available.

## 10. things to coordinate with Member 1 (nothing was changed for these)

1. **pyyaml**: the generator needs it to read the yaml specs. add it with `py -m pipenv install --dev pyyaml`; that edits `Pipfile` and `Pipfile.lock`, which are shared, so it was left to you.
   member 1's ci workflow (`.github/workflows/quality-gate.yml`) installs a fixed package list **without** pyyaml and only runs `tests/team`, so member 2's tests do not run in ci today and cannot break it.
   if the team later adds `tests/member2` to ci, add `pyyaml` to the `pip install` line.
2. **overlap**: `tests/team/test_transfer_rules.py` (rules R1 to R4, member 1's numbering) covers similar ground. member 2 adds the actor x maintenance matrix, the no-group user, generated EP/BVA, state transitions and the defect set. defect ids D1 to D13 are member 2's numbering.
3. **D4**: member 1 removed `test_candidate_defect_json_boolean_cancel_is_treated_as_cancel` in the latest branch commits. the defect is still real, and member 2's D4 characterization and desired tests are now the only place it is recorded. tell member 1 so it is not assumed fixed.
4. **D6**: member 1's `test_R3_dispatch_twice_second_rejected_no_duplicate` passes only because stock is exactly used up (4 of 4). with spare stock the second dispatch succeeds, which is D6. the test name suggests duplicate prevention that the code does not have.
5. **mutation testing**: `pyproject.toml` limits mutmut to `tests/team` and `stock_manager/views.py`, so member 2's files are not part of the mutation score.
6. `pytest.ini`, models, views, serializers, migrations, `Pipfile` and existing tests are untouched. no custom pytest markers were added.

## 11. likely viva questions

**why did you not fix the defects?** the brief and team rules forbid changing shared logic without approval. fixing them would also change other members' results. each defect has a characterization test (today) and an xfail test (desired) so the team can fix them safely.

**how do you know the spec is accurate?** every constraint was read from `views.py` and then confirmed by calling the api, for example quantity strings like `"5"` work, `5.0` does not, and `cancel=true` (boolean) dispatches. a spec test also checks sku/description limits against the django model.

**what is the difference between EP and BVA?** EP picks one value from each group the program treats alike. BVA adds the values on the edges between groups, where off-by-one mistakes (`<` versus `<=`) live.

**why does the generator output "stock+1" instead of a number?** the upper limit depends on live data. the generator describes it relative to stock and the test fills in the real number.

**what is a strict xfail?** a test that is expected to fail. if it unexpectedly passes the suite goes red, which tells the team a defect was fixed and the test should be updated.

**how does a test prove a rejected request did not corrupt data?** it takes a snapshot of items, shop stock, transfers and the maintenance flag before the call and asserts the snapshot is identical afterwards.

**what do the read-back tests add?** they re-read the result through the GET endpoints (`/api/transfer_items/`, `/api/shop_items/`, `/api/items/`), so the test checks what a user would see, not only what the write returned.

**how did you check the tests can fail?** by feeding the modified spec to the EP test (three cases fail) and by fixing defects in a scratch copy (all 19 xfail tests flip).
