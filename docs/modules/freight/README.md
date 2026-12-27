# 运费工具

工作台“物流出货”下的运费计算器（`shipping.calculator`）和费率维护（`shipping.rates`）用于估算和维护报价参数。传统运费询价单有独立记录；发货页可引用的运输方案来自[物流比价](../logistics/README.md)。

```mermaid
flowchart LR
    M["型号与数量"] --> P["解析包装、重量及体积"]
    P --> E["选择地区、运输方式及贸易条款，估算运费"]
    R["获授权人员维护费率"] --> E
    E --> I["创建运费询价单"]
    I --> Q["在可见记录上回填实际报价"]
```

- **操作与权限。** `tab.calc` 控制计算器入口，`freight.edit_rates` 控制费率维护，`freight.fill_quote` 控制回填。员工查看本人运费询价，管理员可跨员工查看。估算结果与询价回填值分别保留其含义。[计算器](../../../KulonTool_Source_0.0.1/ui/calc_tab_component.py) · [询价页面](../../../KulonTool_Source_0.0.1/ui/freight_order_component.py)
- **实现。** 费率表单从现有快照载入，使用费率读写逻辑；询价历史通过独立存储适配访问。涉及贸易条款、路线和计费参数时同步核对页面可选项与计算实现。[费率页面](../../../KulonTool_Source_0.0.1/ui/freight_rates_component.py) · [费率存储](../../../KulonTool_Source_0.0.1/utils/freight_rates.py) · [询价存储](../../../KulonTool_Source_0.0.1/utils/freight_store.py)
- **待确认。** 运价随业务调整，文档只记录参数来源与权限。具体线路、适用日期和费率应以经确认的费率记录为准。
