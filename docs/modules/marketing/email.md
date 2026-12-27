# 邮件生成器

入口 `marketing.email` 需要 `tab.email`。业务员可直接进入编辑器，也可从新客、私域模块带入营销草稿。编辑器用于准备客户邮件内容，生成草稿不代表已给客户发信。

```mermaid
flowchart LR
    I["直接打开或营销草稿回填"] --> B["获取当前账号可用签名、模板与目录"]
    B --> E["编排正文与产品卡片"]
    E --> P["预览"]
    P --> O["复制或导出 EML／PNG"]
```

- **角色与边界。** 服务返回当前会话可用的签名和模板，预览和导出校验目录版本与输入。切换账号或会话过期时，原生桥拒绝旧会话操作；目录冲突时刷新。复制、导出能力取决于启动响应和本机渲染器。
- **接口与 UI。** 页面在内嵌编辑器中通过固定桥接动作请求预览及导出。受控操作包括 `email.bootstrap`、`email.products`、`email.prepare`；编辑器草稿修订与业务单据历史独立。邮件产品卡片使用邮件目录的价格、图片、来源，主数据调整需核对兼容性。[服务适配](../../../KulonTool_Source_0.0.1/modules/email/remote.py) · [原生桥与导出格式](../../../KulonTool_Source_0.0.1/modules/email/native_bridge.py) · [前端来源说明](../../../KulonTool_Source_0.0.1/modules/email/web/SOURCE.md)
- **开发与验证。** 邮件引擎的外部来源与本地适配已有记录，升级时保留兼容性，分别检查签名授权、产品目录、正文回填、预览与导出。[内核来源](../../../KulonTool_Source_0.0.1/modules/email/vendor/README.md) · [桥接回归](../../../KulonTool_Source_0.0.1/tests/test_email_native_bridge.py) · [客户端集成回归](../../../KulonTool_Source_0.0.1/tests/test_email_client_integration.py)
