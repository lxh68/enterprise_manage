"""In-memory presentation service. All companies and analysis are fictional."""
from copy import deepcopy

from datetime import datetime, timezone, timedelta
from modules.marketing.profiles import DEFAULT_PROFILE, normalize_profile


def timestamp():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='microseconds')


COMPANIES = (
    {'id': 'demo-01', 'name': 'Elara Control Systems', 'country': '德国', 'industry': '工业自动化', 'customer_type': '设备制造商', 'size': '51–200人', 'business': '自动化控制柜、装配产线与电气控制系统', 'contact': 'Alex Meyer', 'role': '采购负责人'},
    {'id': 'demo-02', 'name': 'Nordline Integration', 'country': '德国', 'industry': '工业自动化', 'customer_type': '系统集成商', 'size': '11–50人', 'business': '工业系统集成、现场控制和产线改造', 'contact': 'Jordan Weber', 'role': '电气工程负责人'},
    {'id': 'demo-03', 'name': 'Luma Outdoor Projects', 'country': '英国', 'industry': '户外照明', 'customer_type': '设备制造商', 'size': '51–200人', 'business': '户外照明灯具与景观亮化项目', 'contact': 'Taylor Green', 'role': '产品负责人'},
    {'id': 'demo-04', 'name': 'Beacon Lighting Studio', 'country': '德国', 'industry': '户外照明', 'customer_type': '系统集成商', 'size': '11–50人', 'business': '商业建筑照明与户外灯光控制', 'contact': 'Casey Wolf', 'role': '项目负责人'},
    {'id': 'demo-05', 'name': 'Aster Network Cabinets', 'country': '美国', 'industry': '通信设备', 'customer_type': '设备制造商', 'size': '51–200人', 'business': '通信机柜、网络设备与直流供电集成', 'contact': 'Sam Carter', 'role': '硬件工程负责人'},
    {'id': 'demo-06', 'name': 'Harbor Power Distribution', 'country': '新加坡', 'industry': '工业自动化', 'customer_type': '经销商', 'size': '11–50人', 'business': '工业电源与自动化元件分销', 'contact': 'Jamie Tan', 'role': '采购负责人'},
)
STRATEGIES = {
    '工业自动化': {'template_id': 'din-rail-power', 'template': '导轨电源 · 工业绿色',
                  'models': ['HDR-60-24', 'NDR-240-24', 'XDR-240-24'],
                  'application': '控制柜和自动化设备', 'english_application': 'control panels and automation equipment',
                  'reason': '以控制柜供电与选型支持切入，先确认电压、功率和安装空间，再提供型号建议。'},
    '户外照明': {'template_id': 'outdoor-led-power', 'template': 'LED 户外 · 防护驱动',
                 'models': ['HLG-150H-24A', 'ELG-100-24DA-3Y', 'XLG-150-24-A'],
                 'application': '户外灯具和照明项目', 'english_application': 'outdoor lighting projects',
                 'reason': '围绕户外使用、防护要求及调光方式沟通，先了解灯具规格与项目条件。'},
    '通信设备': {'template_id': 'classic-brand', 'template': '通用商务 · 深蓝品牌',
                 'models': ['RSP-500-48', 'NDR-240-48', 'SDR-480-48'],
                 'application': '通信机柜与直流供电', 'english_application': 'network cabinets and DC power systems',
                 'reason': '从直流供电和机柜集成切入，确认母线电压、功率预算及冗余要求。'},
}


class DemoMarketingService:
    def __init__(self):
        self.profiles = {}
        self.save_profile(DEFAULT_PROFILE)
        self.leads = {}
        self.analyses = {}
        self.started = False

    def save_profile(self, profile, original_name=None):
        profile = normalize_profile(profile)
        name = profile['name']
        if name in self.profiles and name != original_name:
            raise ValueError('画像名称已存在，请使用其他名称。')
        previous = self.profiles.get(original_name, {})
        profile['created_at'] = previous.get('created_at', timestamp())
        profile['updated_at'] = timestamp()
        if original_name and original_name != name:
            self.profiles.pop(original_name, None)
        self.profiles[name] = deepcopy(profile)
        return list(self.profiles)

    def discover(self, profile):
        profile = normalize_profile(profile)
        if not profile['is_enabled']:
            raise ValueError('该画像已暂停，请编辑画像并启用后再开始获客。')
        self.started = True
        rows = []
        for original in COMPANIES:
            country = {'德国': 'DE', '英国': 'GB', '美国': 'US', '新加坡': 'SG'}[original['country']]
            industry = {'工业自动化': 'industrial_automation', '户外照明': 'led_application', '通信设备': 'other_industry'}[original['industry']]
            company_type = {'设备制造商': 'manufacturer', '系统集成商': 'engineering_contractor', '经销商': 'dealer'}[original['customer_type']]
            region = {'DE': 'europe', 'GB': 'europe', 'US': 'north_america', 'SG': 'oceania_east'}[country]
            size = original['size'].replace('人', '').replace('–', '-')
            if any(profile[key] and value not in profile[key] for key, value in
                   (('countries', country), ('regions', region), ('industries', industry), ('company_types', company_type))):
                continue
            if profile['company_size'] not in ('any', size):
                continue
            row = deepcopy(original)
            row.update(score=94 if row['id'] == 'demo-01' else 87,
                       website=row['id'] + '.example', email='contact@' + row['id'] + '.example',
                       status='已分析' if row['id'] in self.analyses else '待分析',
                       owner='当前业务员（演示）', duplicate='未重复（演示）')
            self.leads[row['id']] = row
            rows.append(row)
        return deepcopy(rows[:profile['daily_quota']])

    def analyze(self, identity):
        lead = self.leads[identity]
        strategy = deepcopy(STRATEGIES[lead['industry']])
        result = {'lead': deepcopy(lead), 'strategy': strategy,
                  'facts': [lead['business'] + '。', '所属市场：' + lead['country'] + '；客户类型：' + lead['customer_type'] + '。'],
                  'inferences': ['业务场景可能涉及' + strategy['application'] + '的电源选型。',
                                 '采购需求、项目时间和具体规格尚未确认。'],
                  'evidence': '演示资料页：https://' + lead['website'] + '/solutions\n虚构资料，仅演示来源展示；未实际访问网站。',
                  'fit': '固定样例的市场、行业、企业类型和规模符合画像；AI 条件、产品线和联系人角色尚未实际判断。联系人和邮箱为虚构演示值。'}
        self.analyses[identity] = result
        lead['status'] = '已分析'
        return deepcopy(result)

    def first_marketing(self, identity):
        if identity not in self.analyses:
            raise ValueError('请先完成客户分析，再生成首次营销邮件。')
        result = self.analyses[identity]
        lead, strategy = result['lead'], result['strategy']
        company, application = lead['name'], strategy['english_application']
        return {'template_id': strategy['template_id'], 'company': company, 'contact': lead['contact'],
                'market': lead['country'], 'models': strategy['models'],
                'content': {'subject': f'MEAN WELL power options for {company}',
                            'hero_title': 'Power options for your next project',
                            'hero_highlight': application,
                            'hero_description': f'A focused MEAN WELL product shortlist for {company}.',
                            'intro': f'Dear {lead["contact"]},\n\nI am reaching out to introduce KULON and our MEAN WELL power supply range for {application}. If this is relevant to your work at {company}, we would be happy to help with an initial model shortlist.',
                            'fit_reason': 'The models below are starting points for discussion. Please share your required voltage, power and installation conditions so we can check suitability.',
                            'next_step': 'Share your project requirements', 'cta_label': 'Discuss your requirements',
                            'closing': 'Would you be the right person to discuss power supply selection, or could you point me to the relevant colleague?'}}
