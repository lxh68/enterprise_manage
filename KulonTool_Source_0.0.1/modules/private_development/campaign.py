"""Shared workflow options; pure configuration, no UI or providers."""
OBJECTIVES = {'first_contact': '首次触达', 'reactivation': '客户唤醒',
              'reorder': '复购推荐', 'cross_sell': '交叉推荐'}
EVIDENCE = {'website': '客户官网', 'social': '公开社媒线索', 'country': '国家市场情况', 'industry': '行业及应用趋势'}
DEFAULT_CAMPAIGN = {'objective': 'first_contact', 'dimensions': list(EVIDENCE), 'collect_contacts': True}


def recommend_objective(customer, now=None, inactive_days=90):
    """Explain a direction using explicit CRM facts, never grant marketing permission.

    Empty dates do not prove a complete history, and an order creation timestamp
    does not prove a completed sale. Cross-sell needs application analysis.
    """
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    def result(objective, reason):
        return {'objective': objective, 'reason': reason, 'needs_confirmation': not bool(objective),
                'inactive_days': inactive_days}
    if customer.get('eligibility', {}).get('status') in ('active', 'blocked', 'excluded'):
        return result('', '当前客户正在交易或不适合营销，不自动选择营销方向。')
    labels = customer.get('labels', {})
    completed = any(str(labels.get(key, '')).strip() in ('成交', '已成交', '成交客户', '已成交客户')
                    for key in ('custState', 'custStage'))
    value = str(customer.get('lastTrackDate') or '').strip()
    last_date = None
    if value:
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            last_date = parsed.astimezone(timezone.utc).date() if parsed.tzinfo else parsed.date()
            if last_date > now.date():
                return result('', '最近跟进时间在未来，请先核实记录，再手动选择方向。')
        except ValueError:
            return result('', '最近跟进时间格式无法识别，请核实后选择方向。')
    if completed:
        return result('reorder', '孚盟客户状态或阶段明确标记为已成交，建议了解补货或新的采购计划；生成前仍需核实当前交易。')
    # Timestamp alone is only an order signal; neither completion nor no-trade is established.
    if customer.get('orderCreateDate'):
        return result('', '存在订单创建记录，但未确认是否成交及交易结束，请核实后选择方向。')
    if last_date:
        days = (now.date() - last_date).days
        if days >= inactive_days:
            return result('reactivation', f'最近跟进为 {last_date.isoformat()}，距今 {days} 天（唤醒参考值 {inactive_days} 天），建议重新开启沟通。')
        return result('', f'最近跟进距今 {days} 天，仍在 {inactive_days} 天内，不自动视为沉默客户，请选择本次沟通目标。')
    if str(customer.get('lastTrackInfo') or '').strip() in ('从未跟进', '未跟进'):
        return result('first_contact', '孚盟跟进信息明确标记为未跟进，且未发现成交或订单信号，建议首次触达。')
    return result('', '缺少可核实的跟进或成交记录；没有读到记录不代表从未跟进，请核实后选择方向。')


def campaign_options(value=None):
    value = DEFAULT_CAMPAIGN if value is None else value
    if (not isinstance(value, dict) or set(value) != {'objective', 'dimensions', 'collect_contacts'}
            or not isinstance(value['objective'], str) or value['objective'] not in OBJECTIVES or not isinstance(value['dimensions'], list)
            or not value['dimensions'] or any(not isinstance(d, str) or d not in EVIDENCE for d in value['dimensions'])
            or len(set(value['dimensions'])) != len(value['dimensions']) or type(value['collect_contacts']) is not bool):
        raise ValueError('请选择营销方向和至少一个有效分析依据')
    return {'objective': value['objective'], 'dimensions': [d for d in EVIDENCE if d in value['dimensions']],
            'collect_contacts': value['collect_contacts']}
