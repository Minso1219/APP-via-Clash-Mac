# 新 Mac 配置任务指引

这是通用 macOS Clash 代理启动器源码。执行任何操作前，请先阅读 `README.md`，再执行诊断与安装。

1. 检查 macOS、Python 3、Git 与 Clash 运行状态，执行 `zsh scripts/doctor`。不要上传或提交本机系统配置、订阅或凭据。
2. 根据系统代理状态、Clash 界面和监听信息核实实际的 HTTP/SOCKS 端口，不要默认假定为 `7897`。存在多个应用候选时，与用户核实实际使用的应用并通过 `--app` 指定。
3. 使用实际端口运行 `zsh scripts/doctor --app "..." --http-port ... --socks-port ...` 测试代理传输链路（必要时加 `--test-host` 测试目标应用实际域名）；`401`/`403`/`404` 仅说明传输层收到 HTTP 响应，不是业务功能通过的证据。
4. 使用 `zsh scripts/install --app "实际路径" --http-port 数字 --socks-port 数字` 安装启动器。启动器固定生成在 `/Applications/<AppName> via Clash.app`；重复安装会自动备份已有应用和 `config.plist`；若 `/Applications` 不可写直接报错，不自动提权或回退目录。安装时自动从目标官方应用提取 `.icns` 图标（缺少可用图标时中止并保留原安装）。不要修改官方应用本体、系统代理、TUN 或节点。
5. 默认按目标应用是否包含 Electron/Chromium 框架自动决定是否附加 `--proxy-server` 与 `--proxy-bypass-list` 参数（也可按需传 `--proxy-flags on|off`）。
6. 执行 `zsh scripts/verify`，核实 `/Applications` 中的启动器、图标资源及目标进程运行参数；未完成真实网络验收前不要将待验证项目标为成功。
7. 不要自动强制退出正在运行的目标应用。完成安装后提示用户保存当前任务、正常退出原应用，再从新生成的 `<AppName> via Clash.app` 启动并继续验收。
8. 引导用户验证实际请求、多轮交互/长连接及重启表现，并在 Clash 连接日志中核实流量走向。
9. 向用户完整汇报安装路径、配置路径、备份路径和回滚方法。严禁提交本机生成文件、图标、`.app` 包、Clash 配置、订阅或凭据。

维护源码时执行 `python3 -m unittest discover -s tests -v` 与 `zsh -n src/launcher.zsh`，并保持 `scripts/*` 与 `src/launcher.zsh` 具有可执行权限。
