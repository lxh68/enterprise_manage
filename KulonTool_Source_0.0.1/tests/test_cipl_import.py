# -*- coding: utf-8 -*-
"""Importing an existing PI: refused writes must explain why."""

import unittest
from unittest import mock

from core.document_access import write_failure_text


class _FakeClient:
    def __init__(self, error=''):
        self.last_write_error = error


class ImportFailureTextTests(unittest.TestCase):
    def _text(self, error, client=True):
        fake = _FakeClient(error)
        with mock.patch('controlled.client.client_mode', return_value=client), \
                mock.patch('controlled.client.get_client', return_value=fake):
            return write_failure_text('PI 记录保存失败，请刷新后重试')

    def test_default_message_when_nothing_is_known(self):
        self.assertEqual(self._text(''), 'PI 记录保存失败，请刷新后重试')

    def test_local_mode_keeps_default(self):
        self.assertEqual(self._text('无权操作此记录', client=False),
                         'PI 记录保存失败，请刷新后重试')

    def test_owner_conflict_explains_the_way_out(self):
        text = self._text('无权操作此记录')
        self.assertIn('其他业务员', text)
        self.assertIn('归属', text)
        self.assertNotIn('（', text)

    def test_other_refusal_keeps_the_reason(self):
        self.assertEqual(self._text('保存失败或结果未确认'),
                         'PI 记录保存失败，请刷新后重试（保存失败或结果未确认）')


if __name__ == '__main__':
    unittest.main()
