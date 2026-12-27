# -*- coding: utf-8 -*-
import time
from types import MethodType, SimpleNamespace

import pytest

from controlled.client import Client, RemoteError
from ui.main_window import InvoiceApp
from utils.window_activation import activate_existing_window


class FakeWindowAPI:
    def __init__(self, titles):
        self.titles = titles
        self.actions = []

    def GetWindowTextLengthW(self, hwnd):
        return len(self.titles.get(hwnd, ""))

    def GetWindowTextW(self, hwnd, buffer, _size):
        buffer.value = self.titles.get(hwnd, "")
        return len(buffer.value)

    def EnumWindows(self, callback, lparam):
        for hwnd in self.titles:
            callback(hwnd, lparam)
        return 1

    def ShowWindow(self, hwnd, command):
        self.actions.append(('show', hwnd, command))
        return True

    def BringWindowToTop(self, hwnd):
        self.actions.append(('top', hwnd))
        return True

    def SetForegroundWindow(self, hwnd):
        self.actions.append(('foreground', hwnd))
        return True


def test_activate_existing_window_matches_kulon_title_only():
    api = FakeWindowAPI({101: 'Notepad', 202: 'Kulon Tool 3.1.8  -  员工: Alice'})
    assert activate_existing_window(api=api) is True
    assert ('show', 202, 9) in api.actions
    assert ('foreground', 202) in api.actions


def test_activate_existing_window_ignores_unrelated_windows():
    api = FakeWindowAPI({1: 'Notepad', 2: 'Browser'})
    assert activate_existing_window(api=api) is False
    assert api.actions == []


def _transport_with_expired_token(state):
    def transport(operation, body, token):
        state.setdefault('calls', []).append((operation, token))
        if operation == 'login':
            assert body['username'] == state['username']
            assert body['password'] == state['password']
            state['current'] = 'fresh'
            return {'token': 'fresh', 'user': {'username': state['username']}}
        if token == 'old':
            raise RemoteError('unauthorized', '登录已失效')
        return {'operation': operation, 'token': token}
    return transport


def test_expired_server_token_is_reauthenticated_and_request_retried():
    state = {'username': 'alice', 'password': 'secret', 'current': 'old'}
    client = Client('http://127.0.0.1', transport=_transport_with_expired_token(state))
    client.token = 'old'
    client.username = 'alice'
    client.set_reauth_callback(lambda: ('alice', 'secret'))

    assert client.call('catalog.menu') == {'operation': 'catalog.menu', 'token': 'fresh'}
    assert client.token == 'fresh'
    assert [op for op, _token in state['calls']] == ['catalog.menu', 'login', 'catalog.menu']


def test_unauthorized_without_callback_is_not_swallowed():
    client = Client('http://127.0.0.1', transport=lambda *_: (_ for _ in ()).throw(
        RemoteError('unauthorized', '登录已失效')))
    client.token = 'old'
    client.username = 'alice'
    with pytest.raises(RemoteError) as exc:
        client.call('catalog.menu')
    assert exc.value.code == 'unauthorized'


def test_failed_reauth_is_throttled():
    state = {'calls': 0}

    def callback():
        state['calls'] += 1
        return 'alice', 'wrong-password'

    def transport(operation, _body, _token):
        if operation == 'login':
            raise RemoteError('unauthorized', '账号或密码错误')
        raise AssertionError('only login should be attempted')

    client = Client('http://127.0.0.1', transport=transport)
    client.token = 'old'
    client.username = 'alice'
    client.set_reauth_callback(callback)

    assert client._recover_session('old', 0) is False
    assert state['calls'] == 1
    assert client._reauth_blocked_until > time.monotonic()
    assert client._recover_session('old', 0) is False
    assert state['calls'] == 1


def test_logout_does_not_trigger_nested_relogin():
    calls = []

    def transport(operation, _body, _token):
        calls.append(operation)
        raise RemoteError('unauthorized', '登录已失效')

    client = Client('http://127.0.0.1', transport=transport)
    client.token = 'old'
    client.username = 'alice'
    client.set_reauth_callback(lambda: (_ for _ in ()).throw(AssertionError('不应重新登录')))
    client.logout()
    assert calls == ['logout']
    assert client.token == ''


def test_main_window_reauth_credentials_are_process_local_only():
    app = InvoiceApp.__new__(InvoiceApp)
    app.ctx = SimpleNamespace(current_user={
        'username': 'alice', '_login_password': 'secret',
    })
    app._closing = False
    app._request_relogin = False
    assert app._credentials_for_reauth() == ('alice', 'secret')
    app._closing = True
    assert app._credentials_for_reauth() is None
