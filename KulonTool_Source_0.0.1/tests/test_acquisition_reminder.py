from copy import deepcopy
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import hashlib
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from modules.marketing.reminders import ReminderStore, MESSAGE, SHANGHAI
from controlled.marketing_service import MarketingBackend
from modules.marketing.service import AcquisitionService
from modules.marketing.store import MarketingStore
from modules.marketing.providers import Credentials
from modules.marketing.profiles import DEFAULT_PROFILE
from test_marketing_acquisition import FakeSearch, FakeReader
from ui.acquisition_reminder import AcquisitionReminder
from ui.module_slogans import (EMBEDDED_SLOGAN_TITLES, HERO_SLOGAN_TITLES,
                               SLOGANS, add_module_slogan)


class ReminderStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.time = datetime(2026,11,4,9,29,tzinfo=SHANGHAI)
        self.store = ReminderStore(self.directory, lambda:self.time)

    def tearDown(self):self.temporary.cleanup()

    def test_first_reminder_at_0930_and_every_thirty_minutes_after_display(self):
        self.assertFalse(self.store.check()['due'])
        self.time += timedelta(minutes=1)
        first = self.store.check();self.assertTrue(first['due']);self.assertEqual(first['message'],MESSAGE)
        self.assertTrue(self.store.acknowledge(first['day'],first['lease'])['acknowledged'])
        self.time += timedelta(minutes=29,seconds=59)
        self.assertFalse(self.store.check()['due'])
        self.time += timedelta(seconds=1)
        self.assertTrue(self.store.check()['due'])

    def test_starting_discovery_stops_reminders_and_survives_another_device(self):
        self.time=self.time.replace(hour=10)
        self.store.mark_started()
        other = ReminderStore(self.directory,lambda:self.time)
        self.assertTrue(other.check()['used_today']);self.assertFalse(other.check()['due'])

    def test_usage_before_0930_suppresses_today_but_not_next_day(self):
        self.store.mark_started();self.time += timedelta(hours=2)
        self.assertFalse(self.store.check()['due'])
        self.time += timedelta(days=1)
        self.assertTrue(self.store.check()['due'])

    def test_late_login_catches_up_without_waiting_until_tomorrow(self):
        self.time=self.time.replace(hour=15)
        self.assertTrue(self.store.check()['due'])

    def test_one_account_usage_does_not_suppress_another_account(self):
        self.time=self.time.replace(hour=10)
        self.store.mark_started()
        other=ReminderStore(self.directory/'another-account',lambda:self.time)
        self.assertTrue(other.check()['due'])

    def test_yesterday_display_confirmation_cannot_delay_todays_reminder(self):
        self.time=self.time.replace(hour=10)
        yesterday=self.store.check()
        self.time+=timedelta(days=1)
        self.assertFalse(self.store.acknowledge(yesterday['day'],yesterday['lease'])['acknowledged'])
        self.assertTrue(self.store.check()['due'])

    def test_utc_clock_is_converted_to_shanghai_day_and_0930(self):
        self.time=datetime(2026,11,4,1,29,tzinfo=timezone.utc)
        self.assertFalse(self.store.check()['due'])
        self.time += timedelta(minutes=1)
        result=self.store.check();self.assertTrue(result['due']);self.assertEqual(result['day'],'2026-11-04')

    def test_lease_prevents_duplicate_windows_and_expiration_allows_retry(self):
        self.time=self.time.replace(hour=10)
        first=self.store.check()
        other=ReminderStore(self.directory,lambda:self.time)
        self.assertFalse(other.check()['due'])
        self.time+=timedelta(minutes=5,seconds=1)
        second=other.check();self.assertTrue(second['due']);self.assertNotEqual(first['lease'],second['lease'])
        self.assertFalse(self.store.acknowledge(first['day'],first['lease'])['acknowledged'])

    def test_usage_between_claim_and_display_confirmation_cancels_reminder(self):
        self.time=self.time.replace(hour=10)
        claim=self.store.check();self.store.mark_started()
        result=self.store.acknowledge(claim['day'],claim['lease'])
        self.assertFalse(result['acknowledged']);self.assertTrue(result['used_today'])

    def test_preexisting_today_task_counts_as_used_but_yesterday_does_not(self):
        with closing(sqlite3.connect(self.directory/'acquisition.sqlite3')) as db:
            with db:
                db.execute('CREATE TABLE tasks(day TEXT)')
                db.execute('INSERT INTO tasks VALUES (?)',('2026-11-03',))
        self.time=self.time.replace(hour=10)
        self.assertFalse(self.store.check()['used_today'])
        with closing(sqlite3.connect(self.directory/'acquisition.sqlite3')) as db:
            with db:
                db.execute('INSERT INTO tasks VALUES (?)',('2026-11-04',))
        self.assertTrue(self.store.check()['used_today'])

    def test_accepted_discovery_records_usage_but_opening_or_invalid_settings_do_not(self):
        store=MarketingStore(self.directory/'acquisition.sqlite3')
        service=AcquisitionService(store,FakeSearch(),FakeReader(),Credentials('https://invalid.example','fixture','fixture'))
        reminder=ReminderStore(self.directory)
        self.assertFalse(reminder.check()['used_today'])
        profile=deepcopy(DEFAULT_PROFILE);profile['exclude_signals'].remove('已是我司现有客户')
        with self.assertRaises(ValueError):service.discover(profile,{'batch':0,'searches':1})
        self.assertFalse(reminder.check()['used_today'])
        service.discover(profile,{'batch':1,'searches':1,'model':'gpt-6.1-sol'})
        self.assertTrue(reminder.check()['used_today'])
        with reminder.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM usage_days').fetchone()[0],1)


class ReminderBackendTests(unittest.TestCase):
    def test_endpoint_is_account_scoped_and_does_not_construct_crm_or_ai_service(self):
        with tempfile.TemporaryDirectory() as temporary:
            user={'username':'Sales-A','role':'salesperson','permissions':['tab.marketing']}
            authority=SimpleNamespace(data=Path(temporary),lock=threading.RLock(),_account=lambda _:user)
            backend=MarketingBackend(authority);backend.service=Mock(side_effect=AssertionError('No CRM/AI service'))
            reminder=Mock();reminder.check.return_value={'due':False}
            with patch('modules.marketing.reminders.ReminderStore',return_value=reminder) as factory:
                backend.handle('marketing.reminder_check',{'username':'someone-else'},'session')
                expected=Path(temporary)/'marketing'/hashlib.sha256(b'sales-a').hexdigest()
                factory.assert_called_once_with(expected)
            backend.service.assert_not_called()

    def test_administrators_are_not_reminded(self):
        with tempfile.TemporaryDirectory() as temporary:
            authority=SimpleNamespace(data=Path(temporary),lock=threading.RLock(),_account=lambda _:{'username':'Admin','role':'admin','permissions':['*']})
            backend=MarketingBackend(authority)
            self.assertFalse(backend.handle('marketing.reminder_check',{},'session')['due'])


class ReminderDesktopTests(unittest.TestCase):
    def controller(self):
        client=SimpleNamespace(url='https://fixture.example',username='sales',token='session',
                               user={'role':'salesperson','permissions':['tab.marketing']},call=Mock())
        app=SimpleNamespace(root=Mock(),_post_to_ui=lambda callback:callback())
        return AcquisitionReminder(app,lambda:client),client

    def test_used_today_dismisses_global_reminder_without_display(self):
        controller,client=self.controller();client.call.return_value={'due':False,'used_today':True}
        controller.show_message=Mock();controller.dismiss=Mock()
        with patch('ui.acquisition_reminder.threading.Thread') as thread:
            thread.side_effect=lambda **kwargs:SimpleNamespace(start=lambda:kwargs['target']())
            controller.poll()
        controller.show_message.assert_not_called();controller.dismiss.assert_called_once()
        controller.close()

    def test_a_reminder_is_acknowledged_only_if_its_window_can_be_shown(self):
        for shown in (False,True):
            controller,client=self.controller()
            client.call.return_value={'due':True,'day':'2026-11-04','lease':'a'*32,'message':MESSAGE}
            controller.show_message=Mock(return_value=shown)
            with patch('ui.acquisition_reminder.threading.Thread') as thread:
                thread.side_effect=lambda **kwargs:SimpleNamespace(start=lambda:kwargs['target']())
                controller.poll()
            operations=[call.args[0] for call in client.call.call_args_list]
            self.assertEqual('marketing.reminder_ack' in operations,shown)
            controller.close()

    def test_logging_out_or_switching_accounts_makes_an_inflight_result_stale(self):
        controller,client=self.controller();identity=controller.identity(client)
        client.token='another-session'
        self.assertFalse(controller.current(identity));controller.close()

    def test_reminder_button_restores_app_and_opens_new_customer_module(self):
        controller,_=self.controller()
        app=controller.app
        app._wb_titles=['报价单','新客开发','私域客户开发']
        app._tab_frames={'工作台':'workbench'}
        app._restore_from_tray=Mock();app.notebook=Mock();app._show_workbench_page=Mock()
        controller.open_marketing()
        app._restore_from_tray.assert_called_once()
        app.notebook.select.assert_called_once_with('workbench')
        app._show_workbench_page.assert_called_once_with(1)
        controller.close()

    def test_all_slogans_match_requested_copy(self):
        self.assertEqual(SLOGANS,{
            '新客开发':'不断积累新客户，让你的未来更具期待！！！',
            '私域客户开发':'让每一次沟通，离成功更近一步！！！',
            '喜报':'每一次成交都是对自己的认可和鼓励！！！',
            '报价单':'报价是门艺术，让你的艺术绽放！',
            'PI 形式发票':'PI是你的成功在望，记得策略性的跟进哦！',
            'CI & PL':'CI&PL是你对客户服务的体现，请善待你的客户！'})
        self.assertEqual(EMBEDDED_SLOGAN_TITLES, {'新客开发','私域客户开发','喜报'})
        self.assertEqual(HERO_SLOGAN_TITLES, {'报价单','PI 形式发票','CI & PL'})

    def test_embedded_modules_do_not_add_a_second_native_slogan(self):
        with patch('ui.module_slogans.ttk.Label') as label:
            self.assertIsNone(add_module_slogan(Mock(), '新客开发'))
            self.assertIsNone(add_module_slogan(Mock(), '私域客户开发'))
            self.assertIsNone(add_module_slogan(Mock(), '喜报'))
            label.assert_not_called()


if __name__=='__main__':unittest.main()
