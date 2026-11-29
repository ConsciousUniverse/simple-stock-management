# transfer state transition model

## the five states

| state | meaning | how the tests recognise it |
|---|---|---|
| NONE | nothing requested yet (start) | no transfer row, nothing in the get endpoints |
| PENDING | shop user asked for stock and may still change the number | row exists, `ordered = false` |
| ORDERED | shop user submitted; waiting for the manager | row exists, `ordered = true` |
| DISPATCHED | manager sent the stock | row gone, warehouse down, shop stock up |
| CANCELLED | request withdrawn | row gone, no stock moved |

## diagram (what the business design says)

```mermaid
stateDiagram-v2
    [*] --> NONE
    NONE --> PENDING: shop user requests
    PENDING --> PENDING: shop user amends
    PENDING --> ORDERED: shop user submits
    PENDING --> CANCELLED: owner or manager cancels
    ORDERED --> DISPATCHED: manager dispatches
    ORDERED --> CANCELLED: owner or manager cancels
    DISPATCHED --> PENDING: new request starts a new cycle
    CANCELLED --> PENDING: new request starts a new cycle
```

## where the api does not follow the diagram (defects)

| transition | design | api today | defect |
|---|---|---|---|
| NONE -> dispatch | rejected | allowed, stock moves | D1 |
| CANCELLED -> dispatch | rejected | allowed, stock moves | D1 |
| PENDING -> dispatch (never submitted) | rejected | allowed | D2 |
| DISPATCHED -> dispatch again | rejected | allowed while stock lasts | D6 |
| DISPATCHED / CANCELLED -> cancel | rejected | rejected, but with the generic "unexpected error" text | D7 |

the full list of 20 transitions (design verdict, real verdict, http status) is in
`STATE_TRANSITIONS_TABLE.md`, generated from `member2_tools/state_model.py`.
sixteen transitions behave as designed and are tested in `test_m2_state_transitions.py`;
the four deviating ones are tested in the two defect test files.

## actual results (run on this repository)

- 16 of 16 agreeing transitions: passed (status code and read-back state both match).
- 4 of 4 deviating transitions: reproduced (the api allowed what the design rejects).
- 3 whole-lifecycle tests (request -> amend -> submit -> dispatch, ... -> cancel, two cycles): passed.
