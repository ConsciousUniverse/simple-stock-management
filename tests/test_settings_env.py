"""
Required environment variables: a missing or empty one stops the app at
startup with a message naming it, instead of an unrelated crash (or, for the
allowed hosts, every request being refused) further on.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

import ssm.settings as base_settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent

REQUIRED = {
    "DJANGO_SECRET_KEY": "test-secret",
    "DJANGO_DEBUG": "False",
    "DJANGO_ALLOWED_HOSTS": "localhost",
    "DB_NAME": "db.sqlite3",
    "AXES_FAILURE_LIMIT": "3",
    "AXES_COOLOFF_TIME": "1",
    "ALLOW_PW_CHANGE": "True",
    "LOG_FILE": os.devnull,
}

# Import the settings in a fresh interpreter with the .env file ignored, so
# only the variables passed in are set.
IMPORT_SETTINGS = (
    "import dotenv; dotenv.load_dotenv = lambda *args, **kwargs: False; "
    "import ssm.settings"
)


def import_settings_without(missing=None):
    env = {k: v for k, v in os.environ.items() if k not in REQUIRED}
    env.update({k: v for k, v in REQUIRED.items() if k != missing})
    return subprocess.run(
        [sys.executable, "-c", IMPORT_SETTINGS],
        env=env,
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )


def helper(name):
    return getattr(base_settings, name)


class TestStartup:
    def test_settings_load_with_every_variable_set(self):
        result = import_settings_without()
        assert result.returncode == 0, result.stderr

    @pytest.mark.parametrize("name", REQUIRED)
    def test_missing_variable_is_named(self, name):
        result = import_settings_without(name)
        assert result.returncode != 0
        assert (
            f"ImproperlyConfigured: The {name} environment variable is not set"
            in result.stderr
        )


class TestEnvironmentHelpers:
    def test_value_is_returned(self, monkeypatch):
        monkeypatch.setenv("SSM_TEST_VAR", "value")
        assert helper("env")("SSM_TEST_VAR") == "value"

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_missing_or_empty_value_is_refused(self, monkeypatch, value):
        if value is None:
            monkeypatch.delenv("SSM_TEST_VAR", raising=False)
        else:
            monkeypatch.setenv("SSM_TEST_VAR", value)
        with pytest.raises(ImproperlyConfigured, match="SSM_TEST_VAR"):
            helper("env")("SSM_TEST_VAR")

    @pytest.mark.parametrize(
        "value, expected",
        [("True", True), ("true", True), ("1", True), ("False", False), ("no", False)],
    )
    def test_true_or_false(self, monkeypatch, value, expected):
        monkeypatch.setenv("SSM_TEST_VAR", value)
        assert helper("env_bool")("SSM_TEST_VAR") is expected

    def test_whole_number(self, monkeypatch):
        monkeypatch.setenv("SSM_TEST_VAR", "3")
        assert helper("env_int")("SSM_TEST_VAR") == 3

    def test_whole_number_must_be_a_whole_number(self, monkeypatch):
        monkeypatch.setenv("SSM_TEST_VAR", "three")
        with pytest.raises(ImproperlyConfigured, match="must be a whole number"):
            helper("env_int")("SSM_TEST_VAR")
