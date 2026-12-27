# 功能目录第一期发布（2026-11-13）

- Tool 应用提交：a2ec852a134ad6f3531d07c173518185b335d3fd，客户端 3.0.50 / candidate97。
- Admin 应用提交：7091530f4f3bce64934912b7deca67970ec8393e。
- 已部署 Tool 服务端和 Admin；已发布 candidate97，发布流程确认下载哈希、TLS、健康状态及版本保留。
- 服务端默认七个一级目录、十二个模块；配置只保存于 Tool 服务端 `module_catalog.json`。Admin 代理读写并记录审计，KT 只在内存保留目录快照。
- Admin 入口：`/module-catalog`（管理员）。KT 3.0.50 登录获取目录，运行时约 60 秒刷新，也可手动刷新。
- 当前支持名称、图标、排序、启停/开发中/维护、部门/角色/账号范围和最低版本。非空范围取交集，并继续受原功能权限限制。
- 新模块入口尚无本地实现时显示缺失提示；实际模块需按 `KulonTool_Source_0.0.1/MODULE_CATALOG.md` 注册和正常打包发布。独立模块安装与热更新属于第二期。

## 验证

- Tool 目录契约测试 5 项通过（含独立进程服务端权限/CAS测试和页面对象保留测试）。
- Tool 邮件受控服务回归：11 项通过；营销自动任务 9 项和营销运行时 9 项通过。
- Admin 目录、P0 与远程客户端测试合计 39 项通过；Vue 类型检查与生产构建通过。
- Windows 包校验通过，确认 `core.module_catalog`、`ui.module_registry` 已打包，服务端目录存储模块未进入客户端；未启动 EXE 或安装器。
- Linux 独立临时数据目录完成登录、目录读取、停用拒绝、并发版本冲突验证。
- 线上只读验证：7 组 / 12 模块、Admin 新页面资源和匿名接口拒绝。
- 界面交互及原有业务流程由用户手动验收。

## 部署记录

部署采用对已部署源码的哈希核对和增量覆盖，保留现有 Linux 运行环境及历次覆盖；未迁移业务数据库。旧 Tool 发布目录带有无法解析的历史提交标识，故本次首先独立完成服务端源码覆盖、临时环境验证、服务切换和健康验证，再通过正常客户端发布流程发布 candidate97。客户端发布日志中的 `Backend restart: False` 仅描述该后续发布步骤；本次服务端与 Admin 在独立部署步骤中均已重启。

- Tool 当前：`/opt/kulontool-isolated/releases/a2ec852a134a-module-catalog`。
- Tool 前版：`/opt/kulontool-isolated/releases/015f6ac3a1b2-shipping-mark`。
- Admin 当前：`/opt/kulon-admin/releases/7091530f4f3b-module-catalog`。
- Admin 前版：`/opt/kulon-admin/releases/scoretip-e4654a2.HUMmODeQ`。
- 完整哈希清单、阶段脚本及检查日志保存在工作区 `docs/handover-audit/stage3-workspace/module-catalog-phase1-20261113/`；客户端发布回执保存在 `docs/handover-audit/stage3-workspace/release-runs/candidate97-a2ec852a134a-20261113T043607377101Z/`。

## 手动验收建议

1. 刷新后台，打开“KT 功能目录”，编辑功能名称/排序并保存发布。
2. 更新 KT 到 3.0.50，检查默认七组功能；保持一张未提交单据打开，调整目录后点击“刷新目录”，核对菜单变化且草稿内容保留。
3. 检查开发中和维护中提示、部门/账号开放范围、原有报价/PI/CI&PL、邮件、新客开发、私域开发、运费、型号搜索及喜报。
