from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, include
from django.conf import settings
from django.views.generic import RedirectView

from .views import PasswordChangeWithLockoutView, admin_password_change

urlpatterns = []

if not getattr(settings, "ALLOW_PW_CHANGE", True):
    urlpatterns += [
        path("accounts/password_change/", RedirectView.as_view(url="/")),
        path("admin/password_change/", RedirectView.as_view(url="/admin/")),
        path("admin/password_change/done/", RedirectView.as_view(url="/admin/")),
    ]

urlpatterns += [
    path("", include("stock_manager.urls")),
    # The admin section's change password page, with the same three strikes
    # (see ssm/views.py); listed before the admin so it takes this address.
    path(
        "admin/password_change/",
        admin.site.admin_view(admin_password_change, cacheable=True),
    ),
    path("admin/", admin.site.urls),
    # Only the account pages the app uses. Django's password reset pages are
    # left out: nothing links to them, and they would let a password be reset
    # by email even when ALLOW_PW_CHANGE is off.
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    # The app's own password change page, with three strikes for a wrong
    # current password (see ssm/views.py).
    path(
        "accounts/password_change/",
        PasswordChangeWithLockoutView.as_view(),
        name="password_change",
    ),
    path(
        "accounts/password_change/done/",
        auth_views.PasswordChangeDoneView.as_view(),
        name="password_change_done",
    ),
]
