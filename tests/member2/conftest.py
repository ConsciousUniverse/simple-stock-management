"""fixtures for the member 2 tests. the shared ones (manager, shop_user, make_item, ...) come
from tests/conftest.py; nothing in that file is changed."""
import pytest
from rest_framework.test import APIClient

from .helpers import SKU, STOCK


@pytest.fixture
def stocked_item(make_item):
    """the standard item every scenario uses: sku SKU-1 with 10 units in the warehouse."""
    return make_item(sku=SKU, quantity=STOCK)


@pytest.fixture
def other_shop_client(other_shop_user):
    client = APIClient()
    client.force_authenticate(user=other_shop_user)
    return client


@pytest.fixture
def actor_client(api_client, manager_client, shop_client, other_shop_client, plain_client):
    """pick a client by the role names used in the decision tables."""
    table = {
        "anonymous": api_client,
        "manager": manager_client,
        "shop_user": shop_client,
        "owner_shop_user": shop_client,
        "other_shop_user": other_shop_client,
        "no_group_user": plain_client,
    }
    return table.__getitem__
