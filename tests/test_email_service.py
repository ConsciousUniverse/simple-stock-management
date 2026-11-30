import logging

import pytest
from django.contrib.auth.models import User

from email_service.email import SendEmail

pytestmark = pytest.mark.django_db


@pytest.fixture
def notifications_enabled(app_config):
    app_config.allow_email_notifications = True
    app_config.save()
    return app_config


@pytest.fixture
def recipient(groups):
    user = User.objects.create_user(
        username="warehouse", password="x", email="warehouse@example.com"
    )
    user.groups.add(groups["receive_mail"])
    return user


@pytest.fixture
def email_log(caplog):
    """
    Capture what the email module writes to the 'django' logger (the logger
    whose records go to the log file). That logger does not pass records up
    to pytest's handler, so the handler is attached to it directly.
    """
    logger = logging.getLogger("django")
    old_level = logger.level
    logger.addHandler(caplog.handler)
    logger.setLevel(logging.DEBUG)
    yield lambda: "\n".join(record.getMessage() for record in caplog.records)
    logger.removeHandler(caplog.handler)
    logger.setLevel(old_level)


def sample_records():
    return [
        {
            "id": 1,
            "item__sku": "SKU-1",
            "item__description": "Widget",
            "item__retail_price": "9.99",
            "quantity": 3,
        }
    ]


class TestEmailValidate:
    def test_valid_address_passes(self, db):
        sender = SendEmail()
        sender.email_validate("someone@example.com")
        assert sender.email_invalid is False

    @pytest.mark.parametrize("bad", ["not-an-email", "@nouser.com", None])
    def test_invalid_address_flags_instance(self, db, bad):
        sender = SendEmail()
        sender.email_validate(bad)
        assert sender.email_invalid is True


class TestSend:
    def kwargs(self, **overrides):
        base = {
            "body_plaintext": "plain body",
            "body_html": "<p>html body</p>",
            "email_to": ["to@example.com"],
            "email_from": "from@example.com",
        }
        base.update(overrides)
        return base

    def test_returns_false_without_bodies_or_recipients(self, notifications_enabled):
        assert SendEmail().send(**self.kwargs(body_plaintext=None)) is False
        assert SendEmail().send(**self.kwargs(body_html=None)) is False
        assert SendEmail().send(**self.kwargs(email_to=[])) is False
        assert SendEmail().send(**self.kwargs(email_to="not-a-list")) is False

    def test_empty_recipient_entries_ignored(self, notifications_enabled, mailoutbox):
        result = SendEmail().send(**self.kwargs(email_to=["", "to@example.com"]))
        assert result is True
        assert len(mailoutbox) == 1
        assert mailoutbox[0].to == ["to@example.com"]

    def test_returns_false_for_invalid_recipient(
        self, notifications_enabled, mailoutbox
    ):
        result = SendEmail().send(**self.kwargs(email_to=["not-an-email"]))
        assert result is False
        assert len(mailoutbox) == 0

    def test_sends_when_notifications_enabled(self, notifications_enabled, mailoutbox):
        result = SendEmail().send(**self.kwargs())
        assert result is True
        assert len(mailoutbox) == 1
        message = mailoutbox[0]
        assert message.subject == SendEmail.DEFAULT_SUBJECT
        assert message.to == ["to@example.com"]
        assert message.body == "plain body"
        assert message.alternatives == [("<p>html body</p>", "text/html")]

    def test_custom_subject_used(self, notifications_enabled, mailoutbox):
        SendEmail().send(**self.kwargs(subject="Custom subject"))
        assert mailoutbox[0].subject == "Custom subject"

    def test_suppressed_when_notifications_disabled(self, app_config, mailoutbox):
        # Returns True (the call 'succeeded') but nothing is sent.
        result = SendEmail().send(**self.kwargs())
        assert result is True
        assert len(mailoutbox) == 0

    def test_switched_off_email_is_not_written_to_the_log(
        self, app_config, mailoutbox, email_log
    ):
        # The email's addresses and text must not end up in the log file;
        # the log only says that no email was sent.
        SendEmail().send(**self.kwargs())
        logged = email_log()
        for text in ("to@example.com", "from@example.com", "plain body", "html body"):
            assert text not in logged
        assert "switched off" in logged


class TestCompose:
    def test_switched_off_notification_is_not_written_to_the_log(
        self, app_config, recipient, shop_user, mailoutbox, email_log
    ):
        result = SendEmail().compose(
            records=sample_records(),
            user=shop_user,
            notification_type=SendEmail.EmailType.STOCK_TRANSFER,
        )
        assert result is True
        assert len(mailoutbox) == 0
        logged = email_log()
        for text in ("warehouse@example.com", shop_user.email, "SKU-1", "Widget"):
            assert text not in logged

    def test_stock_transfer_notification_sent(
        self, notifications_enabled, recipient, shop_user, mailoutbox
    ):
        result = SendEmail().compose(
            records=sample_records(),
            user=shop_user,
            notification_type=SendEmail.EmailType.STOCK_TRANSFER,
        )

        assert result is True
        assert len(mailoutbox) == 1
        message = mailoutbox[0]
        assert message.to == ["warehouse@example.com"]
        assert "SKU-1" in message.body
        assert "Widget" in message.body
        assert shop_user.username in message.body
        html_body = message.alternatives[0][0]
        assert "SKU-1" in html_body

    def test_html_body_escapes_item_fields(
        self, notifications_enabled, recipient, shop_user, mailoutbox
    ):
        # A hostile item description must not be rendered as live markup in
        # the HTML email sent to warehouse managers.
        records = [
            {
                "id": 1,
                "item__sku": "SKU-1",
                "item__description": '<img src=x onerror="alert(1)">',
                "item__retail_price": "9.99",
                "quantity": 3,
            }
        ]
        SendEmail().compose(
            records=records,
            user=shop_user,
            notification_type=SendEmail.EmailType.STOCK_TRANSFER,
        )
        html_body = mailoutbox[0].alternatives[0][0]
        assert '<img src=x onerror' not in html_body
        assert "&lt;img" in html_body

    def test_duplicate_recipient_addresses_deduplicated(
        self, notifications_enabled, recipient, groups, shop_user, mailoutbox
    ):
        twin = User.objects.create_user(
            username="warehouse2", password="x", email="warehouse@example.com"
        )
        twin.groups.add(groups["receive_mail"])

        SendEmail().compose(
            records=sample_records(),
            user=shop_user,
            notification_type=SendEmail.EmailType.STOCK_TRANSFER,
        )

        assert mailoutbox[0].to == ["warehouse@example.com"]

    def test_returns_false_without_recipients(
        self, notifications_enabled, shop_user, mailoutbox
    ):
        result = SendEmail().compose(
            records=sample_records(),
            user=shop_user,
            notification_type=SendEmail.EmailType.STOCK_TRANSFER,
        )
        assert result is False
        assert len(mailoutbox) == 0

    def test_returns_false_for_unknown_notification_type(
        self, notifications_enabled, recipient, shop_user, mailoutbox
    ):
        result = SendEmail().compose(
            records=sample_records(),
            user=shop_user,
            notification_type="something-else",
        )
        assert result is False
        assert len(mailoutbox) == 0
