# 模块自动生成第二期发布（2026-11-13）

- Tool 应用：bff077d290c3c02ff716ab0d252025661b44588b，KT 3.0.51 / candidate99。
- Admin 应用：08d7dfbb60f585555e86589dea1c9d206ecc4bc7。
- 发布工具补充：50e6cc5，扩展 manifest/公共目录加载器变更要求同步服务端部署，页面代码修改可保持客户端更新。

本期按后续确认的范围交付“后台建菜单和模块 → 自动生成 Git 代码骨架 → 开发分支与 Draft 合并请求 → 正常打包发布”。不包含运行时下载模块、热替换和独立插件安装。

## 使用

刷新后台，新增一级目录及模块，再保存并发布。未知模块自动进入生成队列，下方“模块代码生成”显示等待、运行、成功或失败，以及代码分支和合并请求。已有第一期预留模块可点击“生成代码”；失败可重试。

Git 路径由模块稳定 ID 决定：`hr.performance` 对应 `KulonTool_Source_0.0.1/modules/extensions/hr/performance/`。一级目录只是分类，移动模块和改菜单名称不移动代码。生成内容包含入口、占位页面、服务调用骨架、manifest、测试、assets 目录和开发规范。

开发人员同步生成分支继续开发；完成实际业务和服务端权限校验后改 implemented=true，审核合并并正常打包发布。后台不会直接修改员工电脑目录，也不会自动合并或部署新业务功能。

## 验证及部署

- Admin 目录、生成任务、P0 和远程客户端测试合计44项通过，含真实临时 SQLite 迁移、权限/CSRF、任务租约恢复、代码冲突、Git 提交超时及合并请求失败重试。
- Tool 目录契约5项、扩展加载与生命周期3项通过；发布工具15项通过。
- Vue 类型检查与生产构建通过，Windows 包校验确认扩展加载器进入安装包且不包含服务端存储实现；未启动 EXE 或安装器。
- Linux 独立临时目录验证目录登录/读写/CAS；线上仓库只读连接验证专用项目凭证权限及主分支框架入口。
- 已切换 Tool 与 Admin 服务，Admin 从 a7c9e2b4d108 仅增加生成任务表到 e1827f90ab32。未迁移员工/业务数据。线上只读检查目录仍为8组12项、新后台资源可用且匿名访问生成接口被拒绝。
- 生产环境未创建试验模块或试验合并请求；真实创建和界面业务流程由用户手动验收。

当前 Tool 发布目录 `/opt/kulontool-isolated/releases/bff077d290c3-module-scaffolds`，前版 `a2ec852a134a-module-catalog`。Admin 当前 `/opt/kulon-admin/releases/08d7dfbb60f5-module-scaffolds`，前版 `7091530f4f3b-module-catalog`。切换具有哈希核对和失败回滚；任务表可保留用于回滚恢复。

服务端使用限定 kulontool 项目的 Developer 访问令牌，配置在服务器专用环境文件，不进 Git、不返回浏览器；到期日期2027-05-12，届时轮换。引导用临时高权限令牌已撤销。

哈希清单、脚本和日志：工作区 `docs/handover-audit/stage3-workspace/module-catalog-phase2-20261113/`。客户端发布回执：`docs/handover-audit/stage3-workspace/release-runs/candidate99-bff077d290c3-20261113T072338058423Z/`。
