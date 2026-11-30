from django.urls import path, include
from rest_framework.routers import SimpleRouter
from .views import (
    ItemViewSet,
    ShopItemViewSet,
    TransferItemViewSet,
    index,
    get_user,
    transfer_item,
    complete_transfer,
    set_edit_lock_status,
    get_edit_lock_status,
    submit_transfer_request,
    export_data_excel,
    import_data_excel,
    app_config,  # Add this import
)
from django.conf.urls.static import static
from django.conf import settings

# SimpleRouter rather than DefaultRouter: no index of the API at /api/ and no
# second address with a format suffix (such as .json) for each route.
class PathRouter(SimpleRouter):
    def get_lookup_regex(self, viewset, lookup_prefix=''):
        # Use path converter for detail routes
        lookup_field = getattr(viewset, 'lookup_field', 'pk')
        return r'(?P<%s>.+)' % (lookup_prefix + lookup_field)

# Use PathRouter instead of DefaultRouter
router = PathRouter()
router.register(r"items", ItemViewSet)
router.register(r"shop_items", ShopItemViewSet)
router.register(r"transfer_items", TransferItemViewSet)

urlpatterns = [
    path("", index, name="index"),
    path("api/", include(router.urls)),
    path("api/auth/user/", get_user, name="get_user"),  # Custom user endpoint
    path("api/transfer/", transfer_item, name="transfer_item"),
    path(
        "api/submit-transfer-request/",
        submit_transfer_request,
        name="submit-transfer-request",
    ),
    path("api/complete-transfer/", complete_transfer, name="complete_transfer"),
    path(
        "api/set_edit_lock_status/", set_edit_lock_status, name="set_edit_lock_status"
    ),
    path(
        "api/get_edit_lock_status/", get_edit_lock_status, name="get_edit_lock_status"
    ),
    path("api/export_data/", export_data_excel, name="export_data_excel"),
    path("api/import_data/", import_data_excel, name="import_data_excel"),
    path("api/app_config/", app_config, name="app_config"),  # Register the endpoint
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
