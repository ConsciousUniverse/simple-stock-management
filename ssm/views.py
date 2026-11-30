from django.contrib import admin
from django.contrib.admin.forms import AdminPasswordChangeForm
from django.contrib.auth import logout
from django.contrib.auth.signals import user_login_failed
from django.contrib.auth.views import PasswordChangeView
from django.urls import reverse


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


def admin_password_change(request):
    """
    The admin section's change password page, built exactly as Django's
    AdminSite.password_change builds it, but on the view with three strikes.
    ssm/urls.py routes /admin/password_change/ here, wrapped in the admin's
    own staff-only check.
    """
    site = admin.site
    options = {
        "form_class": site.password_change_form or AdminPasswordChangeForm,
        "success_url": reverse("admin:password_change_done", current_app=site.name),
        "extra_context": site.each_context(request),
    }
    if site.password_change_template is not None:
        options["template_name"] = site.password_change_template
    request.current_app = site.name
    return PasswordChangeWithLockoutView.as_view(**options)(request)
