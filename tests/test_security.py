"""
Security regression tests.

Each test asserts the *secure* behaviour for a vulnerability found in the
security audit, so a regression re-introducing the flaw fails the suite.
"""

import tomllib
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

import ssm.settings as base_settings
from stock_manager.models import Item, ShopItem, TransferItem

pytestmark = pytest.mark.django_db


class TestItemCreateAuthorization:
    """
    Broken access control: POST /api/items/ must be restricted to managers,
    like update and destroy already are. Otherwise any authenticated user
    (e.g. a shop user) can create or silently reactivate+modify warehouse
    stock via a direct API call.
    """

    def test_shop_user_cannot_create_item(self, shop_client):
        response = shop_client.post(
            "/api/items/",
            {"sku": "EVIL", "description": "x", "retail_price": "1.00", "quantity": 1},
            format="json",
        )
        assert response.status_code == 403
        assert not Item.objects.filter(sku="EVIL").exists()

    def test_groupless_user_cannot_create_item(self, plain_client):
        response = plain_client.post(
            "/api/items/",
            {"sku": "EVIL", "description": "x", "retail_price": "1.00", "quantity": 1},
            format="json",
        )
        assert response.status_code == 403
        assert not Item.objects.filter(sku="EVIL").exists()

    def test_shop_user_cannot_reactivate_item_via_create(self, shop_client, make_item):
        make_item(sku="GHOST", description="original", quantity=0, is_active=False)
        response = shop_client.post(
            "/api/items/",
            {"sku": "GHOST", "description": "hijacked", "retail_price": "9.99", "quantity": 999},
            format="json",
        )
        assert response.status_code == 403
        item = Item.objects.get(sku="GHOST")
        assert item.is_active is False
        assert item.description == "original"

    def test_manager_can_still_create_item(self, manager_client):
        response = manager_client.post(
            "/api/items/",
            {"sku": "OK", "description": "Widget", "retail_price": "9.99", "quantity": 5},
            format="json",
        )
        assert response.status_code == 201
        assert Item.objects.filter(sku="OK").exists()


class TestCompleteTransferIDOR:
    """
    IDOR: the cancel path of complete-transfer trusts the shop_user_id in
    the request body. A non-manager must only be able to cancel their *own*
    pending transfers, not another shop user's.
    """

    def payload(self, sku, shop_user_id, cancel="true"):
        return {
            "sku": sku,
            "quantity": 1,
            "shop_user_id": shop_user_id,
            "cancel": cancel,
        }

    def test_shop_user_cannot_cancel_another_users_transfer(
        self, shop_client, shop_user, other_shop_user, app_config, make_item
    ):
        item = make_item(sku="SKU-1", quantity=10)
        victim_transfer = TransferItem.objects.create(
            shop_user=other_shop_user, item=item, quantity=3
        )

        response = shop_client.post(
            "/api/complete-transfer/",
            self.payload("SKU-1", other_shop_user.username),
            format="json",
        )

        assert response.status_code == 403
        assert TransferItem.objects.filter(pk=victim_transfer.pk).exists()

    def test_shop_user_can_still_cancel_own_transfer(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(sku="SKU-1", quantity=10)
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=3)

        response = shop_client.post(
            "/api/complete-transfer/",
            self.payload("SKU-1", shop_user.username),
            format="json",
        )

        assert response.status_code == 200
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_manager_can_still_cancel_any_transfer(
        self, manager_client, other_shop_user, app_config, make_item
    ):
        item = make_item(sku="SKU-1", quantity=10)
        TransferItem.objects.create(
            shop_user=other_shop_user, item=item, quantity=3, ordered=True
        )

        response = manager_client.post(
            "/api/complete-transfer/",
            self.payload("SKU-1", other_shop_user.username),
            format="json",
        )

        assert response.status_code == 200
        assert not TransferItem.objects.filter(
            shop_user=other_shop_user, item=item
        ).exists()


class TestExcelFormulaInjection:
    """
    CSV/Excel formula injection: text cells that begin with a formula
    trigger character must be neutralised on export so they are not executed
    when a manager opens the downloaded spreadsheet.
    """

    def workbook_from_response(self, response):
        return load_workbook(BytesIO(b"".join(response.streaming_content)))

    @pytest.mark.parametrize(
        "payload", ["=1+1", "+1+1", "-1+1", "@SUM(A1)", "=cmd|'/c calc'!A0"]
    )
    def test_dangerous_warehouse_cells_are_escaped(
        self, manager_client, make_item, payload
    ):
        make_item(sku="SKU-1", description=payload)

        workbook = self.workbook_from_response(manager_client.get("/api/export_data/"))
        description_cell = workbook["Warehouse Stock"].cell(row=2, column=2).value

        assert description_cell.startswith("'")
        assert description_cell == "'" + payload

    def test_dangerous_shop_cells_are_escaped(
        self, manager_client, shop_user, make_item
    ):
        item = make_item(sku="=evil", description="Widget")
        ShopItem.objects.create(shop_user=shop_user, item=item, quantity=1)

        workbook = self.workbook_from_response(manager_client.get("/api/export_data/"))
        sku_cell = workbook["Shop Stock"].cell(row=2, column=2).value

        assert sku_cell == "'=evil"

    def test_safe_cells_are_untouched(self, manager_client, make_item):
        make_item(sku="SKU-1", description="Ordinary widget")

        workbook = self.workbook_from_response(manager_client.get("/api/export_data/"))
        row = next(
            workbook["Warehouse Stock"].iter_rows(min_row=2, max_row=2, values_only=True)
        )

        assert row[0] == "SKU-1"
        assert row[1] == "Ordinary widget"


class TestReadOnlyStockViewsets:
    """
    Attack-surface reduction: the shop-item and transfer-item collections are
    read-only in the UI (stock is moved via the dedicated transfer/complete
    endpoints), so the viewsets must not expose write verbs.
    """

    def test_shop_items_reject_create(self, shop_client):
        assert shop_client.post("/api/shop_items/", {}, format="json").status_code == 405

    def test_shop_items_reject_delete(self, shop_client, shop_user, make_item):
        ShopItem.objects.create(shop_user=shop_user, item=make_item(sku="SKU-1"), quantity=1)
        assert shop_client.delete("/api/shop_items/SKU-1/").status_code == 404
        assert ShopItem.objects.filter(item__sku="SKU-1").exists()

    def test_transfer_items_reject_create(self, shop_client):
        assert shop_client.post("/api/transfer_items/", {}, format="json").status_code == 405

    def test_transfer_items_reject_delete(self, shop_client, shop_user, make_item):
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-1"), quantity=1
        )
        assert shop_client.delete("/api/transfer_items/SKU-1/").status_code == 404
        assert TransferItem.objects.filter(item__sku="SKU-1").exists()

    def test_reads_still_work(self, shop_client):
        assert shop_client.get("/api/shop_items/").status_code == 200
        assert shop_client.get("/api/transfer_items/").status_code == 200


class TestTransportSecuritySettings:
    """
    Cookies and transport must be hardened in real deployments (DEBUG off).
    These assert the production wiring on the base settings module, not the
    test-run overrides.
    """

    def test_secure_cookies_track_debug(self):
        assert base_settings.SESSION_COOKIE_SECURE == (not base_settings.DEBUG)
        assert base_settings.CSRF_COOKIE_SECURE == (not base_settings.DEBUG)

    def test_session_cookie_is_httponly(self):
        assert base_settings.SESSION_COOKIE_HTTPONLY is True

    def test_ssl_redirect_and_hsts_track_debug(self):
        assert base_settings.SECURE_SSL_REDIRECT == (not base_settings.DEBUG)
        if base_settings.DEBUG:
            assert base_settings.SECURE_HSTS_SECONDS == 0
        else:
            assert base_settings.SECURE_HSTS_SECONDS > 0

    def test_proxy_ssl_header_configured(self):
        assert base_settings.SECURE_PROXY_SSL_HEADER == (
            "HTTP_X_FORWARDED_PROTO",
            "https",
        )


class TestContentSecurityPolicy:
    """
    The CSP header must be present and, while it keeps 'unsafe-inline' (the
    templates need inline handlers), it must tightly restrict where scripts
    load from and where the page can connect, and must not permit eval/WASM.
    """

    def get_policy(self, client):
        response = client.get("/accounts/login/")
        assert response.status_code == 200
        assert "Content-Security-Policy" in response
        return response["Content-Security-Policy"]

    def test_header_present_on_responses(self, client):
        assert self.get_policy(client)

    def test_scripts_restricted_to_self_and_known_cdn(self, client):
        policy = self.get_policy(client)
        assert "script-src 'self' 'unsafe-inline' https://code.jquery.com" in policy

    def test_connections_restricted_to_self(self, client):
        # Blocks exfiltration / mining-pool callbacks to external hosts.
        assert "connect-src 'self'" in self.get_policy(client)

    def test_eval_and_wasm_not_allowed(self, client):
        policy = self.get_policy(client)
        assert "unsafe-eval" not in policy
        assert "wasm-unsafe-eval" not in policy

    def test_objects_and_base_locked_down(self, client):
        policy = self.get_policy(client)
        assert "object-src 'none'" in policy
        assert "base-uri 'self'" in policy

    def test_applies_to_authenticated_pages(self, client, shop_user):
        client.force_login(shop_user)
        response = client.get("/")
        assert "Content-Security-Policy" in response


class TestErrorMessagesDoNotLeakInternals:
    """
    Unexpected exceptions must not have their raw text returned to the client
    (CWE-209). Intentional, user-facing validation messages (e.g. "Not enough
    stock") are still shown; only unexpected internal errors are masked.
    """

    SECRET = "internal-detail-hostname-42"

    def test_transfer_item_masks_unexpected_error(
        self, shop_client, app_config, make_item, monkeypatch
    ):
        make_item(quantity=10)

        def boom(*args, **kwargs):
            raise RuntimeError(self.SECRET)

        monkeypatch.setattr("stock_manager.views.transfer_to_shop", boom)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "1"},
            format="json",
        )
        assert response.status_code == 400
        assert self.SECRET not in response.json()["detail"]

    def test_transfer_item_still_shows_intended_message(
        self, shop_client, app_config, make_item
    ):
        # A genuine business-rule error must remain visible to the user.
        make_item(quantity=1)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "5"},
            format="json",
        )
        assert response.status_code == 400
        assert "Not enough stock" in response.json()["detail"]

    def test_complete_transfer_masks_unexpected_error(
        self, manager_client, shop_user, app_config, make_item, monkeypatch
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )

        def boom(*args, **kwargs):
            raise RuntimeError(self.SECRET)

        monkeypatch.setattr("stock_manager.views.transfer_to_shop", boom)
        response = manager_client.post(
            "/api/complete-transfer/",
            {"sku": "SKU-1", "quantity": 4, "shop_user_id": "shop1", "cancel": "false"},
            format="json",
        )
        assert response.status_code == 400
        assert self.SECRET not in response.json()["detail"]

    def test_submit_transfer_request_masks_unexpected_error(
        self, shop_client, shop_user, app_config, make_item, monkeypatch
    ):
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(), quantity=2
        )

        def boom(*args, **kwargs):
            raise RuntimeError(self.SECRET)

        # SendEmail.compose is invoked inside the try; make it blow up.
        monkeypatch.setattr(
            "stock_manager.views.SendEmail.compose", boom
        )
        response = shop_client.post(
            "/api/submit-transfer-request/", {}, format="json"
        )
        assert response.status_code == 400
        assert self.SECRET not in response.json()["detail"]


class TestListSortingLimitedToPageColumns:
    """
    The lists can only be sorted by the columns the page offers. Sorting by any
    other field, such as one reached through another table, let a shop user
    work out which items other shops had requested and roughly how much stock
    they held, and an unknown field caused a server error. Any other value is
    ignored, so the list keeps its default order.
    """

    @staticmethod
    def skus(response):
        assert response.status_code == 200
        return [
            row["sku"] if "sku" in row else row["item"]["sku"]
            for row in response.json()["results"]
        ]

    @pytest.mark.parametrize(
        "ordering",
        [
            "-transferitem__quantity",
            "-shopitem__quantity",
            "transferitem__shop_user__password",
            "no_such_field",
        ],
    )
    def test_items_ignore_other_sort_fields(
        self, shop_client, other_shop_user, make_item, ordering
    ):
        a = make_item(sku="A")
        b = make_item(sku="B")
        make_item(sku="C")
        TransferItem.objects.create(shop_user=other_shop_user, item=b, quantity=7)
        ShopItem.objects.create(shop_user=other_shop_user, item=a, quantity=20)

        default = self.skus(shop_client.get("/api/items/"))
        sorted_ = self.skus(shop_client.get(f"/api/items/?ordering={ordering}"))
        assert sorted_ == default

    @pytest.mark.parametrize(
        "ordering",
        ["-item__transferitem__quantity", "-item__shopitem__quantity", "no_such_field"],
    )
    def test_shop_items_ignore_other_sort_fields(
        self, shop_client, shop_user, other_shop_user, make_item, ordering
    ):
        a = make_item(sku="A")
        b = make_item(sku="B")
        ShopItem.objects.create(shop_user=shop_user, item=b, quantity=1)
        ShopItem.objects.create(shop_user=shop_user, item=a, quantity=1)
        TransferItem.objects.create(shop_user=other_shop_user, item=b, quantity=5)
        ShopItem.objects.create(shop_user=other_shop_user, item=b, quantity=9)

        default = self.skus(shop_client.get("/api/shop_items/"))
        sorted_ = self.skus(shop_client.get(f"/api/shop_items/?ordering={ordering}"))
        assert sorted_ == default

    @pytest.mark.parametrize(
        "ordering",
        ["-item__transferitem__quantity", "-item__shopitem__quantity", "no_such_field"],
    )
    def test_transfer_items_ignore_other_sort_fields(
        self, shop_client, shop_user, other_shop_user, make_item, ordering
    ):
        a = make_item(sku="A")
        b = make_item(sku="B")
        TransferItem.objects.create(shop_user=shop_user, item=b, quantity=1)
        TransferItem.objects.create(shop_user=shop_user, item=a, quantity=1)
        TransferItem.objects.create(shop_user=other_shop_user, item=b, quantity=5)
        ShopItem.objects.create(shop_user=other_shop_user, item=b, quantity=9)

        default = self.skus(shop_client.get("/api/transfer_items/"))
        sorted_ = self.skus(
            shop_client.get(f"/api/transfer_items/?ordering={ordering}")
        )
        assert sorted_ == default

    @pytest.mark.parametrize(
        "url, column",
        [
            ("/api/items/", "sku"),
            ("/api/items/", "description"),
            ("/api/items/", "retail_price"),
            ("/api/items/", "quantity"),
            ("/api/shop_items/", "sku"),
            ("/api/shop_items/", "item__sku"),
            ("/api/shop_items/", "item__description"),
            ("/api/shop_items/", "item__retail_price"),
            ("/api/shop_items/", "quantity"),
            ("/api/transfer_items/", "sku"),
            ("/api/transfer_items/", "shop_user__username"),
            ("/api/transfer_items/", "item__sku"),
            ("/api/transfer_items/", "item__description"),
            ("/api/transfer_items/", "quantity"),
        ],
    )
    def test_page_columns_still_sort_both_ways(
        self, shop_client, manager_client, shop_user, other_shop_user, make_item,
        url, column,
    ):
        # A sorts before B on every column the page offers.
        a = make_item(sku="A", description="apple", retail_price="1.00", quantity=1)
        b = make_item(sku="B", description="banana", retail_price="2.00", quantity=2)
        ShopItem.objects.create(shop_user=shop_user, item=a, quantity=1)
        ShopItem.objects.create(shop_user=shop_user, item=b, quantity=2)
        TransferItem.objects.create(shop_user=shop_user, item=a, quantity=1, ordered=True)
        TransferItem.objects.create(
            shop_user=other_shop_user, item=b, quantity=2, ordered=True
        )
        # Shop stock is per shop; the manager sees every shop's sent requests.
        client = shop_client if url == "/api/shop_items/" else manager_client

        assert self.skus(client.get(f"{url}?ordering={column}")) == ["A", "B"]
        assert self.skus(client.get(f"{url}?ordering=-{column}")) == ["B", "A"]


class TestDependencies:
    """
    The Pipfile must name python-dotenv, which provides the `dotenv` module the
    settings import. The package called "dotenv" is a deprecated placeholder
    from a different publisher that contains no code and only pulls in
    python-dotenv, so naming it made every install trust an extra PyPI account
    for no benefit.
    """

    def test_pipfile_names_python_dotenv_not_dotenv(self):
        pipfile = Path(__file__).resolve().parent.parent / "Pipfile"
        packages = tomllib.loads(pipfile.read_text())["packages"]
        names = {name.lower().replace("_", "-") for name in packages}
        assert "python-dotenv" in names
        assert "dotenv" not in names


class TestBrowsableApiRemoved:
    """
    Attack-surface reduction: the page only ever asks the API for JSON, so the
    browsable API (HTML pages for every endpoint) and the login page that
    exists only for it are switched off.
    """

    BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

    def test_browser_gets_json_not_html(self, manager_client):
        response = manager_client.get("/api/items/", HTTP_ACCEPT=self.BROWSER_ACCEPT)
        assert response.status_code == 200
        assert response["Content-Type"].startswith("application/json")

    def test_browsable_format_is_gone(self, manager_client):
        assert manager_client.get("/api/items/?format=api").status_code == 404

    def test_api_login_and_logout_pages_are_gone(self, client):
        assert client.get("/api/auth/login/").status_code == 404
        assert client.post("/api/auth/login/", {}).status_code == 404
        assert client.post("/api/auth/logout/").status_code == 404

    def test_site_login_page_still_works(self, client):
        assert client.get("/accounts/login/").status_code == 200


class TestOptionsDescriptionsRemoved:
    """
    Attack-surface reduction: DRF answers OPTIONS with a description of each
    endpoint and its fields. The page is served from the same site as the API,
    so browsers never need OPTIONS, and it is refused.
    """

    @pytest.mark.parametrize(
        "url", ["/api/items/", "/api/transfer/", "/api/app_config/"]
    )
    def test_options_is_refused(self, manager_client, url):
        response = manager_client.options(url)
        assert response.status_code == 405
        assert "actions" not in response.content.decode()


class TestRoutesServedOnce:
    """
    Attack-surface reduction: the app's routes were included twice, once at
    the site root and once under /api/, so every endpoint also answered under
    /api/api/. Each route is now served once, at the address the page uses.
    """

    def test_doubled_api_addresses_are_gone(self, manager_client, make_item):
        make_item()
        assert manager_client.get("/api/api/items/").status_code == 404
        assert manager_client.get("/api/api/app_config/").status_code == 404
        assert manager_client.post("/api/api/transfer/", {}).status_code == 404

    def test_user_details_only_at_the_page_address(self, shop_client):
        assert shop_client.get("/auth/user/").status_code == 404
        assert shop_client.get("/api/auth/user/").status_code == 200

    def test_page_addresses_still_work(self, client, manager, make_item):
        make_item()
        client.force_login(manager)
        assert client.get("/").status_code == 200
        assert client.get("/api/items/").status_code == 200
        assert client.get("/api/app_config/").status_code == 200


class TestApiRootAndFormatSuffixesRemoved:
    """
    Attack-surface reduction: the router added an index of the API at /api/
    and a second address for every list and item ending in a format suffix
    such as .json. The page uses neither, so both are gone.
    """

    def test_api_index_is_gone(self, manager_client):
        assert manager_client.get("/api/").status_code == 404

    def test_format_suffix_addresses_are_gone(self, manager_client, make_item):
        make_item(sku="SKU-1")
        assert manager_client.get("/api/items.json").status_code == 404
        assert manager_client.get("/api/shop_items.json").status_code == 404
        assert manager_client.get("/api/transfer_items.json").status_code == 404
        # Without the suffix route, Django only adds the missing slash, which
        # makes this the address of an item whose SKU is "SKU-1.json" (SKUs
        # may contain dots), so it no longer returns SKU-1.
        response = manager_client.get("/api/items/SKU-1.json", follow=True)
        assert response.status_code in (404, 405)

    def test_lists_still_work(self, manager_client):
        for url in ("/api/items/", "/api/shop_items/", "/api/transfer_items/"):
            assert manager_client.get(url).status_code == 200


class TestUnusedApiActionsRemoved:
    """
    Attack-surface reduction: the API only offers what the page uses. Items:
    list, create, update with PUT and delete; no single-item read and no PATCH.
    Shop stock and transfer requests: the list only, with no single-item
    address at all.
    """

    def test_single_item_read_is_refused(self, manager_client, make_item):
        make_item(sku="SKU-1")
        assert manager_client.get("/api/items/SKU-1/").status_code == 405

    def test_patch_is_refused(self, manager_client, make_item):
        item = make_item(sku="SKU-1", quantity=10)
        response = manager_client.patch(
            "/api/items/SKU-1/", {"sku": "SKU-1", "quantity": 3}, format="json"
        )
        assert response.status_code == 405
        item.refresh_from_db()
        assert item.quantity == 10

    def test_put_and_delete_still_work(self, manager_client, make_item):
        make_item(sku="SKU-1", quantity=10)
        response = manager_client.put(
            "/api/items/SKU-1/", {"sku": "SKU-1", "quantity": 3}, format="json"
        )
        assert response.status_code == 200
        assert manager_client.delete("/api/items/SKU-1/").status_code == 204

    def test_shop_stock_has_no_single_item_address(
        self, shop_client, shop_user, make_item
    ):
        ShopItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-1"), quantity=4
        )
        assert shop_client.get("/api/shop_items/SKU-1/").status_code == 404

    def test_transfer_requests_have_no_single_item_address(
        self, shop_client, shop_user, make_item
    ):
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-1"), quantity=4
        )
        assert shop_client.get("/api/transfer_items/SKU-1/").status_code == 404


class TestPasswordResetPagesRemoved:
    """
    Attack-surface reduction: Django's password reset pages came in with its
    account URLs, but nothing in the app links to them, and they let a
    password be reset by email even when ALLOW_PW_CHANGE is off. Only the
    login, logout and password change pages remain.
    """

    @pytest.mark.parametrize(
        "url",
        [
            "/accounts/password_reset/",
            "/accounts/password_reset/done/",
            "/accounts/reset/MQ/set-password/",
            "/accounts/reset/done/",
        ],
    )
    def test_reset_pages_are_gone(self, client, url):
        assert client.get(url).status_code == 404

    def test_reset_request_sends_no_email(self, client, shop_user, mailoutbox):
        response = client.post(
            "/accounts/password_reset/", {"email": "shop1@example.com"}
        )
        assert response.status_code == 404
        assert len(mailoutbox) == 0

    def test_account_pages_still_work(self, client, shop_user):
        assert client.get("/accounts/login/").status_code == 200
        client.force_login(shop_user)
        assert client.get("/accounts/password_change/").status_code == 200
        assert client.get("/accounts/password_change/done/").status_code == 200
        assert client.post("/accounts/logout/").status_code == 302
