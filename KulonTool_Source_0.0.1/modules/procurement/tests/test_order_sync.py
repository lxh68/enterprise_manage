from datetime import timedelta
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from modules.procurement.integrations import FumengOrderSource, SalesOrderQueryError
from modules.procurement.order_sync import LAUNCH, RETIRED, OrderImport
from modules.procurement.repository import BusinessRepository


class OrderImportTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.client = Mock()
        self.source = FumengOrderSource(self.client)
        self.sync = OrderImport(BusinessRepository(root.name), lambda: self.source)
        self.rows = {}
        self.quantity = 2
        self.client.sales_order_headers.side_effect = lambda: (list(self.rows.values()) * 2, 'ok')
        self.client.sales_order_structure.side_effect = self.structure

    def row(self, number, status):
        self.rows[number] = {'key_id': '20', 'billCode': number, '_convert': {'auditState': status}}

    def structure(self, struct, **params):
        if struct == 1:
            return [self.rows[params['bill_code']]]
        return [{'key_id': '1', 'saleQty': self.quantity}, {'key_id': '2', 'saleQty': 10}]

    def test_launch_updates_withdrawal_and_restart(self):
        self.row('OLD', '审核通过')
        self.row('NEW', '审核中')
        self.sync.sync(LAUNCH - timedelta(seconds=1))
        self.client.sales_order_headers.assert_not_called()
        self.sync.sync(LAUNCH)
        self.row('NEW', '审核通过')
        for retired in RETIRED:
            self.row(retired, '审核通过')
        self.sync.sync(LAUNCH + timedelta(hours=10, minutes=59))
        self.assertEqual(self.sync.list_orders('', 0, 5)['total'], 0)
        morning = LAUNCH + timedelta(hours=11)
        self.sync.sync(morning)
        self.assertEqual(self.sync.list_orders('', 0, 5)['total'], 1)
        self.assertEqual(len(self.sync.get('new')['lines']), 2)
        self.assertIsNone(self.sync.get('OLD'))
        self.assertTrue(all(not self.sync.get(no) for no in RETIRED))
        restarted = OrderImport(self.sync.repo, lambda: self.source)
        restarted.sync(morning)
        self.assertEqual(self.client.sales_order_headers.call_count, 2)
        self.quantity = 8
        afternoon = LAUNCH + timedelta(hours=15, minutes=30)
        with unittest.mock.patch.object(self.source, 'project_order', side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                restarted.sync(afternoon)
        self.assertEqual(restarted.get('NEW')['lines'][0]['quantity'], 2)
        restarted.sync(afternoon)
        self.assertEqual(restarted.list_orders('NEW', 0, 50)['total'], 1)
        self.assertEqual(restarted.get('NEW')['lines'][0]['quantity'], 8)
        self.row('NEW', '审核中')
        restarted.sync(morning + timedelta(days=1))
        self.assertIsNone(restarted.get('NEW'))

    def test_missing_baseline_does_not_admit_historical_orders(self):
        with self.assertRaisesRegex(SalesOrderQueryError, '零点基线'):
            self.sync.sync(LAUNCH + timedelta(hours=11))
        self.client.sales_order_headers.assert_not_called()
