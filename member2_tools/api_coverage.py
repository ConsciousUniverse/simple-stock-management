"""pytest plugin that measures how much of the documented api the member 2 tests exercise.

enable it only when you want the numbers (it is not loaded by default):
    python -m pytest tests/member2 -q -p member2_tools.api_coverage

it records every call made through rest_framework's APIClient (method, path, caller, body, status)
and every generator case id used as a test parameter, then compares them with the openapi spec.

criteria reported
  C1 operation coverage   documented operations that were called at least once
  C2 status-code coverage documented (operation, status) pairs that were seen at least once
  C3 generated-case use   generator cases (original spec) that were executed as test parameters
  C4 unique test cases    test functions that sent requests, counted once per distinct request sequence
                          (same endpoint + caller + body + database state before the call)
"""
import hashlib
import json
from pathlib import Path

from member2_tools.generator import generate_from_file, load_spec

ROOT = Path(__file__).resolve().parent
SPEC = ROOT / "specs" / "transfer_api.yaml"
OUT_JSON = ROOT / "generated" / "api_coverage.json"
OUT_MD = ROOT / "generated" / "api_coverage.md"

_state = {"calls": [], "case_ids": set(), "per_test": {}, "current": None}


def _db_signature():
    """short hash of the rows a transfer can change; empty string when the db is not available."""
    try:
        from stock_manager.models import Admin, Item, ShopItem, TransferItem
        parts = [
            sorted(Item.objects.values_list("sku", "quantity", "is_active")),
            sorted(ShopItem.objects.values_list("shop_user_id", "item_id", "quantity")),
            sorted(TransferItem.objects.values_list("shop_user_id", "item_id", "quantity", "ordered")),
            list(Admin.objects.values_list("edit_lock", flat=True)),
        ]
        return hashlib.md5(repr(parts).encode()).hexdigest()[:8]
    except Exception:
        return ""


def _normalise(path):
    path = path.split("?")[0]
    return path if path.endswith("/") else path + "/"


def pytest_configure(config):
    from rest_framework.test import APIClient

    original = APIClient.generic

    def recording(self, method, path, data="", *args, **kwargs):
        user = getattr(getattr(self, "handler", None), "_force_user", None)
        caller = getattr(user, "username", "anonymous")
        before = _db_signature() if method.upper() != "GET" else ""
        response = original(self, method, path, data, *args, **kwargs)
        record = (method.upper(), _normalise(path), caller, str(data), before)
        _state["calls"].append((record[0], record[1], response.status_code))
        if _state["current"] is not None:
            _state["per_test"].setdefault(_state["current"], []).append(record)
        return response

    APIClient.generic = recording
    config._m2_original_generic = original


def pytest_runtest_setup(item):
    _state["current"] = item.nodeid
    case = getattr(getattr(item, "callspec", None), "params", {}).get("case")
    if isinstance(case, dict) and "id" in case:
        _state["case_ids"].add(case["id"])


def pytest_runtest_teardown(item):
    _state["current"] = None


def pytest_unconfigure(config):
    from rest_framework.test import APIClient
    if hasattr(config, "_m2_original_generic"):
        APIClient.generic = config._m2_original_generic


def _documented_pairs(spec):
    pairs = set()
    for path, item in spec["paths"].items():
        for method in ("get", "post"):
            if method in item:
                for code in item[method]["responses"]:
                    pairs.add((method.upper(), path, int(code)))
    return pairs


def build_report():
    spec = load_spec(SPEC)
    documented = _documented_pairs(spec)
    operations = sorted({(m, p) for m, p, _ in documented})
    seen_pairs = {(m, p, s) for m, p, s in _state["calls"]}
    seen_ops = {(m, p) for m, p, _ in seen_pairs}

    generated = generate_from_file(SPEC)
    all_ids = {c["id"] for op in generated["operations"] for c in op["cases"]}
    used_ids = _state["case_ids"] & all_ids

    signatures = {}
    for nodeid, records in _state["per_test"].items():
        signatures.setdefault(tuple(records), []).append(nodeid)
    duplicates = {i: ids for i, ids in enumerate(signatures.values()) if len(ids) > 1}

    return {
        "C1_operations": {"documented": len(operations), "called": len(seen_ops & set(operations)),
                          "missing": [list(o) for o in operations if o not in seen_ops]},
        "C2_status_codes": {"documented": len(documented), "seen": len(documented & seen_pairs),
                            "missing": [list(p) for p in sorted(documented - seen_pairs)]},
        "C3_generated_cases": {"generated": len(all_ids), "executed": len(used_ids),
                               "not_executed": sorted(all_ids - used_ids)},
        "C4_unique_cases": {"test_functions_with_requests": len(_state["per_test"]),
                            "unique_request_sequences": len(signatures),
                            "duplicate_groups": len(duplicates),
                            "duplicates": [v for v in duplicates.values()]},
        "calls_recorded": len(_state["calls"]),
    }


def _markdown(r):
    def pct(a, b):
        return "%.1f%%" % (100.0 * a / b) if b else "n/a"
    c1, c2, c3, c4 = r["C1_operations"], r["C2_status_codes"], r["C3_generated_cases"], r["C4_unique_cases"]
    lines = ["# api coverage (member 2 tests against member2_tools/specs/transfer_api.yaml)", "",
             "| criterion | covered | total | percent |", "|---|---|---|---|",
             "| C1 operations called | %d | %d | %s |" % (c1["called"], c1["documented"], pct(c1["called"], c1["documented"])),
             "| C2 documented status codes seen | %d | %d | %s |" % (c2["seen"], c2["documented"], pct(c2["seen"], c2["documented"])),
             "| C3 generated cases executed | %d | %d | %s |" % (c3["executed"], c3["generated"], pct(c3["executed"], c3["generated"])),
             "", "unique test cases (C4): %d test functions sent requests, %d distinct request sequences, %d duplicate groups."
             % (c4["test_functions_with_requests"], c4["unique_request_sequences"], c4["duplicate_groups"]), ""]
    if c2["missing"]:
        lines += ["status codes documented but never seen:"] + ["- %s %s -> %s" % tuple(m) for m in c2["missing"]] + [""]
    if c1["missing"]:
        lines += ["operations never called:"] + ["- %s %s" % tuple(m) for m in c1["missing"]] + [""]
    if c3["not_executed"]:
        lines += ["generated cases never executed:"] + ["- %s" % i for i in c3["not_executed"]] + [""]
    return "\n".join(lines)


def pytest_sessionfinish(session, exitstatus):
    if not _state["calls"]:
        return
    report = build_report()
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(_markdown(report), encoding="utf-8")
    tr = session.config.pluginmanager.get_plugin("terminalreporter")
    if tr:
        tr.write_line("")
        tr.write_line("api coverage written to %s" % OUT_MD)
        c = report
        tr.write_line("C1 %d/%d  C2 %d/%d  C3 %d/%d  C4 unique %d of %d"
                      % (c["C1_operations"]["called"], c["C1_operations"]["documented"],
                         c["C2_status_codes"]["seen"], c["C2_status_codes"]["documented"],
                         c["C3_generated_cases"]["executed"], c["C3_generated_cases"]["generated"],
                         c["C4_unique_cases"]["unique_request_sequences"], c["C4_unique_cases"]["test_functions_with_requests"]))
