"""Read the official product catalog from the isolated logistics service."""
import json
from pathlib import Path
from threading import Lock
from time import monotonic

import requests

from controlled.authority import ServiceError
from core.permissions import PermissionChecker
from utils.windows_credentials import load_password


ORIGIN = 'https://192.168.2.150:9443'
CA_BUNDLE = Path(__file__).resolve().parents[3] / 'KULON_Admin' / 'kulon-ca.pem'
SOURCE_CONFIG = 'state/logistics-product-source.json'
CREDENTIAL_PREFIX = 'KulonTool.LocalLogistics.ReadOnlyCatalog.v1:'
PRODUCT_READS = frozenset({'list', 'asset'})
LOCAL_VIEWER = 'logistics_sales_demo'
CUSTOMER_DIRECTORY_SECONDS = 60


def request(operation, body, token=''):
    if operation not in {'login', 'logout', 'products.list', 'products.asset', 'fumamx.customers'}:
        raise ValueError('物流联调仅允许读取产品及授权客户资料')
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(ORIGIN + '/v1/call', json={'operation': operation, 'body': body},
                                    headers={'Authorization': 'Bearer ' + token} if token else {},
                                    verify=str(CA_BUNDLE), allow_redirects=False, timeout=(4, 15))
            payload = response.json()
    except requests.exceptions.SSLError:
        raise ServiceError('upstream', '正式产品服务器证书校验失败') from None
    except (requests.RequestException, ValueError):
        raise ServiceError('upstream', '正式产品服务器暂不可用') from None
    if response.status_code != 200 or not isinstance(payload, dict) or not payload.get('ok'):
        code = payload.get('code') if isinstance(payload, dict) else None
        if code == 'unauthorized':
            raise ServiceError(code, '正式产品账号认证已失效，请重新连接')
        if code == 'forbidden':
            raise ServiceError(code, '正式产品账号没有该产品资料的读取权限')
        if code == 'invalid' and operation == 'products.asset':
            raise ServiceError(code, '正式目录未提供该型号的资料，请在产品中心确认')
        raise ServiceError('upstream', '正式产品服务器未接受此请求')
    return payload['result']


def login(username, password):
    result = request('login', {'username': username, 'password': password})
    token = result['token']
    try:
        if result['user'].get('role') == 'admin':
            raise ServiceError('forbidden', '请使用具备产品查询权限的普通正式账号')
        request('products.list', {'limit': 1}, token)
    except (ServiceError, ValueError):
        logout(token)
        raise
    return token


def logout(token):
    if token:
        try:
            request('logout', {}, token)
        except ServiceError:
            pass


class LogisticsLiveProducts:
    """Attach a read-only upstream to one explicitly configured local workbench."""

    def __init__(self, local, root, local_customers=None):
        self.local = local
        self.local_customers = local_customers
        self.config = Path(root) / SOURCE_CONFIG
        self.lock = Lock()
        self.customer_lock = Lock()
        self.customer_directory = None
        self.identity = None
        self.token = ''

    def handle(self, user, operation, body):
        if operation not in PRODUCT_READS:
            raise ServiceError('forbidden', '物流工作台仅允许读取产品资料')
        username = self._configured_account()
        if not username:
            return self.local.handle(user, operation, body)
        if not (user.get('username', '').casefold() == LOCAL_VIEWER
                and PermissionChecker(user).can('tab.search')
                and self.local.authority.module_catalog.allowed('products.search', user)):
            raise ServiceError('forbidden', '当前联调账号没有产品查询权限')
        return self._read(username, 'products.' + operation, body)

    def customers(self, user):
        username = self._configured_account()
        if not username:
            return self.local_customers(user)
        if (user.get('username', '').casefold() != LOCAL_VIEWER
                or not PermissionChecker(user).can_any('tab.quote', 'tab.pi', 'tab.cipl')):
            raise ServiceError('forbidden', '当前联调账号没有客户资料读取权限')
        with self.customer_lock:
            directory = self.customer_directory
            if directory and directory[0] == username and directory[1] > monotonic():
                return directory[2]
            self.customer_directory = None
            rows = self._read(username, 'fumamx.customers', {})[0]
            if rows is not None:
                self.customer_directory = (username, monotonic() + CUSTOMER_DIRECTORY_SECONDS, rows)
            return rows

    def _configured_account(self):
        try:
            document = self.config.read_text(encoding='utf-8')
        except FileNotFoundError:
            return None
        try:
            username = json.loads(document)['username']
            if not isinstance(username, str) or not username or len(username) > 64:
                raise ValueError('账号配置无效')
        except (TypeError, KeyError, ValueError):
            raise ServiceError('configuration', '本地产品连接配置无效，请重新连接') from None
        return username

    def _read(self, username, operation, body):
        with self.lock:
            if username != self.identity:
                logout(self.token)
                self.identity, self.token = username, ''
            if not self.token:
                self._connect(username)
            try:
                return request(operation, body, self.token)
            except ServiceError as error:
                if error.code != 'unauthorized':
                    raise
                self.token = ''
                self._connect(username)
                return request(operation, body, self.token)

    def _connect(self, username):
        password = load_password(CREDENTIAL_PREFIX + username.casefold())
        if not password:
            raise ServiceError('configuration', '缺少正式产品账号凭据，请重新连接')
        self.token = login(username, password)
