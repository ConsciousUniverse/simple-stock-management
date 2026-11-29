"""sanity checks on the two openapi files, and a drift check against the real models."""
import pytest

from member2_tools.generator import generate_from_spec, load_spec
from stock_manager.models import Item

from .helpers import SPEC_MODIFIED, SPEC_ORIGINAL

EXPECTED_PATHS = {
    "/api/transfer/", "/api/submit-transfer-request/", "/api/complete-transfer/",
    "/api/transfer_items/", "/api/shop_items/", "/api/set_edit_lock_status/", "/api/get_edit_lock_status/",
}


@pytest.fixture(scope="module")
def original():
    return load_spec(SPEC_ORIGINAL)


@pytest.fixture(scope="module")
def modified():
    return load_spec(SPEC_MODIFIED)


def operations(spec):
    for path, item in spec["paths"].items():
        for method in ("get", "post"):
            if method in item:
                yield method, path, item[method]


def test_all_transfer_paths_are_documented(original):
    assert set(original["paths"]) == EXPECTED_PATHS


def test_every_operation_has_an_id_summary_and_responses(original):
    for method, path, op in operations(original):
        assert op.get("operationId"), (method, path)
        assert op.get("summary"), (method, path)
        assert "200" in op["responses"], (method, path)


def test_every_operation_documents_the_anonymous_403(original):
    # the global security block applies to all of them
    assert original["security"] == [{"sessionAuth": []}]
    for method, path, op in operations(original):
        assert "403" in op["responses"], (method, path)


def test_mutating_transfer_operations_declare_their_roles(original):
    for path in ("/api/transfer/", "/api/submit-transfer-request/", "/api/complete-transfer/", "/api/set_edit_lock_status/"):
        assert original["paths"][path]["post"].get("x-allowed-roles"), path


def test_required_fields_match_what_the_views_need(original):
    schemas = original["components"]["schemas"]
    assert schemas["TransferRequest"]["required"] == ["sku", "transfer_quantity"]
    assert schemas["CompleteTransferRequest"]["required"] == ["sku", "shop_user_id"]


def test_spec_limits_match_the_model_fields(original):
    item = original["components"]["schemas"]["ItemSummary"]["properties"]
    assert item["sku"]["maxLength"] == Item._meta.get_field("sku").max_length
    assert item["description"]["maxLength"] == Item._meta.get_field("description").max_length


def test_generator_accepts_both_specs(original, modified):
    for spec in (original, modified):
        assert generate_from_spec(spec)["summary"]["total_cases"] > 0


def _diff(a, b, path=""):
    """paths where two nested structures differ"""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for key in sorted(set(a) | set(b)):
            out += _diff(a.get(key), b.get(key), "%s/%s" % (path, key))
        return out
    return [] if a == b else [path]


def test_modified_spec_differs_from_original_only_in_the_two_constraints(original, modified):
    changed = set(_diff(original, modified))
    allowed = {
        "/info/title", "/info/version", "/info/description",
        "/components/schemas/TransferQuantity/minimum",
        "/components/schemas/TransferQuantity/maximum",
        "/components/schemas/TransferQuantity/description",
    }
    assert changed == allowed, sorted(changed ^ allowed)
    q = modified["components"]["schemas"]["TransferQuantity"]
    assert (q["minimum"], q["maximum"]) == (2, 50)
    assert original["components"]["schemas"]["TransferQuantity"]["minimum"] == 1
    assert "maximum" not in original["components"]["schemas"]["TransferQuantity"]
