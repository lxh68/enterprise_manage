# 物流管理系统 P0 基础框架搭建报告

> 本文记录 P0 时点。当前页面、业务与权限见[物流模块概述](../../../docs/modules/logistics/README.md)，发货、附件及签收规则见[发货与签收](../../../docs/modules/logistics/shipment.md)。

2026 年 11 月 27 日。Windows 源码客户端从工作台逐个打开六个物流入口，内嵌页面使用当前账号访问阿里云测试机上的候选服务。KULON Admin 接入了现有员工页面授权和物流占位页。

## 目录与运行方式

| 层级 | 接入点与职责 |
|---|---|
| 桌面菜单 | core/module_catalog.py 定义与采购同级的物流分组。ui/module_registry.py 为六个二级入口注册独立组件，原生菜单使用项目已有的 Remix Icon 字体。六项分别对应比价、出库与发货、物流单据、运输跟踪、物流费用和物流统计。 |
| 内嵌页面 | ui/embedded_component.py 与 modules/embedded_webview.py 复用采购 Tk 宿主、tkwry、来源限制、本地静态资源服务与视图生命周期。显示、隐藏、刷新、换号和关闭沿用工作台机制。 |
| 前端 | modules/logistics/frontend/src 下的 router.ts、api.ts、store.ts 管理六个内存路由、类型化响应和用户状态。views 下每页一个组件。原生二级菜单负责切换，页面随宿主尺寸调整。离线构建位于 modules/logistics/web/dist。 |
| 公共组件 | 六个页面实际使用 Element Plus 2.14.8。ElContainer、ElHeader 和 ElMain 负责布局，ElCard 承载业务页。ElSkeleton、ElAlert、ElButton 分别负责加载、错误与重试。复用采购的 EmptyState 和基础样式。首次导航引起的短暂桥接取消可自动重试。未来有真实列表时接入采购已有的 FilterBar、PaginationBar 和表单控件。 |
| 桥接与权限 | modules/logistics/bridge.py 将当前页面绑定到 logistics_rpc。令牌保留在原生客户端。Pinia 只有在服务端返回的页面与路由一致时才开放页面，重新显示时再次校验。 |
| 服务与数据 | modules/logistics/service.py 在现有受控服务内处理初始化请求，使用现有 BusinessRepository 打开 kulon_business.sqlite3。 |
| 管理后台 | /logistics 路由、导航和员工授权共用页面键 logistics。包括管理员在内默认均关闭，可通过现有人员与权限页显式授权。后台预留 /api/admin/logistics 前缀，由现有页面权限依赖校验。 |

## 真实接口、数据库与权限

通过 POST /v1/call 发送受控请求，并使用现有 Bearer 会话。

~~~json
{"operation":"logistics.info","body":{"page":"shipment"}}
~~~

成功响应使用现有 ok/result 信封，返回服务端账号 actor、获准页面 page 和从 SQLite 读取的 schema_version。六个目录项默认停用。在测试目录开放某一项后，仍需通过目录受众、部门模块限制和既有管理员或 tab.logistics 权限校验。服务端拒绝额外身份参数。成功打开记录账号和页面，失败沿用标准错误码与受控请求日志。

读取使用 mode=ro 并执行 PRAGMA schema_version。缺失或不可读的库返回 storage 错误。测试比较了读取前后的数据库文件内容。物流新增业务表、数据迁移及写操作均为零。

## 已确认的扩展边界

- 后续为各业务动作单独定义类型、参数校验、操作权限与服务端数据范围。模型及查询放在物流域内。迁移采用独立编号和版本记录，并沿用现有连接、事务、提交与回滚机制。
- 采购侧可评估 modules/procurement/integrations.py 的 FumengOrderSource.fetch_order、现有 LogisticsDispatchSource 声明，以及 workflow.py 中 PurchaseWorkflow 的到货和直发记录。订单合并、拆分、数量核对、归档和回写仍需共同确认。
- CI、PL 可复用 ui/cipl_tab_component.py 的既有入口、core.pi_word_generator.generate_cipl_docx 与 controlled/cipl_archive.py 的授权归档。
- 商机询价接收与报价结果回传待双方确认接口。物流运行和测试均可脱离商机模块。客户服务的签收和异常、财务的费用及结算同属后续协作范围。
- 六个业务页目前仅展示用途和开发中状态。询价派单、采购同步、出库扣减、单据生成、第三方轨迹、审批及统计图表待业务规则确认。

## 四份业务设计材料核对

已核对 LOG-01 至 LOG-04 的 V0.1 评审稿（2026 年 11 月 26 日）。总体流程是已确认的业务基线。各稿中的业务细则、权限、接口和优先级由对应负责人评审。本次 P0 按启动任务的基础框架范围验收。LOG-02 中另有 V1.0 首期业务闭环的建议范围，不能用六个入口和初始化接口代替该闭环的验收。

| 资料 | 对照结果 |
|---|---|
| LOG-01 详细业务流程及业务规则 | 六个入口覆盖询比价、出库发货、单据、运输跟踪、费用和统计。后续发货要支持公司发货、自提和供应商直发。可分配量按来源行及批次核算，采购整单归档和物流签收完成分别计算。 |
| LOG-02 功能需求清单 | F01–F15、F20、F22–F24 是评审稿建议的首期业务功能。当前框架仅提供页面入口、模块级鉴权和初始化日志，尚未完成 F22 所要求的行级范围和关键业务动作审计。 |
| LOG-03 角色与权限矩阵 | 后续业务权限需要同时校验动作、数据范围和单据状态。跨订单合单还需按来源行过滤数量、金额、单据和附件。敏感审批需要单独授权。 |
| LOG-04 数据交互与技术架构设计 | 现有 Vue、受控服务 `/v1/call` 和 Admin 接入方式一致。已实现的物流动作仅为 `logistics.info`。评审稿中的 `log.*`、`proc.delivery.confirmed` 和逻辑表需要在确认实际采购来源、并发数量约束和回传幂等规则后落实。 |

## 验证结果

| 项目 | 实测结果 |
|---|---|
| 完整 Windows 工作台 | 源码版 InvoiceApp 在隔离测试会话加载云端目录。通过现有工作台页面选择逻辑依次打开六个入口，逐项核对 WebView 内的标题。 |
| Windows 到阿里云 | 原生内嵌页面通过 SSH 隧道调用云端候选服务的 /v1/call。六页均显示服务器返回的账号。单页宿主交替使用 640×480 和 1100×700，验证无横向溢出。实际检查了 Element Plus 内容卡片和账号栏，模拟收回权限后验证错误提示，恢复权限后点击重试按钮并确认卡片重新出现。 |
| 云端后端 | 阿里云 Ubuntu 测试机以 kulonstage 账号运行真实 HTTP 服务。覆盖未登录、默认停用、普通账号无权、额外身份参数、数据库缺失、正常读取、切换维护状态和退出。 |
| 云端 Admin | 在一次性 SQLite 库执行既有 Alembic 迁移并启动候选应用。验证 /logistics、构建资源、未登录 /api/auth/me 的 401，以及显式授权策略。 |
| 本地回归 | Tool 采购、目录与图标测试通过 17 项及 8 项子测试。Admin 的 P0、采购审批及目录测试通过 35 项，新增物流页面授权及撤销测试通过 1 项。 |
| 构建 | 物流和 Admin 均通过 TypeScript 类型检查及 Vite 构建。Admin 有资源分块体积提示。源码快照、PyInstaller 资源声明及客户端包校验已覆盖物流资源。 |
| 待验收 | Windows 正式安装包、自动更新及共享测试入口切换尚待验证。本轮使用 Windows 源码客户端，没有提升正式版本号或发布生产更新。 |

阿里云候选目录为 `/opt/kulon-staging/candidates/logistics-p0-20261127-iin6g-element-plus`。上传包的 SHA-256 为 `6697596ced5b84b062966c7236e980bb91c4eaaac3261d6d134dc23891acce26`。测试账号、业务库和监听均为临时资源。测试结束后原有 staging Tool、Admin、代理服务均为 active，共享测试网址仍指向既有版本。

Windows 在 Tool 源码目录运行 `python tools/check_logistics_p0.py --webview` 可复验组件链路。Linux 在候选的 tool 目录运行 `/opt/kulon-staging/venv/bin/python -B tools/check_logistics_p0.py` 可复验真实接口。检查脚本自动创建隔离数据。

## Windows 一键本地联调

双击工作区根目录的 `start_local_dev.cmd` 即可构建前端、启动本地 Tool 服务与 Admin，并打开桌面客户端和浏览器。两个登录窗口均自动填入本地 `Admin` 测试账号，点击登录即可。密码由本地测试服务首次启动时生成，保存在测试目录的 `LOCAL-DEV-LOGIN.txt`。物流测试数据位于 `stage3-workspace/logistics-p0-local-dev`，Admin 页面为 `http://localhost:8001/logistics`。关闭桌面客户端后，本次启动的两个服务随之退出。

命令行运行 `start_local_dev.cmd logistics --check` 可检查六个接口和 Admin 登录授权。运行 `start_local_dev.cmd procurement` 可启动原采购测试环境。

## Git 与文件清单

两个仓库为本次工作创建的本地开发分支均为 `codex/logistics-p0`。Tool 基于 `457b5c4`，Admin 基于 `6ebb4c8`。候选包取自已验证的工作区。四份业务设计材料的核对结果见上文。

工作区根目录另更新了 `start_local_dev.cmd`。

### kulonNew

除 .gitignore 和 tools/release/release_client.py 外，下列路径以 KulonTool_Source_0.0.1 为根。

- `.gitignore`
- `KulonTool_ServerClient.spec`
- `assets/iconfont/LICENSE`
- `assets/iconfont/iconfont.ttf`
- `controlled/authority.py`
- `controlled/client.py`
- `controlled/module_catalog.py`
- `controlled/service_http.py`
- `core/module_catalog.py`
- `core/permissions.py`
- `main.py`
- `modules/embedded_webview.py`
- `modules/logistics/README.md`
- `modules/logistics/__init__.py`
- `modules/logistics/bridge.py`
- `modules/logistics/desktop.py`
- `modules/logistics/domain.py`
- `modules/logistics/frontend/index.html`
- `modules/logistics/frontend/package-lock.json`
- `modules/logistics/frontend/package.json`
- `modules/logistics/frontend/src/App.vue`
- `modules/logistics/frontend/src/LogisticsPage.vue`
- `modules/logistics/frontend/src/api.ts`
- `modules/logistics/frontend/src/env.d.ts`
- `modules/logistics/frontend/src/main.ts`
- `modules/logistics/frontend/src/router.ts`
- `modules/logistics/frontend/src/store.ts`
- `modules/logistics/frontend/src/views/DocumentsView.vue`
- `modules/logistics/frontend/src/views/ExpensesView.vue`
- `modules/logistics/frontend/src/views/QuotationView.vue`
- `modules/logistics/frontend/src/views/ShipmentView.vue`
- `modules/logistics/frontend/src/views/StatisticsView.vue`
- `modules/logistics/frontend/src/views/TrackingView.vue`
- `modules/logistics/frontend/tsconfig.json`
- `modules/logistics/frontend/vite.config.ts`
- `modules/logistics/service.py`
- `modules/logistics/web/dist/assets/DocumentsView-D4Fe4e30.js`
- `modules/logistics/web/dist/assets/ExpensesView-v6E5JX5l.js`
- `modules/logistics/web/dist/assets/LogisticsPage-BHUnNXkZ.css`
- `modules/logistics/web/dist/assets/LogisticsPage-CIJ8P07q.js`
- `modules/logistics/web/dist/assets/QuotationView-CCQIici0.js`
- `modules/logistics/web/dist/assets/ShipmentView-BJ7GI6Cc.js`
- `modules/logistics/web/dist/assets/StatisticsView-BppwHKBP.js`
- `modules/logistics/web/dist/assets/TrackingView-NEuzDloZ.js`
- `modules/logistics/web/dist/assets/index-B0D8bV4L.css`
- `modules/logistics/web/dist/assets/index-BT0TQyLh.js`
- `modules/logistics/web/dist/index.html`
- `modules/procurement/desktop.py`
- `modules/procurement/repository.py`
- `modules/procurement/tests/test_scaffold.py`
- `tests/test_module_catalog.py`
- `tools/build_baseline.py`
- `tools/build_server_client.py`
- `tools/check_logistics_p0.py`
- `tools/run_logistics_dev.py`
- `tools/run_procurement_dev_client.py`
- `tools/run_procurement_dev_service.py`
- `tools/release/release_client.py`
- `ui/embedded_component.py`
- `ui/icons.py`
- `ui/logistics_component.py`
- `ui/login_window.py`
- `ui/main_window.py`
- `ui/module_registry.py`
- `ui/procurement_component.py`

### KULON_Admin

- `backend/page_policy.py`
- `frontend/src/App.vue`
- `frontend/src/Logistics.vue`
- `frontend/src/Login.vue`
- `frontend/src/main.ts`
- `frontend/src/pageAccess.ts`
- `tests/test_logistics_page.py`
- `tools/open_local_admin.py`
