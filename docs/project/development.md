# 开发与数据接口规范

## 从入口定位变更

先从[业务索引](../README.md)定位模块，再按“页面或组件 → 桥接动作 → 服务授权和业务规则 → 数据仓储”核对。原生 Tk 页面从工厂及对应组件进入。新增工作台模块按[功能目录接入规范](../../KulonTool_Source_0.0.1/MODULE_CATALOG.md)注册，保留已发布的模块标识、老数据和调用方兼容性。

前端负责输入提示、加载状态和防止重复点击；服务端独立校验身份、动作、业务约束和数据版本。涉及权限或数量的变更要覆盖成功、拒绝、并发冲突及重试路径。UI 改造在页面及专属组件内完成，并验证实际宿主视口。[UI 规范](ui.md)

## 受控接口

- 客户端经 `POST /v1/call` 提交 `operation` 和 `body`。会话由 Python 客户端持有，服务端从会话取得操作者。接口文档记录操作名、固定页面、输入输出及错误条件。[客户端](../../KulonTool_Source_0.0.1/controlled/client.py) · [HTTP 服务](../../KulonTool_Source_0.0.1/controlled/service_http.py)
- 采购、物流桥仅开放所属模块的动作。物流将页面固定到请求体中的 `page`，调用 `logistics.<动作>`；返回成功结果或可展示错误。不同桥的错误结构按各自契约读取。[采购桥](../../KulonTool_Source_0.0.1/modules/procurement/bridge.py) · [物流桥](../../KulonTool_Source_0.0.1/modules/logistics/bridge.py)
- 版本冲突后重新读取记录，由用户核对再提交。已有采购工作流写操作用同一 `request_id` 去重；发货保存和交接使用记录修订号。设计新动作时说明实际重试语义。[采购工作流](../../KulonTool_Source_0.0.1/modules/procurement/workflow.py) · [发货处理](../../KulonTool_Source_0.0.1/modules/logistics/shipments.py)

## 数据归属与变更

| 数据 | 维护位置与约束 |
| --- | --- |
| 账号、功能目录、产品与传统业务 JSON | 沿用已有读写适配、锁、版本检查和原子保存；区分桌面共享模式与受控服务数据目录。[JSON 存储](../../KulonTool_Source_0.0.1/utils/json_storage.py) |
| 采购与物流业务 | 服务数据目录内的 `kulon_business.sqlite3`。采购和物流各有迁移入口；先核对所属模块、外键与老数据，成组写入使用事务。[采购仓储](../../KulonTool_Source_0.0.1/modules/procurement/repository.py) · [物流仓储](../../KulonTool_Source_0.0.1/modules/logistics/repository.py) |
| 附件、生成文件、主数据资料 | 按模块约定保存与读取。发货附件随交接事务写入业务库；产品资料按内容哈希存储；本机单据保存位置随客户端模式与偏好而异。[产品资料专题](../../docs/20261113-server-product-center.md) |
| 外部业务来源 | 记录读写方向和业务键。采购订单同步读取孚盟审核状态；私域跟进另有独立写入路径。禁止把某个模块的读写权限推广到其他模块。 |

涉及表结构时，在模块页记录迁移位置、受影响字段、旧记录处理和验证方法。原交付数据字典可用于追溯旧结构。[原版存储与 API 审计](../../docs/handover-audit/03-数据库与API说明.md)
