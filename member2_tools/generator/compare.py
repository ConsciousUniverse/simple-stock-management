"""compare two generator reports (before / after a constraint change).

three views of the change:
  1. constraints  - which schema keywords changed for each field
  2. partitions   - which named partitions (case codes) appeared, vanished or got a new value
  3. verdicts     - concrete values whose valid/invalid verdict flipped
"""


def _field_constraints(report):
    out = {}
    for op in report["operations"]:
        for f in op["fields"]:
            out[(op["operation"], f["name"])] = f["constraints"]
    return out


def _case_map(report):
    return {c["id"]: c for op in report["operations"] for c in op["cases"]}


def _value_key(case):
    if case["omit"]:
        return (case["operation"], case["field"], "<omitted>")
    if case["relative_to"]:
        r = case["relative_to"]
        return (case["operation"], case["field"], "%s%+d" % (r["name"], r["offset"]))
    return (case["operation"], case["field"], repr(case["value"]))


def compare_reports(before, after):
    result = {"constraints": [], "partitions": {"added": [], "removed": [], "value_changed": [], "unchanged": 0},
              "verdicts": [], "totals": {}}

    # 1. constraint keywords
    b_fields, a_fields = _field_constraints(before), _field_constraints(after)
    for key in sorted(set(b_fields) | set(a_fields)):
        b, a = b_fields.get(key, {}), a_fields.get(key, {})
        for kw in sorted(set(b) | set(a)):
            if b.get(kw) != a.get(kw):
                result["constraints"].append({
                    "operation": key[0], "field": key[1], "keyword": kw,
                    "before": b.get(kw, "(absent)"), "after": a.get(kw, "(absent)"),
                })

    # 2. partitions by case id
    bc, ac = _case_map(before), _case_map(after)
    for cid in ac:
        if cid not in bc:
            c = ac[cid]
            result["partitions"]["added"].append(_brief(c))
    for cid in bc:
        if cid not in ac:
            result["partitions"]["removed"].append(_brief(bc[cid]))
    for cid in bc:
        if cid in ac:
            b, a = bc[cid], ac[cid]
            if (b["value"], b["relative_to"], b["validity"]) != (a["value"], a["relative_to"], a["validity"]):
                result["partitions"]["value_changed"].append({
                    "id": cid, "partition_before": b["partition"], "partition_after": a["partition"],
                    "value_before": _show(b), "value_after": _show(a),
                    "validity_before": b["validity"], "validity_after": a["validity"],
                })
            else:
                result["partitions"]["unchanged"] += 1

    # 3. verdict flips per concrete value
    b_by_val = {_value_key(c): c for c in bc.values()}
    a_by_val = {_value_key(c): c for c in ac.values()}
    for key in sorted(set(b_by_val) & set(a_by_val), key=str):
        b, a = b_by_val[key], a_by_val[key]
        if b["validity"] != a["validity"]:
            result["verdicts"].append({
                "operation": key[0], "field": key[1], "value": key[2],
                "before": b["validity"], "after": a["validity"],
                "why": "was %s under the old rule, now %s" % (b["partition"], a["partition"]),
            })

    result["totals"] = {
        "cases_before": len(bc), "cases_after": len(ac),
        "partitions_added": len(result["partitions"]["added"]),
        "partitions_removed": len(result["partitions"]["removed"]),
        "partitions_value_changed": len(result["partitions"]["value_changed"]),
        "partitions_unchanged": result["partitions"]["unchanged"],
        "verdict_flips": len(result["verdicts"]),
    }
    return result


def _show(case):
    if case["omit"]:
        return "<omitted>"
    if case["relative_to"]:
        r = case["relative_to"]
        return "%s%+d" % (r["name"], r["offset"])
    return repr(case["value"])


def _brief(case):
    return {"id": case["id"], "field": case["field"], "partition": case["partition"],
            "value": _show(case), "validity": case["validity"], "technique": case["technique"]}


def comparison_to_markdown(result, before_label="original", after_label="modified"):
    lines = ["# constraint change comparison (%s -> %s)" % (before_label, after_label), ""]
    t = result["totals"]
    lines += ["generated cases: %d before, %d after. partitions added %d, removed %d, value changed %d, unchanged %d. "
              "verdict flips %d." % (t["cases_before"], t["cases_after"], t["partitions_added"],
                                      t["partitions_removed"], t["partitions_value_changed"],
                                      t["partitions_unchanged"], t["verdict_flips"]), ""]

    lines += ["## 1. constraints that changed", "", "| operation | field | keyword | before | after |", "|---|---|---|---|---|"]
    for c in result["constraints"]:
        lines.append("| %s | %s | %s | %s | %s |" % (c["operation"], c["field"], c["keyword"], c["before"], c["after"]))

    lines += ["", "## 2. partitions that changed value", "",
              "| field | partition (before -> after) | value before | value after | verdict before | verdict after |",
              "|---|---|---|---|---|---|"]
    for c in result["partitions"]["value_changed"]:
        lines.append("| %s | %s -> %s | %s | %s | %s | %s |" % (
            c["id"].split("|")[1], c["partition_before"], c["partition_after"], c["value_before"],
            c["value_after"], c["validity_before"], c["validity_after"]))

    lines += ["", "## 3. partitions that are new", "", "| field | partition | value | verdict | technique |", "|---|---|---|---|---|"]
    for c in result["partitions"]["added"]:
        lines.append("| %s | %s | %s | %s | %s |" % (c["field"], c["partition"], c["value"], c["validity"], c["technique"]))

    lines += ["", "## 4. partitions that disappeared", ""]
    if result["partitions"]["removed"]:
        lines += ["| field | partition | value |", "|---|---|---|"]
        for c in result["partitions"]["removed"]:
            lines.append("| %s | %s | %s |" % (c["field"], c["partition"], c["value"]))
    else:
        lines.append("none: this change only tightened limits, so no partition went away.")

    lines += ["", "## 5. values whose verdict flipped", "", "| field | value | before | after | reason |", "|---|---|---|---|---|"]
    for v in result["verdicts"]:
        lines.append("| %s | %s | %s | %s | %s |" % (v["field"], v["value"], v["before"], v["after"], v["why"]))
    lines.append("")
    return "\n".join(lines)
