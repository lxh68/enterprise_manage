import copy
import json
import unittest

from modules.email.application import PrepareEmail
from modules.email.domain import EmailError, EmailRequest, MAX_REQUEST_BYTES


class Access:
    def __init__(self, key="Brown"):
        self.key = key
        self.calls = []

    def require_access(self, salesperson_id, *, export):
        self.calls.append((salesperson_id, export))
        if self.key == "DENIED":
            raise EmailError("FORBIDDEN", "test session revoked")
        return self.key


class Catalog:
    def __init__(self):
        self.record = {"brand": "MEANWELL", "model": "RSP-100-24", "price": None, "currency": "USD"}

    def require_version(self, version):
        if version != "synthetic-v1":
            raise EmailError("CATALOG_CONFLICT", "stale catalog")

    def get_product(self, identity, *, version):
        self.require_version(version)
        return copy.deepcopy(self.record)


class EmailContractTests(unittest.TestCase):
    def payload(self):
        return {"contract_version": "email-v1", "catalog_version": "synthetic-v1",
                "template_id": "medical-power", "salesperson_id": "synthetic-salesperson",
                "products": [{"brand": "MEANWELL", "model": "RSP-100-24"}],
                "content": {"subject": "Synthetic only"}, "format": "preview"}

    def prepare(self, payload, access=None, catalog=None):
        return PrepareEmail(access or Access(), catalog or Catalog()).execute(EmailRequest.from_payload(payload))

    def test_authoritative_unknown_price_and_stock_are_not_invented(self):
        result = self.prepare(self.payload())
        self.assertIsNone(result["products"][0]["price"])
        self.assertIsNone(result["products"][0]["originalPrice"])
        self.assertEqual(result["products"][0]["availability"], "Quote on request")

    def test_description_override_preserves_blank_and_does_not_change_catalog(self):
        payload, catalog = self.payload(), Catalog()
        self.assertNotIn('descriptionOverride', self.prepare(payload, catalog=catalog)['products'][0])
        for value in ('Custom product description', ''):
            payload['products'][0]['description_override'] = value
            self.assertEqual(self.prepare(payload, catalog=catalog)['products'][0]['descriptionOverride'], value)
        self.assertNotIn('descriptionOverride', catalog.record)
        for value in (None, 123, ['text'], 'a' * 2001):
            payload['products'][0]['description_override'] = value
            with self.assertRaises(EmailError):
                self.prepare(payload)

    def test_price_override_keeps_company_original(self):
        payload, catalog = self.payload(), Catalog()
        payload["products"][0]["unit_price_override"] = "9.99"
        catalog.record["price"] = "12.30"
        result = self.prepare(payload, catalog=catalog)["products"][0]
        self.assertEqual((result["price"], result["originalPrice"]), ("9.99", "12.30"))
        self.assertEqual(catalog.record["price"], "12.30")

    def test_explicit_null_override_means_inquiry(self):
        payload, catalog = self.payload(), Catalog()
        payload["products"][0]["unit_price_override"] = None
        catalog.record["price"] = "12.30"
        self.assertIsNone(self.prepare(payload, catalog=catalog)["products"][0]["price"])

    def test_rejects_nine_products_before_catalog_access(self):
        payload = self.payload()
        payload["products"] *= 9
        with self.assertRaises(EmailError):
            EmailRequest.from_payload(payload)

    def test_rejects_duplicate_identity_and_missing_brand(self):
        payload = self.payload()
        payload["products"] *= 2
        with self.assertRaises(EmailError):
            EmailRequest.from_payload(payload)
        payload["products"] = [{"model": "RSP-100-24"}]
        with self.assertRaises(EmailError):
            EmailRequest.from_payload(payload)

    def test_does_not_accept_client_prices_or_role(self):
        for key in ("price", "currency", "imageUrl"):
            payload = self.payload()
            payload["products"][0][key] = "spoofed"
            with self.assertRaises(EmailError):
                EmailRequest.from_payload(payload)
        payload = self.payload()
        payload["role"] = "admin"
        with self.assertRaises(EmailError):
            EmailRequest.from_payload(payload)

    def test_invalid_price_values_do_not_turn_into_zero(self):
        for value in ("", " ", 0, -1, True, "NaN", "Infinity", "1000000001"):
            payload = self.payload()
            payload["products"][0]["unit_price_override"] = value
            with self.subTest(value=value), self.assertRaises(EmailError):
                EmailRequest.from_payload(payload)

    def test_session_revocation_and_missing_signature_are_rejected(self):
        for key in ("DENIED", "", "unknown"):
            with self.subTest(key=key), self.assertRaises(EmailError) as caught:
                self.prepare(self.payload(), access=Access(key))
            self.assertEqual(caught.exception.code, "FORBIDDEN")

    def test_exports_request_export_authorization(self):
        for fmt in ("preview", "html", "png", "eml"):
            payload, access = self.payload(), Access()
            payload["format"] = fmt
            self.prepare(payload, access=access)
            self.assertEqual(access.calls, [("synthetic-salesperson", fmt != "preview")])

    def test_stale_catalog_unknown_template_and_identity_mismatch(self):
        payload = self.payload()
        payload["catalog_version"] = "old"
        with self.assertRaises(EmailError) as caught:
            self.prepare(payload)
        self.assertEqual(caught.exception.code, "CATALOG_CONFLICT")
        payload = self.payload()
        payload["template_id"] = "typo"
        with self.assertRaises(EmailError):
            self.prepare(payload)
        catalog = Catalog()
        catalog.record["brand"] = "OTHER"
        with self.assertRaises(EmailError):
            self.prepare(self.payload(), catalog=catalog)

    def test_other_brand_is_not_rendered_with_meanwell_branding(self):
        payload = self.payload()
        payload["products"][0]["brand"] = "OTHER"
        with self.assertRaises(EmailError):
            self.prepare(payload)

    def test_raw_json_limit_duplicate_keys_and_constants(self):
        for raw in (b" " * (MAX_REQUEST_BYTES + 1), b'{"x":1,"x":2}', b'{"x":NaN}', b'\xff'):
            with self.assertRaises(EmailError):
                EmailRequest.from_bytes(raw)
        result = EmailRequest.from_bytes(json.dumps(self.payload()).encode("utf-8"))
        self.assertEqual(result.salesperson_id, "synthetic-salesperson")

    def test_subject_and_content_cannot_inject_unsupported_fields(self):
        for content in ({"subject": "Hi\r\nBcc: x"}, {"assetBaseUrl": "file:///local"},
                        {"cta_url": "javascript:alert(1)"}, {"compatibility_mode": "true"}):
            payload = self.payload()
            payload["content"] = content
            with self.assertRaises(EmailError):
                EmailRequest.from_payload(payload)


if __name__ == "__main__":
    unittest.main()
