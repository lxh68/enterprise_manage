# 3.0.52 工作台导航修复（2026-11-13）

应用提交：3bf0549dd684d7efe493e2e092fc214c5b49a45d；KT 3.0.52 / candidate100。

- 人力资源一级目录尚未添加二级模块，原先被空目录过滤规则隐藏。现在已启用的真实空目录返回一个只用于导航的“开发中”占位；配置过真实模块但被权限过滤为空的目录仍隐藏。占位标识保留 `@empty-group:` 前缀，不写入目录、不触发代码生成。
- 离开工作台时页面被 grid_remove，返回时仅调用 on_show 导致底层旧加载提示露出。现在先恢复同一页面再调用 on_show，保留草稿，并拒绝过期 Tab 回调切换到旧模块。恢复不依赖目录网络请求成功。

验证：目录契约6项（含独立进程中的页面恢复/草稿保留测试）和扩展生命周期3项通过；Windows构建、包内容、安装器、TLS校验通过。Linux隔离验证确认空目录显示且权限过滤保持；线上只读验证 hrm 返回开发中占位，原目录仍为8组12项，未修改菜单配置或业务记录。未启动用户客户端或安装器，界面交互由用户手动验收。

服务端已部署到 `/opt/kulontool-isolated/releases/3bf0549dd684-navigation-fix`，前版 `bff077d290c3-module-scaffolds`；仅覆盖共享目录转换逻辑，哈希核对后切换、失败可回滚。Admin 无代码或数据库变更。

工作区部署记录：`docs/handover-audit/stage3-workspace/module-catalog-fixes-20261113/`。客户端发布记录：`docs/handover-audit/stage3-workspace/release-runs/candidate100-3bf0549dd684-20261113T073527966035Z/`。
