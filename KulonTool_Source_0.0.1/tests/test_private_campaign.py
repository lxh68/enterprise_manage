"""Objective recommendations use explicit history facts and never change eligibility."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from modules.private_development.campaign import recommend_objective


class RecommendationTests(unittest.TestCase):
    def recommend(self, **row):
        return recommend_objective(row, now=datetime(2026,10,30,tzinfo=timezone.utc))

    def test_old_followup_recommends_reactivation(self):
        result=self.recommend(lastTrackDate='2026-07-01')
        self.assertEqual(result['objective'],'reactivation');self.assertIn('121 天',result['reason'])

    def test_boundary_and_recent_followup(self):
        self.assertEqual(self.recommend(lastTrackDate='2026-08-01')['objective'],'reactivation')
        self.assertEqual(self.recommend(lastTrackDate='2026-08-02')['objective'],'')
        self.assertTrue(self.recommend(lastTrackDate='2026-10-29')['needs_confirmation'])

    def test_missing_history_is_not_first_contact(self):
        self.assertEqual(self.recommend()['objective'],'')
        self.assertEqual(self.recommend(lastTrackInfo='讨论过选型')['objective'],'')

    def test_explicit_never_followed(self):
        self.assertEqual(self.recommend(lastTrackInfo='从未跟进')['objective'],'first_contact')
        self.assertEqual(self.recommend(lastTrackInfo='未跟进',lastTrackDate='2026-10-28')['objective'],'')

    def test_completed_sale_prioritizes_reorder(self):
        self.assertEqual(self.recommend(labels={'custState':'成交'},lastTrackDate='2025-01-01')['objective'],'reorder')
        self.assertEqual(self.recommend(labels={'custStage':'成交客户'})['objective'],'reorder')

    def test_raw_codes_or_order_creation_do_not_prove_sale(self):
        self.assertEqual(self.recommend(custState='3',custStage='16')['objective'],'')
        self.assertEqual(self.recommend(orderCreateDate='2025-01-01')['objective'],'')

    def test_active_and_blocked_never_auto_selected(self):
        for status in ('active','blocked','excluded'):
            self.assertEqual(self.recommend(labels={'custState':'成交'},eligibility={'status':status})['objective'],'')

    def test_invalid_and_future_dates_need_confirmation(self):
        for value in ('yesterday','2026-11-01','2026-13-99'):
            self.assertTrue(self.recommend(lastTrackDate=value)['needs_confirmation'])

    def test_offset_dates_and_no_cross_sell_from_history_alone(self):
        result=self.recommend(lastTrackDate='2026-08-01T23:00:00-02:00')
        self.assertEqual(result['objective'],'')  # UTC Aug 2, 89 calendar days.
        self.assertNotEqual(self.recommend(labels={'custState':'成交'},productRange='电源')['objective'],'cross_sell')

    def test_pure_function_preserves_customer_and_eligibility(self):
        row={'eligibility':{'status':'review','reason':'核实交易'},'labels':{'custState':'成交'}}
        original=deepcopy(row);recommend_objective(row)
        self.assertEqual(row,original)


if __name__=='__main__':unittest.main()
