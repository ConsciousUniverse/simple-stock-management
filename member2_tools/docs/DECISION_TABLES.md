# decision tables (generated from member2_tools/decision_tables.py)

every row below is executed against the real api by tests/member2/test_m2_decision_tables.py.

## BR1 - only shop users can request transfers

| row | actor | maintenance | http status | response contains | effect on data |
|---|---|---|---|---|---|
| BR1-01 | anonymous | off | 403 | credentials | no transfer row |
| BR1-02 | shop_user | off | 200 | Transfer successful | one pending row for the shop user |
| BR1-03 | manager | off | 403 | Permission denied | no transfer row |
| BR1-04 | no_group_user | off | 403 | Permission denied | no transfer row |
| BR1-05 | anonymous | on | 403 | credentials | no transfer row |
| BR1-06 | shop_user | on | 403 | warehouse is being maintained | no transfer row |
| BR1-07 | manager | on | 403 | warehouse is being maintained | no transfer row (maintenance is checked before the role) |
| BR1-08 | no_group_user | on | 403 | warehouse is being maintained | no transfer row |

## BR2 - transfer quantity must be positive and cannot exceed available warehouse stock

| row | sku | quantity | http status | response contains | effect on data |
|---|---|---|---|---|---|
| BR2-01 | exists | not an integer ('abc') | 400 | must be an integer | no transfer row |
| BR2-02 | exists | zero or negative (0) | 400 | greater than zero | no transfer row |
| BR2-03 | exists | 1 .. stock (10) | 200 | Transfer successful | pending row, quantity 10, warehouse stock unchanged |
| BR2-04 | exists | above stock (11) | 400 | Not enough stock | no transfer row |
| BR2-05 | unknown | not an integer ('abc') | 400 | must be an integer | no transfer row (quantity is checked before the sku) |
| BR2-06 | unknown | zero or negative (-3) | 400 | greater than zero | no transfer row |
| BR2-07 | unknown | 1 .. stock (1) | 404 | Item not found | no transfer row |
| BR2-08 | unknown | above stock (999) | 404 | Item not found | no transfer row (sku is checked before stock) |
| BR2-09 | exists, stock 0 | 1 | 400 | Not enough stock | no transfer row |

## BR3 - ordered transfers cannot be amended

| row | state | action | http status | response contains | effect on data |
|---|---|---|---|---|---|
| BR3-01 | none | request 4 | 200 | Transfer successful | one pending row, quantity 4 |
| BR3-02 | pending (4) | request 7 (amend) | 200 | Transfer successful | still one row, quantity 7, still pending |
| BR3-03 | ordered (4) | request 7 (amend) | 400 | already been ordered | row unchanged: quantity 4, ordered |
| BR3-04 | ordered (4) | request 4 (same quantity) | 400 | already been ordered | row unchanged |
| BR3-05 | none | submit | 400 | no outstanding items | no rows |
| BR3-06 | pending (4) | submit | 200 | successfully submitted | row becomes ordered, quantity 4 |
| BR3-07 | ordered (4) | submit again | 400 | no outstanding items | row unchanged, still ordered |

## BR4 - only managers can dispatch; shop users can cancel only their own transfers

| row | actor | action | maintenance | http status | response contains | effect on data |
|---|---|---|---|---|---|---|
| BR4-01 | manager | dispatch | off | 200 | action successful | warehouse 6, shop1 holds 4, transfer row gone |
| BR4-02 | manager | cancel | off | 200 | action successful | warehouse 10, shop1 holds 0, transfer row gone |
| BR4-03 | owner_shop_user | dispatch | off | 403 | not in managers group | nothing changes |
| BR4-04 | owner_shop_user | cancel | off | 200 | action successful | transfer row gone, no stock moved |
| BR4-05 | other_shop_user | dispatch | off | 403 | not in managers group | nothing changes |
| BR4-06 | other_shop_user | cancel | off | 403 | only cancel your own | nothing changes |
| BR4-07 | no_group_user | dispatch | off | 403 | not in managers group | nothing changes |
| BR4-08 | no_group_user | cancel | off | 403 | only cancel your own | nothing changes |
| BR4-09 | anonymous | dispatch | off | 403 | credentials | nothing changes |
| BR4-10 | anonymous | cancel | off | 403 | credentials | nothing changes |
| BR4-11 | manager | dispatch | on | 200 | action successful | managers may still dispatch during maintenance |
| BR4-12 | owner_shop_user | cancel | on | 400 | warehouse is being maintained | nothing changes (shop users are blocked during maintenance) |
