"""Opt-in email operations sharing KULON Authority, with no new employee credentials."""
from copy import deepcopy
import json

from core import auth
from core.permissions import PermissionChecker, TAB_EMAIL, EMAIL_EXPORT
from modules.email.application import PrepareEmail
from modules.email.domain import EmailError, EmailRequest, MAX_REQUEST_BYTES, require
from modules.email.vendor.registry import SIGNATURE_KEYS, SIGNATURE_EMAILS, TEMPLATE_IDS


class BoundAccess:
    def __init__(self, service, authority, token):
        self.service, self.authority, self.token = service, authority, token

    def require_access(self, salesperson_id, *, export):
        _, signatures = self.service.identities(self.authority, self.token, export=export)
        require(salesperson_id in signatures, '此业务员身份没有已核对的签名映射', 'FORBIDDEN')
        return signatures[salesperson_id]['compiler_key']


class EmailService:
    def __init__(self, catalog_provider, signature_bindings):
        self.catalog_provider = catalog_provider
        self.signature_bindings = signature_bindings  # Trusted loader, not browser data.

    def identities(self, authority, token, *, export=False):
        with authority.lock:
            user = authority._account(token)
            require(not user.get('must_change_password'), '请先完成修改密码', 'SESSION_EXPIRED')
            checker = PermissionChecker(user)
            require(checker.can(TAB_EMAIL) and (not export or checker.can(EMAIL_EXPORT)), '所属部门未开放此邮件操作', 'FORBIDDEN')
            require(user.get('role') == 'admin' or (user.get('department_managed') is True
                    and user.get('department_enabled') is True), '需要有效的部门权限', 'FORBIDDEN')
            operators = {str(row.get('username') or '').strip().casefold(): row for row in auth.load_operators()}
            allowed = set(operators) if checker.is_admin else {str(item).strip().casefold() for item in checker.assigned_operators}
            bindings = deepcopy(self.signature_bindings())
            require(isinstance(bindings, dict), '签名映射不可用', 'FORBIDDEN')
            signatures = {}
            for operator_id in sorted(allowed & operators.keys() & bindings.keys()):
                binding, operator = bindings[operator_id], operators[operator_id]
                if not isinstance(binding, dict):
                    continue
                key, verified_email = binding.get('compiler_key'), binding.get('verified_email')
                if (not isinstance(key, str) or key not in SIGNATURE_KEYS or not isinstance(verified_email, str)
                        or not verified_email.strip() or verified_email.casefold() != str(operator.get('email') or '').casefold()
                        or verified_email.casefold() != SIGNATURE_EMAILS[key].casefold()):
                    continue
                signatures[operator_id] = {'id': operator_id, 'label': operator.get('display_name') or operator_id,
                                           'compiler_key': key}
            return deepcopy(user), signatures

    def handle(self, authority, operation, body, token):
        try:
            require(operation in ('email.bootstrap', 'email.products', 'email.prepare'), '不支持的邮件操作')
            user, signatures = self.identities(authority, token)
            try:
                size = len(json.dumps(body, ensure_ascii=False, allow_nan=False).encode('utf-8'))
            except (ValueError, TypeError):
                raise EmailError('VALIDATION', '邮件请求不是有效JSON') from None
            require(size <= MAX_REQUEST_BYTES, '邮件请求超过2MiB限制')
            snapshot = self.catalog_provider()  # I/O outside legacy business lock.
            user, signatures = self.identities(authority, token)
            if operation == 'email.bootstrap':
                require(not body, '启动请求不接受自报身份')
                own = str(user['username']).strip().casefold()
                return {'contract_version': 'email-v1', 'catalog_version': snapshot.version,
                        'signatures': [{'id': row['id'], 'label': row['label']} for row in signatures.values()],
                        'selected_signature_id': own if own in signatures else '',
                        'categories': snapshot.search(limit=1)['categories'],
                        'notice': '明纬邮件目录；历史报价发送前请核价，系列图片仅供参考。',
                        'templates': sorted(TEMPLATE_IDS), 'export_available': PermissionChecker(user).can(EMAIL_EXPORT)}
            if operation == 'email.products':
                require(set(body) <= {'query', 'category', 'image_only', 'offset', 'limit'}, '未知查询字段')
                return snapshot.search(**body)
            request = EmailRequest.from_payload(body)
            result = PrepareEmail(BoundAccess(self, authority, token), snapshot).execute(request)
            # Recheck session and mapping after catalog work; never return a stale signature after revocation.
            key = BoundAccess(self, authority, token).require_access(request.salesperson_id, export=request.format != 'preview')
            require(key == result['salespersonKey'], '签名映射已变更，请刷新', 'FORBIDDEN')
            return result
        except EmailError as error:
            from controlled.authority import ServiceError
            raise ServiceError(error.code, str(error)) from None
