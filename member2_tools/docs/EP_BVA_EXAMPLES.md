# generated ep / bva examples (original spec)

taken from member2_tools/generated/cases_original.json. regenerate with `python -m member2_tools.generator demo`.

## POST /api/transfer/ - transfer_quantity (integer, minimum 1, dynamic maximum = warehouse stock)

| code | technique | value | verdict | expected http | why |
|---|---|---|---|---|---|
| bva.lower.below | BVA | 0 | invalid | 400 | one under the minimum 1; the biggest value that must be rejected |
| bva.lower.at | BVA | 1 | valid | 200 | exactly the minimum 1; the smallest value that must be accepted |
| bva.lower.above | BVA | 2 | valid | 200 | one over the minimum 1; still accepted |
| bva.dynamic.below | BVA | stock-1 | valid | 200 | value is one under the current warehouse stock (resolved by the test at run time) |
| bva.dynamic.at | BVA | stock+0 | valid | 200 | value is exactly equal to the current warehouse stock (resolved by the test at run time) |
| bva.dynamic.above | BVA | stock+1 | invalid | 400 | value is one over the current warehouse stock (resolved by the test at run time) |
| ep.valid.nominal | EP | 5 | valid | 200 | a typical in-range integer (5), away from every boundary |
| ep.valid.numeric_string | EP | "5" | valid | 200 | the code reads quantities with int(str(x)), so the text '5' is accepted like a number |
| ep.invalid.below_range | EP | -4 | invalid | 400 | a number well under the minimum 1 |
| ep.invalid.type.string | EP | "abc" | invalid | 400 | a text value where a whole number is expected, so it must be rejected |
| ep.invalid.type.decimal | EP | 1.5 | invalid | 400 | a decimal number where a whole number is expected, so it must be rejected |
| ep.invalid.type.boolean | EP | true | invalid | 400 | a json boolean where a whole number is expected, so it must be rejected |
| ep.invalid.type.null | EP | null | invalid | 400 | null where a whole number is expected, so it must be rejected |
| ep.invalid.type.array | EP | [] | invalid | 400 | an empty array where a whole number is expected, so it must be rejected |
| ep.invalid.type.object | EP | {} | invalid | 400 | an empty object where a whole number is expected, so it must be rejected |
| ep.omitted | EP | <omitted> | invalid | 400 | the field is required, so leaving it out must be rejected |

## POST /api/complete-transfer/ - cancel (string enum, not enforced by the app)

| code | technique | value | verdict | expected http | why |
|---|---|---|---|---|---|
| ep.valid.enum.true | EP | "true" | valid | 200 | one of the allowed values ['true', 'false'] |
| ep.valid.enum.false | EP | "false" | valid | 200 | one of the allowed values ['true', 'false'] |
| ep.invalid.enum.not_listed | EP | "not-in-enum" | invalid | 400 | text that is not one of ['true', 'false'] |
| ep.invalid.enum.case_variant | EP | "TRUE" | invalid | 400 | 'TRUE' differs from the allowed 'true' only by letter case |
| ep.invalid.enum.empty | EP | "" | invalid | 400 | an empty string is not an enum member |
| ep.invalid.type.decimal | EP | 1.5 | invalid | 400 | a decimal number where a string is expected, so it must be rejected |
| ep.invalid.type.boolean | EP | true | invalid | 400 | a json boolean where a string is expected, so it must be rejected |
| ep.invalid.type.null | EP | null | invalid | 400 | null where a string is expected, so it must be rejected |
| ep.invalid.type.array | EP | [] | invalid | 400 | an empty array where a string is expected, so it must be rejected |
| ep.invalid.type.object | EP | {} | invalid | 400 | an empty object where a string is expected, so it must be rejected |
| ep.omitted | EP | <omitted> | valid | 200 | the field is optional; the server falls back to its default (false) |

## POST /api/set_edit_lock_status/ - edit_lock_status (boolean)

| code | technique | value | verdict | expected http | why |
|---|---|---|---|---|---|
| ep.valid.true | EP | true | valid | 200 | json true |
| ep.valid.false | EP | false | valid | 200 | json false |
| ep.invalid.type.string | EP | "abc" | invalid | 500 | the text 'abc' is not a boolean |
| ep.invalid.type.null | EP | null | invalid | 500 | null is not a boolean |
| ep.invalid.type.array | EP | [] | invalid | 500 | an empty array is not a boolean |
| ep.invalid.type.object | EP | {} | invalid | 500 | an empty object is not a boolean |
| ep.omitted | EP | <omitted> | valid | 200 | the field is optional; the server falls back to its default (False) |

## POST /api/transfer/ - sku (string reference to an existing item)

| code | technique | value | verdict | expected http | why |
|---|---|---|---|---|---|
| ep.valid.existing_reference | EP | "SKU-1" | valid | 200 | 'SKU-1' points at a record that exists |
| ep.invalid.unknown_reference | EP | "no-such-sku" | invalid | 404 | a normal looking string that matches no record |
| ep.invalid.empty | EP | "" | invalid | 404 | an empty string cannot match any record |
| ep.invalid.type.decimal | EP | 1.5 | invalid | 404 | a decimal number where a string is expected, so it must be rejected |
| ep.invalid.type.boolean | EP | true | invalid | 404 | a json boolean where a string is expected, so it must be rejected |
| ep.invalid.type.null | EP | null | invalid | 404 | null where a string is expected, so it must be rejected |
| ep.invalid.type.array | EP | [] | invalid | 404 | an empty array where a string is expected, so it must be rejected |
| ep.invalid.type.object | EP | {} | invalid | 404 | an empty object where a string is expected, so it must be rejected |
| ep.omitted | EP | <omitted> | invalid | 404 | the field is required, so leaving it out must be rejected |
