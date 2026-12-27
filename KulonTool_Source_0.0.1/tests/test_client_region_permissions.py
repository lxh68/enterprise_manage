import unittest

from core.permissions import PermissionChecker, client_scope_label


class ClientRegionPermissionTests(unittest.TestCase):
    def test_unset_marketing_region_is_not_an_all_customer_grant(self):
        user = {'username': 'synthetic-marketing', 'role': 'salesperson', 'region': '',
                'department_managed': True, 'permissions': ['tab.quote'], 'assigned_operators': []}
        rows = [{'owner_id': '亚洲D1'}, {'owner_id': '欧洲D0'}, {'owner_id': 'Free'}]
        self.assertEqual(client_scope_label(user), '未设置区域')
        self.assertEqual(PermissionChecker(user).filter_clients(rows), [])
        user['permissions'].append('client.view_all')
        self.assertEqual(client_scope_label(user), '全区域（含Free）')
        self.assertEqual(PermissionChecker(user).filter_clients(rows), rows)
        self.assertFalse(PermissionChecker(user).can_view_all_business_documents())

    def test_assigned_operator_scope_is_described_without_claiming_all_regions(self):
        user = {'role': 'salesperson', 'region': '', 'assigned_operators': ['brown']}
        self.assertEqual(client_scope_label(user), '按分配业务员')
        self.assertEqual(PermissionChecker(user).filter_clients([
            {'owner_id': '亚洲D1'}, {'owner_id': '欧洲D0'}, {'owner_id': 'Free'}]), [{'owner_id': '亚洲D1'}])

    def test_region_only_salesperson_sees_clients_in_own_region(self):
        checker = PermissionChecker(
            {
                "username": "asia-test",
                "role": "salesperson",
                "region": "亚洲区",
                "assigned_operators": [],
            }
        )
        clients = [
            {"company_name": "Asia Customer", "region": "亚洲区"},
            {"company_name": "North America Customer", "region": "北美区"},
            {"company_name": "Unassigned Customer", "region": ""},
        ]

        visible = checker.filter_clients(clients)

        self.assertEqual([client["company_name"] for client in visible], ["Asia Customer"])

    def test_admin_still_sees_all_regions(self):
        checker = PermissionChecker(
            {"username": "admin", "role": "admin", "region": "亚洲区"}
        )
        clients = [
            {"company_name": "Asia Customer", "region": "亚洲区"},
            {"company_name": "North America Customer", "region": "北美区"},
        ]

        self.assertEqual(checker.filter_clients(clients), clients)


if __name__ == "__main__":
    unittest.main()
