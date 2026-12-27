# 销售单据

报价单、PI 形式发票、CI & PL 分别由 `documents.quote`、`documents.pi`、`documents.cipl` 进入。主要用户是制作本人业务单据的业务员；管理员可跨员工查看业务单据。入口权限为 `tab.quote`、`tab.pi`、`tab.cipl`，可见客户范围与单据创建人范围分别核对。[权限定义](../../../KulonTool_Source_0.0.1/core/permissions.py) · [单据访问](../../../KulonTool_Source_0.0.1/core/document_access.py)

```mermaid
flowchart LR
    C["客户、联系人及产品参数"] --> Q["报价编辑／生成"]
    Q -->|选择报价历史| P["核对并生成 PI"]
    I["已有 PI 文件"] --> M["CI 与 PL 选择来源"]
    P --> M
    M --> V["校验客户与币种、核对装箱"]
    V --> O["生成 CI 与 PL，记录来源"]
```

| 功能 | 操作、关键规则及实现 |
| --- | --- |
| 报价单 | 选择客户与联系人，输入产品、数量、价格及费用，按模板生成。报价历史与输出文件分别核对。[报价页面](../../../KulonTool_Source_0.0.1/ui/quotation_tab_component.py) · [Word 生成](../../../KulonTool_Source_0.0.1/core/word_quotation_generator.py) |
| PI | 可从报价历史导入，核对银行、费用和包装后生成。关联报价在 PI 提交后检查已保存来源、版本及输出文件，再标记已转 PI。[PI 页面](../../../KulonTool_Source_0.0.1/ui/pi_tab_component.py) |
| CI & PL | 选择可见 PI 或导入已有 PI，合并时核对客户身份和币种；核对产品、费用和包装后生成。历史覆盖按来源 PI 或发票编号判断。[CI & PL 页面](../../../KulonTool_Source_0.0.1/ui/cipl_tab_component.py) · [共享计算与来源索引](../../../KulonTool_Source_0.0.1/core/document_workflow.py) |

**技术与验证。** 桌面使用 Tk 表单、产品明细表和项目 Word 模板。受控版通过服务校验来源和归档操作，客户端本机文件与服务记录有不同生命周期。改动保存顺序、覆盖或同号处理时，核对两者并保留旧数据读取。[受控归档](../../../KulonTool_Source_0.0.1/controlled/cipl_archive.py) · [本地工作流测试](../../../KulonTool_Source_0.0.1/tests/test_local_document_workflow.py)

**历史差异。** 早期审计记载“导入报价即标记转换”，后续已修正为提交后核验。旧审计仍可用于追溯原始行为。新增模板或改变合单条件前，需用业务确认的脱敏样单核对金额、数量和包装。[转换修复记录](../../../docs/handover-audit/21-第五批报价转换状态修复记录.md)
