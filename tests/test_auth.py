import importlib

import pytest
from django.urls import clear_url_caches

import ssm.urls

pytestmark = pytest.mark.django_db

LOGIN_URL = "/accounts/login/"


class TestLoginLogout:
    def test_login_page_renders(self, client):
        response = client.get(LOGIN_URL)
        assert response.status_code == 200
        assert "registration/login.html" in [t.name for t in response.templates]

    def test_valid_credentials_redirect_to_index(self, client, shop_user):
        response = client.post(
            LOGIN_URL, {"username": "shop1", "password": "test-pass-123"}
        )
        assert response.status_code == 302
        assert response.url == "/"

    def test_invalid_credentials_rerender_login_page(self, client, shop_user):
        response = client.post(
            LOGIN_URL, {"username": "shop1", "password": "wrong-password"}
        )
        assert response.status_code == 200
        assert response.context["form"].errors

    def test_logout_redirects_to_login(self, client, shop_user):
        client.force_login(shop_user)
        response = client.post("/accounts/logout/")
        assert response.status_code == 302
        assert response.url == LOGIN_URL


class TestBruteForceLockout:
    """django-axes: AXES_FAILURE_LIMIT is pinned to 3 in test settings."""

    @pytest.fixture(autouse=True)
    def axes_enabled(self, settings):
        settings.AXES_ENABLED = True

    def fail_login(self, client, username="shop1"):
        return client.post(
            LOGIN_URL, {"username": username, "password": "wrong-password"}
        )

    def test_locked_out_after_failure_limit(self, client, shop_user):
        for _ in range(3):
            self.fail_login(client)
        # Even the correct password is now rejected with a lockout response.
        response = client.post(
            LOGIN_URL, {"username": "shop1", "password": "test-pass-123"}
        )
        assert response.status_code == 429

    def test_lockout_is_per_username(self, client, shop_user, other_shop_user):
        """
        One user's failures must never lock out other users. (IP-based
        lockout cannot apply here because AXES_CLIENT_IP_CALLABLE nulls the
        client IP for privacy, which would make it a global lockout.)
        """
        for _ in range(3):
            self.fail_login(client, username="shop1")
        response = client.post(
            LOGIN_URL, {"username": "shop2", "password": "test-pass-123"}
        )
        assert response.status_code == 302

    def test_failures_below_limit_do_not_lock_out(self, client, shop_user):
        for _ in range(2):
            self.fail_login(client)
        response = client.post(
            LOGIN_URL, {"username": "shop1", "password": "test-pass-123"}
        )
        assert response.status_code == 302


class TestPasswordChangeToggle:
    """
    ssm.urls conditionally mounts redirect views for the password-change
    pages depending on settings.ALLOW_PW_CHANGE, evaluated at import time —
    so the urlconf has to be reloaded to exercise each branch.
    """

    @staticmethod
    def reload_urlconf():
        importlib.reload(ssm.urls)
        clear_url_caches()

    def test_password_change_available_by_default(self, client, shop_user):
        client.force_login(shop_user)
        response = client.get("/accounts/password_change/")
        assert response.status_code == 200

    def test_password_change_redirected_when_disabled(
        self, client, shop_user, settings
    ):
        client.force_login(shop_user)
        settings.ALLOW_PW_CHANGE = False
        try:
            self.reload_urlconf()
            response = client.get("/accounts/password_change/")
            assert response.status_code == 302
            assert response.url == "/"

            response = client.get("/admin/password_change/")
            assert response.status_code == 302
            assert response.url == "/admin/"
        finally:
            settings.ALLOW_PW_CHANGE = True
            self.reload_urlconf()


class TestPasswordChangeLockout:
    """
    Three strikes on the change password page: each wrong current password
    counts as a failed login for the user (django-axes; AXES_FAILURE_LIMIT is
    3 in test settings), and the third logs the user out and locks the
    account, as at the login page. The page is otherwise unchanged.
    """

    URL = "/accounts/password_change/"

    @pytest.fixture(autouse=True)
    def axes_enabled(self, settings):
        settings.AXES_ENABLED = True

    def change(self, client, old_password, new1="Brand-new-pass-77", new2=None):
        return client.post(
            self.URL,
            {
                "old_password": old_password,
                "new_password1": new1,
                "new_password2": new2 or new1,
            },
        )

    def test_third_wrong_current_password_logs_out_and_locks(self, client, shop_user):
        client.force_login(shop_user)
        assert self.change(client, "wrong-1").status_code == 200
        assert self.change(client, "wrong-2").status_code == 200
        assert self.change(client, "wrong-3").status_code == 429
        # Logged out: the page now asks for a login.
        response = client.get(self.URL)
        assert response.status_code == 302
        assert response.url.startswith(LOGIN_URL)
        # Locked: even the right password is refused at the login page.
        response = client.post(
            LOGIN_URL, {"username": "shop1", "password": "test-pass-123"}
        )
        assert response.status_code == 429
        shop_user.refresh_from_db()
        assert shop_user.check_password("test-pass-123")

    def test_two_wrong_then_right_changes_the_password(self, client, shop_user):
        client.force_login(shop_user)
        self.change(client, "wrong-1")
        self.change(client, "wrong-2")
        response = self.change(client, "test-pass-123")
        assert response.status_code == 302
        assert response.url == "/accounts/password_change/done/"
        shop_user.refresh_from_db()
        assert shop_user.check_password("Brand-new-pass-77")

    def test_other_form_mistakes_are_not_strikes(self, client, shop_user):
        # Mismatched new passwords with the right current password are not
        # guesses at the password, so they do not count.
        client.force_login(shop_user)
        for _ in range(3):
            response = self.change(
                client, "test-pass-123", "Brand-new-pass-77", "Different-pass-88"
            )
            assert response.status_code == 200
        assert self.change(client, "test-pass-123").status_code == 302

    def test_strikes_are_per_user(self, client, shop_user, other_shop_user):
        client.force_login(shop_user)
        for attempt in range(3):
            self.change(client, f"wrong-{attempt}")
        response = client.post(
            LOGIN_URL, {"username": "shop2", "password": "test-pass-123"}
        )
        assert response.status_code == 302

    def test_strikes_add_up_with_failed_logins(self, client, shop_user):
        for _ in range(2):
            client.post(LOGIN_URL, {"username": "shop1", "password": "wrong-password"})
        client.force_login(shop_user)
        assert self.change(client, "wrong-3").status_code == 429

    def test_submitted_passwords_are_not_stored(self, client, shop_user):
        from axes.models import AccessAttempt

        client.force_login(shop_user)
        self.change(client, "Guessed-old-pass-1", "Secret-new-pass-2")
        attempts = AccessAttempt.objects.filter(username="shop1")
        assert attempts.exists()
        stored = " ".join(attempts.values_list("post_data", flat=True))
        assert "Guessed-old-pass-1" not in stored
        assert "Secret-new-pass-2" not in stored


class TestAdminPasswordChangeLockout:
    """
    The admin section's own change password page has the same three strikes
    as the app's, sharing the count with the login page, and is otherwise
    the admin's page as before (staff only, admin look, same success page).
    """

    URL = "/admin/password_change/"

    @pytest.fixture(autouse=True)
    def axes_enabled(self, settings):
        settings.AXES_ENABLED = True

    @pytest.fixture
    def staff(self, manager):
        manager.is_staff = True
        manager.save()
        return manager

    def change(self, client, old_password, url=None):
        return client.post(
            url or self.URL,
            {
                "old_password": old_password,
                "new_password1": "Brand-new-pass-77",
                "new_password2": "Brand-new-pass-77",
            },
        )

    def test_third_wrong_current_password_logs_out_and_locks(self, client, staff):
        client.force_login(staff)
        assert self.change(client, "wrong-1").status_code == 200
        assert self.change(client, "wrong-2").status_code == 200
        assert self.change(client, "wrong-3").status_code == 429
        response = client.get(self.URL)
        assert response.status_code == 302
        assert response.url.startswith("/admin/login/")
        response = client.post(
            LOGIN_URL, {"username": "manager", "password": "test-pass-123"}
        )
        assert response.status_code == 429
        staff.refresh_from_db()
        assert staff.check_password("test-pass-123")

    def test_two_wrong_then_right_changes_the_password(self, client, staff):
        client.force_login(staff)
        self.change(client, "wrong-1")
        self.change(client, "wrong-2")
        response = self.change(client, "test-pass-123")
        assert response.status_code == 302
        assert response.url == "/admin/password_change/done/"
        staff.refresh_from_db()
        assert staff.check_password("Brand-new-pass-77")

    def test_strikes_add_up_across_both_change_password_pages(self, client, staff):
        client.force_login(staff)
        self.change(client, "wrong-1", url="/accounts/password_change/")
        self.change(client, "wrong-2", url="/accounts/password_change/")
        assert self.change(client, "wrong-3").status_code == 429

    def test_page_is_still_the_admin_page(self, client, staff):
        client.force_login(staff)
        response = client.get(self.URL)
        assert response.status_code == 200
        assert "registration/password_change_form.html" in [
            t.name for t in response.templates
        ]
        assert response.context["site_header"] == "SSM Administration "
        assert response.context["has_permission"] is True

    def test_non_staff_are_still_sent_to_the_admin_login(self, client, shop_user):
        client.force_login(shop_user)
        response = client.get(self.URL)
        assert response.status_code == 302
        assert response.url == "/admin/login/?next=/admin/password_change/"

    def test_csrf_token_still_required(self, staff):
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(staff)
        assert self.change(client, "test-pass-123").status_code == 403
        staff.refresh_from_db()
        assert staff.check_password("test-pass-123")
