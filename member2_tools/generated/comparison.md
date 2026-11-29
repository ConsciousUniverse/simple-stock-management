# constraint change comparison (original -> modified)

generated cases: 77 before, 85 after. partitions added 8, removed 0, value changed 12, unchanged 65. verdict flips 2.

## 1. constraints that changed

| operation | field | keyword | before | after |
|---|---|---|---|---|
| POST /api/complete-transfer/ | quantity | maximum | (absent) | 50 |
| POST /api/complete-transfer/ | quantity | minimum | 1 | 2 |
| POST /api/transfer/ | transfer_quantity | maximum | (absent) | 50 |
| POST /api/transfer/ | transfer_quantity | minimum | 1 | 2 |

## 2. partitions that changed value

| field | partition (before -> after) | value before | value after | verdict before | verdict after |
|---|---|---|---|---|---|
| transfer_quantity | below minimum (1) -> below minimum (2) | 0 | 1 | invalid | invalid |
| transfer_quantity | at minimum (1) -> at minimum (2) | 1 | 2 | valid | valid |
| transfer_quantity | just above minimum (1) -> just above minimum (2) | 2 | 3 | valid | valid |
| transfer_quantity | valid whole number -> valid whole number | 5 | 26 | valid | valid |
| transfer_quantity | numeric string -> numeric string | '5' | '26' | valid | valid |
| transfer_quantity | far below range -> far below range | -4 | -3 | invalid | invalid |
| quantity | below minimum (1) -> below minimum (2) | 0 | 1 | invalid | invalid |
| quantity | at minimum (1) -> at minimum (2) | 1 | 2 | valid | valid |
| quantity | just above minimum (1) -> just above minimum (2) | 2 | 3 | valid | valid |
| quantity | valid whole number -> valid whole number | 5 | 26 | valid | valid |
| quantity | numeric string -> numeric string | '5' | '26' | valid | valid |
| quantity | far below range -> far below range | -4 | -3 | invalid | invalid |

## 3. partitions that are new

| field | partition | value | verdict | technique |
|---|---|---|---|---|
| transfer_quantity | just below maximum (50) | 49 | valid | BVA |
| transfer_quantity | at maximum (50) | 50 | valid | BVA |
| transfer_quantity | above maximum (50) | 51 | invalid | BVA |
| transfer_quantity | far above range | 60 | invalid | EP |
| quantity | just below maximum (50) | 49 | valid | BVA |
| quantity | at maximum (50) | 50 | valid | BVA |
| quantity | above maximum (50) | 51 | invalid | BVA |
| quantity | far above range | 60 | invalid | EP |

## 4. partitions that disappeared

none: this change only tightened limits, so no partition went away.

## 5. values whose verdict flipped

| field | value | before | after | reason |
|---|---|---|---|---|
| quantity | 1 | valid | invalid | was at minimum (1) under the old rule, now below minimum (2) |
| transfer_quantity | 1 | valid | invalid | was at minimum (1) under the old rule, now below minimum (2) |
