# -*- coding: utf-8 -*-
"""运费费率表加载 / 持久化。

费率数据外置到共享盘 DATA_DIR 下的 freight_rates.json，改费率只改 JSON、不重新
打包发版，共享盘上所有人下次启动生效。文件缺失或损坏时回退到本模块内置的
DEFAULT_FREIGHT_RATES（地面真值，来自《货物出口运费估算表new.docx》逐格精确抽取），
保证程序不崩，并在控制台告警。

数据源头与保真纪律见 skill: kulontool-freight-calculator
（references/rate-table-ground-truth.md）。绝不凭记忆/估值改费率。

== freight_rates.json 结构 ==
{
  "schema_version": 1,
  "version":     "费率版本号（owner 自定，如 2026-06）",
  "updated_at":  "YYYY-MM-DD HH:MM",
  "updated_by":  "最后修改人登录名",
  "regions":     [ ...10 个国际区，列序与三表一致... ],
  "express":   { 快递：首重/续重混合 + 高重量段元/kg，每段 region->值（null=不可达） },
  "air_ddp":   { 空派DDP：纯重量段，每段 region->元/kg（null=不可达） },
  "sea":       { 海运：主运费 region->美元/方 + 杂费规则常量 },
  "domestic":  { 国内陆运：region->元/kg（长三角/珠三角） },
  "surcharges":{ 报关费等随运输方式不同的附加费 }
}

费率格子约定：能精确抽到的填数字，docx 里 (empty) 不可达的填 null，绝不填估值。
"""

import copy
import os
import threading
from datetime import datetime

from config import FREIGHT_RATES_FILE, FREIGHT_REGIONS, FREIGHT_DOMESTIC_RATES
from utils.data_handler import load_json_data, save_json_data
from utils.packing_policy import (GROSS_WEIGHT_BUFFER_KEY, DEFAULT_GROSS_WEIGHT_BUFFER_RATE,
                                  gross_weight_buffer_from_rates, validate_gross_weight_buffer_rate)

# 当前费率 JSON 结构版本（结构变更时 +1，加载时可据此做兼容/迁移）
SCHEMA_VERSION = 1

# 汇率兜底值（美元→人民币）：旧版费率 JSON 没有 exchange_rate 字段时用
DEFAULT_EXCHANGE_RATE = 6.7

# 国际区列序（与 config.FREIGHT_REGIONS 一致，作为各费率段 dict 的 key 顺序基准）
REGIONS = list(FREIGHT_REGIONS)  # 东亚/东南亚/澳洲/南亚/中东/非洲/东欧/西欧/北美/南美


def _row(values):
    """把一行按 REGIONS 列序的值列表，配成 {区域名: 值} dict（None 表不可达）。"""
    return dict(zip(REGIONS, values))


# ============================================================
# 内置兜底费率（地面真值，docx new 版逐格抽取，null = (empty) 不可达）
# 列序：东亚 东南亚 澳洲 南亚 中东 非洲 东欧 西欧 北美 南美
# ============================================================
DEFAULT_FREIGHT_RATES = {
    GROSS_WEIGHT_BUFFER_KEY: DEFAULT_GROSS_WEIGHT_BUFFER_RATE,
    "schema_version": SCHEMA_VERSION,
    "version": "内置兜底",
    "updated_at": "",
    "updated_by": "",
    "regions": list(REGIONS),

    # 一、快递（首重 0.5kg 起步 + 续重每 0.5kg，约到 21kg；高重量段切元/公斤）
    "express": {
        # 起步价（首重 0.5kg 内）元
        "first_0_5kg": _row([150, 150, 160, 170, 180, 190, 190, 180, 200, 240]),
        # 续重每 0.5kg 加价 元（适用到约 21kg）
        "additional_per_0_5kg": _row([35, 30, 35, 40, 40, 40, 40, 35, 40, 45]),
        # 续重模型适用上限（kg），超过走下面的高重量段元/公斤
        "continuation_max_kg": 21,
        # 高重量段：元/公斤
        "21_50kg_per_kg": _row([38, 38, 51, 67, 73, 73, 73, 59, 59, 73]),
        "50_100kg_per_kg": _row([37, 37, 50, 66, 71, 71, 71, 57, 57, 71]),
        "100kg_plus_per_kg": _row([36, 36, 49, 65, 68, 68, 68, 55, 55, 68]),
    },

    # 二、空派 DDP（纯重量段 × 元/公斤，null = 不可达）
    "air_ddp": {
        "1_5kg": _row([70, 70, 70, 70, None, None, None, None, None, None]),
        "5_21kg": _row([55, 60, 48, None, None, None, None, None, None, None]),
        "21_70kg": _row([50, 56, 31, None, None, None, None, None, None, None]),
        "70_120kg": _row([48, 52, 28, None, None, None, None, None, None, None]),
        "120_200kg": _row([45, 48, 25, None, None, None, None, 70, 70, None]),
        "200kg_plus": _row([40, 45, 45, 50, 50, 60, 60, 65, 65, None]),
    },

    # 三、海运 = 主运费 + 杂费
    "sea": {
        # 主运费（美元/方，不足 1 方按 1 方算）
        "main_freight_usd_per_cbm": _row([20, 25, 28, 35, 40, 50, 55, 50, 50, 65]),
        # 不足 1 方按 1 方算
        "min_cbm": 1,
        # 杂费规则常量
        "warehouse_fee_base": 300,          # 进仓费起步（元）
        "warehouse_fee_per_cbm": 100,       # 进仓费每立方加（元）
        "customs_fee_min": 350,             # 报关费区间下限（元）
        "customs_fee_max": 500,             # 报关费区间上限（元）
        "doc_fee": 100,                     # 资料费（元）
        "original_bl_fee": 500,             # 正本提单费（元/票）
        "insurance_rate": 0.015,            # 海运保险费 = 货值 × 1.5%
        # DDP 税费 / 当地派送费：近程白底 / 远程灰底两档（元/kg）
        "ddp_tax_per_kg_near": 7,           # 白底（近程）
        "ddp_tax_per_kg_far": 10,           # 灰底（远程）
        "ddp_delivery_per_kg_near": 2,      # 白底（近程）
        "ddp_delivery_per_kg_far": 4,       # 灰底（远程）
        # 近程白底区域（DDP 税7/派2）；其余为远程灰底（税10/派4）
        "near_regions": ["东亚", "东南亚", "澳洲", "南亚"],
    },

    # 国内陆运费率（元/公斤）——来自 config.FREIGHT_DOMESTIC_RATES
    "domestic": dict(FREIGHT_DOMESTIC_RATES),

    # 报关费随运输方式不同的附加（元）
    "surcharges": {
        "express_customs_add": 150,  # 快递报关费另加（2026-06 Leo 拍板：50→150）
        "air_ddp_customs_add": 350,  # 空派 DDP 报关费另加
    },

    # 美元→人民币汇率（用于双币种展示换算，仅供参考显示，不把美元合并进人民币合计）
    "exchange_rate": 6.7,
}


# 计算器必须能在共享盘断连或响应很慢时立即显示。内存快照初始使用内置
# 兜底，后台读到共享费率后再原子替换；调用方拿到的始终是深拷贝，避免
# UI 误改全局快照。
_rates_cache_lock = threading.Lock()
_rates_cache = copy.deepcopy(DEFAULT_FREIGHT_RATES)


def _update_rates_cache(rates):
    global _rates_cache
    with _rates_cache_lock:
        _rates_cache = copy.deepcopy(rates)


def get_cached_rates():
    """立即返回当前内存费率快照，不访问共享盘。"""
    with _rates_cache_lock:
        return copy.deepcopy(_rates_cache)


def get_gross_weight_buffer_rate():
    """Read the loaded policy without network/file IO during row calculations."""
    with _rates_cache_lock:
        return gross_weight_buffer_from_rates(_rates_cache)


def _validate(data):
    """最小校验：必须是 dict 且含三大费率块。结构不对返回 False 走兜底。"""
    if not isinstance(data, dict):
        return False
    for key in ("express", "air_ddp", "sea"):
        if not isinstance(data.get(key), dict):
            return False
    return True


def rates_mtime():
    """费率文件最后修改时间戳（脏检查用；文件不存在或 stat 失败返回 0）。

    UI 切到费率维护页时用它判断文件是否变化，没变就不重读重建，
    避免每次切页都同步读网络盘 + 重建控件造成的卡顿。
    """
    try:
        return os.path.getmtime(FREIGHT_RATES_FILE)
    except OSError:
        return 0.0


def load_rates():
    """读取运费费率表。

    文件存在且结构合法 → 返回文件内容；
    文件缺失/损坏/结构非法 → 返回内置兜底 DEFAULT_FREIGHT_RATES（深拷贝）并告警。
    任何情况都返回可用的 dict，调用方无需自己兜底。
    """
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') != 'client' and not os.path.exists(FREIGHT_RATES_FILE):
        # 首次部署没有外置文件很正常，静默用兜底（不当作错误刷屏）
        rates = copy.deepcopy(DEFAULT_FREIGHT_RATES)
        _update_rates_cache(rates)
        return rates
    data = load_json_data(FREIGHT_RATES_FILE, None)
    if not _validate(data):
        print(f"[freight_rates] 费率表损坏或结构非法，回退内置兜底：{FREIGHT_RATES_FILE}")
        rates = copy.deepcopy(DEFAULT_FREIGHT_RATES)
        _update_rates_cache(rates)
        return rates
    # 旧版费率 JSON 可能没有 exchange_rate 字段，读时补兜底（不写盘，保存时由 UI 写入）
    data.setdefault("exchange_rate", DEFAULT_EXCHANGE_RATE)
    _update_rates_cache(data)
    return data


def get_exchange_rate(rates=None):
    """取美元→人民币汇率（用于双币种展示换算）。

    rates 传入已加载的费率 dict 可避免重复读文件；不传则现读。
    缺失或非正数时回退 DEFAULT_EXCHANGE_RATE。
    """
    if rates is None:
        rates = load_rates()
    try:
        rate = float(rates.get("exchange_rate", DEFAULT_EXCHANGE_RATE))
        return rate if rate > 0 else DEFAULT_EXCHANGE_RATE
    except (TypeError, ValueError):
        return DEFAULT_EXCHANGE_RATE


def save_rates(data, updated_by=""):
    """写回费率表，自动盖元数据（updated_at / updated_by / schema_version）。

    返回 True/False（落盘成功与否）。失败不抛异常，由调用方据返回值提示。
    """
    data = dict(data)
    try:
        data[GROSS_WEIGHT_BUFFER_KEY] = validate_gross_weight_buffer_rate(
            data.get(GROSS_WEIGHT_BUFFER_KEY, DEFAULT_GROSS_WEIGHT_BUFFER_RATE))
    except ValueError:
        return False
    data["schema_version"] = SCHEMA_VERSION
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    if updated_by:
        data["updated_by"] = updated_by
    data.setdefault("regions", list(REGIONS))
    saved = save_json_data(FREIGHT_RATES_FILE, data)
    if saved:
        _update_rates_cache(data)
    return saved


def export_default_rates(updated_by=""):
    """把内置兜底费率落盘成 freight_rates.json（首次部署/重置费率用）。"""
    import copy
    data = copy.deepcopy(DEFAULT_FREIGHT_RATES)
    data["version"] = "2026-06"  # 首次导出的费率版本
    return save_rates(data, updated_by=updated_by)
