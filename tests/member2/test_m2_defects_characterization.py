"""characterization tests: they pin what the api does TODAY, defects included.

read this file as a list of reproduced defects, not as approval of the behaviour. every test
passes while the defect exists. if the team fixes a defect, the matching test here will fail
and should then be deleted or rewritten (the xfail test in test_m2_defects_desired.py will
start to pass at the same moment, which is the signal).

ids refer to member2_tools/defects.py.
"""
import pytest
from django.db import transaction
from rest_framework.test import APIClient

from stock_manager.models import Admin, Item, ShopItem, TransferItem

from .helpers import (
    ORIGINAL, OP_COMPLETE, SKU, STOCK, URL_COMPLETE, URL_SET_LOCK, URL_TRANSFER, build_body, case_ids, cases,
    detail, dispatch_body, shop_qty, total_units, warehouse_qty,
)

# the cancel flag values the spec calls invalid but the code does not check (x-enforced: false)
CANCEL_UNENFORCED_INVALID = cases(ORIGINAL, OP_COMPLETE, "cancel", enforced=False, validity="invalid")


def complete(client, body):
    return client.post(URL_COMPLETE, body, format="json")


# ------------------------------------------------------------------ D1: dispatch with no transfer

def test_d1_dispatch_with_no_transfer_row_succeeds_and_moves_stock(manager_client, shop_user, stocked_item, app_config):
    assert TransferItem.objects.count() == 0  # nothing was ever requested
    r = complete(manager_client, dispatch_body(3))
    assert r.status_code == 200
    assert (warehouse_qty(), shop_qty(shop_user)) == (7, 3)


# ------------------------------------------------------------------ D2: dispatch of an unsubmitted transfer

def test_d2_dispatch_of_a_pending_unsubmitted_transfer_succeeds(manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=False)
    r = complete(manager_client, dispatch_body(4))
    assert r.status_code == 200
    assert (warehouse_qty(), shop_qty(shop_user), TransferItem.objects.count()) == (6, 4, 0)


# ------------------------------------------------------------------ D3: quantity differs from the request

@pytest.mark.parametrize("dispatched", [1, 9], ids=["fewer-than-requested", "more-than-requested"])
def test_d3_dispatched_quantity_can_differ_from_the_requested_quantity(dispatched, manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    r = complete(manager_client, dispatch_body(dispatched))
    assert r.status_code == 200
    assert shop_qty(shop_user) == dispatched  # the manager's number wins, the requested 4 is ignored
    assert TransferItem.objects.count() == 0  # and the request is closed even when only 1 of 4 moved


# ------------------------------------------------------------------ D4: cancel flag misread (generator driven)

@pytest.mark.parametrize("case", CANCEL_UNENFORCED_INVALID, ids=case_ids(CANCEL_UNENFORCED_INVALID))
def test_d4_every_invalid_cancel_value_is_treated_as_dispatch(case, manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    body = build_body(case, {"sku": SKU, "quantity": 4, "shop_user_id": "shop1"}, STOCK)

    r = complete(manager_client, body)

    assert r.status_code == 200, "%s -> %s" % (case["id"], detail(r))
    assert (warehouse_qty(), shop_qty(shop_user), TransferItem.objects.count()) == (6, 4, 0)  # stock moved, not cancelled


def test_d4_json_true_dispatches_instead_of_cancelling(manager_client, shop_user, stocked_item, app_config):
    """the exact case from the audit: cancel sent as the json boolean true."""
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    r = complete(manager_client, dispatch_body(4, cancel=True))
    assert r.status_code == 200
    assert warehouse_qty() == 6 and shop_qty(shop_user) == 4


def test_d4_only_the_exact_lowercase_string_true_cancels(manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    assert complete(manager_client, dispatch_body(4, cancel="true")).status_code == 200
    assert (warehouse_qty(), shop_qty(shop_user), TransferItem.objects.count()) == (10, 0, 0)


# ------------------------------------------------------------------ D5: dispatch to non shop users

@pytest.mark.parametrize("username", ["manager", "nobody"], ids=["manager-account", "no-group-account"])
def test_d5_dispatch_to_a_user_outside_shop_users_succeeds(username, manager_client, manager, plain_user, stocked_item, app_config):
    r = complete(manager_client, dispatch_body(3, username))
    assert r.status_code == 200
    assert warehouse_qty() == 7
    assert ShopItem.objects.get(shop_user__username=username).quantity == 3  # stock credited to a non shop user


# ------------------------------------------------------------------ D6: the same transfer dispatched twice

def test_d6_the_same_transfer_can_be_dispatched_twice_while_stock_lasts(manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    assert complete(manager_client, dispatch_body(4)).status_code == 200
    assert complete(manager_client, dispatch_body(4)).status_code == 200  # no transfer exists any more
    assert (warehouse_qty(), shop_qty(shop_user)) == (2, 8)
    assert total_units() == STOCK  # units are conserved, but the shop got double what it asked for


# ------------------------------------------------------------------ D7: cancel of a non-existent transfer

def test_d7_cancelling_a_missing_transfer_returns_the_generic_error_message(manager_client, shop_user, stocked_item, app_config):
    r = complete(manager_client, dispatch_body(1, cancel="true"))
    assert r.status_code == 400
    assert "unexpected error" in detail(r).lower()


# ------------------------------------------------------------------ D8: inactive items

def test_d8_an_inactive_item_can_be_requested_and_dispatched(shop_client, manager_client, shop_user, make_item, app_config):
    make_item(sku="GONE", quantity=10, is_active=False)
    assert shop_client.post(URL_TRANSFER, {"sku": "GONE", "transfer_quantity": 2}, format="json").status_code == 200
    r = complete(manager_client, dispatch_body(2, sku="GONE"))
    assert r.status_code == 200
    assert Item.objects.get(sku="GONE").quantity == 8


# ------------------------------------------------------------------ D9: maintenance toggle crash

def test_d9_non_boolean_maintenance_value_crashes_with_500(manager, app_config):
    client = APIClient(raise_request_exception=False)
    client.force_authenticate(user=manager)
    r = client.post(URL_SET_LOCK, {"edit_lock_status": "abc"}, format="json")
    transaction.set_rollback(False)
    assert r.status_code == 500
    assert Admin.objects.get(id=1).edit_lock is False  # nothing was written


# ------------------------------------------------------------------ D10: no reservation

def test_d10_two_shops_can_both_request_most_of_the_stock(shop_client, other_shop_client, stocked_item, app_config):
    body = {"sku": SKU, "transfer_quantity": 8}
    assert shop_client.post(URL_TRANSFER, body, format="json").status_code == 200
    assert other_shop_client.post(URL_TRANSFER, body, format="json").status_code == 200
    assert TransferItem.objects.filter(quantity=8).count() == 2  # 16 requested against 10 in stock


# ------------------------------------------------------------------ D11: lenient integer parsing

@pytest.mark.parametrize("text,parsed", [("+5", 5), (" 5 ", 5), ("1_0", 10), ("00005", 5)])
def test_d11_odd_integer_strings_are_accepted(text, parsed, shop_client, shop_user, stocked_item, app_config):
    r = shop_client.post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": text}, format="json")
    assert r.status_code == 200
    assert TransferItem.objects.get(shop_user=shop_user).quantity == parsed


# ------------------------------------------------------------------ D12: shop user cancels an ordered transfer

def test_d12_the_owner_can_cancel_after_submitting(shop_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    r = complete(shop_client, dispatch_body(4, cancel="true"))
    assert r.status_code == 200
    assert TransferItem.objects.count() == 0 and warehouse_qty() == STOCK
