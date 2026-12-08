# 获取米家插座 IP 与 32 位 Token

MiPlugSync 默认通过局域网本地 MIoT 协议直接控制智能插座，因此需要提前获取插座的**局域网 IP**、**设备型号（Model）**与 **32 位十六进制 Token**。

> 本项目不内置小米账号登录逻辑，也不依赖旧版米家 APK 备份提取，推荐使用开源工具 [Xiaomi-cloud-tokens-extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor)。

## 获取步骤

1. 前往 [Xiaomi-cloud-tokens-extractor Releases](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor/releases) 下载对应系统的可执行文件，或克隆其仓库后在 Python 环境中运行 `token_extractor.py`。
2. 运行工具，在登录方式提示处选择二维码登录（输入 `q`）。
3. 使用绑定了该智能插座的**米家 App** 扫描终端/窗口中的二维码完成登录。
4. 服务器区域选择中国大陆（输入 `cn`，其他区域请按实际账号区域填写）。
5. 在输出的设备列表中找到目标插座（例如 `MODEL: cuco.plug.v3`），记录以下三项信息：
   - `IP`（建议同时在路由器后台为该设备绑定 DHCP 静态 IP）
   - `MODEL`（例如 `cuco.plug.v3`）
   - `TOKEN`（32 位十六进制字符串）

## 填入 MiPlugSync

### 方式一：通过桌面界面配置（推荐）

1. 打开 `MiPlugSync` 主界面，切换到左侧「**策略与设置**」页面。
2. 在「**设备连接与凭证**」卡片中依次填入 **插座 IP**、**设备型号** 与 **本地 Token**。
3. 点击「**测试连接**」确认局域网通信正常。
4. 点击「**保存并生效**」，服务会自动写入配置并重新连接设备。

### 方式二：通过命令行配置（源码/开发者）

在管理员权限终端中运行：

```powershell
& .\.venv\Scripts\python.exe -m miplug_sync setup
```

按提示输入 IP、型号与 32 位 Token 后，程序会立即执行一次本地 MIoT 状态查询，验证成功后才会保存配置。

## 安全说明

- Token 等同于插座本地控制密钥，请勿分享给他人、提交到 Git 仓库或粘贴到公开 Issue/日志中。
- MiPlugSync 将 Token 单独保存在 `%ProgramData%\MiPlugSync\device.json`，并通过 Windows ACL 将读取权限限制为仅 `SYSTEM` 和 `Administrators`。
- 图形界面「策略与设置」中的 Token 输入框不会回显已保存的明文，导出诊断信息与运行日志也会自动过滤敏感凭据。
