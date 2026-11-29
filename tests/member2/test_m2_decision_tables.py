"""runs every row of the four decision tables (member2_tools/decision_tables.py) against the api.

the table rows hold the expected status, message and effect. this file holds the set-up for
each row. a final test checks that every table row has a runner here and the other way round,
so the documented tables and the executed tests cannot drift apart.
"""
import pytest

from member2_tools.decision_tables import TABLES

from stock_manager.models import TransferItem

from .helpers import (
    SKU, URL_COMPLETE, URL_SUBMIT, URL_TRANSFER, detail, dispatch_body, set_lock, shop_qty, snapshot,
    total_units, warehouse_qty,
)


def rows(rule):
    return TABLES[rule]["rows"]


def row_ids(rule):
    return [r["id"] for r in rows(rule)]


def check_message(row, response):
    expected = row["detail"].lower()
    assert expected in detail(response).lower(), "%s: wanted %r in %r" % (row["id"], row["detail"], detail(response))


# ------------------------------------------------------------------ BR1: only shop users request transfers

@pytest.mark.parametrize("row", rows("BR1"), ids=row_ids("BR1"))
def test_br1_only_shop_users_can_request(row, actor_client, shop_user, stocked_item, app_config):
    set_lock(row["when"]["maintenance"] == "on")
    before = snapshot()

    r = actor_client(row["when"]["actor"]).post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": 10}, format="json")

    assert r.status_code == row["status"], detail(r)
    check_message(row, r)
    if row["status"] == 200:
        t = TransferItem.objects.get(shop_user=shop_user, item=stocked_item)
        assert (t.quantity, t.ordered) == (10, False)
        assert warehouse_qty() == 10  # requesting does not reduce stock
    else:
        assert snapshot() == before


# ------------------------------------------------------------------ BR2: quantity positive and within stock

# row id -> (sku to send, stock of SKU-1, quantity to send, does the sku exist)
BR2_RUNNERS = {
    "BR2-01": (SKU, 10, "abc"),
    "BR2-02": (SKU, 10, 0),
    "BR2-03": (SKU, 10, 10),
    "BR2-04": (SKU, 10, 11),
    "BR2-05": ("NO-SUCH-SKU", 10, "abc"),
    "BR2-06": ("NO-SUCH-SKU", 10, -3),
    "BR2-07": ("NO-SUCH-SKU", 10, 1),
    "BR2-08": ("NO-SUCH-SKU", 10, 999),
    "BR2-09": (SKU, 0, 1),
}


@pytest.mark.parametrize("row", rows("BR2"), ids=row_ids("BR2"))
def test_br2_quantity_rule(row, shop_client, shop_user, make_item, app_config):
    sku, stock, qty = BR2_RUNNERS[row["id"]]
    make_item(sku=SKU, quantity=stock)
    before = snapshot()

    r = shop_client.post(URL_TRANSFER, {"sku": sku, "transfer_quantity": qty}, format="json")

    assert r.status_code == row["status"], detail(r)
    check_message(row, r)
    if row["status"] == 200:
        assert TransferItem.objects.get(shop_user=shop_user).quantity == qty
        assert warehouse_qty() == stock
    else:
        assert snapshot() == before


# ------------------------------------------------------------------ BR3: ordered transfers cannot be amended

# row id -> (starting state, action, argument, expected (quantity, ordered) of the row afterwards or None)
BR3_RUNNERS = {
    "BR3-01": ("none", "request", 4, (4, False)),
    "BR3-02": ("pending", "request", 7, (7, False)),
    "BR3-03": ("ordered", "request", 7, (4, True)),
    "BR3-04": ("ordered", "request", 4, (4, True)),
    "BR3-05": ("none", "submit", None, None),
    "BR3-06": ("pending", "submit", None, (4, True)),
    "BR3-07": ("ordered", "submit", None, (4, True)),
}


@pytest.mark.parametrize("row", rows("BR3"), ids=row_ids("BR3"))
def test_br3_amend_rule(row, shop_client, shop_user, stocked_item, app_config):
    start, action, arg, final = BR3_RUNNERS[row["id"]]
    if start in ("pending", "ordered"):  # reach the starting state through the api itself
        assert shop_client.post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": 4}, format="json").status_code == 200
    if start == "ordered":
        assert shop_client.post(URL_SUBMIT, {}, format="json").status_code == 200
    before = snapshot()

    if action == "request":
        r = shop_client.post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": arg}, format="json")
    else:
        r = shop_client.post(URL_SUBMIT, {}, format="json")

    assert r.status_code == row["status"], detail(r)
    check_message(row, r)
    rows_now = list(TransferItem.objects.filter(shop_user=shop_user).values_list("quantity", "ordered"))
    assert rows_now == ([final] if final else [])  # never more than one row
    if row["status"] != 200:
        assert snapshot() == before
    assert warehouse_qty() == 10


# ------------------------------------------------------------------ BR4: who can dispatch / cancel

@pytest.mark.parametrize("row", rows("BR4"), ids=row_ids("BR4"))
def test_br4_dispatch_and_cancel_permissions(row, actor_client, shop_user, stocked_item, app_config):
    when = row["when"]
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    set_lock(when["maintenance"] == "on")
    before = snapshot()

    cancel = "true" if when["action"] == "cancel" else "false"
    r = actor_client(when["actor"]).post(URL_COMPLETE, dispatch_body(4, "shop1", cancel=cancel), format="json")

    assert r.status_code == row["status"], detail(r)
    check_message(row, r)
    if row["status"] == 200 and when["action"] == "dispatch":
        assert (warehouse_qty(), shop_qty(shop_user), TransferItem.objects.count()) == (6, 4, 0)
        assert total_units() == 10
    elif row["status"] == 200:
        assert (warehouse_qty(), shop_qty(shop_user), TransferItem.objects.count()) == (10, 0, 0)
    else:
        assert snapshot() == before


# ------------------------------------------------------------------ table and runner stay in step

def test_every_table_row_has_a_runner():
    assert set(BR2_RUNNERS) == set(row_ids("BR2"))
    assert set(BR3_RUNNERS) == set(row_ids("BR3"))
    all_ids = [i for rule in TABLES for i in row_ids(rule)]
    assert len(all_ids) == len(set(all_ids))
