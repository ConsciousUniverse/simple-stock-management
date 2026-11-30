from django.db import models
from django.contrib.auth.models import User
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.core.validators import MaxValueValidator, MinValueValidator

# Override the __str__ method of the User model to return the username
User.add_to_class("__str__", lambda self: self.username)

DEFAULT_MAX_UPLOAD_SIZE_MB = 2

# The largest stock quantity the app accepts: the most an integer column
# holds on Django's other databases. SQLite goes higher, but spreadsheets
# store numbers as floating point, which keeps whole numbers exact only up to
# about 9 quadrillion, so larger values would not survive an export and
# re-import.
MAX_QUANTITY = 2_147_483_647


class Admin(models.Model):
    edit_lock = models.BooleanField(default=False)
    allow_uploads = models.BooleanField(default=False)
    allow_upload_deletions = models.BooleanField(default=False)
    # Loading a spreadsheet takes roughly 85 times its file size in memory
    # (measured with openpyxl), so larger uploads are refused before they are
    # opened, to keep a server with little memory responsive.
    max_upload_size_mb = models.PositiveIntegerField(
        default=DEFAULT_MAX_UPLOAD_SIZE_MB,
        validators=[MinValueValidator(1)],
        verbose_name="Maximum upload size (MB)",
        help_text="The largest spreadsheet a manager can upload. Loading a spreadsheet takes roughly 85 times its file size in memory, so keep this low on a server with little memory.",
    )
    allow_email_notifications = models.BooleanField(default=False)
    allow_shop_user_cancellations = models.BooleanField(
        default=False,
        help_text="Let shop users cancel transfer requests they have already sent. Managers can always cancel.",
    )
    records_per_page = models.IntegerField(default=25, validators=[MinValueValidator(1)])

    class Meta:
        verbose_name = "App Configuration"
        verbose_name_plural = "App Configuration"

    # The accessors below must not assume the configuration row exists yet
    # (e.g. on a fresh install); they fall back to the field defaults.

    @staticmethod
    def is_edit_locked():
        config = Admin.objects.first()
        return config.edit_lock if config else False

    @staticmethod
    def is_allow_updoads():
        config = Admin.objects.first()
        return config.allow_uploads if config else False

    @staticmethod
    def is_allow_upload_deletions():
        config = Admin.objects.first()
        return config.allow_upload_deletions if config else False

    @staticmethod
    def is_allow_email_notifications():
        config = Admin.objects.first()
        return config.allow_email_notifications if config else False

    @staticmethod
    def is_allow_shop_user_cancellations():
        config = Admin.objects.first()
        return config.allow_shop_user_cancellations if config else False

    @staticmethod
    def get_records_per_page():
        config = Admin.objects.first()
        return config.records_per_page if config else 25

    @staticmethod
    def get_max_upload_size_mb():
        config = Admin.objects.first()
        return config.max_upload_size_mb if config else DEFAULT_MAX_UPLOAD_SIZE_MB

    def __str__(self):
        return f"Configuration Options"


class Item(models.Model):
    sku = models.CharField(primary_key=True, unique=True, editable=True, max_length=100)
    description = models.CharField(max_length=250)
    retail_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.IntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(MAX_QUANTITY)]
    )
    last_updated = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)  # Soft-delete flag

    def __str__(self):
        return f"{self.sku} ({'Active' if self.is_active else 'Inactive'})"

    def save(self, *args, **kwargs):
        """
        Coerce retail_price to a Decimal with 2 decimal places and validate.
        This handles Decimal representations that may use scientific notation
        (e.g. '0E-2') by converting to a fixed-point string before regex check.
        """
        try:
            dec = Decimal(self.retail_price)
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Retail price must be a valid number.")

        # Quantize to two decimal places using HALF_UP rounding
        dec = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Use a fixed-point string representation for validation (avoids scientific notation)
        dec_str = format(dec, 'f')
        if not re.match(r"^\d+(\.\d{1,2})?$", dec_str):
            raise ValueError(
                "Retail price must be a valid number with up to 2 decimal places."
            )

        self.retail_price = dec
        super().save(*args, **kwargs)


class ShopItem(models.Model):
    shop_user = models.ForeignKey(
        User, on_delete=models.CASCADE
    )  # Relates item to a User
    item = models.ForeignKey(
        Item, on_delete=models.SET_NULL, null=True, blank=True
    )  # Relates ShopItem to Item, allows null if Item is deleted
    quantity = models.IntegerField(default=0)
    last_updated = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = (
            "shop_user",
            "item",
        )  # Ensure unique combination of shop_user and item

    def __str__(self):
        return f"{self.shop_user.username} - {self.item.sku if self.item else 'Item Deleted'}"


class TransferItem(models.Model):
    shop_user = models.ForeignKey(
        User, on_delete=models.CASCADE
    )  # Relates item to a User
    item = models.ForeignKey(
        Item, on_delete=models.CASCADE
    )  # Relates TransferItem to Item without a default value
    quantity = models.IntegerField(default=0)
    ordered = models.BooleanField(default=False)
    last_updated = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            # One transfer request per shop user and item: a repeat request
            # amends the existing one, and two simultaneous first requests
            # cannot both insert a row.
            models.UniqueConstraint(
                fields=["shop_user", "item"],
                name="transferitem_unique_shop_user_item",
            )
        ]

    def __str__(self):
        return f"{self.shop_user.username} - {self.item.sku}"
