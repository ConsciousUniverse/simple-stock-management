"""state transition tests (member2_tools/state_model.py), driven through the real api.

each starting state is reached by calling the api (not by writing rows with the orm), the
event is applied, and the result is read back through the GET endpoints.

only transitions where the business design and the api agree are asserted here. the four
transitions where the api breaks the design (T12, T13, T14, T17) are covered in the
defect test files, so passing tests never hide a defect.
"""
import pytest

from member2_tools.state_model import ALLOWED, STATES, TRANSITIONS, agreeing, deviating

from .helpers import Lifecycle, SKU, STOCK, detail, total_units

QTY = 4


@pytest.fixture
def lc(shop_client, manager_client, shop_user, stocked_item, app_config):
    return Lifecycle(shop_client, manager_client, shop_user)


def reach(lc, state):
    """walk the api to the wanted state. returns the (warehouse, shop) stock expected there."""
    steps = {
        "NONE": [],
        "PENDING": [lambda: lc.request(QTY)],
        "ORDERED": [lambda: lc.request(QTY), lc.submit],
        "DISPATCHED": [lambda: lc.request(QTY), lc.submit, lambda: lc.dispatch(QTY)],
        "CANCELLED": [lambda: lc.request(QTY), lc.submit, lambda: lc.cancel("manager")],
    }[state]
    for step in steps:
        assert step().status_code == 200, "could not reach %s" % state
    return (STOCK - QTY, QTY) if state == "DISPATCHED" else (STOCK, 0)


def apply(lc, t):
    qty = 7 if (t["frm"] == "PENDING" and t["event"] == "request") else QTY
    if t["event"] == "request":
        return lc.request(qty), qty
    if t["event"] == "submit":
        return lc.submit(), qty
    if t["event"] == "dispatch":
        return lc.dispatch(QTY), qty
    return lc.cancel("manager" if t["actor"] == "manager" else "shop"), qty


def expect_observation(obs, to_state, qty, warehouse, shop):
    """what the get endpoints must show once the transfer is in to_state"""
    if to_state == "PENDING":
        assert obs["row"] == {"quantity": qty, "ordered": False}
    elif to_state == "ORDERED":
        assert obs["row"] == {"quantity": qty, "ordered": True}
    else:  # DISPATCHED or CANCELLED: no row left, stock numbers tell the two apart
        assert obs["row"] is None
    assert (obs["warehouse"], obs["shop"]) == (warehouse, shop)


AGREEING = agreeing()


@pytest.mark.parametrize("t", AGREEING, ids=["%s-%s-%s-%s" % (t["id"], t["frm"], t["event"], t["actor"]) for t in AGREEING])
def test_transition_matches_design(t, lc, shop_user):
    warehouse, shop = reach(lc, t["frm"])
    before = lc.observe()

    r, qty = apply(lc, t)

    assert r.status_code == t["status"], "%s: %s" % (t["id"], detail(r))
    after = lc.observe()
    if t["design"] == ALLOWED:
        if t["event"] == "dispatch":
            warehouse, shop = warehouse - QTY, shop + QTY
        expect_observation(after, t["to"], qty, warehouse, shop)
    else:
        assert after == before  # a rejected event changes nothing visible
    assert total_units() == STOCK


def test_every_state_is_covered_by_the_model():
    used = {t["frm"] for t in TRANSITIONS} | {t["to"] for t in TRANSITIONS if t["to"]}
    assert used == set(STATES)


def test_the_four_deviating_transitions_are_the_ones_handled_as_defects():
    assert sorted(t["id"] for t in deviating()) == ["T12", "T13", "T14", "T17"]
    assert all(t["defect"] for t in deviating())


# ------------------------------------------------------------------ whole lifecycles

def test_lifecycle_request_amend_submit_dispatch(lc, shop_user, shop_client, manager_client):
    assert lc.observe() == {"row": None, "warehouse": 10, "shop": 0}
    assert lc.request(3).status_code == 200
    assert lc.observe()["row"] == {"quantity": 3, "ordered": False}
    assert manager_client.get("/api/transfer_items/").json()["results"] == []  # managers only see ordered rows
    assert lc.request(7).status_code == 200  # amend
    assert lc.observe()["row"] == {"quantity": 7, "ordered": False}
    assert lc.submit().status_code == 200
    assert lc.observe()["row"] == {"quantity": 7, "ordered": True}
    seen = manager_client.get("/api/transfer_items/").json()["results"]
    assert [(r["shop_user"]["username"], r["item"]["sku"], r["quantity"]) for r in seen] == [("shop1", SKU, 7)]
    assert lc.request(2).status_code == 400  # ordered: no more amending
    assert lc.dispatch(7).status_code == 200
    assert lc.observe() == {"row": None, "warehouse": 3, "shop": 7}
    assert manager_client.get("/api/transfer_items/").json()["results"] == []
    assert total_units() == 10


def test_lifecycle_request_submit_cancel_by_manager(lc):
    assert lc.request(5).status_code == 200
    assert lc.submit().status_code == 200
    assert lc.cancel("manager").status_code == 200
    assert lc.observe() == {"row": None, "warehouse": 10, "shop": 0}
    assert lc.request(2).status_code == 200  # a cancelled transfer does not block a fresh request
    assert lc.observe()["row"] == {"quantity": 2, "ordered": False}


def test_second_cycle_adds_to_existing_shop_stock(lc):
    for qty in (3, 4):
        assert lc.request(qty).status_code == 200
        assert lc.submit().status_code == 200
        assert lc.dispatch(qty).status_code == 200
    assert lc.observe() == {"row": None, "warehouse": 3, "shop": 7}
    assert total_units() == 10
