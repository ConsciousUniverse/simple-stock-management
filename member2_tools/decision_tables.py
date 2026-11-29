"""decision tables for the four agreed business rules.

this file is the single source of truth: tests/member2/test_m2_decision_tables.py runs
every row against the real api, and docs/DECISION_TABLES.md is rendered from the same rows
(python -m member2_tools.decision_tables --write member2_tools/docs/DECISION_TABLES.md).

row keys:
  id         short row id used in test names
  when       the condition values for the row (what the test sets up)
  status     http status the api returns today
  detail     text the response detail must contain (None = not checked)
  effect     what must be true in the database afterwards
"""

# plain-english rule statements, as agreed in the task sheet
RULES = {
    "BR1": "only shop users can request transfers",
    "BR2": "transfer quantity must be positive and cannot exceed available warehouse stock",
    "BR3": "ordered transfers cannot be amended",
    "BR4": "only managers can dispatch; shop users can cancel only their own transfers",
}

MAINTENANCE_TEXT = "warehouse is being maintained"

TABLES = {
    # ---- BR1: who may call POST /api/transfer/ (actor x maintenance mode)
    "BR1": {
        "conditions": ["actor", "maintenance"],
        "rows": [
            {"id": "BR1-01", "when": {"actor": "anonymous", "maintenance": "off"}, "status": 403,
             "detail": "credentials", "effect": "no transfer row"},
            {"id": "BR1-02", "when": {"actor": "shop_user", "maintenance": "off"}, "status": 200,
             "detail": "Transfer successful", "effect": "one pending row for the shop user"},
            {"id": "BR1-03", "when": {"actor": "manager", "maintenance": "off"}, "status": 403,
             "detail": "Permission denied", "effect": "no transfer row"},
            {"id": "BR1-04", "when": {"actor": "no_group_user", "maintenance": "off"}, "status": 403,
             "detail": "Permission denied", "effect": "no transfer row"},
            {"id": "BR1-05", "when": {"actor": "anonymous", "maintenance": "on"}, "status": 403,
             "detail": "credentials", "effect": "no transfer row"},
            {"id": "BR1-06", "when": {"actor": "shop_user", "maintenance": "on"}, "status": 403,
             "detail": MAINTENANCE_TEXT, "effect": "no transfer row"},
            {"id": "BR1-07", "when": {"actor": "manager", "maintenance": "on"}, "status": 403,
             "detail": MAINTENANCE_TEXT, "effect": "no transfer row (maintenance is checked before the role)"},
            {"id": "BR1-08", "when": {"actor": "no_group_user", "maintenance": "on"}, "status": 403,
             "detail": MAINTENANCE_TEXT, "effect": "no transfer row"},
        ],
    },
    # ---- BR2: quantity rule for POST /api/transfer/ (sku exists x quantity class), stock = 10
    "BR2": {
        "conditions": ["sku", "quantity"],
        "rows": [
            {"id": "BR2-01", "when": {"sku": "exists", "quantity": "not an integer ('abc')"}, "status": 400,
             "detail": "must be an integer", "effect": "no transfer row"},
            {"id": "BR2-02", "when": {"sku": "exists", "quantity": "zero or negative (0)"}, "status": 400,
             "detail": "greater than zero", "effect": "no transfer row"},
            {"id": "BR2-03", "when": {"sku": "exists", "quantity": "1 .. stock (10)"}, "status": 200,
             "detail": "Transfer successful", "effect": "pending row, quantity 10, warehouse stock unchanged"},
            {"id": "BR2-04", "when": {"sku": "exists", "quantity": "above stock (11)"}, "status": 400,
             "detail": "Not enough stock", "effect": "no transfer row"},
            {"id": "BR2-05", "when": {"sku": "unknown", "quantity": "not an integer ('abc')"}, "status": 400,
             "detail": "must be an integer", "effect": "no transfer row (quantity is checked before the sku)"},
            {"id": "BR2-06", "when": {"sku": "unknown", "quantity": "zero or negative (-3)"}, "status": 400,
             "detail": "greater than zero", "effect": "no transfer row"},
            {"id": "BR2-07", "when": {"sku": "unknown", "quantity": "1 .. stock (1)"}, "status": 404,
             "detail": "Item not found", "effect": "no transfer row"},
            {"id": "BR2-08", "when": {"sku": "unknown", "quantity": "above stock (999)"}, "status": 404,
             "detail": "Item not found", "effect": "no transfer row (sku is checked before stock)"},
            {"id": "BR2-09", "when": {"sku": "exists, stock 0", "quantity": "1"}, "status": 400,
             "detail": "Not enough stock", "effect": "no transfer row"},
        ],
    },
    # ---- BR3: amend rule (existing transfer state x action)
    "BR3": {
        "conditions": ["existing state", "action"],
        "rows": [
            {"id": "BR3-01", "when": {"state": "none", "action": "request 4"}, "status": 200,
             "detail": "Transfer successful", "effect": "one pending row, quantity 4"},
            {"id": "BR3-02", "when": {"state": "pending (4)", "action": "request 7 (amend)"}, "status": 200,
             "detail": "Transfer successful", "effect": "still one row, quantity 7, still pending"},
            {"id": "BR3-03", "when": {"state": "ordered (4)", "action": "request 7 (amend)"}, "status": 400,
             "detail": "already been ordered", "effect": "row unchanged: quantity 4, ordered"},
            {"id": "BR3-04", "when": {"state": "ordered (4)", "action": "request 4 (same quantity)"}, "status": 400,
             "detail": "already been ordered", "effect": "row unchanged"},
            {"id": "BR3-05", "when": {"state": "none", "action": "submit"}, "status": 400,
             "detail": "no outstanding items", "effect": "no rows"},
            {"id": "BR3-06", "when": {"state": "pending (4)", "action": "submit"}, "status": 200,
             "detail": "successfully submitted", "effect": "row becomes ordered, quantity 4"},
            {"id": "BR3-07", "when": {"state": "ordered (4)", "action": "submit again"}, "status": 400,
             "detail": "no outstanding items", "effect": "row unchanged, still ordered"},
        ],
    },
    # ---- BR4: who may dispatch / cancel (actor x action), item stock 10, ordered transfer of 4 owned by shop1
    "BR4": {
        "conditions": ["actor", "action", "maintenance"],
        "rows": [
            {"id": "BR4-01", "when": {"actor": "manager", "action": "dispatch", "maintenance": "off"}, "status": 200,
             "detail": "action successful", "effect": "warehouse 6, shop1 holds 4, transfer row gone"},
            {"id": "BR4-02", "when": {"actor": "manager", "action": "cancel", "maintenance": "off"}, "status": 200,
             "detail": "action successful", "effect": "warehouse 10, shop1 holds 0, transfer row gone"},
            {"id": "BR4-03", "when": {"actor": "owner_shop_user", "action": "dispatch", "maintenance": "off"}, "status": 403,
             "detail": "not in managers group", "effect": "nothing changes"},
            {"id": "BR4-04", "when": {"actor": "owner_shop_user", "action": "cancel", "maintenance": "off"}, "status": 200,
             "detail": "action successful", "effect": "transfer row gone, no stock moved"},
            {"id": "BR4-05", "when": {"actor": "other_shop_user", "action": "dispatch", "maintenance": "off"}, "status": 403,
             "detail": "not in managers group", "effect": "nothing changes"},
            {"id": "BR4-06", "when": {"actor": "other_shop_user", "action": "cancel", "maintenance": "off"}, "status": 403,
             "detail": "only cancel your own", "effect": "nothing changes"},
            {"id": "BR4-07", "when": {"actor": "no_group_user", "action": "dispatch", "maintenance": "off"}, "status": 403,
             "detail": "not in managers group", "effect": "nothing changes"},
            {"id": "BR4-08", "when": {"actor": "no_group_user", "action": "cancel", "maintenance": "off"}, "status": 403,
             "detail": "only cancel your own", "effect": "nothing changes"},
            {"id": "BR4-09", "when": {"actor": "anonymous", "action": "dispatch", "maintenance": "off"}, "status": 403,
             "detail": "credentials", "effect": "nothing changes"},
            {"id": "BR4-10", "when": {"actor": "anonymous", "action": "cancel", "maintenance": "off"}, "status": 403,
             "detail": "credentials", "effect": "nothing changes"},
            {"id": "BR4-11", "when": {"actor": "manager", "action": "dispatch", "maintenance": "on"}, "status": 200,
             "detail": "action successful", "effect": "managers may still dispatch during maintenance"},
            {"id": "BR4-12", "when": {"actor": "owner_shop_user", "action": "cancel", "maintenance": "on"}, "status": 400,
             "detail": MAINTENANCE_TEXT, "effect": "nothing changes (shop users are blocked during maintenance)"},
        ],
    },
}


def render_markdown():
    out = ["# decision tables (generated from member2_tools/decision_tables.py)", "",
           "every row below is executed against the real api by tests/member2/test_m2_decision_tables.py.", ""]
    for rule_id, text in RULES.items():
        table = TABLES[rule_id]
        cols = sorted({k for r in table["rows"] for k in r["when"]}, key=lambda k: list(table["rows"][0]["when"]).index(k)
                      if k in table["rows"][0]["when"] else 99)
        out += ["## %s - %s" % (rule_id, text), "",
                "| row | " + " | ".join(cols) + " | http status | response contains | effect on data |",
                "|---|" + "---|" * len(cols) + "---|---|---|"]
        for r in table["rows"]:
            out.append("| %s | %s | %d | %s | %s |" % (
                r["id"], " | ".join(str(r["when"].get(c, "")) for c in cols),
                r["status"], r["detail"], r["effect"]))
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    import sys
    text = render_markdown()
    if len(sys.argv) == 3 and sys.argv[1] == "--write":
        with open(sys.argv[2], "w", encoding="utf-8") as fh:
            fh.write(text)
        print("written:", sys.argv[2])
    else:
        print(text)
