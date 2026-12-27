# 采购与订单管理基础框架

> 当前工作台入口、审批与物流分工见[采购管理](../../../docs/modules/procurement/README.md)。下文保留各阶段的接口、迁移和联调细节。

## 工作台接入

沿用 KT 功能目录一级标识 `purchase`（采购管理）。六个二级模块由 `core.module_catalog.MODULES` 注册：

| 二级模块标识 | 页面 |
| --- | --- |
| `procurement.demands` | 采购需求 |
| `procurement.summary` | 采购需求汇总 |
| `procurement.supplier_lists` | 供应商采购清单 |
| `procurement.payments` | 付款清单 |
| `procurement.receipts` | 到货与入库 |
| `procurement.orders` | 销售订单进度 |

现有服务器目录若尚无这些二级入口，读取时会在内存目录中补齐；管理员可在 KT 功能目录页面调整名称、顺序、图标、开放范围和状态，再“保存并发布”。无需手动填写六个模块标识。默认模块状态为启用，但必须有 `tab.procurement` 权限且位于目录开放范围内才能调用受保护接口。旧客户端会将未安装的新模块显示为需要更新或未安装，不加载远程代码。

每个二级模块有自己的工作台页面，页面工厂加载同一份 Vue 构建资源并固定到对应路由。Vue Router 使用内存路由，避免本地 WebView 的 Hash 导航取消原生 RPC。WebView 仅访问回环地址上的静态资源；页面通过 `procurement_rpc` 原生桥调用已有 `Client.call('procurement.*')`。Session Token 始终由 Python 客户端保存，并由 Controlled Service 确定真实操作者。

## 目录

- `frontend/`：Vue 3、TypeScript、Vite、Pinia、Vue Router 源码。
- `web/dist/`：构建后的离线静态资源，客户端 spec 收集此目录。
- `desktop.py`、`bridge.py`：Tk WebView 宿主、本地静态服务和受限 RPC 桥。
- `service.py`、`schemas.py`、`domain.py`：服务、请求校验和业务规则基线。
- `repository.py`、`models.py`、`migrations/`：独立 `kulon_business.sqlite3`。迁移版本 1 创建 `procurement_suppliers`，并在 `procurement_schema_migrations` 记录版本。
- `integrations.py`：孚盟销售订单只读字段映射和物流出库接口约定。
- `tests/`：目录、会话、权限和数据库隔离测试。

## 供应商管理服务接口

通过现有 `POST /v1/call`、登录会话和采购权限访问，`body.page` 固定为 `suppliers`。

| 操作 | 请求字段 | 返回 |
| --- | --- | --- |
| `procurement.suppliers.list` | 可选 `query`、`offset`、`limit`，默认从第 0 条起取 20 条 | `items` 和匹配总数 `total` |
| `procurement.suppliers.create` | `id` 由调用端生成 UUID v4，另传 `supplier` | 新记录 |
| `procurement.suppliers.update` | `id`、读取时返回的 `version`、完整的 `supplier` | 更新后的记录 |

`supplier` 对象含名称 `name`、税号 `tax_id`、地址 `address`、联系人 `contact`、电话 `phone`。名称必填，其余可为空。税号和电话使用文本保存。新增重试沿用同一 UUID，编辑提交时使用原记录版本，冲突返回 HTTP 409。审计字段和版本由服务端维护。

数据库位于服务的数据目录。采购模块健康检查或首次访问供应商接口时在事务内执行迁移。正式环境发布前应备份业务库，在对应环境检查采购模块健康接口返回的 `schema_version`。

## 采购需求查询

采购需求通过服务端的孚盟配置查询 `NewSC002`。App Secret 由现有服务凭据管理，访问令牌缓存在服务进程内并按有效期刷新。桌面端只收到展示所需的订单、商品和汇率字段。

| 操作 | 请求字段 |
| --- | --- |
| `procurement.demands.sales_orders` | `page: "demands"`，可选 `offset`、`limit`、完整单号 `query` |
| `procurement.demands.sales_order` | `page: "demands"`、`order_no` |
| `procurement.demands.sales_order_pi` | `page: "demands"`、`order_no`、`pdf_page` |

列表接口返回 `items` 和 `total`，详情接口返回一张订单或 `null`。采购需求及精确单号查询只读取已同步的本地订单。服务按北京时间在 2026-12-02 00:00 记录已审核通过的订单编号作为上线基线，当时不导入商品明细。每天 11:00、15:30 核对孚盟单据状态（auditState），导入新通过的订单；同一销售订单号更新原记录。已撤回的单据退出需求，已产生的采购记录独立保留。三张联调订单永久排除。若错过零点基线，须恢复当时的已通过单号后才能开始导入。后续时段中断可在恢复后补同步。

PI 接口回传 PDF 当前页预览以及可从正文识别的 PI 总金额，附件地址留在服务端。采购流程会保存已关联销售订单的必要字段，用于追溯采购单和计算进度。查询、预览和采购流程均不回填孚盟。

## 采购流程联调

业务库保留销售来源、采购单及明细、付款、到货、批次归档、出库和请求去重记录。版本 4 迁移把旧采购单的销售来源补到各商品行，并加入供应商报价及未付款采购减量记录。

| 操作 | 页面权限 | 行为 |
| --- | --- | --- |
| `procurement.workflow.read` | 当前采购页面 | 返回采购数据和版本号，传入相同 `revision` 时省略未变化的数据 |
| `procurement.workflow.create` | 采购需求 | 一张采购单对应一个供应商，从各商品行的销售 PI 计算剩余量，允许跨销售单与按价格或交期拆行 |
| `procurement.workflow.reduce` | 采购订单 | 未付款时按商品行减量，保留原因并释放相应销售需求 |
| `procurement.workflow.pay` | 付款 | 按采购单金额一次登记全款及凭证 |
| `procurement.workflow.receive` | 到货与入库 | 已付款的采购单可分批登记到货与合格数量 |
| `procurement.workflow.archive` | 到货与入库 | 按批次登记部分或全部合格数量归档 |
| `procurement.workflow.ship` | 销售订单进度 | 按关联销售行和合格入库量登记本地出库，整单出齐后显示已归档 |

写操作携带 `page`、调用端生成的 UUID `request_id` 和 `input` 对象。同一请求重试沿用原 UUID。服务端在事务内处理编号、数量上限和状态校验。

创建时每行传 `orderNo`、`demandLine` 和 `quantity`，并明确选择是否含税。采购数量全部用于对应销售需求行，且不能超过该行剩余需求。收货时使用采购商品行编号，销售出库仍使用销售 PI 和销售需求行编号。

采购员在客户端创建采购单后自动进入「待采购审核」。老板在 KULON Admin 的「采购审批」中审核采购单和付款单；采购单通过后才可在客户端创建付款单，付款单通过后仅财务可登记实付。驳回采购单后原申请人可修改重提；采购单有修改时，旧付款申请保留记录但失效。

服务数据目录下配置三个 JSON 字符串数组：`procurement_buyer_accounts.json`（采购员）、`procurement_payment_approvers.json`（两道审批的老板，测试环境已配置 Admin）、`procurement_finance_accounts.json`（登记实付的财务）。账号另需现有采购模块及相应页面权限；网页审批还要求 KULON Admin 管理员身份。未配置的角色默认无写权限。飞书提醒尚未接入。

版本 7 迁移保留已付款单据和原付款记录。未付款、未取消的旧采购单进入待采购审核；已有付款申请继续沿用，必须等采购审核通过。没有有效采购申请人的历史单可由采购员接手；审核人不能接手或自审。

采购合同可在创建时上传，随采购单一起保存；采购单详情提供下载。PDF、图片、.docx 和 .xlsx 可在客户端预览；旧版 .doc 和 .xls 可下载查看。支持 PDF、Word、Excel 和常见图片，每单最多 5 个文件，单个 5 MB，合计 6 MB。

采购员可在创建单据前通过 `procurement.demands.quotes` 按商品编号查询供应商报价，再通过 `procurement.demands.save_quote` 保存当前供应商确认的可供数量、报价和承诺到货日。

## 本地构建与验证

```powershell
Set-Location KulonTool_Source_0.0.1/modules/procurement/frontend
npm.cmd ci
npm.cmd run build
Set-Location ../../..
python -m unittest modules.procurement.tests.test_scaffold modules.procurement.tests.test_authority -v
```

`test_authority` 使用隔离的临时目录和合成账号，不访问公司服务。`tools/preview_procurement_embed.py` 使用本地探针账号验证 Tk/WebView 子容器与 Vue 资源加载，不使用真实采购数据。正式运行需要已核验的 `tkwry==0.1.9` 和系统 WebView2 Runtime；当前客户端打包 spec 已收集 `tkwry` 及本模块 `web/dist`。生产环境无需 Vite 服务器。

## 后续业务表设计约束

销售订单与采购需求逐单关联；汇总保留 PI 商品原始行。供应商采购清单单据只对应一个供应商，经采购分配关系记录各原始订单的采购数量。采购清单的分批入库、部分归档与销售订单整单出库后归档分别建模。后续迁移应使用 `procurement_` 表名前缀、外部订单与业务关联 ID、操作者和版本字段，并在事务内处理并发更新。

### 付款申请单

采购员选择电汇、支票或其他付款方式，填写供应商开户行、银行账号和付款摘要，银行备注选填。提交审批成功后，桌面客户端弹出 Excel 另存为窗口。取消或写入失败后，可在采购订单详情补存当前申请。申请日期按北京时间展示，申请人、供应商、币种和金额取自已提交记录。发票号、部门、要求付款日期及签批栏留待填写。Excel 勾选申请时指定的付款方式。历史申请未记录方式时保留空白。历史记录保留原有的付款账户信息。

采购订单详情和后台审批详情支持直接预览已提交的付款申请单，沿用收款账户的可见权限。
