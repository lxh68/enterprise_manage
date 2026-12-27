# -*- coding: utf-8 -*-
"""运费报价单（询价记录）持久化。

数据存放在共享盘 DATA_DIR 下的 freight_inquiries.json，结构：
{
  "inquiries": [ { ...一条运费报价单... } ]
}

一条运费报价单字段：
  id            询价编号（FQ-YYMMDD-HHMMSS-xxxx）
  created_at    创建时间（YYYY-MM-DD HH:MM）
  created_by    创建人登录名
  created_by_name 创建人显示名
  source        来源：quotation / manual
  quote_no      关联报价单号（来源报价单时）
  customer      客户名称
  origin        出发地（固定 HangZhou）
  destination   目的国（自由文本）
  destination_address 目的地详细地址
  region        目的地区域
  shipping_methods 运输方式列表（海运/空运/快递/陆运）
  trade_methods    贸易方式列表（国内交货/FOB/DDP）
  total_weight  总毛重（KGS）
  total_volume  总体积（CBM）
  items         货物明细 [{model, qty, gw, volume}]
  status        待报价 / 已报价
  quotes        报价列表 [{trade_method, price, currency, forwarder, remark,
                           filled_by, filled_at}]
  remark        备注
"""

import random
import time
from copy import deepcopy
from datetime import datetime

from config import FREIGHT_FILE
from utils.data_handler import load_json_data, save_json_data, JsonConflictError
from utils.json_storage import file_lock

STATUS_PENDING = "待报价"
STATUS_QUOTED = "已报价"


class FreightStoreError(RuntimeError):
    """Raised when a freight inquiry cannot be persisted."""


def _default():
    return {"inquiries": []}


class _InquiryList(list):
    """Keep the source revision when changing the inquiries collection."""


def load_inquiries():
    """读取全部运费报价单（返回 list，最新在前）。"""
    # Cooperating readers must not open the target during a Windows replace.
    # Keep the lock only for the snapshot read; CAS still detects later edits.
    with file_lock(FREIGHT_FILE):
        data = load_json_data(FREIGHT_FILE, _default())
    inquiries = data.get("inquiries") if isinstance(data, dict) else None
    valid = isinstance(inquiries, list) and all(isinstance(row, dict) for row in inquiries)
    rows = _InquiryList(inquiries if valid else [])
    rows.document = data
    rows.writable = valid and getattr(data, '_json_writable', False)
    return rows


def _save_all(inquiries):
    document = inquiries.document
    document["inquiries"] = inquiries
    return save_json_data(FREIGHT_FILE, document, raise_on_conflict=True)


def _change_inquiries(change):
    # A failed compare-and-swap writes nothing. Only this known-safe conflict
    # is retried; an unconfirmed/failed physical commit must be shown to users.
    for attempt in range(12):
        rows = load_inquiries()
        if not rows.writable:
            raise FreightStoreError("运费数据无法读取或格式损坏，请停止操作并联系管理员")
        result = change(rows)
        if result is None:
            return None
        try:
            if not _save_all(rows):
                raise FreightStoreError("运费数据保存失败或结果未确认，请刷新核对后重试")
            return result
        except JsonConflictError:
            time.sleep(random.uniform(.005, .02))
    raise FreightStoreError("其他客户端持续修改运费数据，请刷新后重试")


def generate_inquiry_id():
    """生成询价编号：FQ-YYMMDD-HHMMSS-xxxx"""
    now = datetime.now()
    suffix = f"{random.randint(0, 9999):04d}"
    return f"FQ-{now.strftime('%y%m%d-%H%M%S')}-{suffix}"


def add_inquiry(record):
    """新增一条运费报价单，返回保存后的记录。"""
    record = deepcopy(record)
    record.setdefault("id", generate_inquiry_id())
    record.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M"))
    record.setdefault("status", STATUS_PENDING)
    record.setdefault("quotes", [])
    def add(inquiries):
        if not str(record.get("id") or "").strip():
            raise FreightStoreError("询价编号不能为空")
        if any(row.get("id") == record["id"] for row in inquiries):
            raise FreightStoreError("询价编号已存在，请重新创建，原记录未覆盖")
        inquiries.append(record)
        return record
    return _change_inquiries(add)


def update_inquiry(inquiry_id, **fields):
    """按 id 更新某条运费报价单字段，返回更新后的记录或 None。"""
    if "id" in fields and fields["id"] != inquiry_id:
        raise FreightStoreError("不能修改已有询价编号")
    def update(inquiries):
        for rec in inquiries:
            if rec.get("id") == inquiry_id:
                rec.update(deepcopy(fields))
                return rec
        return None
    return _change_inquiries(update)


def set_quotes(inquiry_id, quotes, filled_by="", filled_by_name=""):
    """回填报价：写入 quotes 列表，并把状态改为已报价。

    quotes: [{trade_method, price, currency, forwarder, remark}]
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    normalized = []
    for q in quotes:
        nq = dict(q)
        nq.setdefault("currency", "USD")
        nq["filled_by"] = filled_by
        nq["filled_by_name"] = filled_by_name
        nq["filled_at"] = now
        normalized.append(nq)
    status = STATUS_QUOTED if normalized else STATUS_PENDING
    return update_inquiry(inquiry_id, quotes=normalized, status=status)


def visible_inquiries(username, can_view_all):
    """按权限过滤：管理员看全部，其他账号只看自己创建的。最新在前。"""
    inquiries = load_inquiries()
    if not can_view_all:
        inquiries = [r for r in inquiries if inquiry_belongs_to_user(r, username)]
    return sorted(inquiries, key=lambda r: r.get("created_at", ""), reverse=True)


def inquiry_belongs_to_user(record, username):
    """Return whether a freight inquiry explicitly belongs to this login."""
    owner = str((record or {}).get("created_by") or "").strip().casefold()
    current = str(username or "").strip().casefold()
    return bool(owner and current and owner == current)


def delete_inquiry(inquiry_id):
    """删除指定运费报价单（按 id）。返回 True/False。"""
    def delete(inquiries):
        remaining = [r for r in inquiries if r.get("id") != inquiry_id]
        if len(remaining) == len(inquiries):
            return None
        inquiries[:] = remaining
        return True
    try:
        return bool(_change_inquiries(delete))
    except FreightStoreError:
        # Keep the legacy boolean API; UI must not interpret False as success.
        return False
