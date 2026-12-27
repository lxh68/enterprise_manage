# 构建、打包与部署入口

| 目标 | 工作目录与入口 | 成果及适用范围 |
| --- | --- | --- |
| 修改采购或物流内嵌前端 | 在对应 `modules/<模块>/frontend` 下按锁文件安装依赖，执行 `npm.cmd run build` | Vue 类型检查与 Vite 构建，产物位于相邻 `web/dist`，由客户端加载。[采购脚本](../../KulonTool_Source_0.0.1/modules/procurement/frontend/package.json) · [物流脚本](../../KulonTool_Source_0.0.1/modules/logistics/frontend/package.json) |
| 本地物流联调 | 从源码目录使用项目开发 Python 运行 `python tools/run_logistics_dev.py --skip-build`，适用于已有前端产物的环境 | 使用独立测试服务、数据库和本地 Admin。脚本列明相邻 Admin 仓库、虚拟环境和端口依赖。[启动脚本](../../KulonTool_Source_0.0.1/tools/run_logistics_dev.py) |
| 发货与运输跟踪回归 | 在 Windows 项目开发环境、源码目录执行 `python tools/check_logistics_shipments.py --webview` | 临时库覆盖真实服务和原生页面。外观变更另需查看实际截图。[检查脚本](../../KulonTool_Source_0.0.1/tools/check_logistics_shipments.py) |
| 客户端安装包与更新 | 仓库根目录的 `release.ps1`，先读发布手册 | 默认查看离线计划；prepare 涉及构建与上传，publish 会切换发布。版本、构建清单、下载核验和回退按手册执行。[统一发布指南](../../tools/release/README.md) |
| 服务部署与联动 | 先确定受控服务、客户端、Admin 哪些需要更新 | 隔离环境搭建参照 Linux 指南；正式服务的备份、停写、切换及恢复条件按统一发布指南执行。[隔离部署](../../KulonTool_Source_0.0.1/deployment/linux-isolated/README.md) |

单纯更新 Markdown 可通过入口、代码引用、链接和敏感信息检查验收。源码构建、本地验证、正式发布分别记录。版本化安装说明和旧候选指南仅用于其标注的版本。
