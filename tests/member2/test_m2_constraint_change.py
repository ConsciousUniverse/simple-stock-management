"""two-constraint demonstration: minimum transfer quantity 1 -> 2, new maximum 50.

part A (no database): the generator, fed the original and the modified spec, produces
        different test data. we check exactly what changed.
part B (api):         the same modified-spec values are sent to the REAL api. the application
        code was not changed, so it still follows the ORIGINAL rule. these tests record that
        gap on purpose: the modified spec is a demonstration, not enforced behaviour.
        if the team later implements the new limits, part B must be rewritten.
"""
import json

import pytest

from member2_tools.generator import compare_reports, generate_from_file, select_cases

from .helpers import (
    GENERATED_DIR, MODIFIED, ORIGINAL, OP_COMPLETE, OP_TRANSFER, SKU, SPEC_MODIFIED, SPEC_ORIGINAL, URL_COMPLETE,
    URL_TRANSFER, case_ids, cases, detail, dispatch_body,
)


def values(report, op, field, prefix):
    return {c["code"]: c["value"] for c in select_cases(report, operation=op, field=field)
            if c["code"].startswith(prefix) and not c["relative_to"]}


# ------------------------------------------------------------------ part A: spec and generator only

@pytest.mark.parametrize("op,field", [(OP_TRANSFER, "transfer_quantity"), (OP_COMPLETE, "quantity")])
def test_lower_boundary_values_move_from_0_1_2_to_1_2_3(op, field):
    before = values(ORIGINAL, op, field, "bva.lower")
    after = values(MODIFIED, op, field, "bva.lower")
    assert before == {"bva.lower.below": 0, "bva.lower.at": 1, "bva.lower.above": 2}
    assert after == {"bva.lower.below": 1, "bva.lower.at": 2, "bva.lower.above": 3}


@pytest.mark.parametrize("op,field", [(OP_TRANSFER, "transfer_quantity"), (OP_COMPLETE, "quantity")])
def test_upper_boundary_exists_only_after_the_change(op, field):
    assert values(ORIGINAL, op, field, "bva.upper") == {}
    assert values(MODIFIED, op, field, "bva.upper") == {
        "bva.upper.below": 49, "bva.upper.at": 50, "bva.upper.above": 51}


def test_verdicts_of_valid_and_invalid_values_flip_as_expected():
    def verdict(report, value):
        found = [c for c in select_cases(report, operation=OP_TRANSFER, field="transfer_quantity")
                 if not c["omit"] and not c["relative_to"] and c["value"] == value]
        return found[0]["validity"] if found else None
    assert (verdict(ORIGINAL, 1), verdict(MODIFIED, 1)) == ("valid", "invalid")   # 1 used to be the minimum
    assert (verdict(ORIGINAL, 2), verdict(MODIFIED, 2)) == ("valid", "valid")
    assert (verdict(ORIGINAL, 51), verdict(MODIFIED, 51)) == (None, "invalid")    # 51 only exists after the change


def test_dynamic_stock_boundary_and_type_partitions_are_unaffected():
    result = compare_reports(ORIGINAL, MODIFIED)
    touched = {p["id"] for p in result["partitions"]["value_changed"]} | {p["id"] for p in result["partitions"]["added"]}
    assert not any("bva.dynamic" in i or "ep.invalid.type" in i or ep_omitted(i) for i in touched)
    assert result["partitions"]["removed"] == []


def ep_omitted(case_id):
    return case_id.endswith("ep.omitted")


def test_comparison_totals_for_the_demonstration():
    totals = compare_reports(ORIGINAL, MODIFIED)["totals"]
    assert totals["partitions_added"] == 8          # 4 new partitions on each of the two quantity fields
    assert totals["partitions_value_changed"] == 12  # 6 re-valued partitions on each field
    assert totals["verdict_flips"] == 2              # the value 1, on each field
    assert totals["cases_after"] - totals["cases_before"] == 8


def test_only_the_quantity_fields_change():
    result = compare_reports(ORIGINAL, MODIFIED)
    fields = {c["field"] for c in result["constraints"]}
    assert fields == {"transfer_quantity", "quantity"}
    assert {(c["keyword"]) for c in result["constraints"]} == {"minimum", "maximum"}


def test_committed_generated_files_are_up_to_date():
    """regenerate with: python -m member2_tools.generator demo"""
    for name, spec in (("cases_original.json", SPEC_ORIGINAL), ("cases_modified.json", SPEC_MODIFIED)):
        committed = json.loads((GENERATED_DIR / name).read_text(encoding="utf-8"))
        assert committed == json.loads(json.dumps(generate_from_file(spec))), "%s is stale, regenerate it" % name
    committed_cmp = json.loads((GENERATED_DIR / "comparison.json").read_text(encoding="utf-8"))
    assert committed_cmp == json.loads(json.dumps(compare_reports(ORIGINAL, MODIFIED)))


# ------------------------------------------------------------------ part B: the real api does not enforce it

MOD_STATIC = [c for c in cases(MODIFIED, OP_TRANSFER, "transfer_quantity")
              if c["code"].startswith("bva.lower") or c["code"].startswith("bva.upper")]
BIG_STOCK = 100  # large enough that only the (unchanged) original rule can decide the outcome


@pytest.mark.parametrize("case", MOD_STATIC, ids=case_ids(MOD_STATIC))
def test_modified_spec_limits_are_not_enforced_by_the_api(case, shop_client, make_item, app_config):
    make_item(sku=SKU, quantity=BIG_STOCK)
    r = shop_client.post(URL_TRANSFER, {"sku": SKU, "transfer_quantity": case["value"]}, format="json")

    original_rule_says = 200 if 1 <= case["value"] <= BIG_STOCK else 400
    assert r.status_code == original_rule_says, detail(r)  # the api still follows the ORIGINAL rule

    gap = r.status_code != case["expected_status"]       # the modified spec predicted something else
    assert gap == (case["value"] in (1, 51)), "unexpected agreement/disagreement for %r" % case["value"]


def test_dispatch_quantity_limits_are_not_enforced_either(manager_client, shop_user, make_item, app_config):
    from stock_manager.models import TransferItem
    item = make_item(sku=SKU, quantity=BIG_STOCK)
    TransferItem.objects.create(shop_user=shop_user, item=item, quantity=1, ordered=True)
    assert manager_client.post(URL_COMPLETE, dispatch_body(1), format="json").status_code == 200   # modified spec: invalid
    assert manager_client.post(URL_COMPLETE, dispatch_body(51), format="json").status_code == 200  # modified spec: invalid
