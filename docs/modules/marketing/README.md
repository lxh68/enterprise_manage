# 客户营销

“新客开发”面向潜在客户发现，“私域客户开发”面向孚盟中已有且绑定到当前账号的客户。两个入口都可将核实后的营销内容交给[邮件生成器](email.md)，客户范围和准入依据各自独立。

```mermaid
flowchart LR
    A["新客画像和区域"] --> B["发现线索、去重、分析并复核"]
    P["私域账号绑定与客户清单"] --> Q["核对归属、交易状态与官网事实"]
    B --> M["准备营销草稿"]
    Q --> M
    M --> E["邮件生成器编辑、预览"]
```

| 入口 | 操作与数据范围 | 定位实现 |
| --- | --- | --- |
| `marketing.acquisition`，权限 `tab.marketing` | 选择开发画像与区域，生成搜索计划、发现候选、分析、复核并准备首次营销。长任务通过作业状态反馈；分段加载不完整时提示刷新。范围受区域和客户去重策略限制。 | [桌面适配与作业](../../../KulonTool_Source_0.0.1/modules/marketing/remote.py) · [区域策略](../../../KulonTool_Source_0.0.1/modules/marketing/customer_policy.py) · [受控服务](../../../KulonTool_Source_0.0.1/controlled/marketing_service.py) |
| `marketing.private`，权限 `tab.private_development` | 从当前账号绑定的 CRM 所属人加载客户，筛选、研究官网、分析、核实后准备草稿或同步跟进。服务复核归属；禁止营销、删除状态及需人工核实的情形有单独处理。 | [准入策略](../../../KulonTool_Source_0.0.1/modules/private_development/policy.py) · [桌面动作清单](../../../KulonTool_Source_0.0.1/modules/private_development/native_bridge.py) · [服务端](../../../KulonTool_Source_0.0.1/controlled/private_development.py) |

**规则与技术。** 私域按所属人标识匹配，地区或姓名只能辅助管理员核对绑定。公私海字段保留作源资料，已退出营销准入判断。遇到未识别的客户状态，界面需保留人工核实状态。新客使用 `marketing.*` 作业，私域使用 `private_development.*`；客户分析、邮件草稿与跟进写入是不同动作。[公私海规则调整](../../../docs/handover-audit/移除私域公私海准入规则-20261104.md) · [业务参考资料](../../../KulonTool_Source_0.0.1/modules/marketing/reference/README.md)

**操作参考与维护。** [业务员培训讲义](../../../docs/培训/客户开发业务员培训-3.0.22.md)可用于理解三种获取渠道和人工检查步骤。准入和状态以当前策略与已确认变更复核。渠道可用性、模型配置及生产账号绑定须按环境核实；文档不收录名单或客户档案。
