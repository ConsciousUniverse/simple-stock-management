from django.contrib.auth import logout
from django.contrib.auth.signals import user_login_failed
from django.contrib.auth.views import PasswordChangeView


class PasswordChangeWithLockoutView(PasswordChangeView):
    """
    Django's password change page with the login page's three strikes: each
    wrong current password counts as a failed login for the user (recorded by
    django-axes, so AXES_FAILURE_LIMIT and AXES_COOLOFF_TIME apply), and when
    that locks the account the user is logged out and shown the same lockout
    message as at the login page.
    """

    def form_invalid(self, form):
        if form.has_error("old_password", code="password_incorrect"):
            user_login_failed.send(
                sender=self.__class__,
                credentials={"username": self.request.user.get_username()},
                request=self.request,
            )
            if getattr(self.request, "axes_locked_out", False):
                # AxesMiddleware swaps this response for the lockout message.
                logout(self.request)
        return super().form_invalid(form)
