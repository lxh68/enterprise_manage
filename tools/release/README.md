# KULON 一键打包发布

统一入口在仓库根目录 `release.ps1`。脚本只编排现有批准构建环境及 SSH 凭据助手，不存储账号密码、不安装依赖、不执行生成的安装器或客户端 EXE。当前生产版本不会因为新增这个脚本而改变。

## 可视化发布

双击仓库根目录的 `release-gui.cmd`。工具默认以离线计划启动，可选择仅客户端、仅后台或联合发布，再选择预检、正式发布或验证。界面展示发布阶段和最终结果，可直接打开本次日志。

客户端流程以已提交的 Git 版本为输入。后台流程从已审核的 `backend-job.json` 暂存和切换服务，正式切换前勾选本轮停写确认。仅后台模式校验 Git 文件与任务包一致，正式验证会核对当前服务与客户端更新源。工具沿用已有构建环境及 SSH 助手。

命令行也可通过 `-Scope backend` 使用仅后台模式，或通过 `-Scope combined` 明确选择联合发布。

## 常用命令

```powershell
# 查看离线计划，不联网、不构建、不上传、不改生产
.\release.ps1

# 完成构建、校验、上传及服务器预检，保持正式更新源不变
.\release.ps1 -Mode prepare

# 客户端改动：一条命令完成打包、上传、发布、完整下载验证及服务器旧包清理
.\release.ps1 -Mode publish

# 只验证当前已经发布的版本，不重新打包或发布
.\release.ps1 -Mode verify
```

开发修改仍需完成相应测试并提交。发布前将 `version.py`、`tools/build_server_client.py`、`packaging/server_client_installer.py` 的版本一致提升，提交源码后执行以上命令。脚本不会擅自提交其他人的代码或自动提升业务版本。

公开版本从 **Kulon Tool 3.0.9** 开始。常规修复及不涉及大功能模块新增的调整只递增补丁号（例如 3.0.10），大功能模块新增时再评估次版本或主版本升级。同步维护应用显示版本、构建器 `DISPLAY_VERSION` 和安装器 `DISPLAY_NAME`。旧客户端更新协议继续使用内部 `0.0.3-server-candidateN` 序号，三处内部版本须一致递增；它不作为公开产品版本号。交付安装器和便携包使用公开版本命名。

脚本自动复用相同 commit 的一个已验证构建；多个构建时明确指定：

```powershell
.\release.ps1 -Mode publish -Manifest 'C:\完整路径\build-manifest.json'
```

已是线上版本时核对已发布构建的源码，未变化则只执行只读验证，不重复构建、切换或发布；如果业务源码已经改变但忘记升版本则停止。选择旧版本会停止，不通过发布脚本强制降级。计划和日志不需要复制给 AI 逐步编排，只有故障或后台切换确认才需要介入。

## 流程与日志

1. 核对提交和三个版本元数据，检查已提交源码，读取固定 TLS 更新源和真实后台状态。
2. 识别常用后台/共享代码路径变化，缺少后台任务包则停止；该检查不能替代代码变更范围评审。
3. 复用或构建客户端；构建前检查至少 4 GiB 空间。保留原构建器的 CRC、SSL、模块边界、载荷一致及冻结式导入检查。
4. 检查本地安装器/ZIP 的 SHA256，上传后再次核对 SHA、大小、CRC、关键资源及后台 ready。
5. 对正式 feed 使用互斥锁及预期版本比较后原子发布，写入前备份旧 feed。
6. 实际完整下载新包并通过固定 TLS、大小和 SHA 校验，复查后台状态。
7. 仅清理服务器更新源 artifacts 内更早的 ZIP，保留新版本及前一个实际发布版本，记录删除凭据。不删员工安装目录、本地历史基线、业务数据或后台恢复备份。

日志统一保存在 `docs/handover-audit/stage3-workspace/release-runs/<版本-commit-时间>/`。`result.json` 记录各步状态；控制台只显示阶段和日志路径。后续的包缓存清理由独立授权范围决定，脚本不扫描其他磁盘目录。

任何失败立即停止，不跳过校验继续发布。发布后的验证或清理失败会记录 `failed-after-publication`，不能误认为更新源未改变。后台已切换但客户端尚未发布时会记录 `failed-after-backend-cutover`；连接中断无法确认切换/发布是否完成时会标记 outcome-unknown，先检查现场，不盲目重跑或回滚正在使用的后台。

## 包含后台更新时

后台业务变更仍须提供**已经评审、固定哈希**的任务包，包含暂存脚本、停写备份/失败恢复/切换脚本和发布后验证脚本。统一入口会调用它们，不临时猜测后台部署范围。

```powershell
# 仅暂存后台和客户端，尚不切换
.\release.ps1 -Mode prepare -BackendJob 'C:\任务目录\backend-job.json'

# 本轮用户明确确认已暂停生成/保存后，执行同一个入口
.\release.ps1 -Mode publish -BackendJob 'C:\任务目录\backend-job.json' -WritingPaused
```

`-WritingPaused` 表示本轮实际获得的停写确认，不能沿用上次确认，也不能自动加上。没有该参数，后台发布在联网和构建前停止。已暂存目录会先核对目标文件哈希，正确时复用，避免重复暂存失败。

后台任务配置格式如下，所有文件必须位于任务配置所在目录，SHA256 为实际文件哈希；`commit` 必须与本次客户端提交一致。实际配置放在忽略的工作目录，不将凭据放入配置。

```json
{
  "format": 1,
  "commit": "本次完整40位commit",
  "base": "/opt/kulontool-isolated/releases/当前后台",
  "target": "/opt/kulontool-isolated/releases/新后台",
  "files": [{"path": "modules/private_development/research.py", "sha256": "目标源码64位哈希"}],
  "uploads": [{"file": "backend-overlay.tar.gz", "remote": "/tmp/kulon-backend-版本.tar.gz", "sha256": "64位哈希"}],
  "stage": {"file": "stage-backend.sh", "sha256": "64位哈希"},
  "cutover": {"file": "cutover.sh", "sha256": "64位哈希"},
  "verify": {"file": "post-publish-health.sh", "sha256": "64位哈希"}
}
```

当前脚本假定服务端部署目录沿用 `/opt/kulontool-isolated` 和 `/var/lib/kulontool-client-updates`，构建环境及 SSH 助手沿用本工作区已批准路径。更换开发电脑/服务器时先更新配置和验证，不能把密码写进脚本。

## 本地测试

```powershell
& 'docs/handover-audit/stage3-workspace/build-baseline/candidate-env-20261022T090111382/Scripts/python.exe' -B -m unittest discover -s tools/release -p 'test_*.py'
```

测试只使用临时文件和合成数据，覆盖版本一致、包哈希、路径约束、feed 冲突停止、旧包保护、后台任务哈希及停写确认等；不会实际发布测试包。
