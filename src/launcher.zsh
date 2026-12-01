#!/bin/zsh
set -eu

self_plist="${0:A:h:h}/Info.plist"
launcher_name="APP via Clash"
if [[ -f "$self_plist" ]]; then
  parsed_name=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' "$self_plist" 2>/dev/null || true)
  [[ -n "$parsed_name" ]] && launcher_name="$parsed_name"
fi

fail() {
  print -u2 -- "$1"
  /usr/bin/osascript - "$launcher_name" "$1" <<'APPLESCRIPT'
on run argv
  display alert (item 1 of argv) message (item 2 of argv)
end run
APPLESCRIPT
  exit 1
}

[[ -f "$self_plist" ]] || fail '启动器 Info.plist 缺失，请重新运行 scripts/install。'
config_key=$(/usr/libexec/PlistBuddy -c 'Print :AppViaClashConfigKey' "$self_plist" 2>/dev/null) || fail '启动器缺少配置键，请重新运行 scripts/install。'
[[ -n "$config_key" && "$config_key" != */* && "$config_key" != .* ]] || fail '启动器配置键无效。'

config="$HOME/Library/Application Support/APP via Clash/$config_key/config.plist"
[[ -f "$config" ]] || fail '缺少配置，请在源码仓库运行 scripts/install。'

read_value() { /usr/libexec/PlistBuddy -c "Print :$1" "$config"; }
app=$(read_value AppPath) || fail '无法读取应用路径。'
expected_id=$(read_value BundleID) || fail '无法读取目标应用 Bundle ID。'
http=$(read_value HTTPPort) || fail '无法读取 HTTP 端口。'
socks=$(read_value SOCKSPort) || fail '无法读取 SOCKS 端口。'
electron_flags=$(read_value UseElectronFlags 2>/dev/null || echo 'true')

for value in "$http" "$socks"; do
  [[ "$value" == <1-65535> ]] || fail '代理端口无效。'
  /usr/bin/nc -z -w 2 127.0.0.1 "$value" 2>/dev/null || fail "代理端口 $value 未响应，请启动 Clash。"
done

plist="$app/Contents/Info.plist"
id=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$plist" 2>/dev/null) || fail '目标应用不存在。'
[[ "$id" == "$expected_id" ]] || fail "目标应用 Bundle ID 不匹配（期望 $expected_id，实际 $id），请重新配置。"

name=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$plist")
[[ -n "$name" && "$name" != */* ]] || fail '无效的应用可执行文件名。'
target="$app/Contents/MacOS/$name"
[[ -x "$target" ]] || fail '目标应用可执行文件不存在或无执行权限。'

if /bin/ps -axo comm= | /usr/bin/grep -Fxq "$target"; then
  fail '目标应用已经在运行，请先保存任务并正常退出，再使用此启动器。'
fi

export HTTP_PROXY="http://127.0.0.1:$http"
export HTTPS_PROXY="$HTTP_PROXY"
export ALL_PROXY="socks5://127.0.0.1:$socks"
export NO_PROXY='localhost,127.0.0.1,::1'
export http_proxy="$HTTP_PROXY"
export https_proxy="$HTTPS_PROXY"
export all_proxy="$ALL_PROXY"
export no_proxy="$NO_PROXY"

if [[ "$electron_flags" == 'true' || "$electron_flags" == '1' ]]; then
  exec "$target" --proxy-server="$HTTP_PROXY" --proxy-bypass-list='localhost,127.0.0.1,::1,*.local,<local>' "$@"
else
  exec "$target" "$@"
fi
