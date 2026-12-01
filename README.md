# APP-via-Clash-Mac

适用于 macOS 的通用 Clash 代理应用启动器生成工具。无须开启全局 TUN 或修改官方 `.app` 本体，即可为任意指定 macOS 桌面应用（如 Antigravity、Codex、ChatGPT、Cursor 等）在 `/Applications` 中生成独立的 `<AppName> via Clash.app` 启动器。

启动器在拉起目标应用时自动导出大小写双套代理环境变量（`HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY` 与 `http_proxy`/`https_proxy`/`all_proxy`/`no_proxy`），并在检测到 Electron/Chromium 框架（或显式开启）时附加 `--proxy-server` 与 `--proxy-bypass-list` 参数，同时兼顾主进程与子进程网络流量。

## 获取源码

需要 macOS、Python 3、Git，以及已安装的 Clash（或 Mihomo / Clash Verge 等兼容客户端）和目标桌面应用。

```sh
git clone https://github.com/Minso1219/APP-via-Clash-Mac.git
cd APP-via-Clash-Mac
```

## 交给 AI Agent 在新 Mac 上自动配置的提示词

```text
请使用公开仓库 Minso1219/APP-via-Clash-Mac 为本机桌面应用配置 Clash 代理启动器。
先克隆（或安全更新）到本地独立目录，阅读 AGENTS.md 和 README.md。
执行 doctor 扫描本机应用与 Clash HTTP/SOCKS 端口，使用实际端口（必要时通过 --test-host 指定目标应用域名）测试代理链路。
确认目标应用路径后运行 install 生成启动器，并执行 verify。
不要照搬其他机器的端口和应用路径，不要强制退出正在运行的任务。
完成后给我切换启动器的操作步骤，待我重新打开后继续验收实际网络功能。
本机配置、订阅和凭据不得上传或提交。
```

## 检查、安装与验证

入口均通过 macOS `zsh` 调用，仅使用 Python 标准库，无需安装第三方依赖。先查看候选应用、系统代理与命令帮助：

```sh
zsh scripts/doctor
zsh scripts/install --help
```

按本机诊断出的实际应用路径与 Clash 端口运行（以下 `7897` 仅为示例，请按实测端口替换；HTTP 与 SOCKS 分离时分别指定）：

```sh
zsh scripts/doctor --app '/Applications/Antigravity.app' --http-port 7897 --socks-port 7897
zsh scripts/install --app '/Applications/Antigravity.app' --http-port 7897 --socks-port 7897
zsh scripts/verify --app '/Applications/Antigravity.app'
```

同一台 Mac 可为多个不同应用分别安装启动器（各自独立存放配置与备份，互不冲突）：

```sh
zsh scripts/install --app '/Applications/Codex.app' --http-port 7897 --socks-port 7897
zsh scripts/verify
```

### 参数说明

- `--app`：目标 `.app` 完整路径或名称（如 `Codex`、`/Applications/Antigravity.app`）。未指定时若仅有一个已配置应用则复用其路径，否则需明确指定。
- `--http-port` / `--socks-port`：显式指定 Clash HTTP 与 SOCKS5 监听端口（初次安装必填，不默认 `7897`；重复安装时可复用已有配置）。
- `--proxy-flags {auto,on,off}`：控制是否向目标应用附加 `--proxy-server` 与 `--proxy-bypass-list` 参数。默认 `auto`（检测到 Electron/Chromium 框架自动开启，原生应用关闭）。
- `--test-host`：自定义安装前后的代理连通性探测域名（可多次传入）；默认探测 `cp.cloudflare.com` 与 `www.google.com`。收到 `401`/`403`/`404` 等状态码仅代表传输层收到响应，不代表应用登录或业务对话成功。

## 工作机制与文件位置

- **启动器安装位置**：`/Applications/<AppName> via Clash.app`。安装和验证均固定使用 `/Applications`；目录不可写时直接报错，不自动切换用户目录或提权。
- **图标提取**：优先读取目标官方应用 `Info.plist` 中 `CFBundleIconFile` 声明的 `.icns` 文件（支持省略扩展名），依次回退到 `icon.icns`、`app.icns`、`AppIcon.icns`。图标仅从本机复制，不随源码提交；缺少可用图标时终止安装并保留原安装。
- **配置与备份目录**：`~/Library/Application Support/APP via Clash/<BundleID>/config.plist`（权限 `600`），仅保存目标路径、Bundle ID、端口与参数开关；重复安装时旧启动器与配置会备份到同目录下的 `backups/<时间戳及随机后缀>/`。
- **安全边界**：启动器通过 `/usr/libexec/PlistBuddy` 读取配置，不使用 `source` 执行任何配置文件。启动前会检查 Clash 端口连通性与目标进程是否已在运行，不自动启动 Clash，也不强制终止正在运行的程序，更不会修改官方应用本体或系统代理设置。
- **Gatekeeper 提示**：生成的本地 `.app` 没有 Developer ID 签名或公证，首次运行如被 macOS 拦截，请在核对源码后通过「系统设置 -> 隐私与安全性」允许打开，不要关闭 SIP 或系统安全保护。

## 验收和回滚

先保存当前工作并正常退出目标应用，再从 `/Applications/<AppName> via Clash.app` 打开；确认工作正常后可将其固定到 Dock。随后测试实际网络请求、长连接与退出重启，并在 Clash 连接日志中核实流量走向。

- **停用**：正常退出后，直接打开官方原版 `/Applications/<AppName>.app` 即可。
- **恢复**：退出目标应用，根据安装输出中的具体备份路径，将备份目录中的 `<AppName> via Clash.app` 恢复到 `/Applications`，将 `config.plist` 恢复到对应配置目录。
- **更新**：确认源码目录无未提交改动后执行 `git pull --ff-only`，然后对目标应用重新执行 `zsh scripts/install --app ...`（已有端口与配置可自动复用）。

## 开发验证

```sh
python3 -m unittest discover -s tests -v
zsh -n src/launcher.zsh
```

项目不包含节点、私钥、订阅、图标和机器专属配置，测试全程使用临时目录，不会修改本机正在使用的启动器与配置。
