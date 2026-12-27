# 产品中心

通过 `products.search`（搜索型号）按品牌或型号查询产品、查看规格书和产品图片。当前受控服务版由 Tool 管理主数据和资料，Admin 提供管理入口；报价、PI、CI & PL 及运费计算沿用包装和编码的主数据契约。[产品中心整合说明](../../../docs/20261113-server-product-center.md)

```mermaid
flowchart LR
    A["管理员维护型号、上传资料"] --> S["服务校验版本、分块与内容哈希"]
    S --> M["产品主数据和资料引用"]
    M --> U["员工检索并按需查看 PDF 或图片"]
    M --> D["业务单据读取包装及编码"]
```

| 职责 | 实现与边界 |
| --- | --- |
| 检索 | `tab.search` 与模块目录控制访问，普通账号查询启用的产品。客户端按需获取所选资料，校验后在临时查看目录打开。[桌面检索](../../../KulonTool_Source_0.0.1/ui/search_model_component.py) |
| 维护 | 查询和资料读取使用 `products.list`、`products.asset`；其他产品写操作要求管理员。后台管理变动经 Tool 服务落盘。并发修改或上传未完成时保留原有引用。[服务处理器](../../../KulonTool_Source_0.0.1/controlled/products.py) |
| 数据 | `products_backen.json` 保存型号、包装、编码与资料引用，`product-assets/` 以内容哈希存放文件。旧写入要保留服务器元数据，历史单据保留当时数值。邮件产品价格和图片来源另有契约。 |

**维护与进度。** 2026-11-13 的整合专题已覆盖迁移盘点、冲突处理和部署次序，继续作为详细手册。各环境资料迁移完成度待以实际盘点报告确认。修改检索、权限、哈希或分块处理时复用[服务器产品测试](../../../KulonTool_Source_0.0.1/tests/test_server_products.py)。
