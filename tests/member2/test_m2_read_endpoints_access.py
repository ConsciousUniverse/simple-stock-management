"""access checks for every GET operation in the spec (read-back endpoints and the maintenance flag).

the list of endpoints comes from the openapi file, so a new GET path added to the spec is
tested for the anonymous 403 and for role access without writing another test.
"""
import pytest

from member2_tools.generator import load_spec

from .helpers import SPEC_ORIGINAL

GET_PATHS = [path for path, item in load_spec(SPEC_ORIGINAL)["paths"].items() if "get" in item]
ROLES = ["manager", "shop_user", "no_group_user"]


def test_the_spec_lists_the_three_read_endpoints_and_the_lock_flag():
    assert sorted(GET_PATHS) == ["/api/get_edit_lock_status/", "/api/shop_items/", "/api/transfer_items/"]


@pytest.mark.parametrize("path", GET_PATHS)
def test_anonymous_callers_are_refused(path, api_client, app_config):
    r = api_client.get(path)
    assert r.status_code == 403
    assert "credentials" in r.json()["detail"].lower()


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("path", GET_PATHS)
def test_every_signed_in_role_can_read(path, role, actor_client, app_config):
    r = actor_client(role).get(path)
    assert r.status_code == 200


@pytest.mark.parametrize("path", ["/api/transfer_items/", "/api/shop_items/"])
def test_read_endpoints_refuse_writes(path, manager_client):
    # the collections are read-only: no verb other than GET (and the safe ones) is routed
    for verb in ("post", "put", "patch", "delete"):
        assert getattr(manager_client, verb)(path, {}, format="json").status_code == 405
