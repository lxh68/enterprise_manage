# KULON TOOL 项目文档

KULON TOOL 是面向销售、采购及物流人员的 Windows 工作台。本仓库维护桌面客户端、Tool 受控服务和内嵌业务页面；KULON Admin 在相邻的独立仓库维护。本索引描述当前工作树，发布情况另查对应版本记录。[仓库说明](../README.md)

## 公共文档

| 查什么 | 从哪里开始 |
| --- | --- |
| 系统架构、模块关系、权限入口 | [架构与业务关系](project/architecture.md) |
| 代码组织、数据库、接口和变更验证 | [开发与数据接口规范](project/development.md) |
| 桌面主题、Web 页面、图标和视觉验收 | [UI 规范](project/ui.md) |
| 本地构建、客户端打包、服务部署 | [构建与部署入口](project/build.md) |
| 业务口径、文档更新时机、冲突处理 | [文档维护规范](project/documentation.md) |

## 按业务入口查找

| 工作台入口 | 模块文档 | 当前范围 |
| --- | --- | --- |
| 报价单、PI、CI & PL | [销售单据](modules/documents/README.md) | 报价转换、合并校验、生成与历史 |
| 新客开发、私域客户开发、邮件生成器 | [客户营销](modules/marketing/README.md) · [邮件生成器](modules/marketing/email.md) | 客户发现、归属与准入、编辑和导出 |
| 运费计算器、费率维护 | [运费工具](modules/freight/README.md) | 包装估算、运费询价、费率维护 |
| 产品中心／搜索型号 | [产品中心](modules/products/README.md) | 型号、包装、规格书及产品图片 |
| 采购需求、需求汇总、供应商、采购订单、付款清单 | [采购管理](modules/procurement/README.md) | 审核订单同步、采购与付款、向物流交付 |
| 物流比价、发货管理（含仓库到货登记）、运输跟踪及交付统计 | [物流管理](modules/logistics/README.md) · [发货与签收](modules/logistics/shipment.md) | 比价和履约已接入；物流单据、费用保留占位页 |
| 喜报／签单分享 | [喜报](modules/bulletin/README.md) | 模板渲染、本地预览及导出 |
| 工作台公共能力 | [架构与业务关系](project/architecture.md) · [功能目录接入规范](../KulonTool_Source_0.0.1/MODULE_CATALOG.md) | 登录、目录、权限、扩展入口、问题反馈 |

商机管理和社媒营销的内置入口仍为开发中占位。后续取得确认的流程或有实际实现时，再建模块目录。[模块注册表](../KulonTool_Source_0.0.1/core/module_catalog.py)

## 已有材料如何使用

| 原位置 | 用途 |
| --- | --- |
| [交接审计](handover-audit/README-项目接管总报告.md) | 按当时版本保留架构、存储、业务审计及阶段决策。判断现状时回到上表对应模块。 |
| [培训](培训/) · [本地验收示例](bulletin-local-qa/README.md) | 查操作演示和当次验证环境；培训内容带版本号。 |
| [发布公告](release-notes/) · [发布交付记录](../work_report/) | 查指定版本的发布事实、范围与验收。 |
| 源码旁的 README、docs 下带日期的专题 | 保留原链接和归属；模块页引用仍适用的操作细节，并注明过时条目。 |

本次盘点以 2026-12-03 的模块注册、路由、服务处理和已有交付文档为依据。
