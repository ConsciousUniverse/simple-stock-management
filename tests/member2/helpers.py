"""plain helper functions shared by the member 2 tests (no fixtures in here)."""
import re
from pathlib import Path

from stock_manager.models import Admin, Item, ShopItem, TransferItem

from member2_tools.generator import generate_from_file, select_cases

ROOT = Path(__file__).resolve().parents[2]
SPEC_DIR = ROOT / "member2_tools" / "specs"
GENERATED_DIR = ROOT / "member2_tools" / "generated"
SPEC_ORIGINAL = SPEC_DIR / "transfer_api.yaml"
SPEC_MODIFIED = SPEC_DIR / "transfer_api_modified.yaml"

URL_TRANSFER = "/api/transfer/"
URL_SUBMIT = "/api/submit-transfer-request/"
URL_COMPLETE = "/api/complete-transfer/"
URL_TRANSFER_ITEMS = "/api/transfer_items/"
URL_SHOP_ITEMS = "/api/shop_items/"
URL_ITEMS = "/api/items/"
URL_SET_LOCK = "/api/set_edit_lock_status/"
URL_GET_LOCK = "/api/get_edit_lock_status/"

OP_TRANSFER = "POST /api/transfer/"
OP_COMPLETE = "POST /api/complete-transfer/"
OP_SET_LOCK = "POST /api/set_edit_lock_status/"

SKU = "SKU-1"
STOCK = 10

# generated once at import time; the generator reads the spec, it never touches the database
ORIGINAL = generate_from_file(SPEC_ORIGINAL)
MODIFIED = generate_from_file(SPEC_MODIFIED)


# ------------------------------------------------------------ generated case helpers

def case_ids(cases):
    """readable pytest ids such as quantity-bva.lower.below-0"""
    def short(c):
        if c["omit"]:
            return "omitted"
        if c["relative_to"]:
            return "stock%+d" % c["relative_to"]["offset"]
        return re.sub(r"[^A-Za-z0-9_.+-]", "_", repr(c["value"]))[:16] or "empty"
    return ["%s-%s-%s" % (c["field"], c["code"], short(c)) for c in cases]


def resolve(case, stock):
    """concrete value for a case; relative cases become stock + offset"""
    if case["relative_to"]:
        return stock + case["relative_to"]["offset"]
    return case["value"]


def build_body(case, base, stock):
    """copy the base body and put the generated value (or its absence) into the field"""
    body = dict(base)
    if case["omit"]:
        body.pop(case["field"], None)
    else:
        body[case["field"]] = resolve(case, stock)
    return body


def stock_for(case):
    """warehouse stock to create, so that stock never decides the outcome of a static-range case.

    a valid absolute value must not be blocked by stock, and an invalid absolute value must not be
    rejected merely because stock ran out: the spec rule under test has to be the only reason.
    relative (stock +/- n) cases keep the standard stock because they test the stock rule itself.
    """
    if case["relative_to"] or case["omit"]:
        return STOCK
    v = case["value"]
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        return STOCK
    try:
        return max(STOCK, int(v))
    except ValueError:
        return STOCK


def cases(report, operation, field, **filters):
    return select_cases(report, operation=operation, field=field, **filters)


# ------------------------------------------------------------ database helpers

def snapshot():
    """everything a transfer could change, without timestamps, as comparable plain data."""
    return {
        "items": sorted(Item.objects.values_list("sku", "description", "retail_price", "quantity", "is_active")),
        "shop_items": sorted(ShopItem.objects.values_list("shop_user_id", "item_id", "quantity")),
        "transfers": sorted(TransferItem.objects.values_list("shop_user_id", "item_id", "quantity", "ordered")),
        "edit_lock": list(Admin.objects.values_list("edit_lock", flat=True)),
    }


def warehouse_qty(sku=SKU):
    return Item.objects.get(sku=sku).quantity


def shop_qty(user, sku=SKU):
    row = ShopItem.objects.filter(shop_user=user, item_id=sku).first()
    return row.quantity if row else 0


def total_units(sku=SKU):
    """warehouse plus every shop's holding: must stay constant, transfers only move units around."""
    held = sum(ShopItem.objects.filter(item_id=sku).values_list("quantity", flat=True))
    return warehouse_qty(sku) + held


def set_lock(on):
    Admin.objects.update(edit_lock=bool(on))


def detail(response):
    try:
        return str(response.json().get("detail", ""))
    except Exception:
        return ""


def dispatch_body(quantity, shop_username="shop1", sku=SKU, cancel="false"):
    return {"sku": sku, "quantity": quantity, "shop_user_id": shop_username, "cancel": cancel}


# ------------------------------------------------------------ read-back through the api

def _page_rows(response):
    assert response.status_code == 200, response.content
    return response.json()["results"]


def read_transfer_row(client, sku=SKU):
    """the transfer row the caller can see for this sku, via GET /api/transfer_items/"""
    rows = [r for r in _page_rows(client.get(URL_TRANSFER_ITEMS, {"search": sku})) if r["item"]["sku"] == sku]
    assert len(rows) <= 1, "api exposes duplicate transfer rows: %s" % rows
    return rows[0] if rows else None


def read_shop_qty(client, sku=SKU):
    rows = [r for r in _page_rows(client.get(URL_SHOP_ITEMS, {"search": sku})) if r["item_sku"] == sku]
    assert len(rows) <= 1, "api exposes duplicate shop rows: %s" % rows
    return rows[0]["quantity"] if rows else 0


def read_warehouse_qty(client, sku=SKU):
    rows = [r for r in _page_rows(client.get(URL_ITEMS, {"search": sku})) if r["sku"] == sku]
    return rows[0]["quantity"] if rows else None


class Lifecycle:
    """drives one shop user + one manager through the api and reads everything back through GET."""

    def __init__(self, shop_client, manager_client, shop_user, sku=SKU):
        self.shop, self.manager, self.user, self.sku = shop_client, manager_client, shop_user, sku

    def request(self, qty):
        return self.shop.post(URL_TRANSFER, {"sku": self.sku, "transfer_quantity": qty}, format="json")

    def submit(self):
        return self.shop.post(URL_SUBMIT, {}, format="json")

    def dispatch(self, qty):
        return self.manager.post(URL_COMPLETE, dispatch_body(qty, self.user.username, self.sku), format="json")

    def cancel(self, by="manager"):
        client = self.manager if by == "manager" else self.shop
        return client.post(URL_COMPLETE, dispatch_body(1, self.user.username, self.sku, cancel="true"), format="json")

    def observe(self):
        row = read_transfer_row(self.shop, self.sku)
        return {
            "row": None if row is None else {"quantity": row["quantity"], "ordered": row["ordered"]},
            "warehouse": read_warehouse_qty(self.manager, self.sku),
            "shop": read_shop_qty(self.shop, self.sku),
        }
