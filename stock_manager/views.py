import logging
import re
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from rest_framework import mixins, viewsets
from rest_framework.permissions import IsAuthenticated, AllowAny
from .models import MAX_QUANTITY, Item, ShopItem, TransferItem, Admin
from .serializers import ItemSerializer, ShopItemSerializer, TransferItemSerializer
from .pagination import CustomPagination
from django.contrib.auth.models import User  # For accessing the User model
from django.core.exceptions import PermissionDenied
from rest_framework.response import (
    Response,
)  # For returning HTTP responses in REST framework
from rest_framework.decorators import api_view, permission_classes
from django.db.models.functions import Lower, Cast
from rest_framework import status
from django.views.decorators.csrf import ensure_csrf_cookie
from django.db import transaction
from django.db.models import IntegerField, Q, F
from email_service.email import SendEmail
from .utils import SpreadsheetTools
from natsort import natsorted

logger = logging.getLogger(__name__)


def allowed_ordering(request, allowed):
    """
    Return the requested sort order if it names one of the allowed columns,
    with an optional leading minus for descending; otherwise None, so the list
    keeps its default order. Sorting by any other field, such as one reached
    through another table, would let a user work out data from records they
    cannot see, and an unknown field would cause a server error.
    """
    ordering = request.query_params.get("ordering")
    if ordering and ordering.removeprefix("-") in allowed:
        return ordering
    return None


# API View
class ItemViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    # Only what the page uses: list, create, update with PUT and delete. There
    # is no single-item read, and PATCH is refused.
    http_method_names = ["get", "post", "put", "delete"]
    queryset = Item.objects.filter(is_active=True)
    serializer_class = ItemSerializer
    lookup_field = "sku"
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination
    # The columns the page sorts by; any other ordering value is ignored.
    ordering_fields = ("sku", "description", "retail_price", "quantity")

    def get_queryset(self):
        queryset = Item.objects.filter(is_active=True)
        search_query = self.request.query_params.get("search", None)
        if search_query:
            queryset = queryset.filter(
                Q(description__icontains=search_query) | Q(sku__icontains=search_query)
            )  # 🔍 Search filter
        ordering = allowed_ordering(self.request, self.ordering_fields)
        if ordering:
            if ordering.lstrip('-') == "sku":
                items = list(queryset)
                reverse = ordering.startswith('-')
                items = natsorted(items, key=lambda x: x.sku, reverse=reverse)
                return items
            if ordering.startswith("-"):
                field = ordering[1:]
                if field == "quantity":
                    queryset = queryset.order_by(Cast(field, IntegerField()).desc())
                else:
                    queryset = queryset.order_by(Lower(field)).reverse()
            else:
                if ordering == "quantity":
                    queryset = queryset.order_by(Cast(ordering, IntegerField()))
                else:
                    queryset = queryset.order_by(Lower(ordering))
        else:
            queryset = queryset.order_by("last_updated").reverse()
        return queryset

    def create(self, request, *args, **kwargs):
        if not request.user.groups.filter(name="managers").exists():
            return Response(
                {"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN
            )
        sku = request.data.get("sku")
        if sku:
            try:
                item = Item.objects.get(sku=sku)
                if not item.is_active:
                    # Reactivate and update fields
                    serializer = ItemSerializer(item, data=request.data, partial=True)
                    if serializer.is_valid():
                        serializer.save(is_active=True)
                        return Response(serializer.data, status=status.HTTP_200_OK)
                    else:
                        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
                else:
                    return Response({"detail": "Item with this SKU already exists."}, status=status.HTTP_400_BAD_REQUEST)
            except Item.DoesNotExist:
                pass
        return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        if not request.user.groups.filter(name="managers").exists():
            return Response(
                {"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN
            )
        sku = request.data.get("sku")
        try:
            item = Item.objects.get(sku=sku)
            if not item.is_active:
                serializer = ItemSerializer(item, data=request.data, partial=True)
                if serializer.is_valid():
                    serializer.save(is_active=True)
                    return Response(serializer.data, status=status.HTTP_200_OK)
                else:
                    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        except Item.DoesNotExist:
            return Response(
                {"error": "Item not found."}, status=status.HTTP_404_NOT_FOUND
            )
        serializer = ItemSerializer(item, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_200_OK)
        else:
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def destroy(self, request, *args, **kwargs):
        if not request.user.groups.filter(name="managers").exists():
            return Response(
                {"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN
            )
        sku = kwargs.get("sku")
        try:
            item = Item.objects.get(sku=sku)
            with transaction.atomic():
                item.is_active = False
                item.save()
                # A deleted item can no longer be dispatched, so its pending
                # transfer requests go with it.
                TransferItem.objects.filter(item=item).delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Item.DoesNotExist:
            return Response({"error": "Item not found."}, status=status.HTTP_404_NOT_FOUND)


class ShopItemViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    # List only: shop stock is only ever moved via the transfer/complete
    # endpoints, and the page reads the whole list, so this collection exposes
    # no write verbs and no single-item address.
    http_method_names = ["get"]
    queryset = ShopItem.objects.all()
    serializer_class = ShopItemSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination
    # The columns the page sorts by; any other ordering value is ignored.
    ordering_fields = (
        "sku",
        "item__sku",
        "item__description",
        "item__retail_price",
        "quantity",
    )

    def get_queryset(self):
        queryset = ShopItem.objects.filter(shop_user=self.request.user).exclude(item=None)
        search_query = self.request.query_params.get("search", None)
        if search_query:
            queryset = queryset.filter(
                Q(item__description__icontains=search_query)
                | Q(item__sku__icontains=search_query)
            )  # 🔍 Search filter
        ordering = allowed_ordering(self.request, self.ordering_fields)
        if ordering:
            if ordering.lstrip('-') == "sku":
                items = list(queryset)
                reverse = ordering.startswith('-')
                items = natsorted(items, key=lambda x: x.item.sku if x.item else '', reverse=reverse)
                return items
            if ordering.startswith("-"):
                field = ordering[1:]
                if field == "quantity":
                    queryset = queryset.order_by(Cast(field, IntegerField()).desc())
                else:
                    queryset = queryset.order_by(Lower(field)).reverse()
            else:
                if ordering == "quantity":
                    queryset = queryset.order_by(Cast(ordering, IntegerField()))
                else:
                    queryset = queryset.order_by(Lower(ordering))
        else:
            # Deterministic default ordering keeps pagination stable.
            queryset = queryset.order_by("-last_updated")
        return queryset


class TransferItemViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    # List only: transfers are created via /api/transfer/ and dispatched or
    # cancelled via /api/complete-transfer/, and the page reads the whole
    # list, so this collection exposes no write verbs and no single-item
    # address.
    http_method_names = ["get"]
    queryset = TransferItem.objects.all()
    serializer_class = TransferItemSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = CustomPagination
    # The columns the page sorts by; any other ordering value is ignored.
    ordering_fields = (
        "sku",
        "shop_user__username",
        "item__sku",
        "item__description",
        "quantity",
    )

    def get_queryset(self):
        user = self.request.user
        if user.groups.filter(name="managers").exists():
            queryset = TransferItem.objects.filter(ordered=True)
        else:
            queryset = TransferItem.objects.filter(shop_user=user)
        search_query = self.request.query_params.get("search", None)
        if search_query:
            queryset = queryset.filter(
                Q(item__description__icontains=search_query)
                | Q(item__sku__icontains=search_query)
            )  # 🔍 Search filter
        ordering = allowed_ordering(self.request, self.ordering_fields)
        if ordering:
            if ordering.lstrip('-') == "sku":
                items = list(queryset)
                reverse = ordering.startswith('-')
                items = natsorted(items, key=lambda x: x.item.sku, reverse=reverse)
                return items
            if ordering.startswith("-"):
                field = ordering[1:]
                if field == "quantity":
                    queryset = queryset.order_by(Cast(field, IntegerField()).desc())
                else:
                    queryset = queryset.order_by(Lower(field)).reverse()
            else:
                if ordering == "quantity":
                    queryset = queryset.order_by(Cast(ordering, IntegerField()))
                else:
                    queryset = queryset.order_by(Lower(ordering))
        else:
            # Deterministic default ordering keeps pagination stable.
            queryset = queryset.order_by("-last_updated")
        return queryset


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def set_edit_lock_status(request):
    if not request.user.groups.filter(name="managers").exists():
        return Response(
            {"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN
        )

    edit_lock_status = request.data.get("edit_lock_status", False)
    # Accept a JSON boolean, or "true" / "false" sent as a string in any case.
    if isinstance(edit_lock_status, str) and edit_lock_status.lower() in (
        "true",
        "false",
    ):
        edit_lock_status = edit_lock_status.lower() == "true"
    if not isinstance(edit_lock_status, bool):
        return Response(
            {"detail": "Maintenance mode must be set to true or false."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    admin, created = Admin.objects.get_or_create(id=1)
    admin.edit_lock = edit_lock_status
    admin.save()
    return Response(
        {"edit_lock": admin.edit_lock},
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_edit_lock_status(request):
    return Response({"edit_lock": Admin.is_edit_locked()})


# Main Page View
@ensure_csrf_cookie
@login_required
def index(request):
    return render(request, "index.html")


@api_view(["GET"])
def get_user(request):
    # Ensure the user is authenticated
    if not request.user.is_authenticated:
        return Response(
            {"detail": "Authentication credentials were not provided."}, status=401
        )

    user = request.user
    return Response(
        {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "groups": list(user.groups.values_list("name", flat=True)),
        }
    )


def parse_quantity(value):
    """
    Read a quantity sent as a JSON whole number, or as a string made only of
    the digits 0-9 (an optional leading minus sign is read too, so callers can
    reject it as not above zero). Anything else, such as "+5", " 5 ", "1_0",
    "5.0" or true, gives None.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value):
        try:
            return int(value)
        except ValueError:  # more digits than Python will convert
            return None
    return None


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def transfer_item(request):
    if Admin.is_edit_locked():
        logger.debug("Transfer attempt while update mode is enabled.")
        return Response(
            {
                "detail": "Transfers are disabled as the warehouse is being maintained. Please try again later."
            },
            status=status.HTTP_403_FORBIDDEN,
        )
    if not request.user.groups.filter(name="shop_users").exists():
        logger.debug("Permission denied: user is not in shop_users group.")
        return Response(
            {"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN
        )
    sku = request.data.get("sku")
    # Accept the quantity as either a JSON number or a string of digits.
    transfer_quantity = parse_quantity(request.data.get("transfer_quantity"))
    if transfer_quantity is None:
        logger.debug("Invalid transfer quantity: not an integer.")
        return Response(
            {"detail": "Transfer quantity must be an integer."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if transfer_quantity <= 0:
        logger.debug("Invalid transfer quantity: less than or equal to zero.")
        return Response(
            {"detail": "Transfer quantity must be greater than zero."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        # A deleted item cannot be requested.
        item = Item.objects.get(sku=sku, is_active=True)
        transfer_to_shop(item, request.user, transfer_quantity)
    except Item.DoesNotExist:
        logger.debug("Item not found: sku=%s", sku)
        return Response({"detail": "Item not found."}, status=status.HTTP_404_NOT_FOUND)
    except (ValueError, LookupError) as e:
        # Intentional, user-facing business-rule messages.
        logger.debug("Transfer rejected: %s", str(e))
        return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        # Do not leak unexpected internal error detail to the client.
        logger.error("Unexpected error during transfer.", exc_info=True)
        return Response(
            {"detail": "An unexpected error occurred while processing the transfer."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response({"detail": "Transfer successful."}, status=status.HTTP_200_OK)


def transfer_to_shop(
    item, shop_user, transfer_quantity, complete=False, cancel=False, manager=False
):
    if Admin.is_edit_locked() and not manager:
        raise ValueError(
            "Transfers are disabled as the warehouse is being maintained. Please try again later."
        )
    if cancel:
        # Once a request has been sent, the manager may be emailed and dispatch
        # it before seeing a cancellation, so shop users may only cancel a sent
        # request if the app configuration allows it. Managers always can. The
        # cancel is a single conditional delete, so a send or a dispatch that
        # lands at the same moment is settled by the database, not by a read
        # that may already be out of date.
        requests = TransferItem.objects.filter(item=item, shop_user=shop_user)
        only_unsent = not manager and not Admin.is_allow_shop_user_cancellations()
        deleted, _ = (
            requests.filter(ordered=False) if only_unsent else requests
        ).delete()
        if not deleted:
            if only_unsent and requests.filter(ordered=True).exists():
                raise PermissionDenied(
                    "This item has already been ordered and is awaiting dispatch. Please contact the warehouse manager if you wish to cancel your order."
                )
            raise LookupError(
                "There is nothing to cancel; this transfer has already been dispatched or cancelled."
            )
    else:
        transfer_quantity = int(transfer_quantity)
        if transfer_quantity <= 0:
            raise ValueError("Transfer quantity must be greater than zero.")
        if transfer_quantity > MAX_QUANTITY:
            raise ValueError(
                f"Transfer quantity must be no more than {MAX_QUANTITY}."
            )
        if item.quantity < transfer_quantity:
            raise ValueError("Not enough stock to transfer")
        if not complete:
            xfer_item, created = TransferItem.objects.get_or_create(
                shop_user=shop_user, item=item
            )
            if xfer_item.ordered:
                raise LookupError(
                    "This item has already been ordered and is awaiting dispatch. Please contact the warehouse manager if you wish to amend your order."
                )
            xfer_item.quantity = transfer_quantity
            xfer_item.save()
        else:
            # Dispatch: move stock from the warehouse to the shop. The
            # submitted transfer request is used up first, in the same
            # transaction, so a request that does not exist, has not been
            # submitted yet, or was already dispatched (e.g. from a page that
            # has not been refreshed) cannot move stock. The warehouse
            # decrement is a single conditional UPDATE, so two concurrent
            # dispatches cannot oversell (guards against a check-then-update
            # race).
            shop_user = User.objects.get(id=shop_user)
            if not shop_user.groups.filter(name="shop_users").exists():
                raise ValueError("Stock can only be dispatched to shop users.")
            with transaction.atomic():
                claimed, _ = TransferItem.objects.filter(
                    item=item, shop_user=shop_user, ordered=True
                ).delete()
                if not claimed:
                    if TransferItem.objects.filter(
                        item=item, shop_user=shop_user
                    ).exists():
                        raise LookupError(
                            "This transfer request has not been submitted yet, so it cannot be dispatched."
                        )
                    raise LookupError(
                        "There is no transfer request to dispatch; it has already been dispatched or cancelled."
                    )
                rows = Item.objects.filter(
                    pk=item.pk, quantity__gte=transfer_quantity
                ).update(quantity=F("quantity") - transfer_quantity)
                if not rows:
                    raise ValueError("Not enough stock to transfer")
                shop_item, _ = ShopItem.objects.get_or_create(
                    item=item, shop_user=shop_user
                )
                # The shop's stock may not go past the largest quantity the
                # app stores; refusing here undoes the whole dispatch.
                added = ShopItem.objects.filter(
                    pk=shop_item.pk, quantity__lte=MAX_QUANTITY - transfer_quantity
                ).update(quantity=F("quantity") + transfer_quantity)
                if not added:
                    raise ValueError(
                        f"The shop would then hold more than {MAX_QUANTITY} of this item, the most the app can store."
                    )
            item.refresh_from_db()


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def submit_transfer_request(request):
    try:
        if not Admin.is_edit_locked():
            # Mark the requests as sent before emailing the managers, so the
            # email lists exactly the requests that were marked, and a cancel,
            # amendment or new request made while the email is going out is
            # handled as it would be after any send.
            unsent_ids = list(
                TransferItem.objects.filter(
                    shop_user=request.user.id, ordered=False
                ).values_list("id", flat=True)
            )
            marked = TransferItem.objects.filter(
                id__in=unsent_ids, ordered=False
            ).update(ordered=True)
            if marked:
                SendEmail().compose(
                    records=list(
                        TransferItem.objects.filter(
                            id__in=unsent_ids, ordered=True
                        ).values(
                            "id",
                            "item__sku",
                            "item__description",
                            "item__retail_price",
                            "quantity",
                        )
                    ),
                    user=request.user,
                    notification_type=SendEmail.EmailType.STOCK_TRANSFER,
                )
            else:
                return Response(
                    {"detail": "There were no outstanding items to request!"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            return Response(
                {
                    "detail": "Transfers cannot proceed while the warehouse is under maintenance. Please try again later."
                },
                status=status.HTTP_403_FORBIDDEN,
            )
    except Exception:
        # Do not leak unexpected internal error detail to the client.
        logger.error("Unexpected error while submitting transfer.", exc_info=True)
        return Response(
            {"detail": "An unexpected error occurred while submitting the transfer request."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        {"detail": "Transfer successfully submitted."}, status=status.HTTP_200_OK
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def complete_transfer(request):
    sku = request.data.get("sku")
    quantity = request.data.get("quantity")
    shop_user_id = request.data.get("shop_user_id")
    cancel = str(request.data.get("cancel")).lower() == "true"
    try:
        shop_user = User.objects.get(username=shop_user_id)
        shop_user_id = shop_user.id
    except User.DoesNotExist:
        logger.debug("User does not exist!")
        return Response(
            {"detail": "Shop user not found."}, status=status.HTTP_400_BAD_REQUEST
        )
    is_manager = request.user.groups.filter(name="managers").exists()
    if not is_manager:
        # Non-managers may only cancel, and only their own transfers. The
        # shop_user_id in the request body must not let one shop user act on
        # another's pending transfers.
        if not cancel:
            return Response(
                {"detail": "Permission denied. User is not in managers group."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if shop_user != request.user:
            return Response(
                {"detail": "Permission denied. You may only cancel your own transfers."},
                status=status.HTTP_403_FORBIDDEN,
            )
    if not cancel:
        # Dispatch requires a valid positive quantity; a negative value would
        # otherwise inflate warehouse stock.
        quantity = parse_quantity(quantity)
        if quantity is None or quantity <= 0:
            return Response(
                {"detail": "Quantity must be a positive integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    try:
        # A deleted item cannot be dispatched, but a request left over for one
        # can still be cancelled.
        if cancel:
            item = Item.objects.get(sku=sku)
        else:
            item = Item.objects.get(sku=sku, is_active=True)
        transfer_to_shop(
            manager=is_manager,
            item=item,
            shop_user=shop_user_id,
            transfer_quantity=quantity,
            complete=True,
            cancel=cancel,
        )
    except Item.DoesNotExist:
        logger.debug("Item not found: sku=%s", sku)
        return Response({"detail": "Item not found."}, status=status.HTTP_404_NOT_FOUND)
    except PermissionDenied as e:
        logger.debug("Transfer action refused: %s", str(e))
        return Response({"detail": str(e)}, status=status.HTTP_403_FORBIDDEN)
    except (ValueError, LookupError) as e:
        # Intentional, user-facing business-rule messages.
        logger.debug("Transfer action rejected: %s", str(e))
        return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        # Do not leak unexpected internal error detail to the client.
        logger.error("Unexpected error during transfer action.", exc_info=True)
        return Response(
            {"detail": "An unexpected error occurred while processing the transfer action."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        {"detail": "Transfer action successful."}, status=status.HTTP_200_OK
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def app_config(request):
    config = Admin.objects.first()
    return Response({
        "records_per_page": config.records_per_page if config else 25,
        "allow_upload_deletions": config.allow_upload_deletions if config else False,
        "allow_shop_user_cancellations": (
            config.allow_shop_user_cancellations if config else False
        ),
        # Add other config values here if needed
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def export_data_excel(request):
    """
    Export data as Excel for download.
    """
    if not (
        request.user.groups.filter(name="managers").exists()
        or request.user.groups.filter(name="shop_users").exists()
    ):
        logger.debug("Permission denied: user is not in shop_users or managers group.")
        return Response(
            {"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN
        )
    return SpreadsheetTools(request).generate_excel_response()


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def import_data_excel(request):
    """
    Import data from an uploaded Excel file.
    """
    # Only allow managers to perform the upload.
    if not request.user.groups.filter(name="managers").exists():
        logger.debug("Permission denied: user is not in managers group.")
        return Response(
            {"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN
        )
    if not Admin.is_allow_updoads():
        logger.debug("Attempted upload when disabled.")
        return Response(
            {"detail": "Uploads are disabled in the app configuration."}, status=400
        )
    return SpreadsheetTools(request).handle_excel_upload()
