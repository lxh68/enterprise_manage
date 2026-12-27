from __future__ import annotations

import json
import tempfile
import unittest
import requests
from pathlib import Path
from unittest.mock import patch

from utils import fumamx_credentials
from utils.fumamx_client import (
    LIST_URL,
    OPEN_DETAIL_URL,
    TOKEN_URL,
    CUSTOMER_MODULE,
    PRODUCT_MODULE,
    FumamxClient,
)
from ui.fumamx_customer_adapter import normalize_customers
from utils.customer_search import customer_document_code


class FakeResponse:
    def __init__(self, status_code=200, data=None, headers=None):
        self.status_code = status_code
        self._data = data
        self.headers = headers or {}
        self.closed = False

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data

    def close(self):
        self.closed = True


class QueueSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if not self.responses:
            raise AssertionError("unexpected network request")
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def token_response(token="memory-token"):
    return FakeResponse(
        data={
            "code": "0",
            "data": {"accessToken": token, "expiresIn": 3600},
        }
    )


def api_response(data):
    return FakeResponse(data={"code": "0", "data": data})


def make_client(session, **settings):
    config = {"enabled": True, "app_id": "app-id", **settings}
    return FumamxClient(
        config,
        app_secret="test-secret",
        session=session,
        time_fn=lambda: 1_000.0,
    )


class TransportRecoveryTests(unittest.TestCase):
    def test_sales_order_401_refreshes_token_and_retries_same_read_once(self):
        session = QueueSession(token_response("old"), FakeResponse(status_code=401), token_response("new"),
                               api_response({"struct_1": [{"billCode": "test-order"}]}))
        client = make_client(session)
        self.assertEqual(client.sales_order_structure(1, bill_code="test-order"), [{"billCode": "test-order"}])
        self.assertEqual([call[1] for call in session.calls], [TOKEN_URL, OPEN_DETAIL_URL, TOKEN_URL, OPEN_DETAIL_URL])
        self.assertEqual(session.calls[1][2]["json"], session.calls[3][2]["json"])
        self.assertEqual(session.calls[3][2]["headers"]["accessToken"], "new")

    def test_sales_order_401_retry_does_not_loop(self):
        session = QueueSession(token_response("old"), FakeResponse(status_code=401), token_response("new"),
                               FakeResponse(status_code=401))
        with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
            make_client(session).sales_order_structure(1, bill_code="test-order")
        self.assertEqual(len(session.calls), 4)

    def test_quick_token_disconnect_retries_once_without_exposing_secret(self):
        session = QueueSession(requests.ConnectionError('test-secret'), token_response())
        with self.assertLogs('utils.fumamx_client', level='WARNING') as logs:
            ok, message = make_client(session).test_connection()
        self.assertTrue(ok)
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.calls[0][2]['json'], session.calls[1][2]['json'])
        self.assertEqual(session.calls[1][2]['timeout'], (3.0, 8.0))
        self.assertNotIn('test-secret', '\n'.join(logs.output) + message)

    def test_page_disconnect_retries_same_page_and_preserves_rights(self):
        session = QueueSession(token_response(), api_response({'totalNum': 2, 'list': [{'key_id': '1'}]}),
                               requests.ConnectionError('dropped'),
                               api_response({'totalNum': 2, 'list': [{'key_id': '2'}]}))
        with self.assertLogs('utils.fumamx_client', level='WARNING'):
            rows, message = make_client(session).list_records(CUSTOMER_MODULE, page_size=1, respect_rights=True)
        self.assertEqual([r['key_id'] for r in rows], ['1', '2'])
        self.assertEqual(session.calls[2][2]['json'], session.calls[3][2]['json'])
        self.assertIs(session.calls[3][2]['json']['withoutRight'], False)

    def test_exhausted_retry_discards_partial_rows(self):
        session = QueueSession(token_response(), api_response({'totalNum': 2, 'list': [{'key_id': '1'}]}),
                               requests.ConnectionError('test-secret'), requests.ConnectionError('test-secret'))
        with self.assertLogs('utils.fumamx_client', level='WARNING'):
            rows, message = make_client(session).list_records(CUSTOMER_MODULE, page_size=1)
        self.assertIsNone(rows)
        self.assertIn('客户资料读取', message)
        self.assertNotIn('test-secret', message)
        self.assertEqual(len(session.calls), 4)

    def test_certificate_and_proxy_errors_never_retry(self):
        for error in (requests.exceptions.SSLError('test-secret'), requests.exceptions.ProxyError('test-secret')):
            with self.subTest(error=type(error).__name__), self.assertLogs('utils.fumamx_client', level='WARNING'):
                session = QueueSession(error)
                ok, message = make_client(session).test_connection()
                self.assertFalse(ok)
                self.assertEqual(len(session.calls), 1)
                self.assertNotIn('test-secret', message)

    def test_slow_timeout_does_not_double_wait(self):
        session = QueueSession(requests.ReadTimeout('test-secret'))
        with patch('utils.fumamx_client.time.monotonic', side_effect=[0, 30]), self.assertLogs('utils.fumamx_client', level='WARNING'):
            ok, message = make_client(session).test_connection()
        self.assertFalse(ok)
        self.assertIn('超时', message)
        self.assertEqual(len(session.calls), 1)


class CredentialsTests(unittest.TestCase):
    def setUp(self):
        # Never consult a developer's real shared credential file in a unit test.
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        isolated = patch.object(fumamx_credentials, 'FUMAMX_SHARED_CONFIG_FILE',
                                str(Path(temporary.name) / 'absent.json'))
        isolated.start()
        self.addCleanup(isolated.stop)

    def test_shared_fumamx_record_is_read_by_all_clients(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            shared_file = Path(temporary_directory) / "fumamx_api.json"
            with patch.object(
                fumamx_credentials, "FUMAMX_SHARED_CONFIG_FILE", str(shared_file)
            ), patch.object(fumamx_credentials, "load_password", return_value=""):
                self.assertTrue(
                    fumamx_credentials.save_shared_fumamx_settings(
                        {"enabled": True, "app_id": "shared-app"},
                        app_secret="shared-secret",
                    )
                )
                self.assertEqual(
                    fumamx_credentials.load_shared_fumamx_settings(),
                    {"enabled": True, "app_id": "shared-app"},
                )
                self.assertEqual(
                    fumamx_credentials.load_shared_app_secret(), "shared-secret"
                )
                self.assertEqual(
                    fumamx_credentials.load_app_secret(), "shared-secret"
                )
                stored = json.loads(shared_file.read_text(encoding="utf-8"))
                self.assertEqual(stored["app_secret"], "shared-secret")

    def test_shared_secret_can_be_rotated_without_losing_app_id(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            shared_file = Path(temporary_directory) / "fumamx_api.json"
            with patch.object(
                fumamx_credentials, "FUMAMX_SHARED_CONFIG_FILE", str(shared_file)
            ), patch.object(fumamx_credentials, "load_password", return_value=""):
                self.assertTrue(
                    fumamx_credentials.save_shared_fumamx_settings(
                        {"enabled": True, "app_id": "shared-app"},
                        app_secret="old-secret",
                    )
                )
                self.assertTrue(
                    fumamx_credentials.store_shared_app_secret("new-secret")
                )
                self.assertEqual(
                    fumamx_credentials.load_shared_fumamx_settings(),
                    {"enabled": True, "app_id": "shared-app"},
                )
                self.assertEqual(
                    fumamx_credentials.load_shared_app_secret(), "new-secret"
                )

    def test_secret_uses_windows_credential_wrapper_without_plaintext_fallback(self):
        with patch.object(fumamx_credentials, "store_password", return_value=True) as store:
            self.assertTrue(fumamx_credentials.store_app_secret("secret-value"))
        self.assertEqual(
            store.call_args.args,
            ("KulonTool.Fumamx.AppSecret.v1", "secret-value"),
        )

        with patch.object(
            fumamx_credentials, "load_password", return_value="secret-value"
        ):
            self.assertEqual(fumamx_credentials.load_app_secret(), "secret-value")

        with patch.object(fumamx_credentials, "delete_password", return_value=True):
            self.assertTrue(fumamx_credentials.delete_app_secret())

    def test_invalid_secret_is_not_sent_to_credential_manager(self):
        with patch.object(fumamx_credentials, "store_password") as store:
            self.assertFalse(fumamx_credentials.store_app_secret(""))
            self.assertFalse(fumamx_credentials.store_app_secret("bad\nsecret"))
        store.assert_not_called()


class EndpointSecurityTests(unittest.TestCase):
    def test_config_cannot_override_fixed_token_endpoint(self):
        session = QueueSession(token_response())
        client = make_client(
            session,
            token_url="https://evil.example/token",
            list_url="https://evil.example/list",
            detail_url="https://evil.example/detail",
        )

        ok, message = client.test_connection()

        self.assertTrue(ok, message)
        self.assertEqual(session.calls[0][1], TOKEN_URL)
        self.assertFalse(session.calls[0][2]["allow_redirects"])

    def test_plaintext_secret_in_settings_is_ignored(self):
        with patch("utils.fumamx_client.load_app_secret", return_value=""):
            client = FumamxClient(
                {"enabled": True, "app_id": "app", "app_secret": "plaintext"},
                session=QueueSession(),
            )
            self.assertFalse(client.enabled)
            ok, message = client.test_connection()

        self.assertFalse(ok)
        self.assertIn("App Secret", message)
        self.assertNotIn("plaintext", message)

    def test_rejects_unsafe_redirect_before_second_request(self):
        unsafe_locations = (
            "http://opengw.fumamx.com/auth-server/open/acquire_token",
            "https://evil.example/auth-server/open/acquire_token",
            "https://opengw.fumamx.com:444/auth-server/open/acquire_token",
            "https://user@opengw.fumamx.com/auth-server/open/acquire_token",
            "https://opengw.fumamx.com/bill-server/pure/get_page_list",
        )
        for location in unsafe_locations:
            with self.subTest(location=location):
                session = QueueSession(
                    FakeResponse(302, headers={"Location": location})
                )
                client = make_client(session)
                ok, message = client.test_connection()
                self.assertFalse(ok)
                self.assertEqual(len(session.calls), 1)
                self.assertNotIn("test-secret", message)

    def test_allows_valid_same_endpoint_redirect(self):
        redirect = FakeResponse(
            307, headers={"Location": "/auth-server/open/acquire_token"}
        )
        session = QueueSession(redirect, token_response())
        client = make_client(session)

        ok, message = client.test_connection()

        self.assertTrue(ok, message)
        self.assertEqual(len(session.calls), 2)
        self.assertTrue(redirect.closed)

    def test_server_error_does_not_echo_secret_or_response_message(self):
        session = QueueSession(
            FakeResponse(
                data={
                    "code": "-1",
                    "message": "test-secret memory-token must never be shown",
                }
            )
        )
        client = make_client(session)

        ok, message = client.test_connection()

        self.assertFalse(ok)
        self.assertIn("code=-1", message)
        self.assertNotIn("test-secret", message)
        self.assertNotIn("memory-token", message)


class GenericReadTests(unittest.TestCase):
    def test_list_records_paginates_with_cached_memory_token(self):
        session = QueueSession(
            token_response(),
            api_response(
                {
                    "totalNum": 3,
                    "list": [
                        {"key_id": "1", "custName": "One"},
                        {"key_id": "2", "custName": "Two"},
                    ],
                }
            ),
            api_response(
                {"totalNum": 3, "list": [{"key_id": "3", "custName": "Three"}]}
            ),
        )
        client = make_client(session)

        rows, message = client.list_records(CUSTOMER_MODULE, page_size=2)

        self.assertEqual(message, "ok")
        self.assertEqual([row["key_id"] for row in rows], ["1", "2", "3"])
        self.assertEqual([call[1] for call in session.calls], [TOKEN_URL, LIST_URL, LIST_URL])
        self.assertEqual(session.calls[1][2]["json"]["page"], {"from": 0, "size": 2})
        self.assertEqual(session.calls[2][2]["json"]["page"], {"from": 2, "size": 2})
        self.assertEqual(session.calls[1][2]["headers"]["accessToken"], "memory-token")

    def test_capped_page_size_does_not_truncate_known_total(self):
        session = QueueSession(token_response(),
                               api_response({'totalNum': 3, 'list': [{'key_id': '1'}, {'key_id': '2'}]}),
                               api_response({'totalNum': 3, 'list': [{'key_id': '3'}]}))
        rows, message = make_client(session).list_records(CUSTOMER_MODULE, page_size=500, respect_rights=True)
        self.assertEqual(message, 'ok')
        self.assertEqual(len(rows), 3)
        self.assertEqual(session.calls[2][2]['json']['page'], {'from': 2, 'size': 500})
        self.assertIs(session.calls[1][2]['json']['withoutRight'], False)

    def test_empty_page_before_reported_total_is_not_success(self):
        session = QueueSession(token_response(), api_response({'totalNum': 2, 'list': [{'key_id': '1'}]}),
                               api_response({'totalNum': 2, 'list': []}))
        rows, message = make_client(session).list_records(CUSTOMER_MODULE, page_size=500)
        self.assertIsNone(rows)
        self.assertIn('完整', message)

    def test_detail_uses_module_specific_endpoint_and_struct_id(self):
        session = QueueSession(
            token_response(),
            api_response({"struct_1": [{"billCode": "P-1", "spuName": "Power"}]}),
        )
        client = make_client(session)

        rows, message = client.detail(
            CUSTOMER_MODULE, struct_id=1, bill_code="C-1"
        )

        self.assertEqual(message, "ok")
        self.assertEqual(rows[0]["spuName"], "Power")
        self.assertEqual(session.calls[1][1], OPEN_DETAIL_URL)
        self.assertEqual(
            session.calls[1][2]["json"],
            {"moduleCode": CUSTOMER_MODULE, "structId": 1, "billCode": "C-1"},
        )

    def test_disallowed_module_and_structure_do_not_touch_network(self):
        session = QueueSession()
        client = make_client(session)

        rows, message = client.list_records("NewUnknown")
        self.assertIsNone(rows)
        self.assertIn("白名单", message)
        rows, message = client.detail(CUSTOMER_MODULE, struct_id=999, master_key_id="1")
        self.assertIsNone(rows)
        self.assertIn("结构号", message)
        for forbidden_module in ("NewSC001", "NewSC002"):
            rows, message = client.list_records(forbidden_module)
            self.assertIsNone(rows)
            self.assertIn("白名单", message)
        rows, message = client.list_records(PRODUCT_MODULE)
        self.assertIsNone(rows)
        self.assertIn("列表读取", message)
        self.assertEqual(session.calls, [])

    def test_product_detail_is_allowlisted_only_for_image_lookup(self):
        session = QueueSession(
            token_response(),
            api_response({
                "struct_1": [{
                    "billCode": "P-1",
                    "imagesId": "[{\"url\": \"https://cdncerespuc.fumamx.com/p.png\"}]",
                }]
            }),
        )
        client = make_client(session)

        product, message = client.get_product_detail("P-1")

        self.assertEqual(message, "ok")
        self.assertEqual(product["billCode"], "P-1")
        self.assertEqual(session.calls[1][2]["json"], {
            "moduleCode": PRODUCT_MODULE,
            "structId": 1,
            "billCode": "P-1",
        })

    def test_product_image_uses_signed_fumamx_url_and_local_cache(self):
        image_value = json.dumps([
            {
                "fileId": "file-1",
                "name": "LRS-35-5.png",
                "url": "https://cdncerespuc.fumamx.com/LRS-35-5.png?sig=test",
            }
        ])
        image_response = FakeResponse(
            data=None,
            headers={"content-type": "image/png"},
        )
        image_response.content = b"png-bytes"
        session = QueueSession(
            token_response(),
            api_response({
                "struct_1": [{"billCode": "P-1", "imagesId": image_value}]
            }),
            image_response,
        )
        client = make_client(session)

        with tempfile.TemporaryDirectory() as temporary_directory:
            path, message = client.fetch_product_image(
                "LRS-35-5", "P-1", cache_dir=temporary_directory
            )
            self.assertTrue(path)
            self.assertTrue(Path(path).is_file())
            self.assertEqual(message, "已从孚盟获取图片")
            self.assertEqual([call[0] for call in session.calls], ["POST", "POST", "GET"])


class NormalizationTests(unittest.TestCase):
    def test_customer_from_fumamx_drives_document_code(self):
        response = {
            "totalNum": 1,
            "list": [{
                "key_id": "EXAMPLE-CUSTOMER-001",
                "billCode": "EXAMPLE-001",
                "custName": "Example Customer",
                "custShortName": "EXC",
                "customstr2": "EXC",
                "custAddr": "Example Street 1",
                "mailAddress": "buyer@example.invalid",
                "contName": "Example Buyer",
                "tel": "+1 000 0000",
                "_convert": {
                    "countryId_1": "Example Country",
                    "provinceId_1": "Example Province",
                    "cityId_1": "Example City",
                    "custAreas": "Example Region",
                },
            }],
        }
        session = QueueSession(token_response(), api_response(response))

        customers, message = make_client(session).list_customers()

        self.assertEqual(message, "ok")
        normalized = normalize_customers(customers)
        self.assertEqual(len(normalized), 1)
        customer = normalized[0]
        self.assertEqual(customer["company_name"], "Example Customer")
        self.assertEqual(customer["short_code"], "EXC")
        self.assertEqual(customer_document_code(customer), "EXC")
        self.assertEqual(customer["address_country"], "Example Country")
        self.assertEqual(customer["region"], "Example Region")

    def test_customer_normalization_keeps_only_minimal_raw_identity(self):
        session = QueueSession(
            token_response(),
            api_response(
                {
                    "totalNum": 1,
                    "list": [
                        {
                            "key_id": "C-1",
                            "billCode": "CUS-1",
                            "custName": "ACME",
                            "custAddr": "Main Street",
                            "mailAddress": "buyer@example.test",
                            "appSecret": "must-drop",
                            "privateUnknown": "must-not-be-persisted",
                            "_convert": {
                                "countryId": "Germany",
                                "ownerCtId": "Alice",
                            },
                        }
                    ],
                }
            ),
        )
        client = make_client(session)

        customers, message = client.list_customers()

        self.assertEqual(message, "ok")
        customer = customers[0]
        self.assertEqual(customer["company_name"], "ACME")
        self.assertEqual(customer["address_country"], "Germany")
        self.assertEqual(customer["email"], "buyer@example.test")
        self.assertEqual(
            customer["raw"],
            {
                "module_code": CUSTOMER_MODULE,
                "key_id": "C-1",
                "bill_code": "CUS-1",
            },
        )
        self.assertNotIn("privateUnknown", customer["raw"])

    def test_contact_request_and_normalization(self):
        contact_session = QueueSession(
            token_response(),
            api_response(
                {
                    "totalNum": 1,
                    "list": [
                        {
                            "key_id": "CT-1",
                            "contName": "Jane",
                            "mailAddress": "jane@example.test",
                            "primaryContact": 1,
                        }
                    ],
                }
            ),
        )
        contacts, message = make_client(contact_session).list_customer_contacts("101")
        self.assertEqual(message, "ok")
        self.assertTrue(contacts[0]["is_primary"])
        sub_bill = contact_session.calls[1][2]["json"]["subBill"]
        self.assertEqual(sub_bill["keyId"], 101)
        self.assertEqual(sub_bill["originModuleCode"], CUSTOMER_MODULE)


if __name__ == "__main__":
    unittest.main()
