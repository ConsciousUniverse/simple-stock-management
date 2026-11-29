"""duplicate prevention, database read-back and stock consistency.

read-back means: after every write, the numbers are read again through the GET endpoints
(and compared with the database), not just trusted from the write response.
"""
import random

import pytest
from django.db import IntegrityError, transaction

from stock_manager.models import Item, ShopItem, TransferItem

from .helpers import (
    Lifecycle, SKU, URL_COMPLETE, URL_GET_LOCK, URL_SET_LOCK, URL_SUBMIT, URL_TRANSFER, URL_TRANSFER_ITEMS,
    URL_SHOP_ITEMS, detail, dispatch_body, read_shop_qty, read_transfer_row, read_warehouse_qty, set_lock,
    snapshot, total_units, warehouse_qty,
)


@pytest.fixture
def lc(shop_client, manager_client, shop_user, stocked_item, app_config):
    return Lifecycle(shop_client, manager_client, shop_user)


# ------------------------------------------------------------------ duplicate prevention

def test_repeating_the_same_request_keeps_a_single_row(lc):
    for _ in range(5):
        assert lc.request(4).status_code == 200
    assert TransferItem.objects.count() == 1
    assert lc.observe()["row"] == {"quantity": 4, "ordered": False}


def test_repeated_amends_keep_one_row_and_the_last_value_wins(lc):
    for qty in (2, 9, 5):
        assert lc.request(qty).status_code == 200
    assert TransferItem.objects.count() == 1
    assert read_transfer_row(lc.shop)["quantity"] == 5


def test_two_shop_users_get_separate_rows_for_the_same_item(lc, other_shop_client, other_shop_user):
    assert lc.request(3).status_code == 200
    assert other_shop_client.post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": 6}, format="json").status_code == 200
    assert TransferItem.objects.count() == 2
    # each shop user sees only their own row through the api
    assert read_transfer_row(lc.shop)["quantity"] == 3
    assert read_transfer_row(other_shop_client)["quantity"] == 6


def test_double_submit_second_call_is_rejected_and_changes_nothing(lc):
    lc.request(4)
    assert lc.submit().status_code == 200
    before = snapshot()
    r = lc.submit()
    assert r.status_code == 400 and "no outstanding" in detail(r).lower()
    assert snapshot() == before


def test_double_cancel_second_call_is_rejected_and_changes_nothing(lc):
    lc.request(4)
    lc.submit()
    assert lc.cancel("manager").status_code == 200
    before = snapshot()
    assert lc.cancel("manager").status_code == 400
    assert snapshot() == before


def test_repeated_dispatch_cycles_never_create_a_second_shop_stock_row(lc, shop_user):
    for qty in (2, 3, 1):
        lc.request(qty)
        lc.submit()
        assert lc.dispatch(qty).status_code == 200
    assert ShopItem.objects.filter(shop_user=shop_user, item_id=SKU).count() == 1
    assert read_shop_qty(lc.shop) == 6  # one row, quantities added up
    assert warehouse_qty() == 4


def test_database_refuses_a_second_shop_stock_row_for_the_same_user_and_item(shop_user, stocked_item):
    ShopItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        ShopItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=2)


def test_transfer_rows_have_no_database_uniqueness_so_the_app_logic_is_the_only_guard(lc, shop_user, stocked_item):
    """observation (defect D13): two rows for one (user, item) can exist if created outside the view.
    the view then refuses to touch them (generic 400) and the api read-back exposes the duplicate."""
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=1)
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=2)  # the orm accepts it
    before = snapshot()
    r = lc.request(3)
    assert r.status_code == 400 and "unexpected" in detail(r).lower()
    assert snapshot() == before
    rows = lc.shop.get(URL_TRANSFER_ITEMS).json()["results"]
    assert len(rows) == 2  # the duplicate is visible through the api


# ------------------------------------------------------------------ read-back through the GET endpoints

def test_readback_after_every_step_matches_the_database(lc, shop_user, manager_client):
    lc.request(4)
    row = read_transfer_row(lc.shop)
    db = TransferItem.objects.get(shop_user=shop_user)
    assert (row["quantity"], row["ordered"], row["item"]["sku"], row["shop_user"]["username"]) == (db.quantity, db.ordered, SKU, "shop1")
    assert row["item"]["quantity"] == 10  # nested item shows warehouse stock, untouched by a request

    lc.submit()
    assert TransferItem.objects.get().ordered is True
    assert read_transfer_row(manager_client)["ordered"] is True

    lc.dispatch(4)
    assert read_warehouse_qty(manager_client) == warehouse_qty() == 6
    assert read_shop_qty(lc.shop) == ShopItem.objects.get(shop_user=shop_user).quantity == 4
    shop_row = lc.shop.get(URL_SHOP_ITEMS).json()["results"][0]
    assert shop_row["item"]["quantity"] == 6 and shop_row["item_sku"] == SKU  # nested warehouse stock moved too
    assert read_transfer_row(manager_client) is None and read_transfer_row(lc.shop) is None


def test_a_shop_user_only_sees_their_own_rows(lc, other_shop_client, shop_user, other_shop_user):
    lc.request(3)
    lc.submit()
    lc.dispatch(3)
    assert read_shop_qty(lc.shop) == 3
    assert read_shop_qty(other_shop_client) == 0  # shop2 cannot see shop1's stock
    other_shop_client.post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": 2}, format="json")
    assert read_transfer_row(lc.shop) is None and read_transfer_row(other_shop_client)["quantity"] == 2


def test_maintenance_flag_readback(manager_client, shop_client, app_config):
    assert shop_client.get(URL_GET_LOCK).json() == {"edit_lock": False}
    assert manager_client.post(URL_SET_LOCK, {"edit_lock_status": True}, format="json").status_code == 200
    assert shop_client.get(URL_GET_LOCK).json() == {"edit_lock": True}
    assert shop_client.post(URL_SET_LOCK, {"edit_lock_status": False}, format="json").status_code == 403
    assert shop_client.get(URL_GET_LOCK).json() == {"edit_lock": True}  # the rejected call changed nothing


def test_maintenance_mode_blocks_shop_actions_but_not_manager_dispatch(lc, manager_client, shop_user):
    lc.request(4)
    lc.submit()
    set_lock(True)
    before = snapshot()
    assert lc.request(2).status_code == 403
    assert lc.submit().status_code == 403
    assert lc.cancel("shop").status_code == 400  # blocked, but as a 400 not a 403
    assert snapshot() == before
    assert lc.dispatch(4).status_code == 200  # managers can still complete work
    assert total_units() == 10


# ------------------------------------------------------------------ rejected operations must not corrupt data

def _baseline(make_item, shop_user, other_shop_user):
    a, b = Item.objects.get(sku=SKU), make_item(sku="OTHER", quantity=5)
    TransferItem.objects.create(shop_user=shop_user, item=a, quantity=3, ordered=False)
    TransferItem.objects.create(shop_user=other_shop_user, item=b, quantity=2, ordered=True)
    ShopItem.objects.create(shop_user=shop_user, item=b, quantity=1)


def test_a_battery_of_rejected_operations_leaves_every_record_untouched(
    stocked_item, make_item, shop_user, other_shop_user, plain_user, shop_client, other_shop_client,
    manager_client, plain_client, api_client, app_config,
):
    _baseline(make_item, shop_user, other_shop_user)
    base = snapshot()
    req = lambda client, body: client.post(URL_TRANSFER, body, format="json")
    comp = lambda client, body: client.post(URL_COMPLETE, body, format="json")
    attempts = [
        ("quantity zero", req(shop_client, {"sku": SKU, "transfer_quantity": 0}), 400),
        ("quantity negative", req(shop_client, {"sku": SKU, "transfer_quantity": -1}), 400),
        ("quantity text", req(shop_client, {"sku": SKU, "transfer_quantity": "abc"}), 400),
        ("over stock", req(shop_client, {"sku": SKU, "transfer_quantity": 11}), 400),
        ("unknown sku", req(shop_client, {"sku": "NOPE", "transfer_quantity": 1}), 404),
        ("amend ordered row", req(other_shop_client, {"sku": "OTHER", "transfer_quantity": 1}), 400),
        ("manager requests", req(manager_client, {"sku": SKU, "transfer_quantity": 1}), 403),
        ("no-group user requests", req(plain_client, {"sku": SKU, "transfer_quantity": 1}), 403),
        ("anonymous requests", req(api_client, {"sku": SKU, "transfer_quantity": 1}), 403),
        ("plain user submits nothing", plain_client.post(URL_SUBMIT, {}, format="json"), 400),
        ("shop user dispatches", comp(shop_client, dispatch_body(1)), 403),
        ("shop2 cancels shop1's", comp(other_shop_client, dispatch_body(1, cancel="true")), 403),
        ("unknown shop user", comp(manager_client, dispatch_body(1, "ghost")), 400),
        ("dispatch zero", comp(manager_client, dispatch_body(0)), 400),
        ("dispatch text", comp(manager_client, dispatch_body("x")), 400),
        ("dispatch over stock", comp(manager_client, dispatch_body(11)), 400),
        ("dispatch unknown sku", comp(manager_client, dispatch_body(1, sku="NOPE")), 404),
        ("shop user toggles maintenance", shop_client.post(URL_SET_LOCK, {"edit_lock_status": True}, format="json"), 403),
    ]
    for label, response, status in attempts:
        assert response.status_code == status, "%s -> %s %s" % (label, response.status_code, detail(response))
        assert snapshot() == base, "%s changed the database" % label


# ------------------------------------------------------------------ stock consistency

def test_total_units_stay_constant_over_a_long_mixed_sequence(
    stocked_item, shop_user, other_shop_user, shop_client, other_shop_client, manager_client, app_config,
):
    """40 seeded random operations (valid and invalid). units may move between the warehouse and
    the shops but can never appear or vanish, and no number may go negative."""
    rng = random.Random(2024)
    clients = {"shop1": shop_client, "shop2": other_shop_client}
    for _ in range(40):
        who = rng.choice(["shop1", "shop2"])
        action = rng.choice(["request", "submit", "dispatch", "cancel"])
        if action == "request":
            clients[who].post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": rng.randint(0, 12)}, format="json")
        elif action == "submit":
            clients[who].post(URL_SUBMIT, {}, format="json")
        elif action == "dispatch":
            manager_client.post(URL_COMPLETE, dispatch_body(rng.randint(1, 12), who), format="json")
        else:
            manager_client.post(URL_COMPLETE, dispatch_body(1, who, cancel="true"), format="json")
        assert total_units() == 10
        assert warehouse_qty() >= 0
        assert all(q >= 0 for q in ShopItem.objects.values_list("quantity", flat=True))
    # final read-back through the api agrees with the database
    assert read_warehouse_qty(manager_client) == warehouse_qty()
    for name, user in (("shop1", shop_user), ("shop2", other_shop_user)):
        held = ShopItem.objects.filter(shop_user=user).values_list("quantity", flat=True)
        assert read_shop_qty(clients[name]) == (held[0] if held else 0)
