"""state model of a transfer, as the business sees it.

states
  NONE        no transfer row exists yet (start state)
  PENDING     row exists, ordered = false (shop user may still amend)
  ORDERED     row exists, ordered = true  (waiting for the manager)
  DISPATCHED  row deleted and stock moved warehouse -> shop
  CANCELLED   row deleted and no stock moved

the database only stores PENDING and ORDERED (as one row). DISPATCHED and CANCELLED are
end states that the tests recognise from "row gone" plus the stock numbers.

each transition row records TWO verdicts:
  design  what the business rules say should happen
  actual  what the api really does today (measured by running it)
when they differ, the row points at a defect id from defects.py. tests that follow the
agreed design live in test_m2_defects_desired.py; tests that pin today's behaviour live in
test_m2_defects_characterization.py. only rows where design == actual are tested in
test_m2_state_transitions.py.
"""

STATES = ("NONE", "PENDING", "ORDERED", "DISPATCHED", "CANCELLED")

ALLOWED = "allowed"
REJECTED = "rejected"

# events: request / submit are shop user actions, dispatch / cancel_* complete the transfer
TRANSITIONS = [
    # id, from, event, actor, design verdict, to-state if allowed, actual verdict, actual http status, defect, note
    dict(id="T01", frm="NONE", event="request", actor="shop_user", design=ALLOWED, to="PENDING",
         actual=ALLOWED, status=200, defect=None, note="first request creates the pending row"),
    dict(id="T02", frm="PENDING", event="request", actor="shop_user", design=ALLOWED, to="PENDING",
         actual=ALLOWED, status=200, defect=None, note="amend while pending replaces the quantity"),
    dict(id="T03", frm="PENDING", event="submit", actor="shop_user", design=ALLOWED, to="ORDERED",
         actual=ALLOWED, status=200, defect=None, note="submit marks the row ordered"),
    dict(id="T04", frm="ORDERED", event="request", actor="shop_user", design=REJECTED, to=None,
         actual=REJECTED, status=400, defect=None, note="ordered rows cannot be amended (rule 3)"),
    dict(id="T05", frm="ORDERED", event="submit", actor="shop_user", design=REJECTED, to=None,
         actual=REJECTED, status=400, defect=None, note="nothing pending left to submit"),
    dict(id="T06", frm="NONE", event="submit", actor="shop_user", design=REJECTED, to=None,
         actual=REJECTED, status=400, defect=None, note="nothing to submit"),
    dict(id="T07", frm="ORDERED", event="dispatch", actor="manager", design=ALLOWED, to="DISPATCHED",
         actual=ALLOWED, status=200, defect=None, note="stock moves warehouse -> shop"),
    dict(id="T08", frm="ORDERED", event="cancel", actor="manager", design=ALLOWED, to="CANCELLED",
         actual=ALLOWED, status=200, defect=None, note="no stock moves"),
    dict(id="T09", frm="ORDERED", event="cancel", actor="shop_user", design=ALLOWED, to="CANCELLED",
         actual=ALLOWED, status=200, defect="D12",
         note="own transfer, so rule 4 allows it; the readme wording about 'no further changes' is ambiguous (open question)"),
    dict(id="T10", frm="PENDING", event="cancel", actor="shop_user", design=ALLOWED, to="CANCELLED",
         actual=ALLOWED, status=200, defect=None, note="shop user withdraws own pending request"),
    dict(id="T11", frm="PENDING", event="cancel", actor="manager", design=ALLOWED, to="CANCELLED",
         actual=ALLOWED, status=200, defect=None, note="manager may cancel any transfer"),
    dict(id="T12", frm="PENDING", event="dispatch", actor="manager", design=REJECTED, to=None,
         actual=ALLOWED, status=200, defect="D2", note="an unsubmitted request should not be dispatchable"),
    dict(id="T13", frm="NONE", event="dispatch", actor="manager", design=REJECTED, to=None,
         actual=ALLOWED, status=200, defect="D1", note="no transfer exists at all, yet stock moves"),
    dict(id="T14", frm="DISPATCHED", event="dispatch", actor="manager", design=REJECTED, to=None,
         actual=ALLOWED, status=200, defect="D6", note="a finished transfer can be dispatched again while stock lasts"),
    dict(id="T15", frm="DISPATCHED", event="cancel", actor="manager", design=REJECTED, to=None,
         actual=REJECTED, status=400, defect="D7", note="rejected, but with the generic 'unexpected error' message"),
    dict(id="T16", frm="CANCELLED", event="cancel", actor="manager", design=REJECTED, to=None,
         actual=REJECTED, status=400, defect="D7", note="rejected, but with the generic 'unexpected error' message"),
    dict(id="T17", frm="CANCELLED", event="dispatch", actor="manager", design=REJECTED, to=None,
         actual=ALLOWED, status=200, defect="D1", note="cancelled transfer can still be dispatched"),
    dict(id="T18", frm="DISPATCHED", event="request", actor="shop_user", design=ALLOWED, to="PENDING",
         actual=ALLOWED, status=200, defect=None, note="a finished transfer does not block a new request"),
    dict(id="T19", frm="CANCELLED", event="request", actor="shop_user", design=ALLOWED, to="PENDING",
         actual=ALLOWED, status=200, defect=None, note="a cancelled transfer does not block a new request"),
    dict(id="T20", frm="DISPATCHED", event="submit", actor="shop_user", design=REJECTED, to=None,
         actual=REJECTED, status=400, defect=None, note="nothing pending to submit"),
]


def agreeing():
    """rows where design and actual match: safe to assert as normal tests."""
    return [t for t in TRANSITIONS if t["design"] == t["actual"]]


def deviating():
    """rows where the api does not follow the design: these are defects."""
    return [t for t in TRANSITIONS if t["design"] != t["actual"]]


def render_markdown():
    out = ["# transfer state transitions (generated from member2_tools/state_model.py)", "",
           "| id | from | event | actor | design says | api does | http | defect | note |",
           "|---|---|---|---|---|---|---|---|---|"]
    for t in TRANSITIONS:
        out.append("| %s | %s | %s | %s | %s | %s | %d | %s | %s |" % (
            t["id"], t["frm"], t["event"], t["actor"], t["design"], t["actual"], t["status"],
            t["defect"] or "-", t["note"]))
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
