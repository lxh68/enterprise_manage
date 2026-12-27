# KulonTool 0.0.1 部署与首次使用说明

本文档适用于 `KulonTool_Installer_v0.0.1.exe`。程序可以安装在每台电脑本地，但登录账号、权限、配置和业务数据默认直接读取公司 T 盘。T 盘未通过云图挂载时，程序不会回退到本地账号目录，而是在登录前提示数据目录不可用。

## 一、部署结构

建议在 T 盘准备以下目录：

```text
T:\公司共享文件\软件和工具\
├─ KulonTool_Data\       # users.json、operators.json、config.json 等共享数据
├─ KulonTool_Files\      # 可选：报价单、PI、CI&PL 等生成文件的共享归档目录
└─ KulonTool\            # 可选：程序统一存放目录；本安装器也可以安装到每台电脑本地
```

孚盟共享配置文件由程序自动创建在：

```text
T:\公司共享文件\软件和工具\KulonTool_Data\fumamx_api.json
```

该文件包含孚盟的启用状态、App ID 和 App Secret。管理员保存一次后，所有能访问该 T 盘路径的客户端都读取同一份配置。

> `fumamx_api.json` 中包含 App Secret 明文。建议给 `KulonTool_Data` 配置 ACL：管理员拥有修改权限，员工至少拥有读取权限；如果员工需要在 T 盘保存报价、PI 或其他共享业务数据，则给员工该目录的“修改”权限，但不要给普通用户目录管理权限。

## 二、共享盘准备

1. 确认所有员工电脑都能访问并映射同一个 T 盘，不能每台电脑映射到不同位置。
2. 创建目录：

   ```text
   T:\公司共享文件\软件和工具\KulonTool_Data
   T:\公司共享文件\软件和工具\KulonTool_Files
   ```

3. 确认管理员可以在 `KulonTool_Data` 创建和修改文件。
4. 确认员工电脑至少可以读取 `KulonTool_Data`，并且能读取 `fumamx_api.json`。

## 三、每台电脑安装程序

1. 双击：

   ```text
   KulonTool_Installer_v0.0.1.exe
   ```

2. 安装目录可以使用默认值：

   ```text
   %LOCALAPPDATA%\Programs\KulonTool
   ```

3. 安装完成后，不要把 `KulonTool_Data`、`KulonTool_Files` 放进程序安装目录，也不要在升级时删除这两个共享目录。

安装器已经包含 KulonTool 运行所需的 Python 运行时和第三方依赖，员工电脑不需要另外安装 Python、pip 或项目源码。安装完成后直接运行：

```text
%LOCALAPPDATA%\Programs\KulonTool\KulonTool.exe
```

但程序首次登录前仍必须登录云图并连接 T 盘；安装器只负责安装程序文件，不会创建本地账号，也不会替代 T 盘共享目录。

## 四、共享数据目录

标准部署不需要设置 `KULONTOOL_DATA_DIR`。程序未检测到该环境变量时，自动使用：

```text
T:\公司共享文件\软件和工具\KulonTool_Data
```

程序未设置 `KULONTOOL_BUSINESS_ROOT` 时，生成文件默认使用：

```text
T:\公司共享文件\软件和工具\KulonTool_Files
```

只有共享根目录不是标准 T 盘路径时，才需要在每台 Windows 电脑上设置环境变量。例如使用 UNC 路径时：

```powershell
$sharedData = '\\server\share\KulonTool_Data'
$sharedFiles = '\\server\share\KulonTool_Files'
[Environment]::SetEnvironmentVariable('KULONTOOL_DATA_DIR', $sharedData, 'User')
[Environment]::SetEnvironmentVariable('KULONTOOL_BUSINESS_ROOT', $sharedFiles, 'User')
```

执行后要完全退出并重新打开 KulonTool；已经运行的程序不会自动读取新环境变量。

也可以为程序创建启动脚本，避免修改 Windows 用户环境变量：

```bat
@echo off
set "KULONTOOL_DATA_DIR=T:\公司共享文件\软件和工具\KulonTool_Data"
set "KULONTOOL_BUSINESS_ROOT=T:\公司共享文件\软件和工具\KulonTool_Files"
start "" "%LOCALAPPDATA%\Programs\KulonTool\KulonTool.exe"
```

注意：`%LOCALAPPDATA%\KulonToolDelivery` 只保存本机个人偏好、缓存和“记住密码”的本机凭据，不保存正式部署的登录账号。标准部署不应把 `KULONTOOL_DATA_DIR` 指向本地目录。

## 五、第一次启动：初始化 Admin

只在共享数据目录确定后进行第一次启动。

1. 先登录云图并确认 T 盘已连接。标准 T 盘部署不需要设置环境变量；如果使用自定义 UNC 路径，先确认 `KULONTOOL_DATA_DIR` 已生效。
2. 启动 `KulonTool.exe`。
3. 程序会在 `KulonTool_Data` 创建 `users.json`，初始只包含一个未设置密码的 `Admin` 账号。
4. 首次启动会弹出 Admin 密码设置窗口。设置一个至少 6 位的管理员密码。
5. 使用以下账号登录：

   ```text
   用户名：Admin
   密码：刚刚设置的管理员密码
   ```

6. 首次启动还会初始化 `operators.json`。其中的 Allen、Brown 等是报价单中的业务员身份，不是登录账号，也不能用来登录。

## 六、管理员配置孚盟 API

使用 Admin 登录后：

1. 打开“设置”。
2. 在“孚盟 API（只读数据源）”中勾选“启用孚盟只读数据源”。
3. 填写 App ID 和 App Secret。
4. 点击“测试连接”。
5. 点击“保存设置”，或直接点击“刷新孚盟客户”。
6. 确认以下文件已经生成并包含最新配置：

   ```text
   T:\公司共享文件\软件和工具\KulonTool_Data\fumamx_api.json
   ```

员工端不需要再次填写孚盟 App ID 或 App Secret。只要 T 盘路径一致且有读取权限，员工重新启动程序后会自动使用共享配置。

## 七、管理员新建员工账号

使用 Admin 登录后：

1. 打开“设置”。
2. 点击“用户管理”。
3. 点击“新增用户”。
4. 填写：
   - 用户名：不能包含空格，长度不超过 64 个字符。
   - 显示名：员工在界面和文件中显示的名称。
   - 角色：普通员工或管理员。普通员工按最小权限创建；只有必要时才创建管理员。
   - 区域：用于客户区域可见范围控制。
   - 初始密码：至少 6 位。
5. 点击“保存”。
6. 如需限制员工可使用的报价业务员身份，选中员工后点击“分配业务员”。

只要 Admin 所在电脑和员工电脑都访问同一个标准 T 盘路径（或使用同一个自定义 `KULONTOOL_DATA_DIR`），新账号会写入同一个：

```text
T:\公司共享文件\软件和工具\KulonTool_Data\users.json
```

员工退出并重新打开 KulonTool 后即可使用新账号登录。

## 八、员工首次登录

1. 确认员工电脑已登录云图并映射 T 盘。
2. 如果使用标准 T 盘路径，不需要设置 `KULONTOOL_DATA_DIR`；如果使用自定义共享路径，确认变量已生效，并完全重启程序。
3. 使用管理员创建的用户名和初始密码登录。
4. 如果管理员使用“重置密码”，员工下次登录后会被要求修改密码。
5. 员工可以在“设置 → 修改我的密码”修改自己的密码。

登录密码哈希保存在共享 `users.json` 中；勾选“记住密码”时，当前 Windows 用户的实际密码另外保存在本机 Windows Credential Manager。该本机凭据只用于自动填充/自动登录，不参与账号鉴权，也不会写入共享文件。

## 九、日常账号管理

管理员可以在“设置 → 用户管理”中：

- 编辑显示名、角色和区域。
- 重置密码。
- 启用或停用账号。
- 删除普通员工账号。
- 分配该员工可以使用的业务员身份。

`Admin` 账号不能删除，也不能停用。

## 十、升级注意事项

升级时只替换程序安装目录中的程序文件。不要删除或覆盖：

```text
T:\公司共享文件\软件和工具\KulonTool_Data\
T:\公司共享文件\软件和工具\KulonTool_Files\
```

尤其不要删除以下文件：

```text
users.json
operators.json
config.json
fumamx_api.json
```

## 十一、交付文件与路径

### 11.1 交付目录

本机交付目录为：

```text
D:\pycharm\Py_codes\KulonTool交付版\release\0.0.1\
├─ KulonTool_Installer_v0.0.1.exe       # 安装器
├─ KulonTool_v0.0.1_Portable.zip        # 便携版程序包
├─ KulonTool_部署说明_0.0.1.md           # 本说明
└─ KulonTool_v0.0.1_交付版.zip           # 发给客户的完整压缩包
```

实际交付时只需要把 `KulonTool_v0.0.1_交付版.zip` 发给客户。该完整压缩包内包含安装器、便携版、部署说明和 `KulonTool_Source_0.0.1\` 源码目录。解压后可以选择运行安装器，或直接解压并使用便携版。`D:\pycharm\Py_codes\KulonTool交付版` 是开发和打包目录，不需要复制到员工电脑。

### 11.2 交付包内的源码路径

解压 `KulonTool_v0.0.1_交付版.zip` 后，源码位于：

```text
KulonTool_Source_0.0.1\
├─ main.py、config.py、version.py、requirements.txt
├─ core\、ui\、utils\、tools\、packaging\
├─ assets\、templates\、themes\、data\
├─ tests\
└─ KulonTool.spec、KulonTool_Installer_v0.0.1.spec
```

源码目录不包含 `build\`、`dist\`、`release\`、Python 缓存、测试缓存或运行时账号/密钥文件。源码用于审阅、二次开发和重新打包，不是员工日常启动程序的目录。

### 11.3 程序安装目录

安装器默认把程序安装到当前 Windows 用户的本机目录：

```text
%LOCALAPPDATA%\Programs\KulonTool\
└─ KulonTool.exe
```

安装目录只放程序文件，不放账号、孚盟密钥或共享业务数据。升级时只替换这个目录中的程序文件。

### 11.4 共享鉴权、配置和业务文件

登录云图并连接 T 盘后，正式部署的共享根目录为：

```text
T:\公司共享文件\软件和工具\
├─ KulonTool_Data\
│  ├─ users.json              # 登录账号、密码哈希、角色和权限
│  ├─ operators.json          # 报价单业务员身份，不是登录账号
│  ├─ config.json             # 共享业务配置
│  ├─ fumamx_api.json         # 孚盟 App ID、App Secret 和启用状态
│  ├─ clients.json            # 客户资料
│  ├─ products.json           # 产品资料
│  ├─ quotations.json         # 报价记录
│  ├─ order.json              # 订单记录
│  ├─ cipl_records.json       # CI/PL 记录
│  └─ datasheets\             # 共享数据表目录
└─ KulonTool_Files\           # 报价单、PI、CI&PL 等生成文件
```

其中最关键的路径是：

```text
T:\公司共享文件\软件和工具\KulonTool_Data\users.json
T:\公司共享文件\软件和工具\KulonTool_Data\fumamx_api.json
T:\公司共享文件\软件和工具\KulonTool_Files\
```

管理员新建账号、修改密码或保存孚盟配置后，其他电脑读取的就是上述同一份 T 盘文件。不要把这些文件复制到每台电脑的 `AppData`，也不要在多台电脑分别创建本地账号。

### 11.5 本机个人文件

本机只保存当前 Windows 用户的个人偏好、缓存、模型索引和“记住密码”的 Windows 凭据：

```text
%LOCALAPPDATA%\KulonToolDelivery\
├─ user_settings.json        # 个人界面和导出偏好
├─ login_prefs.json          # 当前 Windows 用户的登录偏好
├─ model_index*.json         # 本机模型索引和缓存
└─ product_images\           # 本机图片缓存
```

这个目录不作为正式登录鉴权来源。T 盘未连接时，程序会提示先登录云图，不会改用这里的本地账号文件。

## 十二、常见问题

### 登录时提示数据目录不可用

检查云图是否已登录、T 盘是否连接。如果使用自定义共享路径，再检查 `KULONTOOL_DATA_DIR` 是否拼写正确，并完全退出后重新打开程序。程序不会改用本地 `AppData` 账号文件。

### 新建员工账号后，其他电脑找不到

通常是管理员和员工电脑没有读取同一个共享目录，或者其中一台电脑没有登录云图。检查两台电脑是否都使用标准 T 盘，或自定义环境变量是否指向同一个共享路径。

### 孚盟提示未配置或缺少 App Secret

检查：

1. `T:\公司共享文件\软件和工具\KulonTool_Data\fumamx_api.json` 是否存在。
2. 当前员工是否有读取该文件的权限。
3. 管理员是否在设置中点击过“保存设置”或“刷新孚盟客户”。
4. 是否所有电脑都映射了同一个 T 盘。

### 管理员能登录，员工不能登录

确认员工电脑和管理员电脑使用的是同一份 T 盘 `users.json`，并且员工电脑已登录云图。可以在启动前检查 `KULONTOOL_DATA_DIR`；标准 T 盘部署下该变量可以为空。
