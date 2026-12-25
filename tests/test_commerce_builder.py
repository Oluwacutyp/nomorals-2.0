"""Wave-4 commerce builder: catalog/cart/checkout/receipt/builder.

No real money anywhere: every plan/receipt asserts
real_money=False and charge_attempted=False.
"""

from __future__ import annotations

import copy
import json
import unittest

from nomorals.tools.commerce_builder import commerce_builder

CATALOG = [
    {"id": "ankara-dress", "name": "Ankara Dress",
     "price_minor": 2500000, "currency": "NGN", "stock": 4,
     "category": "fashion", "tags": ["ankara", "dress"],
     "description": "Handmade ankara dress"},
    {"id": "shea-butter", "name": "Shea Butter 500g",
     "price_minor": 450000, "currency": "NGN", "stock": 20,
     "category": "beauty", "tags": ["shea"]},
    {"id": "sold-out", "name": "Sold Out Item",
     "price_minor": 100, "currency": "NGN", "stock": 0},
]
CAT = json.dumps(CATALOG)
CART = json.dumps([{"product_id": "ankara-dress", "qty": 2},
                   {"product_id": "shea-butter", "qty": 1}])
FIELDS = "buyer_name,buyer_contact,delivery_address"


class CommerceBuilderTests(unittest.TestCase):
    def test_status_no_real_money(self):
        out = commerce_builder("status")
        self.assertTrue(out["ok"])
        self.assertFalse(out["real_money"])
        self.assertFalse(out["charge_attempted"])

    def test_catalog_search_filter_page(self):
        out = commerce_builder("catalog", query="ankara",
                               catalog_json=CAT)
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["products"][0]["id"], "ankara-dress")
        out = commerce_builder("catalog", category="beauty",
                               catalog_json=CAT)
        self.assertEqual([p["id"] for p in out["products"]],
                         ["shea-butter"])
        out = commerce_builder("catalog", catalog_json="[]")
        self.assertEqual(out["total"], 0)

    def test_catalog_validation_strict(self):
        for bad in (
                [{"id": "x", "name": "X", "price_minor": 1.5}],
                [{"id": "x", "name": "X", "price_minor": True}],
                [{"id": "bad id!", "name": "X", "price_minor": 1}],
                [{"id": "x", "name": "X", "price_minor": 1,
                  "surprise": 1}],
                [{"id": "x", "name": "X", "price_minor": 1},
                 {"id": "x", "name": "Y", "price_minor": 2}],
                [{"id": "x", "name": "X", "price_minor": -1}],
                [{"id": "x", "name": "X", "price_minor": 1,
                  "currency": "ngn"}]):
            out = commerce_builder("catalog",
                                   catalog_json=json.dumps(bad))
            self.assertFalse(out["ok"], bad)
            self.assertEqual(out["error_kind"], "bad_input")

    def test_cart_pricing_integer_minor_half_up(self):
        out = commerce_builder(
            "cart", catalog_json=CAT, cart_json=CART,
            discount_bps=1000, tax_bps=750, shipping_minor=150000)
        self.assertTrue(out["checkout_ready"])
        self.assertEqual(out["subtotal_minor"], 5450000)
        self.assertEqual(out["discount_minor"], 545000)
        # (5450000-545000)*750/10000 = 367875 exactly
        self.assertEqual(out["tax_minor"], 367875)
        self.assertEqual(out["total_minor"],
                         4905000 + 367875 + 150000)
        self.assertEqual(out["currency"], "NGN")

    def test_cart_blockers_named_not_corrected(self):
        cart = json.dumps([
            {"product_id": "ankara-dress", "qty": 99},
            {"product_id": "ghost", "qty": 1},
            {"product_id": "ankara-dress", "qty": 1}])
        out = commerce_builder("cart", catalog_json=CAT,
                               cart_json=cart)
        kinds = [b["kind"] for b in out["blockers"]]
        self.assertEqual(kinds, ["insufficient_stock",
                                 "unknown_product",
                                 "duplicate_line"])
        self.assertFalse(out["checkout_ready"])

    def test_cart_mixed_currency_and_empty(self):
        catalog = json.dumps(CATALOG + [
            {"id": "usd-item", "name": "USD", "price_minor": 5,
             "currency": "USD", "stock": 1}])
        cart = json.dumps([{"product_id": "shea-butter", "qty": 1},
                           {"product_id": "usd-item", "qty": 1}])
        out = commerce_builder("cart", catalog_json=catalog,
                               cart_json=cart)
        self.assertIn("mixed_currency",
                      [b["kind"] for b in out["blockers"]])
        self.assertIsNone(out["currency"])
        out = commerce_builder("cart", catalog_json=CAT,
                               cart_json="[]")
        self.assertEqual(out["blockers"][0]["kind"], "empty_cart")

    def test_checkout_plan_blockers_and_no_charge(self):
        out = commerce_builder("checkout_plan", catalog_json=CAT,
                               cart_json=CART)
        self.assertFalse(out["checkout_ready"])
        self.assertEqual(out["blockers"][0]["kind"],
                         "missing_fields")
        self.assertFalse(out["real_money"])
        self.assertFalse(out["charge_attempted"])
        out = commerce_builder(
            "checkout_plan", catalog_json=CAT, cart_json=CART,
            provided_fields=FIELDS, payment_rungs="card,wallet")
        self.assertTrue(out["checkout_ready"])
        self.assertEqual(out["payment_rungs"], ["card", "wallet"])
        again = commerce_builder(
            "checkout_plan", catalog_json=CAT, cart_json=CART,
            provided_fields=FIELDS, payment_rungs="card,wallet")
        self.assertEqual(out["plan_id"], again["plan_id"])
        bad = commerce_builder(
            "checkout_plan", catalog_json=CAT, cart_json=CART,
            provided_fields=FIELDS, payment_rungs="crypto_moon")
        self.assertFalse(bad["ok"])

    def test_receipt_deterministic_and_verify(self):
        out = commerce_builder("receipt", catalog_json=CAT,
                               cart_json=CART,
                               provided_fields=FIELDS)
        self.assertTrue(out["ok"])
        receipt = out["receipt"]
        self.assertFalse(receipt["real_money"])
        again = commerce_builder("receipt", catalog_json=CAT,
                                 cart_json=CART,
                                 provided_fields=FIELDS)
        self.assertEqual(receipt["receipt_id"],
                         again["receipt"]["receipt_id"])
        verified = commerce_builder(
            "verify_receipt", receipt_json=json.dumps(receipt))
        self.assertTrue(verified["valid"], verified)

    def test_receipt_tamper_fails_and_unready_refused(self):
        receipt = commerce_builder(
            "receipt", catalog_json=CAT, cart_json=CART,
            provided_fields=FIELDS)["receipt"]
        tampered = copy.deepcopy(receipt)
        tampered["total_minor"] += 1
        out = commerce_builder(
            "verify_receipt", receipt_json=json.dumps(tampered))
        self.assertFalse(out["valid"])
        self.assertTrue(out["findings"])
        refused = commerce_builder("receipt", catalog_json=CAT,
                                   cart_json=CART)
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error_kind"], "refused")

    def test_builder_plan_composes_department(self):
        out = commerce_builder("builder", catalog_json=CAT,
                               shop_name="Anu Fabrics")
        self.assertTrue(out["ok"])
        self.assertEqual(out["product_count"], 3)
        self.assertIn("category:fashion", out["pages"])
        self.assertIn("ankara-dress", out["feed_json"])
        self.assertEqual(len(out["cover_briefs"]), 3)
        self.assertFalse(out["cover_briefs"][0]["generated"])
        self.assertFalse(out["deployed"])
        self.assertFalse(out["published"])

    def test_product_and_unknown_action(self):
        out = commerce_builder("product", catalog_json=CAT,
                               product_id="shea-butter")
        self.assertTrue(out["product"]["in_stock"])
        out = commerce_builder("product", catalog_json=CAT,
                               product_id="nope")
        self.assertEqual(out["error_kind"], "not_found")
        self.assertFalse(commerce_builder("charge_card")["ok"])


if __name__ == "__main__":
    unittest.main()
