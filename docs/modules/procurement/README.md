# 采购管理

采购以孚盟已审核销售订单为需求，按销售行形成采购单，审核与实付后向物流提供可交付明细。客户端入口包括采购需求、需求汇总、供应商管理、采购订单及付款清单。供应商字段、请求契约、附件格式及迁移沿革继续在[采购技术手册](../../../KulonTool_Source_0.0.1/modules/procurement/README.md)维护。

```mermaid
flowchart LR
    A["已审核销售订单同步"] --> B["采购需求／销售行"]
    B --> C["选供应商并建立采购单"]
    C --> D{"采购审核"}
    D -->|驳回| C
    D -->|通过| E["申请付款"]
    E --> F["付款审核通过"]
    F --> G["财务登记实付"]
    G --> P["本采购单有效明细全部采购已齐"]
    P --> H["物流到货、入库或直发交接"]
```

**规则与权限**

- 服务以北京时间 2026-12-02 零点的已审核单号作为基线，按 11:00、15:30 时段核对审核状态。撤回订单退出需求，已创建的采购记录保留。未取得基线时提示同步未启动。来源是孚盟销售订单，非桌面 PI 历史。[同步实现](../../../KulonTool_Source_0.0.1/modules/procurement/order_sync.py)
- 采购订单列表可筛选齐货状态，详情的「货物交付登记」按商品列出已齐数量。全款实付记录生效时整单齐货，以登记的付款日期为业务日期。未实付及已取消订单不累计已齐数量，历史订单使用同一规则。
- 一张采购单对应一个供应商；采购行关联销售来源行，可跨销售订单，采购量受剩余需求限制。未付款减量须保留原因，释放相应需求。保存前检查版本或工作流请求 ID，避免重复入账。[工作流](../../../KulonTool_Source_0.0.1/modules/procurement/workflow.py)
- 采购员下单，授权审核人员在 Admin 办理采购与付款审核，获实付权限的账号登记付款。网页与桌面均需相应入口授权，桌面桥对审核写入提示转网页办理。服务可按账号、动作、币种和金额范围判定，另有旧账号配置兼容路径。目标环境采用哪套规则需查服务配置。[服务能力](../../../KulonTool_Source_0.0.1/modules/procurement/service.py) · [金额权限规则](../../../KulonTool_Source_0.0.1/modules/procurement/access_rules.py) · [桌面桥](../../../KulonTool_Source_0.0.1/modules/procurement/bridge.py)
- 客户端需求页查询订单并按行核对；采购订单、付款和交付详情用于追溯。审批驳回后的修改重提、旧付款申请失效及历史已付款单保护，见技术手册“采购流程联调”。

**数据与下游。** `procurement_import_orders` 用于同步订单；采购流程保留 `procurement_sales_sources` 快照，`procurement_purchase_orders`、`procurement_purchase_lines` 及来源关联表区分订单与行，`procurement_payments`、`procurement_receipts` 等供物流交付核对。接口按 `procurement.demands.*`、`procurement.suppliers.*`、`procurement.workflow.*` 分组。[仓储与迁移](../../../KulonTool_Source_0.0.1/modules/procurement/repository.py) · [物流交付](../logistics/README.md)

**验收环境。** 采购桥还保留演练路径：`reviewRead/reviewSave` 共享同一客户端会话的内存快照，配置演练目录后还可以预览本地样例 PI。验收持久化、跨账号审批和物流取数时应走受控服务工作流，并核对服务返回的 `persistent_workflow` 能力与重新读取的记录。[演练快照](../../../KulonTool_Source_0.0.1/modules/procurement/review_state.py) · [工作流会话](../../../KulonTool_Source_0.0.1/modules/procurement/frontend/src/reviewSession.ts)

**菜单差异。** 原技术手册的“六个二级模块”是早期入口清单。当前目录注册包含供应商管理，菜单过滤旧 `receipts` 和 `orders`，旧前端路由分别转至采购订单和采购需求。查实际入口以[路由](../../../KulonTool_Source_0.0.1/modules/procurement/frontend/src/router.ts)和[菜单过滤](../../../KulonTool_Source_0.0.1/core/module_catalog.py)为据。飞书审批提醒的正式接入仍待核实。
