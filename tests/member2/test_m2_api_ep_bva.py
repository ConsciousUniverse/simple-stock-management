"""ep / bva tests whose input values come straight from the generator output.

every parametrized case is one generated value. the test sends it to the real api, checks
the status the spec predicts, and then checks the database:
  valid value    -> the expected rows exist, stock numbers are right
  invalid value  -> the whole database snapshot is identical to the one taken before the call

cases the application does not enforce (x-enforced: false, see defect D4) are NOT run here;
they live in test_m2_defects_characterization.py and test_m2_defects_desired.py.
"""
import pytest
from django.db import transaction
from rest_framework.test import APIClient

from stock_manager.models import Admin, ShopItem, TransferItem

from .helpers import (
    ORIGINAL, OP_COMPLETE, OP_SET_LOCK, OP_TRANSFER, SKU, STOCK, URL_COMPLETE, URL_GET_LOCK, URL_SET_LOCK,
    URL_TRANSFER, build_body, case_ids, cases, detail, resolve, shop_qty, snapshot, stock_for, total_units,
    warehouse_qty,
)

TQ = cases(ORIGINAL, OP_TRANSFER, "transfer_quantity", enforced=True)
TSKU = cases(ORIGINAL, OP_TRANSFER, "sku", enforced=True)
CQ = cases(ORIGINAL, OP_COMPLETE, "quantity", enforced=True)
CSKU = cases(ORIGINAL, OP_COMPLETE, "sku", enforced=True)
CUSER = cases(ORIGINAL, OP_COMPLETE, "shop_user_id", enforced=True)
CCANCEL_VALID = cases(ORIGINAL, OP_COMPLETE, "cancel", enforced=False, validity="valid")
LOCK_VALID = cases(ORIGINAL, OP_SET_LOCK, "edit_lock_status", validity="valid")
LOCK_INVALID = cases(ORIGINAL, OP_SET_LOCK, "edit_lock_status", validity="invalid")


def _msg(case, response):
    return "%s: sent %r -> %s %s" % (case["id"], resolve(case, STOCK), response.status_code, detail(response))


# ------------------------------------------------------------------ POST /api/transfer/

@pytest.mark.parametrize("case", TQ, ids=case_ids(TQ))
def test_transfer_quantity(case, shop_client, shop_user, make_item, app_config):
    stock = stock_for(case)
    item = make_item(sku=SKU, quantity=stock)
    make_item(sku="BYSTANDER", quantity=5)  # a second record that must never be touched
    before = snapshot()

    body = build_body(case, {"sku": SKU, "transfer_quantity": 1}, stock)
    r = shop_client.post(URL_TRANSFER, body, format="json")

    assert r.status_code == case["expected_status"], _msg(case, r)
    if case["validity"] == "valid":
        row = TransferItem.objects.get(shop_user=shop_user, item=item)
        assert row.quantity == int(resolve(case, stock))
        assert row.ordered is False
        assert warehouse_qty() == stock  # a request never moves stock
        assert ShopItem.objects.count() == 0
    else:
        assert snapshot() == before


@pytest.mark.parametrize("case", TSKU, ids=case_ids(TSKU))
def test_transfer_sku(case, shop_client, shop_user, make_item, app_config):
    make_item(sku=SKU, quantity=STOCK)
    make_item(sku="BYSTANDER", quantity=5)
    before = snapshot()

    r = shop_client.post(URL_TRANSFER, build_body(case, {"sku": SKU, "transfer_quantity": 1}, STOCK), format="json")

    assert r.status_code == case["expected_status"], _msg(case, r)
    if case["validity"] == "valid":
        assert TransferItem.objects.filter(shop_user=shop_user, item_id=SKU, quantity=1).count() == 1
    else:
        assert snapshot() == before


# ------------------------------------------------------------------ POST /api/complete-transfer/

def _ordered_transfer(shop_user, item, qty=4):
    return TransferItem.objects.create(shop_user=shop_user, item=item, quantity=qty, ordered=True)


def _check_dispatch(case, r, shop_user, stock, moved, before):
    assert r.status_code == case["expected_status"], _msg(case, r)
    if case["validity"] == "valid":
        assert warehouse_qty() == stock - moved
        assert shop_qty(shop_user) == moved
        assert TransferItem.objects.count() == 0
        assert total_units() == stock  # units only moved, none created or lost
    else:
        assert snapshot() == before


@pytest.mark.parametrize("case", CQ, ids=case_ids(CQ))
def test_dispatch_quantity(case, manager_client, shop_user, make_item, app_config):
    stock = stock_for(case)
    item = make_item(sku=SKU, quantity=stock)
    _ordered_transfer(shop_user, item)
    before = snapshot()

    body = build_body(case, {"sku": SKU, "quantity": 4, "shop_user_id": "shop1", "cancel": "false"}, stock)
    r = manager_client.post(URL_COMPLETE, body, format="json")

    moved = int(resolve(case, stock)) if case["validity"] == "valid" else 0
    _check_dispatch(case, r, shop_user, stock, moved, before)


@pytest.mark.parametrize("case", CSKU, ids=case_ids(CSKU))
def test_dispatch_sku(case, manager_client, shop_user, make_item, app_config):
    item = make_item(sku=SKU, quantity=STOCK)
    _ordered_transfer(shop_user, item)
    before = snapshot()

    body = build_body(case, {"sku": SKU, "quantity": 4, "shop_user_id": "shop1", "cancel": "false"}, STOCK)
    r = manager_client.post(URL_COMPLETE, body, format="json")

    _check_dispatch(case, r, shop_user, STOCK, 4, before)


@pytest.mark.parametrize("case", CUSER, ids=case_ids(CUSER))
def test_dispatch_shop_user_id(case, manager_client, shop_user, make_item, app_config):
    item = make_item(sku=SKU, quantity=STOCK)
    _ordered_transfer(shop_user, item)
    before = snapshot()

    body = build_body(case, {"sku": SKU, "quantity": 4, "shop_user_id": "shop1", "cancel": "false"}, STOCK)
    r = manager_client.post(URL_COMPLETE, body, format="json")

    _check_dispatch(case, r, shop_user, STOCK, 4, before)


@pytest.mark.parametrize("case", CCANCEL_VALID, ids=case_ids(CCANCEL_VALID))
def test_cancel_flag_valid_values(case, manager_client, shop_user, make_item, app_config):
    """only the documented enum values and the omitted default are run here (all valid)."""
    item = make_item(sku=SKU, quantity=STOCK)
    _ordered_transfer(shop_user, item)

    body = build_body(case, {"sku": SKU, "quantity": 4, "shop_user_id": "shop1"}, STOCK)
    r = manager_client.post(URL_COMPLETE, body, format="json")

    assert r.status_code == 200, _msg(case, r)
    assert TransferItem.objects.count() == 0
    if case["value"] == "true":  # cancel: no stock moves
        assert warehouse_qty() == STOCK and shop_qty(shop_user) == 0
    else:                        # "false" or omitted: dispatch
        assert warehouse_qty() == STOCK - 4 and shop_qty(shop_user) == 4


# ------------------------------------------------------------------ maintenance mode toggle (boolean)

@pytest.mark.parametrize("case", LOCK_VALID, ids=case_ids(LOCK_VALID))
def test_edit_lock_valid_values(case, manager_client, app_config):
    Admin.objects.update(edit_lock=True)  # start from the opposite of the False default so a change is visible
    body = build_body(case, {}, STOCK)
    r = manager_client.post(URL_SET_LOCK, body, format="json")

    expected = False if case["omit"] else case["value"]
    assert r.status_code == 200, _msg(case, r)
    assert r.json() == {"edit_lock": expected}
    # read-back through the get endpoint and the database
    assert manager_client.get(URL_GET_LOCK).json() == {"edit_lock": expected}
    assert Admin.objects.get(id=1).edit_lock is expected


@pytest.mark.parametrize("case", LOCK_INVALID, ids=case_ids(LOCK_INVALID))
def test_edit_lock_invalid_values_are_not_applied(case, manager, app_config):
    """the api answers 500 today (defect D9). this test pins that and proves nothing was written."""
    Admin.objects.update(edit_lock=True)
    client = APIClient(raise_request_exception=False)
    client.force_authenticate(user=manager)

    r = client.post(URL_SET_LOCK, build_body(case, {}, STOCK), format="json")

    assert r.status_code == case["expected_status"] == 500
    transaction.set_rollback(False)  # the crash marked the test transaction as failed; clear it to read back
    assert Admin.objects.get(id=1).edit_lock is True
