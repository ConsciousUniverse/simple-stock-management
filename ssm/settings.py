from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv
import os

load_dotenv()


def env(name):
    """
    Return a required environment variable (usually set in the .env file).
    A missing or empty one stops the app at startup with a message naming
    it, instead of an unrelated crash further on.
    """
    value = os.getenv(name)
    if value is None or not value.strip():
        raise ImproperlyConfigured(
            f"The {name} environment variable is not set. Add it to the .env "
            "file (.env_default lists every variable the app needs)."
        )
    return value


def env_bool(name):
    return env(name).strip().lower() in ("true", "1", "yes", "on")


def env_int(name):
    value = env(name)
    try:
        return int(value)
    except ValueError:
        raise ImproperlyConfigured(
            f"The {name} environment variable must be a whole number, not {value!r}."
        ) from None


BASE_DIR = Path(__file__).resolve().parent.parent
# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = env("DJANGO_SECRET_KEY")
# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env_bool("DJANGO_DEBUG")
ALLOWED_HOSTS = [host.strip() for host in env("DJANGO_ALLOWED_HOSTS").split(",")]
ALLOW_PW_CHANGE = env_bool("ALLOW_PW_CHANGE")
# --- HTTPS / cookie hardening ---
# Enabled automatically whenever DEBUG is off (i.e. any real deployment). The
# app is intended to run behind a TLS-terminating reverse proxy, so trust its
# X-Forwarded-Proto header when deciding whether a request arrived over HTTPS.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
# Content-Security-Policy (set by ssm.middleware.ContentSecurityPolicyMiddleware).
# 'unsafe-inline' is required because the templates use inline event handlers
# and inline styles; the value of this policy is the tight host allowlisting of
# script-src/connect-src (blocks external miners/malware and data exfiltration)
# and the deliberate omission of 'unsafe-eval'/'wasm-unsafe-eval'. Update the
# script-src/style-src hosts if the CDN sources in the templates change.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://code.jquery.com; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data:; "
    "font-src 'self' https://cdn.jsdelivr.net data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "stock_manager",
    "axes",
    "email_service.apps.EmailServiceConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "ssm.middleware.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]
AXES_FAILURE_LIMIT = env_int("AXES_FAILURE_LIMIT")
AXES_COOLOFF_TIME = env_int("AXES_COOLOFF_TIME")
# Lock out by username only: the client IP is deliberately not logged (see
# AXES_CLIENT_IP_CALLABLE below), so including "ip_address" here would give
# every client the same null IP identity and one user's failures would lock
# out all users.
AXES_LOCKOUT_PARAMETERS = ["username"]
AXES_CLIENT_IP_CALLABLE = lambda x: None  # Disable logging IP
# axes.W006 recommends adding "ip_address" to AXES_LOCKOUT_PARAMETERS, but
# that advice does not apply here: with the client IP nulled above, every
# request shares one IP identity and the lockout would become global.
SILENCED_SYSTEM_CHECKS = ["axes.W006"]
# Masked in the form data axes stores with each failed attempt: axes always
# masks "password", but a wrong current password on the change password page
# also counts as a failed attempt, and that form has three password fields.
AXES_SENSITIVE_PARAMETERS = [
    "username",
    "ip_address",
    "old_password",
    "new_password1",
    "new_password2",
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {"anon": "100/day", "user": "100/second"},
    "DEFAULT_PAGINATION_CLASS": "stock_manager.pagination.CustomPagination",
    # The page only asks for JSON, so the browsable API's HTML pages are off.
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    # No descriptions of the endpoints in answer to OPTIONS (it gets a 405);
    # the page is on the same site as the API, so browsers never need it.
    "DEFAULT_METADATA_CLASS": None,
}
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/accounts/login/"
ROOT_URLCONF = "ssm.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(BASE_DIR, "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]
EMAIL_BACKEND = os.getenv("MAIL_SERVICE_BACKEND")
DEFAULT_FROM_EMAIL = os.getenv("MAIL_DEFAULT_FROM")
SERVER_EMAIL = os.getenv("MAIL_SERVER_EMAIL")
ANYMAIL = {
    "IGNORE_UNSUPPORTED_FEATURES": True,
    "SPARKPOST_API_KEY": os.getenv("MAIL_SERVICE_API_KEY"),
    "SPARKPOST_API_URL": os.getenv("MAIL_SERVICE_API_URL"),
}
WSGI_APPLICATION = "ssm.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / env("DB_NAME"),
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = os.path.join(BASE_DIR, "static")
MEDIA_URL = "/media/"
MEDIA_ROOT = os.path.join(BASE_DIR, "media")
LOG_FILE = env("LOG_FILE")  # this directory & file needs to be created first!
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "%(levelname)s %(asctime)s %(module)s %(process)d %(thread)d %(message)s"
        },
        "simple": {"format": "%(asctime)s %(levelname)s %(message)s"},
    },
    "handlers": {
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
        "file": {
            "level": "INFO",
            "class": "logging.FileHandler",
            "filename": LOG_FILE,
            "formatter": "verbose",
        },
    },
    "loggers": {
        "django": {
            "handlers": ["file"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
