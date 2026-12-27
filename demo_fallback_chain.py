# -*- coding: utf-8 -*-
"""演示 3.0.51 新增的 AI 三层兜底链与瞬时错误重试（不发真实请求，全部模拟）。"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, r'C:\Users\Kulon\Desktop\KulonTool\kulontool\KulonTool_Source_0.0.1')
from unittest.mock import patch
from modules.marketing.providers import AIClient, Credentials, ProviderError, MODELS, FALLBACK_MODEL

ANSWERED = {'choices': [{'message': {'content': '{"ok":true}'}, 'finish_reason': 'stop'}],
            'usage': {'total_tokens': 7}}
creds = Credentials('https://gw.example/v1', 'p'*24, 's'*24,
                    'https://backup.example/v1', 'b'*24,
                    'https://api.deepseek.com/v1', 'd'*24)

print('可选模型（新客开发下拉）:', MODELS)
print('兜底链: 所选GPT模型 → deepseek-flash → %s（DeepSeek 未配置时自动跳过）\n' % FALLBACK_MODEL)

# ── 场景 1：GPT 失败 → DeepSeek 自动接管 ──────────────────────────────
print('【场景1】GPT 网关故障 → DeepSeek 自动接管')
with patch('modules.marketing.providers.json_request') as request:
    request.side_effect = [ProviderError('接口请求失败（HTTP 503）：模型服务或网关超时，请稍后重试或选择其他已验证模型。',
                                         {'http_status': 503, 'transient': False}), ANSWERED]
    result, usage = AIClient(creds, 'gpt-6.1-sol').complete('Return JSON', {'a': 1})
for i, call in enumerate(request.call_args_list, 1):
    route = call.args[0]
    print('  第%d次调用: %s  model=%s' % (i, route, call.args[2]['model']))
print('  → 成功返回 %s | usage.model=%s | fallback_from=%s\n' % (result, usage['model'], usage['fallback_from']))

# ── 场景 2：GPT 与 DeepSeek 都失败 → mimo 兜底 ────────────────────────
print('【场景2】GPT、DeepSeek 均失败 → mimo 最后兜底')
with patch('modules.marketing.providers.json_request') as request:
    request.side_effect = [ProviderError('主模型不可用。'), ProviderError('DeepSeek 不可用。'), ANSWERED]
    result, usage = AIClient(creds, 'gpt-6.1-sol').complete('Return JSON', {'a': 1})
for i, call in enumerate(request.call_args_list, 1):
    print('  第%d次调用: %s  model=%s' % (i, call.args[0], call.args[2]['model']))
print('  → 成功返回 %s | usage.model=%s | fallback_from=%s\n' % (result, usage['model'], usage['fallback_from']))

# ── 场景 3：三条路线全部失败 → 完整报错 ──────────────────────────────
print('【场景3】三条路线全部失败 → 组合报错（含每条原因，不含密钥）')
with patch('modules.marketing.providers.json_request') as request:
    request.side_effect = [ProviderError('主模型不可用。'), ProviderError('DeepSeek 不可用。'),
                           ProviderError('备用模型不可用。')]
    try:
        AIClient(creds, 'gpt-6.1-sol').complete('Return JSON', {})
    except ProviderError as error:
        print('  → 报错文案:', error)
        print('  → details.fallback_model =', error.details['fallback_model'])
print()

# ── 场景 4：瞬时错误自动重试 1 次 ────────────────────────────────────
print('【场景4】瞬时网络抖动（连接超时）→ 自动重试 1 次后成功')
with patch('modules.marketing.providers.time.sleep') as sleep, \
     patch('modules.marketing.providers.json_request') as request:
    request.side_effect = [ProviderError('接口连接超时、连接失败或返回内容无法解析，请重试。', {'transient': True}), ANSWERED]
    result, _ = AIClient(creds, 'gpt-6.1-sol').complete('Return JSON', {'a': 1})
print('  → 共调用 %d 次（第1次瞬时失败后自动重试），等待退避 %s，最终成功\n' % (request.call_count, sleep.call_args))

# ── 场景 5：永久错误不浪费重试，直接降级 ────────────────────────────
print('【场景5】永久错误（鉴权失败）→ 不重试，直接降级到 DeepSeek')
with patch('modules.marketing.providers.time.sleep') as sleep, \
     patch('modules.marketing.providers.json_request') as request:
    request.side_effect = [ProviderError('接口鉴权失败，请检查密钥配置。', {'http_status': 401, 'transient': False}), ANSWERED]
    result, usage = AIClient(creds, 'gpt-6.1-sol').complete('Return JSON', {})
print('  → 第1次调用后立即降级（无重试等待 %s），由 %s 应答\n' % (sleep.called, usage['model']))
