"""unit tests for member2_tools.generator, using tiny inline specs.

these tests do not touch django, the database or the real transfer spec, so the generator
can be trusted (and reused) on its own.
"""
import json

import pytest

from member2_tools.generator import (
    GeneratorError, compare_reports, generate_from_spec, load_spec, report_to_json, select_cases,
)
from member2_tools.generator import cli
from member2_tools.generator.core import resolve_ref


def make_spec(props, required=(), ok="200", extra=None, components=None):
    body = {"type": "object", "required": list(required), "properties": props}
    if extra:
        body.update(extra)
    spec = {
        "openapi": "3.0.3", "info": {"title": "t", "version": "1"},
        "paths": {"/x": {"post": {
            "requestBody": {"content": {"application/json": {"schema": body}}},
            "responses": {ok: {"description": "ok"}},
        }}},
    }
    if components:
        spec["components"] = components
    return spec


def cases_of(spec, field=None, **kw):
    return select_cases(generate_from_spec(spec), field=field, **kw)


def by_code(cases):
    return {c["code"]: c for c in cases}


# ---------------------------------------------------------------- integers

def test_integer_with_min_and_max_gives_six_bva_points():
    spec = make_spec({"n": {"type": "integer", "minimum": 5, "maximum": 10}}, required=["n"])
    bva = by_code(cases_of(spec, "n", technique="BVA"))
    got = {code: (c["value"], c["validity"]) for code, c in bva.items()}
    assert got == {
        "bva.lower.below": (4, "invalid"), "bva.lower.at": (5, "valid"), "bva.lower.above": (6, "valid"),
        "bva.upper.below": (9, "valid"), "bva.upper.at": (10, "valid"), "bva.upper.above": (11, "invalid"),
    }


def test_integer_with_only_minimum_has_no_upper_boundary():
    spec = make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"])
    codes = {c["code"] for c in cases_of(spec, "n")}
    assert "bva.lower.at" in codes
    assert not any(code.startswith("bva.upper") for code in codes)
    assert not any(code == "ep.invalid.above_range" for code in codes)


def test_nominal_value_is_midpoint_when_both_limits_exist():
    spec = make_spec({"n": {"type": "integer", "minimum": 2, "maximum": 50}}, required=["n"])
    assert by_code(cases_of(spec, "n"))["ep.valid.nominal"]["value"] == 26


def test_integer_without_any_limit_reports_a_note_and_no_bva():
    spec = make_spec({"n": {"type": "integer"}}, required=["n"])
    report = generate_from_spec(spec)
    assert not select_cases(report, technique="BVA")
    assert any("no numeric boundary" in note for note in report["operations"][0]["fields"][0]["notes"])


def test_integer_wrong_types_are_all_invalid():
    spec = make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"])
    wrong = [c for c in cases_of(spec, "n") if c["code"].startswith("ep.invalid.type.")]
    assert [c["value"] for c in wrong] == ["abc", 1.5, True, None, [], {}]
    assert all(c["validity"] == "invalid" for c in wrong)


def test_numeric_string_partition_only_when_flag_is_set():
    plain = make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"])
    flagged = make_spec({"n": {"type": "integer", "minimum": 1, "x-numeric-string-accepted": True}}, required=["n"])
    assert "ep.valid.numeric_string" not in by_code(cases_of(plain, "n"))
    case = by_code(cases_of(flagged, "n"))["ep.valid.numeric_string"]
    assert case["value"] == "5" and case["validity"] == "valid"


def test_dynamic_maximum_creates_relative_cases():
    spec = make_spec({"n": {"type": "integer", "minimum": 1, "x-dynamic-maximum": "warehouse_stock"}}, required=["n"])
    rel = by_code([c for c in cases_of(spec, "n") if c["relative_to"]])
    assert {k: (v["relative_to"]["offset"], v["validity"], v["value"]) for k, v in rel.items()} == {
        "bva.dynamic.below": (-1, "valid", None),
        "bva.dynamic.at": (0, "valid", None),
        "bva.dynamic.above": (1, "invalid", None),
    }
    assert rel["bva.dynamic.at"]["relative_to"]["name"] == "warehouse_stock"


def test_duplicate_values_are_listed_once_and_the_bva_label_wins():
    # min 1, max 3 -> the nominal value 2 collides with bva.lower.above (2)
    spec = make_spec({"n": {"type": "integer", "minimum": 1, "maximum": 3}}, required=["n"])
    two = [c for c in cases_of(spec, "n") if not c["omit"] and c["value"] == 2]
    assert len(two) == 1
    assert two[0]["technique"] == "BVA"
    assert "ep.valid.nominal" in two[0]["also_represents"]


# ---------------------------------------------------------------- required / optional

def test_omitted_required_field_is_invalid():
    spec = make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"])
    c = by_code(cases_of(spec, "n"))["ep.omitted"]
    assert c["omit"] is True and c["validity"] == "invalid"


def test_omitted_optional_field_is_valid():
    spec = make_spec({"n": {"type": "integer", "minimum": 1, "default": 3}})
    c = by_code(cases_of(spec, "n"))["ep.omitted"]
    assert c["validity"] == "valid" and "default" in c["explanation"]


def test_required_when_makes_omission_invalid():
    spec = make_spec({"n": {"type": "integer", "minimum": 1}}, extra={"x-required-when": {"n": "mode is dispatch"}})
    c = by_code(cases_of(spec, "n"))["ep.omitted"]
    assert c["validity"] == "invalid" and "mode is dispatch" in c["partition"]


# ---------------------------------------------------------------- strings

def test_string_length_bva():
    spec = make_spec({"s": {"type": "string", "minLength": 2, "maxLength": 5}}, required=["s"])
    got = {c["code"]: (len(c["value"]), c["validity"]) for c in cases_of(spec, "s") if c["code"].startswith("bva.")}
    assert got == {
        "bva.length.lower.below": (1, "invalid"), "bva.length.lower.at": (2, "valid"),
        "bva.length.lower.above": (3, "valid"), "bva.length.upper.below": (4, "valid"),
        "bva.length.upper.at": (5, "valid"), "bva.length.upper.above": (6, "invalid"),
    }


def test_min_length_zero_has_no_below_case():
    spec = make_spec({"s": {"type": "string", "minLength": 0, "maxLength": 3}}, required=["s"])
    codes = {c["code"] for c in cases_of(spec, "s")}
    assert "bva.length.lower.below" not in codes and "bva.length.lower.at" in codes
    # the empty string is also the 'empty is allowed' partition; that is recorded, not lost
    at_min = by_code(cases_of(spec, "s"))["bva.length.lower.at"]
    assert at_min["value"] == "" and "ep.valid.empty" in at_min["also_represents"]


def test_plain_string_allows_empty_when_no_min_length():
    spec = make_spec({"s": {"type": "string"}}, required=["s"])
    assert by_code(cases_of(spec, "s"))["ep.valid.empty"]["validity"] == "valid"


def test_string_wrong_types_skip_the_string_case():
    spec = make_spec({"s": {"type": "string"}}, required=["s"])
    codes = {c["code"] for c in cases_of(spec, "s")}
    assert "ep.invalid.type.string" not in codes and "ep.invalid.type.decimal" in codes


def test_enum_partitions():
    spec = make_spec({"mode": {"type": "string", "enum": ["on", "off"]}}, required=["mode"])
    c = by_code(cases_of(spec, "mode"))
    assert c["ep.valid.enum.on"]["validity"] == "valid" and c["ep.valid.enum.off"]["validity"] == "valid"
    assert c["ep.invalid.enum.not_listed"]["value"] == "not-in-enum"
    assert c["ep.invalid.enum.case_variant"]["value"] == "ON"
    assert c["ep.invalid.enum.empty"]["value"] == ""
    assert c["ep.invalid.type.boolean"]["value"] is True


def test_reference_string_partitions():
    spec = make_spec({"sku": {"type": "string", "x-reference": "Item.sku", "example": "A-1", "x-invalid-status": 404}},
                     required=["sku"])
    c = by_code(cases_of(spec, "sku"))
    assert c["ep.valid.existing_reference"]["value"] == "A-1"
    assert c["ep.invalid.unknown_reference"]["expected_status"] == 404
    assert c["ep.invalid.empty"]["value"] == ""


# ---------------------------------------------------------------- booleans

def test_boolean_partitions():
    spec = make_spec({"flag": {"type": "boolean", "default": False, "x-invalid-status": 500}})
    c = by_code(cases_of(spec, "flag"))
    assert (c["ep.valid.true"]["value"], c["ep.valid.false"]["value"]) == (True, False)
    assert c["ep.invalid.type.string"]["expected_status"] == 500
    assert c["ep.omitted"]["validity"] == "valid"


# ---------------------------------------------------------------- statuses and flags

def test_success_status_comes_from_the_responses_block():
    spec = make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"], ok="201")
    valid = [c for c in cases_of(spec, "n", validity="valid")]
    assert {c["expected_status"] for c in valid} == {201}


def test_invalid_status_defaults_to_400_and_follows_the_extension():
    default = make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"])
    custom = make_spec({"n": {"type": "integer", "minimum": 1, "x-invalid-status": 422}}, required=["n"])
    assert {c["expected_status"] for c in cases_of(default, "n", validity="invalid")} == {400}
    assert {c["expected_status"] for c in cases_of(custom, "n", validity="invalid")} == {422}


def test_enforced_false_is_copied_onto_cases():
    spec = make_spec({"mode": {"type": "string", "enum": ["a"], "x-enforced": False}})
    assert all(c["enforced"] is False for c in cases_of(spec, "mode"))
    assert cases_of(spec, "mode", enforced=True) == []


def test_unknown_keywords_are_reported_not_silently_used():
    spec = make_spec({"s": {"type": "string", "pattern": "^a+$"}}, required=["s"])
    notes = generate_from_spec(spec)["operations"][0]["fields"][0]["notes"]
    assert any("pattern" in n for n in notes)


# ---------------------------------------------------------------- refs and errors

def test_component_refs_are_resolved():
    comps = {"schemas": {"Qty": {"type": "integer", "minimum": 3}}}
    spec = make_spec({"a": {"$ref": "#/components/schemas/Qty"}, "b": {"$ref": "#/components/schemas/Qty"}},
                     required=["a", "b"], components=comps)
    report = generate_from_spec(spec)
    for field in ("a", "b"):
        assert by_code(select_cases(report, field=field))["bva.lower.at"]["value"] == 3


def test_broken_and_circular_refs_raise():
    with pytest.raises(GeneratorError):
        resolve_ref({"components": {}}, {"$ref": "#/components/schemas/Nope"})
    loop = {"components": {"schemas": {"A": {"$ref": "#/components/schemas/B"}, "B": {"$ref": "#/components/schemas/A"}}}}
    with pytest.raises(GeneratorError):
        resolve_ref(loop, {"$ref": "#/components/schemas/A"})
    with pytest.raises(GeneratorError):
        resolve_ref({}, {"$ref": "other.yaml#/X"})


@pytest.mark.parametrize("ftype", ["number", "array", "object"])
def test_unsupported_types_raise(ftype):
    with pytest.raises(GeneratorError):
        generate_from_spec(make_spec({"f": {"type": ftype}}))


def test_operations_without_a_json_body_are_skipped():
    spec = {"openapi": "3.0.3", "info": {}, "paths": {"/x": {"get": {"responses": {"200": {"description": "ok"}}}}}}
    assert generate_from_spec(spec)["operations"] == []


# ---------------------------------------------------------------- output shape

def test_output_is_deterministic_json_with_unique_ids_and_explanations():
    spec = make_spec({"n": {"type": "integer", "minimum": 1, "maximum": 9, "x-dynamic-maximum": "stock"},
                      "s": {"type": "string", "minLength": 1, "maxLength": 4},
                      "b": {"type": "boolean"}}, required=["n", "s"])
    first, second = generate_from_spec(spec), generate_from_spec(spec)
    assert report_to_json(first) == report_to_json(second)
    parsed = json.loads(report_to_json(first))
    all_cases = [c for op in parsed["operations"] for c in op["cases"]]
    ids = [c["id"] for c in all_cases]
    assert len(ids) == len(set(ids))
    for c in all_cases:
        assert c["explanation"] and c["partition"]
        assert c["technique"] in ("EP", "BVA") and c["validity"] in ("valid", "invalid")
    assert parsed["summary"]["total_cases"] == len(all_cases)


def test_select_cases_filters():
    spec = make_spec({"n": {"type": "integer", "minimum": 1, "maximum": 9}}, required=["n"])
    report = generate_from_spec(spec)
    assert all(c["technique"] == "BVA" for c in select_cases(report, technique="BVA"))
    assert all(c["validity"] == "invalid" for c in select_cases(report, validity="invalid"))
    assert select_cases(report, field="missing") == []
    assert select_cases(report, operation="POST /nowhere") == []


# ---------------------------------------------------------------- loading and cli

def test_load_spec_errors(tmp_path):
    with pytest.raises(GeneratorError):
        load_spec(tmp_path / "nope.json")
    bad_ext = tmp_path / "spec.txt"
    bad_ext.write_text("{}")
    with pytest.raises(GeneratorError):
        load_spec(bad_ext)
    not_openapi = tmp_path / "x.json"
    not_openapi.write_text('{"swagger": "2.0"}')
    with pytest.raises(GeneratorError):
        load_spec(not_openapi)


def test_load_spec_reads_json(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(make_spec({"n": {"type": "integer", "minimum": 1}})))
    assert load_spec(path)["openapi"] == "3.0.3"


def test_compare_reports_finds_the_verdict_flip():
    before = generate_from_spec(make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"]))
    after = generate_from_spec(make_spec({"n": {"type": "integer", "minimum": 2}}, required=["n"]))
    result = compare_reports(before, after)
    assert [(c["keyword"], c["before"], c["after"]) for c in result["constraints"]] == [("minimum", 1, 2)]
    assert [(v["value"], v["before"], v["after"]) for v in result["verdicts"]] == [("1", "valid", "invalid")]
    assert result["partitions"]["removed"] == []


def test_compare_identical_reports_reports_no_change():
    report = generate_from_spec(make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"]))
    result = compare_reports(report, report)
    assert result["constraints"] == [] and result["verdicts"] == []
    assert result["totals"]["partitions_value_changed"] == 0


def test_cli_generate_writes_a_report(tmp_path, capsys):
    spec_path = tmp_path / "s.json"
    spec_path.write_text(json.dumps(make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"])))
    out = tmp_path / "out.json"
    assert cli.main(["generate", "--spec", str(spec_path), "--out", str(out)]) == 0
    assert json.loads(out.read_text())["summary"]["total_cases"] > 0
    assert "total cases" in capsys.readouterr().out


def test_cli_reports_a_bad_spec_with_exit_code_2(tmp_path, capsys):
    assert cli.main(["generate", "--spec", str(tmp_path / "missing.yaml")]) == 2
    assert "generator error" in capsys.readouterr().err


def test_cli_compare_writes_json_and_markdown(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(report_to_json(generate_from_spec(make_spec({"n": {"type": "integer", "minimum": 1}}, required=["n"]))))
    b.write_text(report_to_json(generate_from_spec(make_spec({"n": {"type": "integer", "minimum": 2}}, required=["n"]))))
    jo, mo = tmp_path / "c.json", tmp_path / "c.md"
    assert cli.main(["compare", "--before", str(a), "--after", str(b), "--json-out", str(jo), "--md-out", str(mo)]) == 0
    assert json.loads(jo.read_text())["totals"]["verdict_flips"] == 1
    assert "constraints that changed" in mo.read_text()
