"""desired-behaviour tests: what the agreed business rules say SHOULD happen.

every test here is expected to fail today (xfail, strict). they are the other half of the
characterization file: same scenario, opposite expectation.

  - while the defect exists  -> reported as xfailed (suite stays green)
  - after somebody fixes it  -> the test passes, strict xfail turns that into a failure,
                                which is the prompt to delete the xfail marker and the matching
                                characterization test.

raises=AssertionError keeps the markers honest: a crash or a set-up mistake is not
mistaken for the known defect.
"""
import pytest
from django.db import transaction
from rest_framework.test import APIClient

from stock_manager.models import TransferItem

from .helpers import (
    ORIGINAL, OP_COMPLETE, SKU, STOCK, URL_COMPLETE, URL_SET_LOCK, URL_TRANSFER, build_body, case_ids, cases,
    detail, dispatch_body, shop_qty, snapshot, warehouse_qty,
)

CANCEL_UNENFORCED_INVALID = cases(ORIGINAL, OP_COMPLETE, "cancel", enforced=False, validity="invalid")


def desired(defect_id, why):
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason="%s: %s" % (defect_id, why))


def complete(client, body):
    return client.post(URL_COMPLETE, body, format="json")


def assert_rejected_and_unchanged(response, before):
    assert 400 <= response.status_code < 500, "expected a client error, got %s" % response.status_code
    assert snapshot() == before, "a rejected request must not change any record"


@desired("D1", "dispatch must need an existing transfer")
def test_d1_dispatch_without_a_transfer_is_rejected(manager_client, shop_user, stocked_item, app_config):
    before = snapshot()
    assert_rejected_and_unchanged(complete(manager_client, dispatch_body(3)), before)


@desired("D2", "dispatch must wait for the shop user to submit")
def test_d2_dispatch_of_an_unsubmitted_transfer_is_rejected(manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=False)
    before = snapshot()
    assert_rejected_and_unchanged(complete(manager_client, dispatch_body(4)), before)


@desired("D3", "dispatch must match the requested quantity")
@pytest.mark.parametrize("dispatched", [1, 9], ids=["fewer", "more"])
def test_d3_dispatching_a_different_quantity_is_rejected(dispatched, manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    before = snapshot()
    assert_rejected_and_unchanged(complete(manager_client, dispatch_body(dispatched)), before)


@desired("D4", "an invalid cancel flag must be rejected, not treated as dispatch")
@pytest.mark.parametrize("case", CANCEL_UNENFORCED_INVALID, ids=case_ids(CANCEL_UNENFORCED_INVALID))
def test_d4_invalid_cancel_values_are_rejected(case, manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    before = snapshot()
    body = build_body(case, {"sku": SKU, "quantity": 4, "shop_user_id": "shop1"}, STOCK)
    assert_rejected_and_unchanged(complete(manager_client, body), before)


@desired("D4", "json true must never move stock (it should cancel or be rejected)")
def test_d4_json_true_does_not_move_stock(manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    complete(manager_client, dispatch_body(4, cancel=True))
    assert warehouse_qty() == STOCK and shop_qty(shop_user) == 0


@desired("D5", "only shop users may receive dispatched stock")
@pytest.mark.parametrize("username", ["manager", "nobody"], ids=["manager-account", "no-group-account"])
def test_d5_dispatch_to_a_non_shop_user_is_rejected(username, manager_client, manager, plain_user, stocked_item, app_config):
    before = snapshot()
    assert_rejected_and_unchanged(complete(manager_client, dispatch_body(3, username)), before)


@desired("D6", "a finished transfer must not be dispatchable again")
def test_d6_second_dispatch_of_the_same_transfer_is_rejected(manager_client, shop_user, stocked_item, app_config):
    TransferItem.objects.create(shop_user=shop_user, item=stocked_item, quantity=4, ordered=True)
    assert complete(manager_client, dispatch_body(4)).status_code == 200
    before = snapshot()
    assert_rejected_and_unchanged(complete(manager_client, dispatch_body(4)), before)


@desired("D7", "cancelling nothing should say so clearly")
def test_d7_cancelling_a_missing_transfer_gives_a_specific_error(manager_client, shop_user, stocked_item, app_config):
    r = complete(manager_client, dispatch_body(1, cancel="true"))
    assert r.status_code in (400, 404)
    assert "unexpected" not in detail(r).lower()


@desired("D8", "inactive items should behave as not found")
def test_d8_requesting_an_inactive_item_is_rejected(shop_client, make_item, app_config):
    make_item(sku="GONE", quantity=10, is_active=False)
    r = shop_client.post(URL_TRANSFER, {"sku": "GONE", "transfer_quantity": 2}, format="json")
    assert r.status_code == 404


@desired("D9", "a bad maintenance value should be a 400, not a crash")
def test_d9_invalid_maintenance_value_is_a_client_error(manager, app_config):
    client = APIClient(raise_request_exception=False)
    client.force_authenticate(user=manager)
    r = client.post(URL_SET_LOCK, {"edit_lock_status": "abc"}, format="json")
    transaction.set_rollback(False)
    assert r.status_code == 400
