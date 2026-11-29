# transfer state transitions (generated from member2_tools/state_model.py)

| id | from | event | actor | design says | api does | http | defect | note |
|---|---|---|---|---|---|---|---|---|
| T01 | NONE | request | shop_user | allowed | allowed | 200 | - | first request creates the pending row |
| T02 | PENDING | request | shop_user | allowed | allowed | 200 | - | amend while pending replaces the quantity |
| T03 | PENDING | submit | shop_user | allowed | allowed | 200 | - | submit marks the row ordered |
| T04 | ORDERED | request | shop_user | rejected | rejected | 400 | - | ordered rows cannot be amended (rule 3) |
| T05 | ORDERED | submit | shop_user | rejected | rejected | 400 | - | nothing pending left to submit |
| T06 | NONE | submit | shop_user | rejected | rejected | 400 | - | nothing to submit |
| T07 | ORDERED | dispatch | manager | allowed | allowed | 200 | - | stock moves warehouse -> shop |
| T08 | ORDERED | cancel | manager | allowed | allowed | 200 | - | no stock moves |
| T09 | ORDERED | cancel | shop_user | allowed | allowed | 200 | D12 | own transfer, so rule 4 allows it; the readme wording about 'no further changes' is ambiguous (open question) |
| T10 | PENDING | cancel | shop_user | allowed | allowed | 200 | - | shop user withdraws own pending request |
| T11 | PENDING | cancel | manager | allowed | allowed | 200 | - | manager may cancel any transfer |
| T12 | PENDING | dispatch | manager | rejected | allowed | 200 | D2 | an unsubmitted request should not be dispatchable |
| T13 | NONE | dispatch | manager | rejected | allowed | 200 | D1 | no transfer exists at all, yet stock moves |
| T14 | DISPATCHED | dispatch | manager | rejected | allowed | 200 | D6 | a finished transfer can be dispatched again while stock lasts |
| T15 | DISPATCHED | cancel | manager | rejected | rejected | 400 | D7 | rejected, but with the generic 'unexpected error' message |
| T16 | CANCELLED | cancel | manager | rejected | rejected | 400 | D7 | rejected, but with the generic 'unexpected error' message |
| T17 | CANCELLED | dispatch | manager | rejected | allowed | 200 | D1 | cancelled transfer can still be dispatched |
| T18 | DISPATCHED | request | shop_user | allowed | allowed | 200 | - | a finished transfer does not block a new request |
| T19 | CANCELLED | request | shop_user | allowed | allowed | 200 | - | a cancelled transfer does not block a new request |
| T20 | DISPATCHED | submit | shop_user | rejected | rejected | 400 | - | nothing pending to submit |
