"""defect register for the transfer api (found by member 2, none of them fixed here).

status is always 'open': the task says to reproduce and record, not to change app code.
severity is a proposal for the team to confirm.
"""

DEFECTS = [
    dict(id="D1", title="manager can dispatch with no transfer at all", severity="high",
         endpoint="POST /api/complete-transfer/",
         current="200; stock moves warehouse -> shop although no TransferItem row exists",
         desired="reject (nothing was requested or submitted)",
         tests="char: test_d1_*; desired: test_d1_*; state model: T13"),
    dict(id="D2", title="manager can dispatch a transfer that was never submitted", severity="high",
         endpoint="POST /api/complete-transfer/",
         current="200; a pending row (ordered=false) is dispatched and deleted",
         desired="reject until the shop user has submitted (ordered=true)",
         tests="char: test_d2_*; desired: test_d2_*; state model: T12"),
    dict(id="D3", title="dispatched quantity may differ from the requested quantity", severity="medium",
         endpoint="POST /api/complete-transfer/",
         current="200; the manager-supplied quantity is moved, the requested quantity is ignored",
         desired="reject, or dispatch exactly the requested quantity",
         tests="char: test_d3_*; desired: test_d3_*"),
    dict(id="D4", title="cancel flag misread: json true, 'TRUE' and any non-'true' value mean dispatch",
         severity="high", endpoint="POST /api/complete-transfer/",
         current="only the exact string 'true' cancels; everything else dispatches and moves stock",
         desired="invalid flag values are rejected with 400 and nothing changes",
         tests="char: test_d4_*; desired: test_d4_*"),
    dict(id="D5", title="dispatch to users outside the shop_users group", severity="medium",
         endpoint="POST /api/complete-transfer/",
         current="200; stock is credited to a manager or to a user with no group",
         desired="reject (only shop users hold shop stock)",
         tests="char: test_d5_*; desired: test_d5_*"),
    dict(id="D6", title="the same transfer can be dispatched twice", severity="high",
         endpoint="POST /api/complete-transfer/",
         current="200 both times while warehouse stock lasts (follows from D1)",
         desired="second dispatch rejected",
         tests="char: test_d6_*; desired: test_d6_*; state model: T14"),
    dict(id="D7", title="cancelling a non-existent transfer gives the generic error message", severity="low",
         endpoint="POST /api/complete-transfer/",
         current="400 'An unexpected error occurred ...' (TransferItem.DoesNotExist is not caught)",
         desired="a clear 404 / 400 saying there is nothing to cancel",
         tests="char: test_d7_*; desired: test_d7_*; state model: T15, T16"),
    dict(id="D8", title="inactive (soft-deleted) items can be requested and dispatched", severity="medium",
         endpoint="POST /api/transfer/, POST /api/complete-transfer/",
         current="200; Item.objects.get(sku) ignores is_active",
         desired="treat inactive items as not found (404)",
         tests="char: test_d8_*; desired: test_d8_*"),
    dict(id="D9", title="maintenance toggle crashes on non-boolean input", severity="low",
         endpoint="POST /api/set_edit_lock_status/",
         current="unhandled ValidationError -> http 500 for values such as 'abc', null, []",
         desired="400 with a validation message",
         tests="char: test_d9_*, test_edit_lock_invalid_values_are_not_applied; desired: test_d9_*"),
    dict(id="D10", title="no stock reservation: several shops can request more than the stock", severity="low",
         endpoint="POST /api/transfer/",
         current="two shops both get 200 for 8 units of an item with 10 in stock",
         desired="design decision needed (the shortfall only shows up at dispatch time)",
         tests="char only: test_d10_*"),
    dict(id="D11", title="lenient integer parsing", severity="low",
         endpoint="POST /api/transfer/, POST /api/complete-transfer/",
         current="'+5', ' 5 ', '1_0' and '00005' are accepted because the code uses int(str(x))",
         desired="design decision needed (spec documents only plain integers and plain numeric strings)",
         tests="char only: test_d11_*"),
    dict(id="D12", title="open question: shop user can cancel an already ordered transfer", severity="info",
         endpoint="POST /api/complete-transfer/",
         current="200; the owner may cancel after submitting (allowed by rule 4 as written)",
         desired="team to confirm whether ordered transfers should be locked against shop-user cancellation",
         tests="char only: test_d12_*"),
    dict(id="D13", title="no database uniqueness on transfer rows", severity="low",
         endpoint="POST /api/transfer/",
         current="one-row-per-(user, item) is enforced only by get_or_create in the view; two rows created "
                 "elsewhere make every later request for that pair fail with the generic 400",
         desired="a unique constraint on (shop_user, item) would need a migration (coordinate with the team)",
         tests="char only: test_transfer_rows_have_no_database_uniqueness_..."),
]


def render_markdown():
    out = ["# defect register (generated from member2_tools/defects.py)", "",
           "none of these are fixed. each one is reproduced by a characterization test (pins today's behaviour) "
           "and, where a clear business expectation exists, by an xfail 'desired behaviour' test.", "",
           "| id | title | severity | endpoint | current behaviour | desired behaviour | tests |",
           "|---|---|---|---|---|---|---|"]
    for d in DEFECTS:
        out.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            d["id"], d["title"], d["severity"], d["endpoint"], d["current"], d["desired"], d["tests"]))
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    import sys
    text = render_markdown()
    if len(sys.argv) == 3 and sys.argv[1] == "--write":
        with open(sys.argv[2], "w", encoding="utf-8") as fh:
            fh.write(text)
        print("written:", sys.argv[2])
    else:
        print(text)
