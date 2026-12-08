# MiPlugSync

<p align="center">
  <img src="logo.svg" width="140" alt="MiPlugSync Logo">
</p>

<p align="center">
  让 Windows 电脑的开关机状态与米家智能插座通断电状态自动保持同步
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-blue.svg" alt="License: GPL-3.0"></a>
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6.svg" alt="Platform: Windows 10/11 x64">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB.svg" alt="Python 3.10+">
</p>

---

## 1. 项目简介

许多用户会搭配支持 **BIOS「通电自动开机（AC Power Recovery）」** 的笔记本/台式机与米家智能插座来实现远程开机。但日常使用中存在一个常见痛点：

> 当你在本地通过系统菜单或实体电源键正常关机后，智能插座本身依然处于**通电状态**。下次外出想要远程开机时，必须先手动给插座断电，等待电脑主板余电耗散后才能再次通电触发开机，流程繁琐且容易等待失败。

**MiPlugSync** 解决了这一问题：它通过 Windows 后台服务监听系统电源事件，在系统正常关机时自动向局域网内的米家智能插座发送断电指令；在开机或休眠唤醒后自动检查插座状态并恢复通电，让“插座通断电”与“电脑开关机”保持一致。

<!-- 截图存放路径：docs/screenshot.png（替换或补充真实主界面截图后即可在 GitHub 展示） -->
![MiPlugSync 主界面](docs/screenshot.png)

---

## 2. 核心特性与工作原理

MiPlugSync 采用 **「Windows 后台服务 + PySide6 桌面托盘与管理界面 + 局域网本地 MIoT」** 三层架构：

```text
+-----------------------------------+       命名管道 IPC        +-----------------------------------+
|      PySide6 桌面端 / 系统托盘       | <----------------------> |    Windows 服务 (MiPlugSyncSvc)   |
|  状态总览 / 策略设置 / 运行日志查看   |  \\.\pipe\MiPlugSync...  | 监听 PRESHUTDOWN 与休眠唤醒电源事件  |
+-----------------------------------+                           +-----------------+-----------------+
                                                                                  |
                                                                    局域网本地 MIoT (UDP 54321)
                                                                                  v
                                                                +-----------------------------------+
                                                                |      米家智能插座 (cuco.plug.v3)    |
                                                                +-----------------------------------+
```

- **关机自动断电（`SERVICE_CONTROL_PRESHUTDOWN`）**：在 Windows 关机早期预关机阶段执行本地 MIoT 断电指令。
- **低电量保护**：读取本机电池状态，当电量低于阈值（默认 `15%`）或电池状态不可用时，关机时保持插座通电，防止笔记本欠压或异常掉电。
- **防卡死超时预算**：内部关机总预算默认 `2.5s`，外层服务 `PreshutdownTimeout` 限制为 `4.0s`，即使局域网不可达也不会阻塞 Windows 关机。
- **重启智能识别**：在 `0.2s` 硬上限内检索最近 `10s` 的 Windows 系统日志（Event ID 1074，兼容中英文系统）区分“重启”与“关机”；确认重启时跳过断电。
- **休眠与唤醒保护**：常规挂起/睡眠默认不断电；系统开机或从休眠/睡眠恢复后，按退避重试策略等待联网并确保插座通电。
- **本次关机保持通电（单次旁路）**：可在主界面一键开启，使下一次关机跳过自动断电，方便临时维护或充电。
- **安全边界与凭证隔离**：关机关键路径始终仅使用局域网本地控制，不依赖外网/云端；设备 Token 单独保存在 `%ProgramData%\MiPlugSync\device.json`，通过 Windows ACL 限制仅 `SYSTEM` 与管理员可读，界面不回显明文且日志自动脱敏。

---

## 3. 适用范围与前置条件

### 实测与兼容设备

- **实测环境**：`Windows 11` + `联想拯救者 Y9000P` + `米家智能插座 3（cuco.plug.v3）`
- **理论适用**：其他支持 BIOS「通电自动开机（AC Power Recovery）」的笔记本或台式机，以及支持局域网 MIoT 标准开关属性（`siid=2, piid=1`）的米家智能插座。

### 使用前置条件

1. **开启 BIOS 通电自动开机**：在主板 BIOS 中开启 `AC Power Recovery` / `Restore AC Power Loss` / `Power On When AC Connected` 等类似选项（本项目不会修改 BIOS，请先手动验证“关机 → 断电数分钟 → 通电自启”生效）。
2. **固定插座 IP 并关闭 AP 隔离**：在路由器后台为插座绑定 DHCP 静态 IP，并确保**关闭 Wi-Fi AP 隔离（客户端隔离）**，保证电脑可直连插座的局域网 `54321` 端口。
3. **关闭 Windows 快速启动**：Windows 快速启动会导致常规关机进入混合休眠流程，可能不会触发 `PRESHUTDOWN` 通知（可在软件「状态总览」中一键关闭并重启一次生效）。

---

## 4. 快速开始（普通用户推荐）

### 方式一：下载安装包一键安装（推荐）

普通用户无需安装 Python 或任何运行环境：

1. 前往本仓库的 [GitHub Releases](https://github.com/huanyuqingming/MiPlugSync/releases) 页面，下载最新的 **`MiPlugSync-Setup-v*.exe`** 安装包。
2. 双击运行安装向导（支持自定义安装路径，默认安装到 `C:\Program Files\MiPlugSync\`；配置与日志始终存储在 `%ProgramData%\MiPlugSync\`）。
   > **关于 Windows SmartScreen 提示**：由于个人开源安装包未购买商业代码签名证书，首次运行可能弹出“Windows 已保护你的电脑”提示。确认安装包下载自本仓库 Releases 后，点击「**更多信息**」→「**仍要运行**」即可正常安装。
3. 安装程序会自动完成以下初始化：
   - 注册并启动 `MiPlugSyncSvc` 后台 Windows 服务
   - 创建用户登录自启托盘任务 `MiPlugSyncTray`
   - 创建桌面/开始菜单快捷方式

### 获取并配置插座 IP 与 32 位 Token

1. 参考 [Token 获取指引](docs/token-setup.md)，使用开源工具 [Xiaomi-cloud-tokens-extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor) 扫码登录绑定插座的小米账号，记录插座的 `IP`、`MODEL` 与 32 位 `TOKEN`。
2. 打开 `MiPlugSync` 主界面，切换到左侧「**策略与设置**」页面：
   - 在「设备连接与凭证」中填入 **插座 IP**、**设备型号**（默认 `cuco.plug.v3`）和 **本地 Token**。
   - 点击「**测试连接**」，确认局域网通信成功。
   - 点击「**保存并生效**」使配置生效。
3. 回到「**状态总览**」页面，确认「Windows 快速启动」显示为**已禁用**（如仍为开启状态，可点击右侧开关禁用后重启一次 Windows）。

### 日常使用与卸载

- **托盘与主窗口**：
  - 左键单击或双击系统托盘图标可打开主窗口；点击主窗口右上角关闭按钮仅隐藏至托盘，不会停止后台同步。
  - 右键系统托盘菜单支持「**打开主窗口**」与「**退出**」（退出将停止后台服务并退出桌面程序）。
- **干净卸载**：
  - 通过 Windows「**设置 → 应用 → 已安装的应用**」找到 **MiPlugSync** 直接卸载，程序会自动停止服务、移除登录任务与快捷方式。
  - 卸载向导会询问是否执行**纯净卸载**（是否同时删除 `%ProgramData%\MiPlugSync\` 中的配置、Token 与日志）；选择保留可在重装或升级后直接恢复使用，静默卸载下如需一并删除数据可执行：
    ```powershell
    & "$env:ProgramFiles\MiPlugSync\unins000.exe" /VERYSILENT /DELETEDATA
    ```

---

## 5. 从源码运行与自行构建（开发者）

### 环境要求

- Windows 10 / 11 (x64)
- Python 3.10 及以上（打包 Release 推荐使用 Python 3.11 64 位）
- [Inno Setup 6](https://jrsoftware.org/isinfo.php)（仅打包安装程序时需要）

### 准备环境与运行测试

```powershell
git clone https://github.com/huanyuqingming/MiPlugSync.git
cd MiPlugSync

# 创建虚拟环境并安装依赖（python-miio 使用 --no-deps 跳过固件更新依赖 netifaces，无需编译工具链）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install --no-deps python-miio==0.5.12
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# 运行单元测试
.\.venv\Scripts\python.exe -m pytest
```

### 源码调试运行

```powershell
# 启动桌面端（显示主窗口 / 仅最小化到托盘）
.\.venv\Scripts\pythonw.exe .\run_gui.py
.\.venv\Scripts\pythonw.exe .\run_gui.py --minimized

# 或通过管理员 PowerShell 执行源码版服务注册与环境初始化
.\scripts\install.ps1
```

参考配置模板可见仓库根目录的 [config.example.json](config.example.json) 与 [device.example.json](device.example.json)。

### 重新打包 Release 安装包

确保已安装 Inno Setup 6（如 `winget install JRSoftware.InnoSetup`），然后在项目根目录执行：

```powershell
.\scripts\build_release.ps1
```

若 `.venv` 已就绪且依赖未变动，可跳过依赖安装步骤以加快构建：

```powershell
.\scripts\build_release.ps1 -SkipDependencyInstall
```

构建完成后将在 `release\` 目录输出 `MiPlugSync-Setup-v<版本>.exe`（默认自动清理中间 `dist\MiPlugSync` 目录，如需保留可加 `-KeepDist`）。

---

## 6. 常见问题（FAQ）与免责声明

### 为什么偶发重启也会断电？如何修改策略？

Windows 并未向后台服务提供 100% 可靠的“关机/重启”区分标识。MiPlugSync 会在关机预算内以 `0.2s` 上限查询最近 `10s` 的系统日志 **Event ID 1074** 来识别重启；若某些快速重启或第三方工具触发的重启未及时写入该事件，服务将按兜底策略处理。

如果你希望在无法确认时优先避免误断电，可在主界面「**策略与设置 → 重启识别失败策略**」中将其调整为「**无法判断时保持通电**」（对应配置 `shutdown.unknown_restart_policy = "keep_on"`）。

### 如何确认 Windows 快速启动已关闭？

1. 在 `MiPlugSync`「状态总览 → Windows 快速启动」卡片查看实时状态；若提示已开启，可直接点击开关禁用并重启电脑一次。
2. 或在终端检查注册表键值（返回 `0x0` 即为已关闭）：
   ```powershell
   reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power" /v HiberbootEnabled
   ```

### 如何排查设备离线或操作失败？

1. 确认路由器已为插座固定 IP，且未开启 Wi-Fi AP 隔离；电脑能够通过局域网访问插座的 `54321` 端口。
2. 若插座曾重新配网或重置，32 位 Token 会重新生成，请重新提取并更新设置。
3. 打开主界面「**运行日志**」页面查看详细事件，或点击「**复制诊断**」收集脱敏后的状态与日志用于排查。

### 免责声明

- 本项目为个人开源软件，基于 [GNU General Public License v3.0 (GPL-3.0)](LICENSE) 协议发布，**与小米科技 / 米家（Xiaomi / Mijia）无任何官方关联或背书**。
- 本软件涉及 **Windows 系统服务、电源事件拦截及智能插座通断电控制**。请在充分理解相关机制的前提下，优先在无关键负载或非生产环境下验证测试；因硬件兼容性、BIOS 设置、网络波动、异常断电或误配置造成的任何数据丢失、设备故障或损失，作者与贡献者不承担任何责任。
