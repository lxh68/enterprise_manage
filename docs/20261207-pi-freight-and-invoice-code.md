# 20261207 PI 运费遗漏 & 协议号后缀 修复方案

> 状态：**已批准并实施**（2026-12-07）；代码已改，未提交/未发版，等确认
> 范围：客户端（`KulonTool_Source_0.0.1`），不涉及服务端、不涉及权限数据
> 依据：源码逐行核对 + 线上只读数据核验（2026-12-07）
> 代码基线：`2e130f2`（已合并另一位开发者 3.1.13→3.2.2 的 10 个提交）
> 关联工单：BUG-20261127-F6CF8F6C（运费遗漏，夏祥和/EAD1，3.1.5）、BUG-20261203-14BD098C（协议号，余洁/MAD0，3.1.9）

---

## 0.1 业务确认结论（2026-12-07）

| 问题 | 决定 |
|---|---|
| 1. 运费修复范围 | 按 **1B**：带回 + 差额校验 |
| 2. 本地 DOCX/PDF 导入 | **一起修** |
| 3. 单号规则 | 按 **2A**：简称优先，并按下述词数规则兜底 |
| 4. 重名/超长只读检查 | **不需要**；简称由业务员自行维护 |
| 5. 缺简称处理 | **允许手填单号后继续**，不阻断 |
| 6. 存档增加简称快照 | **同意**（`short_name` / `short_code` / `document_code`） |

**单号后缀四级规则**（业务原文）：

1. 客户有**客户简称**的，用客户简称；
2. 公司名**超过 3 个单词**的，取**前三个单词**的首字母大写；
3. 公司名**正好 3 个单词**的，取三个单词首字母大写；
4. 公司名**2 个单词**的，取两个单词首字母大写；
5. 公司名**只有 1 个单词**的，取该单词**前三个字母**大写。

> 分词与取舍（2026-12-07 二次确认）：先把括号内容（含 `(Pty)`）与「（已背调）」清掉，**拆驼峰**（`NuVision` → `Nu` + `Vision`），再**剔除 Co./Ltd./Inc./LLC/Electronics/Trading 等通用词**，只拿有区分度的词套上面的词数规则；剔完只剩 1 个词时取该词前 3 个字母。
> 实例：`NuVision Electronics (Pty) Ltd` → **`NV`**（Nu+Vision）；`ARVELA` → `ARV`；`Example Customer` → `EC`；`Safeway Technical Trading Co LLC` → `ST`；`ABC Trading Co., Ltd` → `ABC`；`Diverse Electronics inc.` → `DIV`；`VINA ALPHA EQUIPMENT` → `VAE`。
> 孚盟「客户简码」（`customstr2` / `short_code`）**退出取号链路**，只保留在客户搜索里——它正是 `NV` 与 `NuVision` 并存的来源。

---

## 0. 结论摘要

| # | 问题 | 结论 |
|---|------|------|
| 1 | PI 录入无法识别报价单总价，运费遗漏 | 报价单里**存了**运费（`shipping_costs`），但“报价单 → PI”回填函数从头到尾**没有把运费写进 PI 表单**；本地报价 DOCX/PDF 导入更是**主动把三项费用清零**。所以 PI 表单总价只有货款。 |
| 2 | 协议号最后应该是公司简称 | 现状后缀由 `customer_document_code()` 按 **客户简码 → 客户简称 → 公司名首字母缩写** 三级兜底取。同一客户会因为“当时客户端有没有拿到孚盟简称/简码”而出现三种后缀，例如 NuVision 历史上出现过 `NV`、`N`、`NuVision` 三种。 |

两个问题都是**纯客户端逻辑**，服务端无需改动、无需重启。修复后必须发新版客户端。

---

## 1. 问题一：PI 运费遗漏

### 1.1 现象

- 报价单 PDF：货款 `$120.00` + 运费 `$39.60` = 总计 `$159.60`（截图 2）。
- 点“从报价单导入”后，PI 表单：货款 `$120.00`、运费 `0.00`、CO.&B/L `0.00`、TOTAL `$120.00`（截图 3）。
- 业务员若直接“生成发票”，PI/PI Word/CI&PL/工作量统计的金额全部少 `$39.60`。

### 1.2 根因（两条链路都不带运费）

链路 A：服务器报价单导入（本次工单走的就是这条）

1. `ui/pi_tab_component.py:542 import_from_quotation_action()` 选报价单；
2. → `_apply_quotation_to_pi_checked()` → `_fill_quotation_draft(quote, source_revision=...)`；
3. `_fill_quotation_draft()` 只回填：客户、商品行、包装、币种、总价重算；
   **全文没有任何一处写 `freight_entry` / `co_bl_fee_entry` / `bank_fee_entry`**；
4. 三个费用框保持构造时的默认值 `0.00`（`ui/pi_tab_component.py:315` 起）；
5. 函数末尾提示语印证这是“有意留空”：“…请核对客户、币种、数量、单价，**补全地址、付款条件、运费及银行信息**后生成PI。”

而报价单侧其实已经保存了这些值：
`ui/quotation_tab_component.py:1636-1649` 保存 `shipping_costs`、`co_bl_fee`，并算出 `total_amount_with_shipping`。

链路 B：本地报价 DOCX/PDF 导入

1. `ui/pi_tab_component.py:518 import_local_quotation_action()` → `core/local_quotation_import.py`；
2. 解析器 `products_from_table()` 遇到 `Total Payment`、`Shipping Costs`、`CO & B/L Fee` 这些行就 `break`，**只返回商品行**，不提取费用；
3. 回到 `_fill_quotation_draft(local=True)`，第 676-680 行**显式把三个费用框写成 `0`**：
   `for widget in (self.bank_fee_entry, self.freight_entry, self.co_bl_fee_entry): widget.insert(0,'0')`。

结论：不是“识别错了金额”，而是**从来就没去取运费**。报价单存了、PDF 上有、PI 表单不读。

### 1.3 证据（线上只读核验）

| 项 | 值 |
|---|---|
| 报价单 `KLQ-XXH-261124-ARVELA` | `shipping_costs = 38.60`，`co_bl_fee = 0.00`，`total_amount_with_shipping = 158.60` |
| 同客户 PDF（截图 2） | 运费 `39.60`，总计 `159.60` |
| 对应 PI `KL-XXH-261127-ARVELA` 存档 | `fees.freight = 39.60`，`total_amount = 159.60` → 说明**是业务员手工补的** |
| 68 张 PI 中运费为 0 的 | 36 张 |
| 68 张 PI 中带 `from_quote_no`（从报价导入）的 | 仅 7 张 |
| 带 `from_quote_no` 的 7 张里运费缺失的 | 0 张（都手工补过） |

推论：目前这笔账是靠业务员逐单手工核对兜住的，所以历史数据没有出现批量错账；但只要漏看一次，单号、总额、CI&PL、业绩统计会一起错。

> ⚠️ 同时发现一处**数据不一致**：报价单存档是 `38.60 / 158.60`，PDF 是 `39.60 / 159.60`，PI 存档跟的是 PDF。说明报价单在出 PDF 之后被改过（或 PDF 与存档不同源）。自动带入必须以**存档记录**为准，并且要在导入时把存档值显示出来，让业务员能发现“PDF 与系统不一致”。

### 1.4 影响面

- 金额：PI 总额、PI Word、CI&PL 金额（`core/cipl_draft.py` 读 PI 的 fees）、`work_analytics` 的 `total_amount` 全部偏小。
- 业务：业务员每单要手工核对运费；漏填会与客户对账不符。
- 范围：所有走“从报价单导入 / 本地导入”的 PI，不区分部门。

### 1.5 修复方案

推荐 **方案 1B**（完整带回 + 交叉校验），而不是只补一行赋值。

**1B-1 服务器报价单导入：把费用带回 PI**

在 `_fill_quotation_draft()` 的商品行填充之后、重算总价之前，增加费用回填：

- `freight_entry` ← `quote['shipping_costs']`
- `co_bl_fee_entry` ← `quote['co_bl_fee']`
- `bank_fee_entry` ← 保持 `0`（报价单没有银行费字段，不要臆造）
- 取值统一走现成的 `utils/calculations.fee_display_and_amount()`：
  - 数字 → 写入两位小数；
  - `TBD`（报价单唯一允许的待定标记）→ **PI 运费必须留 0**，因为 PI 生成时 `money_amount(..., strict=True)` 不接受文字；同时弹提示“报价单运费为 TBD，请在 PI 确认后填写”；
  - 空 → 0；
  - 其它非法文本 → 不写入并提示，不静默改成 0。

**1B-2 本地报价导入：解析并带回费用**

`core/local_quotation_import.py`：

- 在 `products_from_table()` 的商品表结束后，继续扫描 `Shipping Costs` / `CO.&B/L Fee` / `Total Amount` 行的数值列（现有代码已经能识别这些标签，只是直接 `break` 了）；
- 返回值新增 `shipping_costs`、`co_bl_fee`、`total_amount_with_shipping`（解析不到就为空字符串，不抛错）；
- `_fill_quotation_draft(local=True)` 去掉“三项清零”，改为按解析结果回填（没有就是 0）。

**1B-3 导入时交叉校验（关键）**

- 导入确认框里增加一行：`运费 39.60 / CO.&B/L 0.00（来自报价单存档）`；
- 回填并重算后，比较 `PI 表单总价` 与 `quote['total_amount_with_shipping']`：
  - 差额 > 0.01 → 弹提示，列出两个数字，要求业务员确认；
  - 差额 = 0 → 不打扰。
- 这条能同时兜住“存档与 PDF 不一致”“TBD”“历史脏数据”三类情况。

**1B-4 明确不改的东西**

- 不自动改报价单，不回写 `quotations.json`；
- 不改变 PI 生成时的金额校验（`strict=True` 保留）；
- 不动“生成发票”流程与单据字段结构。

### 1.6 改动清单

| 文件 | 位置 | 改动 |
|---|---|---|
| `ui/pi_tab_component.py` | `_fill_quotation_draft()`（约 640-830 行） | 新增费用回填 + 重算 + 差额校验提示；`local=True` 分支去掉清零 |
| `ui/pi_tab_component.py` | `import_local_quotation_action()`（约 518 行） | 确认框展示解析到的运费 |
| `core/local_quotation_import.py` | `products_from_table()` / `import_local_quotation()` | 解析 Shipping Costs / CO.&B/L Fee / Total Amount，新增返回字段 |
| `tests/`（新增） | `test_pi_import_fees.py` | 覆盖：数字运费、0 运费、TBD、空值、非法文本、总额校验 |

### 1.7 测试点

1. 报价单运费 `38.60` → 导入后 PI 运费 `38.60`、总额 `158.60`；
2. 报价单运费 `TBD` → PI 运费 `0.00` + 提示，且能正常生成 PI（不报金额格式错）；
3. 报价单运费 `0.00` → 不提示、总额等于货款；
4. 本地 DOCX 报价（KULON 模板）带 `Shipping Costs 39.60` → 正确带入；
5. 本地 PDF 报价（文本型）同上；扫描件/加密件仍走原报错分支；
6. 存档总额与表单总额差 1 元 → 触发确认提示；
7. 回归：不带运费的旧报价单导入行为不变。

### 1.8 风险与回滚

| 风险 | 说明 | 对策 |
|---|---|---|
| 误把非运费数字当运费 | 报价单版式差异 | 只在 `Shipping Costs` / `CO.&B/L Fee` 标签行取值；解析不到就留空，不猜 |
| TBD 导致生成失败 | PI 生成是 strict 解析 | 明确 TBD 不写入，只提示 |
| 业务员已习惯手填，自动值覆盖造成误改 | 导入本身就是“重建草稿” | 确认框展示带入值；差额提示 |
| 回滚 | 全部在客户端 | 回退版本即可；不涉及数据迁移 |

---

## 2. 问题二：协议号（PI Invoice No.）后缀

### 2.1 现状取值机制（逐级兜底）

生成入口：`ui/pi_tab_component.py:1410 _generate_default_invoice_no()`
格式：`{前缀}-{操作员拼音首字母}-{YYMMDD}-{客户代码}`
触发：`1426 _refresh_invoice_no()` 在客户选择变化时重算，可手工改。

客户代码由 `utils/customer_search.py:94 customer_document_code()` 决定，优先级如下：

| 顺序 | 取值来源 | 字段 | 说明 | 线上实例 |
|---|---|---|---|---|
| 1 | 客户**简码** | `short_code` / `customstr2` / `custShort` / `abbr` … | 孚盟“客户简码”，注释写明“简码用于单号” | `NV`、`DEL`、`HR` |
| 2 | 客户**简称** | `short_name` / `custShortName` … | 孚盟“客户简称”，本应只用于显示/搜索 | `NuVision`、`ARVELA`、`HR-AV Produkter` |
| 3 | 公司名**首字母缩写** | `utils/text_utils.make_short_code()` | 去掉 CO/LTD/ELECTRONICS 等后缀后取首字母，最多 6 位 | `N`、`ARV`、`HAP`、`STT` |
| 4 | 客户编号兜底 | `bill_code` / `customer_key_id` | 前三级都为空时 | `SA-170424-RFQ` 之类 |

数据来源：`ctx.clients_data`（孚盟同步的客户库）；客户不在库/未选中时，`_refresh_invoice_no()` 会用**手输公司名**走第 3 级。

### 2.2 为什么“同一个客户后缀会变”

因为后缀不是客户的固有属性，而是“**生成那一刻客户端手里有哪些字段**”的结果：

- 客户端拿到简码 → `NV`；
- 只拿到简称 → `NuVision`；
- 两者都没有（临时客户、未选中下拉、旧缓存、孚盟接口字段差异）→ 自动缩写，甚至只有 `N`。

线上只读核验（68 张 PI，按公司名归并）：

| 客户 | 出现过的后缀 |
|---|---|
| NuVision Electronics (Pty) Ltd | `N` / `NV` / `NuVision` |
| ARVELA | `ARV` / `ARVELA` |
| Engineering Experts Electronics | `EEE` / `Engineering Experts Electronics` |
| Safeway Technical Trading Co LLC | `ST` / `STT` |
| Diverse Electronics inc. | `DE` / `DEL` |
| HR-AV Produkter | `HAP` / `HR` |
| EMPRESA DE SERVICIOS... | `EDS` / `EMPRESA DE SERVICIOS` |
| VINA ALPHA EQUIPMENT | `VAE` / `VINA ALPHA EQUIPMENT` |

37 个客户中 8 个（22%）出现过 ≥2 种后缀。

补充：`ui/quotation_tab_component.py:509 _generate_quote_no()` 用的是**同一个函数**，所以报价单号也存在同样问题（`KLQ-YJ-261027-NV` 与 `KLQ-...-NuVision` 并存）。

另有一个可观测性缺口：报价单/PI 存档的 `client` / `buyer` 只保存了白名单字段（customer_id、bill_code、company_name、地址、联系人），**没有保存当时的简码/简称**，所以事后无法复盘“为什么这单是 NV、那单是 NuVision”。这也是业务员只能凭感觉提工单的原因。

### 2.3 业务诉求的两种理解（需你确认）

工单原文：“协议号最后应该是公司简称”。有两种可能：

- **理解 A（统一规则）**：以后固定用孚盟“客户简称”，不要有时简码、有时缩写。—— 这是最合理的读法，也解释了为什么同一客户会出现 `NV`、`N`、`NuVision`。
- **理解 B（这一单错了）**：这单应该显示某个特定简称（如 `NVSA`），但系统显示成 `NuVision`。—— 需要确认孚盟里该客户“简称”字段到底是什么。

两者的技术差异只在“第 1 顺位用简称还是简码”。方案里我按 **A** 设计，并对 B 预留切换开关。

### 2.4 候选规则

| 方案 | 规则 | 优点 | 缺点 |
|---|---|---|---|
| **2A（推荐）** | 简称优先：`short_name` → `short_code` → 提示补全（不再静默缩写） | 与工单诉求一致；有简称的客户立刻稳定 | 无简称的老客户导入时会弹提示，需要业务员点一次 |
| 2B | 简码优先（保持第 1 顺位），缺失时用简称，禁用自动缩写 | 单号更短、更像编码 | 与“应该是公司简称”的字面要求相反 |
| 2C | 客户级固定后缀：首次生成时确认一次，写入本地映射并长期复用 | 最稳定，彻底消除“同客户多后缀” | 新增一份配置数据与维护入口，工作量最大 |

建议 **2A 先落地**，2C 作为后续增强（等 2A 跑一版、业务确认规则后再说）。

### 2.5 2A 具体改动

1. `utils/customer_search.py: customer_document_code()`
   - 调整优先级：`_SHORT_NAME_KEYS`（简称）→ `_SHORT_CODE_KEYS`（简码）→ 返回空（不再调用 `make_short_code` 静默生成）；
   - 新增 `strict=False` 参数：`strict=True` 时缺字段返回空，由调用方决定提示；
   - 保留 `make_short_code` 作为**显式**“一键建议”能力，但不参与自动取号。
2. `ui/pi_tab_component.py: _refresh_invoice_no()`
   - 取不到简称/简码时：保留 `KL-操作员-日期-` 前缀，弹一次轻提示“该客户缺少简称，请在客户档案补全或手工填写后缀”，**不阻断**；
   - 记录本次使用的来源（简称/简码/手填），写入 order 的 `buyer` 快照。
3. `ui/quotation_tab_component.py: _refresh_quote_no()` 同步同一规则（保持报价单与 PI 一致）。
4. 存档增强：`quotation.client` / `order.buyer` 增加 `short_name`、`short_code` 两个只读快照字段（仅新增字段，不改既有字段语义），用于事后复盘。
5. 输入校验：后缀允许字母/数字/空格/`-`，长度 1-24；保存前 `strip`。

### 2.6 测试点

1. 客户只有简称 → 后缀 = 简称；
2. 客户有简称+简码 → 后缀 = 简称（2A）；
3. 客户两者都无 → 后缀为空 + 提示，不生成 `N` 这种 1 字母；
4. 客户名含括号/“已背调”标记 → 清洗后取值；
5. 报价单号与 PI 号同一客户后缀一致；
6. 历史单号不被改写（只影响新建）。

### 2.7 风险

- **历史单号不统一**：老单据保持原样，不能回改（客户已收到 PDF，回改会造成对账混乱）。需要在发布说明里写清“仅新单生效”。
- **“简称”可能重名**：全公司范围内两个客户简称相同 → 单号撞号。建议发布前用线上数据做一次重名检查（只读），有重名再决定是否回退到简码。
- **长度**：像 `EMPRESA DE SERVICIOS COMERCIALESMULTIPLES S.A.` 这种客户，简称也可能很长，需要截断到 24 字符并提示。

---

## 3. 发布方式

- 两个问题都是**客户端改动**：打包 EXE → 上传更新源 → 改 `latest.json` → 归档 `release/<版本号>/` 四件套。
- 服务端不需要重启；不涉及 `data/*.json` 结构变更（存档新增三个只读字段随单据写入，老数据缺字段按空处理）。
- 版本号：仓库已推进到 3.2.2 / candidate128（另一开发者），下一版应为 **3.2.3 / candidate129**；**发版前必须 `git fetch` 并读线上 `latest.json` 复核 sequence，不凭推断**。
- 建议**一次发版解决两个问题**，但分成两个独立 commit（费用 / 取号），便于单独回滚。

---

## 4. 明确不改的部分

- 不修改 `core/auth.py`、`core/permissions.py`、`controlled/departments.py`；
- 不修改 `data/users.json`、`data/departments.json`、`data/private_development.json`；
- 不改服务端代码与运行数据；
- 不重算、不回写历史 PI/报价单金额。

---

## 5. 原待拍板事项（已全部确认，见 0.1）

1. ~~问题一是否按 **1B** 做？~~ → 按 1B
2. ~~本地导入这次是否一起修？~~ → 一起修
3. ~~问题二用 **2A** 还是 2B？~~ → 2A + 词数规则
4. ~~是否先做简称重名/超长只读检查？~~ → 不需要
5. ~~缺简称时允许手填后继续？~~ → 允许，不阻断
6. ~~是否同意存档加简称快照？~~ → 同意

---

## 6. 实施记录（2026-12-07）

| 文件 | 改动 |
|---|---|
| `utils/text_utils.py` | `make_short_code()` 重写：拆驼峰（`NuVision` → `Nu`+`Vision`）+ 剔除通用词（Co/Ltd/Inc/Electronics/Trading…）+ 词数四级规则 |
| `utils/customer_search.py` | `customer_document_code()` 改为「简称 → 词数法 → bill_code」，客户简码退出取号 |
| `core/local_quotation_import.py` | 新增 `fees_from_rows()` / `fees_from_lines()`；`import_local_quotation()` 返回 `shipping_costs`、`co_bl_fee`、`total_amount_with_shipping`（无印刷总额时按商品+费用推导） || `ui/pi_tab_component.py` | `_fill_quotation_draft()` 去掉本地导入的三项清零；新增 `_apply_quote_fees()` 回填运费/CO.&B/L（数字/TBD/空/非法分别处理）；新增总额差额校验（>0.01 提示）；本地导入确认框展示运费；`buyer` 快照加 `short_name`/`short_code`/`document_code` |
| `ui/quotation_tab_component.py` | `client` 快照加 `short_name`/`short_code`/`document_code` |
| `tests/test_pi_import_fees.py` | 新增 20 个用例，覆盖词数四规则、简称优先、费用解析五种版式、TBD/非法/空、总额比较 |

> 解析细节：KULON 模板同时印 `Total Payment for Goods`（货款小计）与 `Total Amount`（含运费应付总额），只认后者；`CO. & B/L Fees` 复数形式已兼容。
> 端到端验证：把真实模板 `templates/Quote from Kulon(Simple).docx` 的运费改成 `$39.60`、总额改成 `$82438.20` 后导入，得到 `shipping_costs=39.60 / co_bl_fee=0.00 / total=82438.20`（未误取货款 82398.60）。

未做（刻意为空）：

- 不写回 `clients.json` 或报价单：业务员改单号即可，避免客户主档被孚盟同步覆盖；
- 不给 Invoice No 加强制校验（历史单号可能含非字母字符），文件名仍由 `sanitize_filename_component` 兜底；
- 不改服务端、不改权限文件、不回算历史单据。

---

## 附：核验方法（可复现）

- 代码路径：`ui/pi_tab_component.py`（导入与取号）、`core/local_quotation_import.py`（本地解析）、`ui/quotation_tab_component.py`（报价存档）、`utils/customer_search.py`（客户代码）、`utils/text_utils.py`（缩写算法）。
- 线上数据：`/var/lib/kulontool-isolated/data/quotations.json`、`order.json`、`bug_tickets.json`，全部**只读**读取，未做任何写入。
- 统计口径：按 `invoice.from_quote_no` 关联报价；按 `buyer.company_name` 归并客户后缀。
