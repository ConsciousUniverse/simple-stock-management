import logging

import pytest
from django.db import connection
from django.db.models import QuerySet

from stock_manager.models import Item, ShopItem, TransferItem
from stock_manager.views import transfer_to_shop

pytestmark = pytest.mark.django_db


class TestTransferItemEndpoint:
    """POST /api/transfer/ — a shop user requests stock from the warehouse."""

    def test_anonymous_denied(self, api_client, app_config):
        assert api_client.post("/api/transfer/", {}, format="json").status_code == 403

    def test_denied_during_maintenance(self, shop_client, app_config, make_item):
        app_config.edit_lock = True
        app_config.save()
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "1"},
            format="json",
        )
        assert response.status_code == 403
        assert "maintained" in response.json()["detail"]

    def test_non_shop_user_denied(self, manager_client, app_config, make_item):
        make_item()
        response = manager_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "1"},
            format="json",
        )
        assert response.status_code == 403

    @pytest.mark.parametrize("bad_quantity", ["abc", "1.5", None])
    def test_non_integer_quantity_rejected(
        self, shop_client, app_config, make_item, bad_quantity
    ):
        make_item()
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": bad_quantity},
            format="json",
        )
        assert response.status_code == 400
        assert "must be an integer" in response.json()["detail"]

    def test_missing_quantity_rejected(self, shop_client, app_config, make_item):
        make_item()
        response = shop_client.post(
            "/api/transfer/", {"sku": "SKU-1"}, format="json"
        )
        assert response.status_code == 400
        assert "must be an integer" in response.json()["detail"]

    @pytest.mark.parametrize("bad_quantity", ["0", "-3", 0, -3])
    def test_non_positive_quantity_rejected(
        self, shop_client, app_config, make_item, bad_quantity
    ):
        make_item()
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": bad_quantity},
            format="json",
        )
        assert response.status_code == 400
        assert "greater than zero" in response.json()["detail"]

    @pytest.mark.parametrize(
        "bad_quantity",
        ["+5", " 5 ", "5 ", "1_0", "5\n", "\u0665", "5.0", 5.0, True, "1e1", "9" * 5000],
        ids=[
            "plus-sign",
            "spaces",
            "trailing-space",
            "underscore",
            "newline",
            "non-ascii-digit",
            "decimal-string",
            "json-float",
            "json-true",
            "exponent",
            "too-many-digits",
        ],
    )
    def test_quantity_with_anything_but_digits_rejected(
        self, shop_client, shop_user, app_config, make_item, bad_quantity
    ):
        # Some of these used to be read as whole numbers ("+5" as 5, "1_0" as 10).
        make_item(quantity=10)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": bad_quantity},
            format="json",
        )
        assert response.status_code == 400
        assert "must be an integer" in response.json()["detail"]
        assert not TransferItem.objects.filter(shop_user=shop_user).exists()

    def test_quantity_with_leading_zeros_accepted(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "005"},
            format="json",
        )
        assert response.status_code == 200
        assert TransferItem.objects.get(shop_user=shop_user, item=item).quantity == 5

    def test_quantity_accepted_as_json_number(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": 3},
            format="json",
        )
        assert response.status_code == 200
        transfer = TransferItem.objects.get(shop_user=shop_user, item=item)
        assert transfer.quantity == 3

    def test_works_without_admin_config_row(
        self, shop_client, shop_user, make_item, db
    ):
        # A fresh install has no Admin row; transfers must still work.
        item = make_item(quantity=10)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "3"},
            format="json",
        )
        assert response.status_code == 200
        assert TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_unknown_sku_returns_404(self, shop_client, app_config):
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "NOPE", "transfer_quantity": "1"},
            format="json",
        )
        assert response.status_code == 404

    def test_deleted_item_cannot_be_requested(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10, is_active=False)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "3"},
            format="json",
        )
        assert response.status_code == 404
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_insufficient_stock_rejected(self, shop_client, app_config, make_item):
        make_item(quantity=2)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "3"},
            format="json",
        )
        assert response.status_code == 400
        assert "Not enough stock" in response.json()["detail"]

    def test_successful_request_creates_pending_transfer(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "3"},
            format="json",
        )
        assert response.status_code == 200
        transfer = TransferItem.objects.get(shop_user=shop_user, item=item)
        assert transfer.quantity == 3
        assert transfer.ordered is False
        # Warehouse stock is untouched until the manager dispatches.
        item.refresh_from_db()
        assert item.quantity == 10

    def test_repeat_request_amends_pending_quantity(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        for quantity in ("3", "5"):
            shop_client.post(
                "/api/transfer/",
                {"sku": "SKU-1", "transfer_quantity": quantity},
                format="json",
            )
        transfers = TransferItem.objects.filter(shop_user=shop_user, item=item)
        assert transfers.count() == 1
        assert transfers.get().quantity == 5

    def test_simultaneous_first_requests_leave_one_row(
        self, shop_client, shop_user, app_config, make_item, monkeypatch
    ):
        # Two requests for a new item at once both look for a row, find none,
        # and both insert one. The database now refuses the second insert, and
        # that request amends the first request's row instead.
        item = make_item(quantity=10)
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=2)
        real_get = QuerySet.get
        missed = []

        def get_that_misses_the_other_row_once(queryset, *args, **kwargs):
            if queryset.model is TransferItem and not missed:
                missed.append(True)
                raise TransferItem.DoesNotExist
            return real_get(queryset, *args, **kwargs)

        monkeypatch.setattr(QuerySet, "get", get_that_misses_the_other_row_once)
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "5"},
            format="json",
        )
        assert missed
        assert response.status_code == 200
        rows = TransferItem.objects.filter(shop_user=shop_user, item=item)
        assert rows.count() == 1
        assert rows.get().quantity == 5

    def test_already_ordered_item_cannot_be_amended(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=2, ordered=True
        )
        response = shop_client.post(
            "/api/transfer/",
            {"sku": "SKU-1", "transfer_quantity": "4"},
            format="json",
        )
        assert response.status_code == 400
        assert "already been ordered" in response.json()["detail"]


class TestSubmitTransferRequest:
    """POST /api/submit-transfer-request/ — locks in all pending transfers."""

    def test_anonymous_denied(self, api_client, app_config):
        response = api_client.post("/api/submit-transfer-request/", {}, format="json")
        assert response.status_code == 403

    def test_no_pending_items_rejected(self, shop_client, app_config):
        response = shop_client.post("/api/submit-transfer-request/", {}, format="json")
        assert response.status_code == 400
        assert "no outstanding items" in response.json()["detail"]

    def test_denied_during_maintenance(
        self, shop_client, shop_user, app_config, make_item
    ):
        app_config.edit_lock = True
        app_config.save()
        TransferItem.objects.create(shop_user=shop_user, item=make_item(), quantity=1)
        response = shop_client.post("/api/submit-transfer-request/", {}, format="json")
        assert response.status_code == 403

    def test_marks_pending_transfers_as_ordered(
        self, shop_client, shop_user, app_config, make_item
    ):
        pending = TransferItem.objects.create(
            shop_user=shop_user, item=make_item(), quantity=2
        )
        response = shop_client.post("/api/submit-transfer-request/", {}, format="json")
        assert response.status_code == 200
        pending.refresh_from_db()
        assert pending.ordered is True

    def test_works_without_admin_config_row(self, shop_client, shop_user, make_item, db):
        # A fresh install has no Admin row; submitting must still work.
        pending = TransferItem.objects.create(
            shop_user=shop_user, item=make_item(), quantity=2
        )
        response = shop_client.post("/api/submit-transfer-request/", {}, format="json")
        assert response.status_code == 200
        pending.refresh_from_db()
        assert pending.ordered is True

    def test_does_not_touch_other_users_pending_transfers(
        self, shop_client, shop_user, other_shop_user, app_config, make_item
    ):
        other_pending = TransferItem.objects.create(
            shop_user=other_shop_user, item=make_item(sku="OTHER"), quantity=1
        )
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="MINE"), quantity=1
        )
        shop_client.post("/api/submit-transfer-request/", {}, format="json")
        other_pending.refresh_from_db()
        assert other_pending.ordered is False

    def test_sends_notification_email_when_enabled(
        self, shop_client, shop_user, groups, app_config, make_item, mailoutbox
    ):
        from django.contrib.auth.models import User

        recipient = User.objects.create_user(
            username="warehouse", password="x", email="warehouse@example.com"
        )
        recipient.groups.add(groups["receive_mail"])
        app_config.allow_email_notifications = True
        app_config.save()
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-9"), quantity=2
        )

        response = shop_client.post("/api/submit-transfer-request/", {}, format="json")

        assert response.status_code == 200
        assert len(mailoutbox) == 1
        message = mailoutbox[0]
        assert message.to == ["warehouse@example.com"]
        assert "SKU-9" in message.body

    def test_no_email_sent_when_notifications_disabled(
        self, shop_client, shop_user, groups, app_config, make_item, mailoutbox
    ):
        from django.contrib.auth.models import User

        recipient = User.objects.create_user(
            username="warehouse", password="x", email="warehouse@example.com"
        )
        recipient.groups.add(groups["receive_mail"])
        TransferItem.objects.create(shop_user=shop_user, item=make_item(), quantity=2)

        response = shop_client.post("/api/submit-transfer-request/", {}, format="json")

        assert response.status_code == 200
        assert len(mailoutbox) == 0


class TestSubmitTransferRequestOrder:
    """
    The requests are marked as sent before the managers are emailed, so the
    email lists exactly the requests that were sent, and a shop user acting on
    their own page while the email is going out is treated as acting on sent
    requests.
    """

    URL = "/api/submit-transfer-request/"

    @pytest.fixture
    def email_on(self, groups, app_config):
        from django.contrib.auth.models import User

        recipient = User.objects.create_user(
            username="warehouse", password="x", email="warehouse@example.com"
        )
        recipient.groups.add(groups["receive_mail"])
        app_config.allow_email_notifications = True
        app_config.save()
        return app_config

    @staticmethod
    def while_email_goes_out(monkeypatch, action):
        """Run `action` while the notification email is being sent."""
        from email_service.email import SendEmail

        real_compose = SendEmail.compose

        def compose(self, *args, **kwargs):
            action()
            return real_compose(self, *args, **kwargs)

        monkeypatch.setattr(SendEmail, "compose", compose)

    def test_requests_are_marked_sent_before_the_email(
        self, shop_client, shop_user, email_on, make_item, monkeypatch
    ):
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-A"), quantity=1
        )
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-B"), quantity=1
        )
        unsent_while_emailing = []
        self.while_email_goes_out(
            monkeypatch,
            lambda: unsent_while_emailing.append(
                TransferItem.objects.filter(shop_user=shop_user, ordered=False).count()
            ),
        )
        response = shop_client.post(self.URL, {}, format="json")
        assert response.status_code == 200
        assert unsent_while_emailing == [0]

    def test_cancel_while_the_email_goes_out_is_refused(
        self, shop_client, shop_user, email_on, make_item, monkeypatch, mailoutbox
    ):
        from django.core.exceptions import PermissionDenied

        item = make_item(sku="SKU-A")
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=1)
        refused = []

        def cancel():
            try:
                transfer_to_shop(item, shop_user, 0, cancel=True)
            except PermissionDenied:
                refused.append(True)

        self.while_email_goes_out(monkeypatch, cancel)
        response = shop_client.post(self.URL, {}, format="json")
        assert response.status_code == 200
        assert refused == [True]
        assert TransferItem.objects.filter(
            shop_user=shop_user, item=item, ordered=True
        ).exists()
        assert "SKU-A" in mailoutbox[0].body

    def test_request_added_while_the_email_goes_out_stays_unsent(
        self, shop_client, shop_user, email_on, make_item, monkeypatch, mailoutbox
    ):
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-A"), quantity=1
        )
        late = make_item(sku="SKU-LATE")
        self.while_email_goes_out(
            monkeypatch, lambda: transfer_to_shop(late, shop_user, 2)
        )
        response = shop_client.post(self.URL, {}, format="json")
        assert response.status_code == 200
        assert TransferItem.objects.get(shop_user=shop_user, item=late).ordered is False
        assert "SKU-A" in mailoutbox[0].body
        assert "SKU-LATE" not in mailoutbox[0].body

    def test_no_email_when_the_requests_go_before_they_are_marked(
        self, shop_client, shop_user, email_on, make_item, mailoutbox
    ):
        # A request cancelled at the moment the send marks it leaves nothing
        # to send, so no email goes out and the shop user is told so.
        TransferItem.objects.create(
            shop_user=shop_user, item=make_item(sku="SKU-A"), quantity=1
        )
        done = []

        def wrapper(execute, sql, params, many, context):
            if (
                not done
                and sql.lstrip().upper().startswith("UPDATE")
                and "stock_manager_transferitem" in sql
            ):
                done.append(True)
                TransferItem.objects.filter(shop_user=shop_user).delete()
            return execute(sql, params, many, context)

        with connection.execute_wrapper(wrapper):
            response = shop_client.post(self.URL, {}, format="json")
        assert done
        assert response.status_code == 400
        assert "no outstanding items" in response.json()["detail"]
        assert len(mailoutbox) == 0


class TestCompleteTransfer:
    """POST /api/complete-transfer/ — manager dispatch or cancellation."""

    @staticmethod
    def payload(sku="SKU-1", quantity=4, shop_user_id="shop1", cancel="false"):
        return {
            "sku": sku,
            "quantity": quantity,
            "shop_user_id": shop_user_id,
            "cancel": cancel,
        }

    def test_unknown_shop_user_rejected(self, manager_client, app_config):
        response = manager_client.post(
            "/api/complete-transfer/",
            self.payload(shop_user_id="ghost"),
            format="json",
        )
        assert response.status_code == 400
        assert "Shop user not found" in response.json()["detail"]

    def test_non_manager_cannot_dispatch(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = shop_client.post(
            "/api/complete-transfer/", self.payload(), format="json"
        )
        assert response.status_code == 403

    def test_manager_dispatch_moves_stock(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )

        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )

        assert response.status_code == 200
        item.refresh_from_db()
        assert item.quantity == 6
        shop_item = ShopItem.objects.get(shop_user=shop_user, item=item)
        assert shop_item.quantity == 4
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_dispatch_without_a_transfer_request_rejected(
        self, manager_client, shop_user, app_config, make_item
    ):
        # Nothing was requested, so nothing may be dispatched.
        item = make_item(quantity=10)
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )
        assert response.status_code == 400
        assert "already been dispatched or cancelled" in response.json()["detail"]
        item.refresh_from_db()
        assert item.quantity == 10
        assert not ShopItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_same_transfer_cannot_be_dispatched_twice(
        self, manager_client, shop_user, app_config, make_item
    ):
        # A second dispatch, e.g. from a page that has not been refreshed,
        # used to move the stock again.
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        first = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )
        second = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )
        assert first.status_code == 200
        assert second.status_code == 400
        assert "already been dispatched or cancelled" in second.json()["detail"]
        item.refresh_from_db()
        assert item.quantity == 6
        assert ShopItem.objects.get(shop_user=shop_user, item=item).quantity == 4

    def test_unsubmitted_transfer_cannot_be_dispatched(
        self, manager_client, shop_user, app_config, make_item
    ):
        # The shop user has not sent this request yet, so it is not ready to
        # dispatch.
        item = make_item(quantity=10)
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=4)
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )
        assert response.status_code == 400
        assert "not been submitted" in response.json()["detail"]
        item.refresh_from_db()
        assert item.quantity == 10
        assert not ShopItem.objects.filter(shop_user=shop_user, item=item).exists()
        assert TransferItem.objects.filter(
            shop_user=shop_user, item=item, ordered=False
        ).exists()

    @pytest.mark.parametrize("recipient", ["manager", "plain_user"])
    def test_dispatch_to_non_shop_user_rejected(
        self, request, manager_client, app_config, make_item, recipient
    ):
        # Only shop users hold shop stock, even if a request exists for
        # someone else (e.g. a user since moved out of the shop_users group).
        user = request.getfixturevalue(recipient)
        item = make_item(quantity=10)
        TransferItem.objects.create(shop_user=user, item=item, quantity=4, ordered=True)
        response = manager_client.post(
            "/api/complete-transfer/",
            self.payload(quantity=4, shop_user_id=user.username),
            format="json",
        )
        assert response.status_code == 400
        assert "only be dispatched to shop users" in response.json()["detail"]
        item.refresh_from_db()
        assert item.quantity == 10
        assert not ShopItem.objects.filter(shop_user=user, item=item).exists()
        assert TransferItem.objects.filter(shop_user=user, item=item).exists()

    def test_dispatch_refused_mid_transaction_keeps_the_request(
        self, shop_user, app_config, make_item
    ):
        # The request is used up in the same transaction that moves the
        # stock, so a dispatch that fails part way leaves it pending.
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        # Stock falls after the item was read, so only the guarded update fails.
        Item.objects.filter(pk=item.pk).update(quantity=2)
        with pytest.raises(ValueError, match="Not enough stock"):
            transfer_to_shop(
                item=item,
                shop_user=shop_user.id,
                transfer_quantity=4,
                complete=True,
                manager=True,
            )
        assert TransferItem.objects.filter(shop_user=shop_user, item=item).exists()
        item.refresh_from_db()
        assert item.quantity == 2
        assert not ShopItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_dispatch_rejects_negative_quantity(
        self, manager_client, shop_user, app_config, make_item
    ):
        # A negative dispatch quantity would otherwise *inflate* warehouse
        # stock and reduce shop stock.
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=-5), format="json"
        )
        assert response.status_code == 400
        item.refresh_from_db()
        assert item.quantity == 10
        assert not ShopItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_dispatch_rejects_zero_quantity(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=0), format="json"
        )
        assert response.status_code == 400
        item.refresh_from_db()
        assert item.quantity == 10

    def test_dispatch_rejects_non_integer_quantity(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity="abc"), format="json"
        )
        assert response.status_code == 400
        assert "integer" in response.json()["detail"].lower()
        item.refresh_from_db()
        assert item.quantity == 10

    @pytest.mark.parametrize(
        "bad_quantity",
        ["+4", " 4 ", "4_0", "4\n", "\u0664", "4.0", 4.0, True],
        ids=[
            "plus-sign",
            "spaces",
            "underscore",
            "newline",
            "non-ascii-digit",
            "decimal-string",
            "json-float",
            "json-true",
        ],
    )
    def test_dispatch_quantity_with_anything_but_digits_rejected(
        self, manager_client, shop_user, app_config, make_item, bad_quantity
    ):
        # "4_0" used to dispatch 40 units.
        item = make_item(quantity=50)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/",
            self.payload(quantity=bad_quantity),
            format="json",
        )
        assert response.status_code == 400
        assert "positive integer" in response.json()["detail"]
        item.refresh_from_db()
        assert item.quantity == 50
        assert TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_dispatch_accumulates_existing_shop_stock(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        ShopItem.objects.create(shop_user=shop_user, item=item, quantity=2)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )

        manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )

        shop_item = ShopItem.objects.get(shop_user=shop_user, item=item)
        assert shop_item.quantity == 6

    def test_dispatch_more_than_stock_rejected(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=3)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )
        assert response.status_code == 400
        assert "Not enough stock" in response.json()["detail"]
        item.refresh_from_db()
        assert item.quantity == 3

    def test_unknown_sku_returns_404(self, manager_client, shop_user, app_config):
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(sku="NOPE"), format="json"
        )
        assert response.status_code == 404

    def test_deleted_item_cannot_be_dispatched(
        self, manager_client, shop_user, app_config, make_item
    ):
        # A request left over from before the item was deleted.
        item = make_item(quantity=10, is_active=False)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )
        assert response.status_code == 404
        item.refresh_from_db()
        assert item.quantity == 10
        assert not ShopItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_request_for_deleted_item_can_still_be_cancelled(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10, is_active=False)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(cancel="true"), format="json"
        )
        assert response.status_code == 200
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_shop_user_can_cancel_own_pending_transfer(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=4)

        response = shop_client.post(
            "/api/complete-transfer/", self.payload(cancel="true"), format="json"
        )

        assert response.status_code == 200
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()
        # Cancelling never moves stock.
        item.refresh_from_db()
        assert item.quantity == 10
        assert not ShopItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_shop_user_cannot_cancel_submitted_transfer_by_default(
        self, shop_client, shop_user, app_config, make_item
    ):
        # Once sent, the manager may already be dispatching it; the page
        # greys the button out, and the API refuses too.
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = shop_client.post(
            "/api/complete-transfer/", self.payload(cancel="true"), format="json"
        )
        assert response.status_code == 403
        assert "contact the warehouse manager" in response.json()["detail"]
        assert TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_shop_user_can_cancel_submitted_transfer_when_allowed(
        self, shop_client, shop_user, app_config, make_item
    ):
        app_config.allow_shop_user_cancellations = True
        app_config.save()
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = shop_client.post(
            "/api/complete-transfer/", self.payload(cancel="true"), format="json"
        )
        assert response.status_code == 200
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_manager_can_cancel_submitted_transfer(
        self, manager_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(cancel="true"), format="json"
        )
        assert response.status_code == 200
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    @pytest.mark.parametrize(
        "cancel", [True, "True"], ids=["json-boolean", "capitalised-string"]
    )
    def test_manager_cancel_accepts_boolean_flag(
        self, manager_client, shop_user, app_config, make_item, cancel
    ):
        # A JSON boolean cancel flag used to be read as a dispatch, moving the stock.
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(cancel=cancel), format="json"
        )
        assert response.status_code == 200
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()
        item.refresh_from_db()
        assert item.quantity == 10
        assert not ShopItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_shop_user_cancel_accepts_json_boolean(
        self, shop_client, shop_user, app_config, make_item
    ):
        item = make_item(quantity=10)
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=4)
        response = shop_client.post(
            "/api/complete-transfer/", self.payload(cancel=True), format="json"
        )
        assert response.status_code == 200
        assert not TransferItem.objects.filter(shop_user=shop_user, item=item).exists()

    def test_cancel_of_nonexistent_transfer_rejected(
        self, manager_client, shop_user, app_config, make_item, caplog
    ):
        # A transfer that has gone cannot be cancelled; the message says so,
        # and it is not logged as an unexpected error.
        make_item(quantity=10)
        with caplog.at_level(logging.ERROR):
            response = manager_client.post(
                "/api/complete-transfer/", self.payload(cancel="true"), format="json"
            )
        assert response.status_code == 400
        assert "nothing to cancel" in response.json()["detail"]
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]

    @staticmethod
    def just_before_cancel_delete(action):
        """
        Run `action` once, immediately before the next DELETE on the transfer
        requests table, as if another worker's send or dispatch landed in the
        middle of a cancel.
        """
        done = []

        def wrapper(execute, sql, params, many, context):
            if (
                not done
                and sql.lstrip().upper().startswith("DELETE")
                and "stock_manager_transferitem" in sql
            ):
                done.append(True)
                action()
            return execute(sql, params, many, context)

        return connection.execute_wrapper(wrapper), done

    def test_cancel_overtaken_by_dispatch_does_not_report_success(
        self, shop_client, shop_user, app_config, make_item
    ):
        # A cancel and a dispatch of the same sent request at the same moment:
        # the dispatch takes the request just before the cancel deletes it.
        # The stock has moved, so the cancel must not say it cancelled it.
        app_config.allow_shop_user_cancellations = True
        app_config.save()
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )

        def dispatch():
            transfer_to_shop(
                item=item,
                shop_user=shop_user.id,
                transfer_quantity=4,
                complete=True,
                manager=True,
            )

        overlap, done = self.just_before_cancel_delete(dispatch)
        with overlap:
            response = shop_client.post(
                "/api/complete-transfer/", self.payload(cancel="true"), format="json"
            )
        assert done
        assert response.status_code == 400
        assert "nothing to cancel" in response.json()["detail"]
        assert ShopItem.objects.get(shop_user=shop_user, item=item).quantity == 4

    def test_cancel_overtaken_by_send_keeps_the_request(
        self, shop_client, shop_user, app_config, make_item
    ):
        # A shop user's cancel and their own send at the same moment: the send
        # marks the request as sent just before the cancel deletes it. Shop
        # users may not cancel a sent request here, so it must stay.
        item = make_item(quantity=10)
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=4)

        def send():
            TransferItem.objects.filter(shop_user=shop_user, ordered=False).update(
                ordered=True
            )

        overlap, done = self.just_before_cancel_delete(send)
        with overlap:
            response = shop_client.post(
                "/api/complete-transfer/", self.payload(cancel="true"), format="json"
            )
        assert done
        assert response.status_code == 403
        assert TransferItem.objects.filter(
            shop_user=shop_user, item=item, ordered=True
        ).exists()

    def test_manager_can_dispatch_during_maintenance(
        self, manager_client, shop_user, app_config, make_item
    ):
        app_config.edit_lock = True
        app_config.save()
        item = make_item(quantity=10)
        TransferItem.objects.create(
            shop_user=shop_user, item=item, quantity=4, ordered=True
        )
        response = manager_client.post(
            "/api/complete-transfer/", self.payload(quantity=4), format="json"
        )
        assert response.status_code == 200
        item.refresh_from_db()
        assert item.quantity == 6

    def test_shop_user_cannot_cancel_during_maintenance(
        self, shop_client, shop_user, app_config, make_item
    ):
        app_config.edit_lock = True
        app_config.save()
        item = make_item(quantity=10)
        TransferItem.objects.create(shop_user=shop_user, item=item, quantity=4)
        response = shop_client.post(
            "/api/complete-transfer/", self.payload(cancel="true"), format="json"
        )
        assert response.status_code == 400
        assert TransferItem.objects.filter(shop_user=shop_user, item=item).exists()
