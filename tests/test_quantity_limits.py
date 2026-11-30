"""
Quantities are whole numbers from 0 to 2,147,483,647, the largest value an
integer column holds on Django's other databases. SQLite itself goes up to
9,223,372,036,854,775,807, but spreadsheets store numbers as floating point,
which only holds whole numbers exactly up to about 9 quadrillion, so larger
values did not survive the app's own export and re-import; and a dispatch
that pushed a shop's stock past SQLite's limit turned it into an inexact
decimal. Every way a quantity comes in now keeps to the limit.
"""

import pytest

from stock_manager.models import MAX_QUANTITY, Item, ShopItem, TransferItem

from .conftest import (
    SHOP_HEADER,
    WAREHOUSE_HEADER,
    build_xlsx,
    workbook_from_response,
)

pytestmark = pytest.mark.django_db

IMPORT_URL = "/api/import_data/"


def test_limit_is_the_largest_32_bit_whole_number():
    assert MAX_QUANTITY == 2_147_483_647


class TestItemApi:
    def test_quantity_above_the_limit_is_refused(self, manager_client, make_item):
        item = make_item(sku="SKU-1", quantity=10)
        response = manager_client.put(
            "/api/items/SKU-1/",
            {"sku": "SKU-1", "quantity": MAX_QUANTITY + 1},
            format="json",
        )
        assert response.status_code == 400
        item.refresh_from_db()
        assert item.quantity == 10

    def test_new_item_above_the_limit_is_refused(self, manager_client):
        response = manager_client.post(
            "/api/items/",
            {
                "sku": "NEW-1",
                "description": "Widget",
                "retail_price": "1.00",
                "quantity": MAX_QUANTITY + 1,
            },
            format="json",
        )
        assert response.status_code == 400
        assert not Item.objects.filter(sku="NEW-1").exists()

    def test_quantity_at_the_limit_is_accepted(self, manager_client, make_item):
        item = make_item(sku="SKU-1", quantity=10)
        response = manager_client.put(
            "/api/items/SKU-1/",
            {"sku": "SKU-1", "quantity": MAX_QUANTITY},
            format="json",
        )
        assert response.status_code == 200
        item.refresh_from_db()
        assert item.quantity == MAX_QUANTITY


class TestTransfers:
    def test_request_above_the_limit_is_refused(
        self, shop_client, app_config, make_item
    ):
        make_item(sku="SKU-1", quantity=10)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": str(MAX_QUANTITY + 1)},
            format="json",
        )
        assert response.status_code == 400
        assert "no more than 2147483647" in response.json()["detail"]

    def test_dispatch_above_the_limit_is_refused(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(sku="SKU-1", quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/",
            {
                "sku": "SKU-1",
                "quantity": MAX_QUANTITY + 1,
                "shop_user_id": "shop1",
                "cancel": "false",
            },
            format="json",
        )
        assert response.status_code == 400
        assert "no more than 2147483647" in response.json()["detail"]

    def test_dispatch_cannot_push_shop_stock_past_the_limit(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(sku="SKU-1", quantity=10)
        ShopItem.objects.create(
            shop_user=shop_user, item=item, quantity=MAX_QUANTITY - 3
        )
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=5, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/",
            {"sku": "SKU-1", "quantity": 5, "shop_user_id": "shop1", "cancel": "false"},
            format="json",
        )
        assert response.status_code == 400
        assert "more than 2147483647" in response.json()["detail"]
        # Nothing moved, and the request is still there to dispatch later.
        item.refresh_from_db()
        assert item.quantity == 10
        assert ShopItem.objects.get(shop_user=shop_user, item=item).quantity == (
            MAX_QUANTITY - 3
        )
        assert TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_dispatch_up_to_the_limit_is_accepted(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(sku="SKU-1", quantity=10)
        ShopItem.objects.create(
            shop_user=shop_user, item=item, quantity=MAX_QUANTITY - 5
        )
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=5, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/",
            {"sku": "SKU-1", "quantity": 5, "shop_user_id": "shop1", "cancel": "false"},
            format="json",
        )
        assert response.status_code == 200
        shop_quantity = ShopItem.objects.get(shop_user=shop_user, item=item).quantity
        assert shop_quantity == MAX_QUANTITY
        assert isinstance(shop_quantity, int)


class TestImport:
    @pytest.fixture(autouse=True)
    def uploads_enabled(self, app_config):
        app_config.allow_uploads = True
        app_config.save()

    def post(self, client, sheets):
        sheets = {
            "Warehouse Stock": [WAREHOUSE_HEADER],
            "Shop Stock": [SHOP_HEADER],
            **sheets,
        }
        return client.post(IMPORT_URL, {"file": build_xlsx(sheets)}, format="multipart")

    def warehouse(self, client, quantity):
        return self.post(
            client,
            {
                "Warehouse Stock": [
                    WAREHOUSE_HEADER,
                    ["OK-1", "Widget", "1.00", 3],
                    ["NEW-1", "Widget", "1.00", quantity],
                ]
            },
        )

    @pytest.mark.parametrize(
        "quantity",
        [MAX_QUANTITY + 1, 2**63, 1e30, "9" * 30, -5, 2.7, "abc", None],
        ids=["limit+1", "2**63", "1e30", "30-digit-text", "negative", "fraction", "text", "empty"],
    )
    def test_bad_warehouse_quantity_is_refused_by_row(self, manager_client, quantity):
        response = self.warehouse(manager_client, quantity)
        assert response.status_code == 400
        detail = response.json()["detail"]
        assert "Row 3 of the Warehouse Stock sheet" in detail
        assert "from 0 to 2147483647" in detail
        # The whole upload is refused, so the good row is not imported either.
        assert not Item.objects.filter(sku__in=["OK-1", "NEW-1"]).exists()

    @pytest.mark.parametrize(
        "quantity, stored",
        [(MAX_QUANTITY, MAX_QUANTITY), (0, 0), (5.0, 5), ("7", 7)],
        ids=["limit", "zero", "whole-float", "digit-text"],
    )
    def test_good_warehouse_quantity_is_imported(
        self, manager_client, quantity, stored
    ):
        response = self.warehouse(manager_client, quantity)
        assert response.status_code == 200
        assert Item.objects.get(sku="NEW-1").quantity == stored

    def test_blank_rows_are_still_skipped(self, manager_client):
        response = self.post(
            manager_client,
            {
                "Warehouse Stock": [
                    WAREHOUSE_HEADER,
                    ["OK-1", "Widget", "1.00", 3],
                    [None, None, None, None],
                ]
            },
        )
        assert response.status_code == 200
        assert Item.objects.get(sku="OK-1").quantity == 3

    @pytest.mark.parametrize("quantity", [MAX_QUANTITY + 1, -1, 2.5])
    def test_bad_shop_quantity_is_refused_by_row(
        self, manager_client, shop_user, make_item, quantity
    ):
        make_item(sku="SKU-1", quantity=10)
        response = self.post(
            manager_client,
            {"Shop Stock": [SHOP_HEADER, ["shop1", "SKU-1", "Widget", "9.99", quantity]]},
        )
        assert response.status_code == 400
        assert "Row 2 of the Shop Stock sheet" in response.json()["detail"]
        assert not ShopItem.objects.filter(shop_user=shop_user).exists()

    def test_export_at_the_limit_imports_back_unchanged(
        self, manager_client, make_item
    ):
        make_item(sku="SKU-1", quantity=MAX_QUANTITY)
        workbook = workbook_from_response(manager_client.get("/api/export_data/"))
        rows = [
            list(row)
            for row in workbook["Warehouse Stock"].iter_rows(values_only=True)
        ]
        response = self.post(manager_client, {"Warehouse Stock": rows})
        assert response.status_code == 200
        assert Item.objects.get(sku="SKU-1").quantity == MAX_QUANTITY
