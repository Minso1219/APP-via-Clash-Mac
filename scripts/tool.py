#!/usr/bin/env python3
"""Generic macOS Clash app launcher installer; Python standard library only."""
import argparse
import datetime
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
INSTALL_DIR = Path('/Applications')
SUPPORT_ROOT = Path.home() / 'Library/Application Support/APP via Clash'
LAUNCHER_BUNDLE_ID_PREFIX = 'local.app-via-clash.'
IGNORED_BUNDLE_PREFIXES = (
    LAUNCHER_BUNDLE_ID_PREFIX,
    'local.antigravity.clash-launcher',
    'local.codex.clash-launcher',
)
DEFAULT_TEST_HOSTS = ('cp.cloudflare.com', 'www.google.com')
ELECTRON_FRAMEWORKS = (
    'Electron Framework.framework',
    'Chromium Embedded Framework.framework',
    'nwjs Framework.framework',
)


def run(args):
    return subprocess.run(args, text=True, errors='replace', capture_output=True, timeout=40)


def is_electron(app_path):
    frameworks = app_path / 'Contents/Frameworks'
    if frameworks.is_dir():
        for fw in ELECTRON_FRAMEWORKS:
            if (frameworks / fw).exists():
                return True
    resources = app_path / 'Contents/Resources'
    return (resources / 'app.asar').exists() or (resources / 'app').is_dir()


def app_info(path):
    path = Path(path).expanduser().resolve()
    with (path / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    bundle_id = info.get('CFBundleIdentifier', '')
    if not isinstance(bundle_id, str) or not bundle_id.strip():
        raise ValueError('目标应用缺少有效的 CFBundleIdentifier')
    if any(bundle_id.startswith(prefix) for prefix in IGNORED_BUNDLE_PREFIXES):
        raise ValueError(f'不能将已生成的 Clash 启动器作为目标应用：{bundle_id}')
    executable = info.get('CFBundleExecutable', '')
    if not isinstance(executable, str) or not executable or Path(executable).name != executable:
        raise ValueError('无效的 CFBundleExecutable')
    target = path / 'Contents/MacOS' / executable
    if not target.is_file() or not os.access(target, os.X_OK):
        raise ValueError('目标应用可执行文件不存在或无执行权限')
    name = path.stem or info.get('CFBundleDisplayName') or info.get('CFBundleName') or bundle_id
    if not isinstance(name, str) or not name.strip():
        name = bundle_id
    return {
        'path': str(path),
        'executable': str(target),
        'bundle_id': bundle_id.strip(),
        'name': name.strip(),
        'electron': is_electron(path),
    }


def resolve_app(value):
    candidate = Path(value).expanduser()
    if candidate.exists():
        return app_info(candidate)
    if '/' not in value:
        names = [value] if value.endswith('.app') else [f'{value}.app', value]
        for folder in (INSTALL_DIR, Path.home() / 'Applications'):
            for name in names:
                target = folder / name
                if target.exists():
                    return app_info(target)
    return app_info(candidate)


def candidates():
    found = []
    seen_paths = set()
    for folder in (INSTALL_DIR, Path.home() / 'Applications'):
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if entry.suffix != '.app' or not entry.is_dir():
                continue
            try:
                meta = app_info(entry)
            except (OSError, ValueError, plistlib.InvalidFileException):
                continue
            if meta['path'] not in seen_paths:
                seen_paths.add(meta['path'])
                found.append(meta)
    return found


def config_key_for(bundle_id):
    slug = re.sub(r'[^A-Za-z0-9._-]+', '-', bundle_id).strip('.-')
    if not slug:
        raise ValueError('无法从 CFBundleIdentifier 生成有效的配置键')
    return slug


def launcher_name_for(app_name):
    safe = re.sub(r'[/\\:]+', '-', app_name).strip()
    if not safe:
        raise ValueError('无法生成有效的启动器名称')
    return f'{safe} via Clash.app'


def port(value):
    value = int(value)
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError('端口必须为 1–65535')
    return value


def listening(value):
    try:
        with socket.create_connection(('127.0.0.1', value), timeout=2):
            return True
    except OSError:
        return False


def normalize_hosts(hosts):
    if not hosts:
        return list(DEFAULT_TEST_HOSTS)
    cleaned = []
    for host in hosts:
        item = host.strip()
        item = re.sub(r'^https?://', '', item).split('/')[0]
        if not item or not re.fullmatch(r'[A-Za-z0-9.-]+(?::\d+)?', item):
            raise ValueError(f'无效的探测域名：{host}')
        if item not in cleaned:
            cleaned.append(item)
    return cleaned


def proxy_test(value, socks=False, hosts=None):
    scheme = 'socks5h' if socks else 'http'
    result = []
    for host in normalize_hosts(hosts):
        proc = run(['/usr/bin/curl', '--silent', '--output', '/dev/null',
                    '--write-out', '%{http_code}', '--connect-timeout', '8',
                    '--max-time', '15', '--noproxy', '', '--proxy',
                    f'{scheme}://127.0.0.1:{value}', f'https://{host}/'])
        code = proc.stdout.strip()
        reached = proc.returncode == 0 and re.fullmatch(r'[1-5][0-9]{2}', code) is not None
        result.append({'host': host, 'http_status': code, 'transport_ok': reached})
    return result


def system_ports():
    proc = run(['/usr/sbin/scutil', '--proxy'])
    values = {}
    for key in ('HTTP', 'HTTPS', 'SOCKS'):
        match = re.search(rf'\b{key}Port\s*:\s*(\d+)', proc.stdout)
        host = re.search(rf'\b{key}Proxy\s*:\s*(\S+)', proc.stdout)
        enabled = re.search(rf'\b{key}Enable\s*:\s*1\b', proc.stdout)
        if match and host and enabled and host[1] in ('127.0.0.1', 'localhost', '::1'):
            values[key] = int(match[1])
    return values


def list_configs():
    configs = []
    if not SUPPORT_ROOT.is_dir():
        return configs
    for entry in sorted(SUPPORT_ROOT.iterdir(), key=lambda p: p.name.lower()):
        config_file = entry / 'config.plist'
        if not entry.is_dir() or not config_file.is_file():
            continue
        try:
            with config_file.open('rb') as stream:
                data = plistlib.load(stream)
            if isinstance(data, dict) and data.get('AppPath'):
                configs.append((config_file, data))
        except (OSError, plistlib.InvalidFileException):
            pass
    return configs


def select_install_config(args):
    if args.app:
        meta = resolve_app(args.app)
    else:
        existing_list = list_configs()
        if len(existing_list) == 1:
            meta = resolve_app(existing_list[0][1]['AppPath'])
        else:
            raise ValueError('请通过 --app 指定目标应用路径或名称（如 --app "/Applications/Codex.app"）')
    config_file = SUPPORT_ROOT / config_key_for(meta['bundle_id']) / 'config.plist'
    existing = {}
    if config_file.exists():
        with config_file.open('rb') as stream:
            existing = plistlib.load(stream)
    http = args.http_port or existing.get('HTTPPort')
    socks = args.socks_port or existing.get('SOCKSPort')
    if not http or not socks:
        raise ValueError('请显式提供 --http-port 和 --socks-port；不会默认采用 7897')
    mode = args.proxy_flags or existing.get('ProxyFlagsMode', 'auto')
    if mode == 'on':
        use_electron_flags = True
    elif mode == 'off':
        use_electron_flags = False
    else:
        mode = 'auto'
        use_electron_flags = meta['electron']
    launcher_path = str(INSTALL_DIR / launcher_name_for(meta['name']))
    return {
        'AppPath': meta['path'],
        'BundleID': meta['bundle_id'],
        'AppName': meta['name'],
        'LauncherPath': launcher_path,
        'HTTPPort': port(http),
        'SOCKSPort': port(socks),
        'UseElectronFlags': use_electron_flags,
        'ProxyFlagsMode': mode,
    }


def select_verify_configs(args):
    if args.app:
        meta = resolve_app(args.app)
        config_file = SUPPORT_ROOT / config_key_for(meta['bundle_id']) / 'config.plist'
        if not config_file.is_file():
            raise ValueError(f'未找到 {meta["name"]} 的配置文件：{config_file}')
        with config_file.open('rb') as stream:
            config = plistlib.load(stream)
        if args.http_port:
            config['HTTPPort'] = port(args.http_port)
        if args.socks_port:
            config['SOCKSPort'] = port(args.socks_port)
        return [config]
    existing = list_configs()
    if not existing:
        raise ValueError('未找到任何已安装的启动器配置；请先运行 scripts/install')
    results = []
    for _, config in existing:
        if args.http_port:
            config['HTTPPort'] = port(args.http_port)
        if args.socks_port:
            config['SOCKSPort'] = port(args.socks_port)
        results.append(config)
    return results


def check(config, hosts=None):
    report = {}
    for key, socks in (('HTTPPort', False), ('SOCKSPort', True)):
        value = config[key]
        if not listening(value):
            raise ValueError(f'本地端口 {value} 未监听，请检查 Clash')
        result = proxy_test(value, socks, hosts=hosts)
        report[key] = result
        if not all(item['transport_ok'] for item in result):
            print(json.dumps(report, ensure_ascii=False, indent=2))
            raise ValueError(f'{key}={value} 的代理传输测试失败')
    return report


def app_icon(path):
    resources = Path(path) / 'Contents/Resources'
    with (Path(path) / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    declared = info.get('CFBundleIconFile', '')
    choices = []
    if isinstance(declared, str) and declared and Path(declared).name == declared:
        if not declared.endswith('.icns'):
            declared += '.icns'
        choices.append(resources / declared)
    for fallback in ('icon.icns', 'app.icns', 'AppIcon.icns'):
        candidate = resources / fallback
        if candidate not in choices:
            choices.append(candidate)
    for candidate in choices:
        if candidate.is_file():
            return candidate
    raise ValueError('目标应用缺少可用的 .icns 图标；原安装保持不变')


def verify_launcher(config):
    launcher_path = Path(config.get('LauncherPath') or (INSTALL_DIR / launcher_name_for(config['AppName'])))
    if not (launcher_path / 'Contents/MacOS/launcher').is_file():
        raise ValueError('未找到已安装的启动器：' + str(launcher_path))
    with (launcher_path / 'Contents/Info.plist').open('rb') as stream:
        info = plistlib.load(stream)
    icon = info.get('CFBundleIconFile', '')
    if not isinstance(icon, str) or not icon or Path(icon).name != icon:
        raise ValueError('启动器图标声明无效')
    if not (launcher_path / 'Contents/Resources' / icon).is_file():
        raise ValueError('启动器图标资源缺失')
    expected_key = config_key_for(config['BundleID'])
    if info.get('AppViaClashConfigKey') != expected_key:
        raise ValueError('启动器配置键声明无效或与目标应用不匹配')
    return launcher_path


def ensure_backups(support_dir):
    path = support_dir / 'backups'
    path.mkdir(exist_ok=True)
    return path


def install(config):
    meta = app_info(config['AppPath'])
    launcher_app_name = launcher_name_for(meta['name'])
    destination = INSTALL_DIR / launcher_app_name
    config_key = config_key_for(meta['bundle_id'])
    support_dir = SUPPORT_ROOT / config_key
    icon = app_icon(config['AppPath'])
    if not os.access(destination.parent, os.W_OK):
        raise ValueError(f'无法写入 {destination.parent}；请使用有该目录写入权限的账户，不会自动切换目录或提权')
    SUPPORT_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    SUPPORT_ROOT.chmod(0o700)
    support_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    support_dir.chmod(0o700)
    config_file = support_dir / 'config.plist'
    backup = None
    if destination.exists() or config_file.exists():
        backup = Path(tempfile.mkdtemp(prefix=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-'),
                                     dir=str(ensure_backups(support_dir))))
        if destination.exists():
            shutil.copytree(destination, backup / launcher_app_name, symlinks=True)
        if config_file.exists():
            shutil.copy2(config_file, backup / 'config.plist')
    # Build and lint before replacing the installed launcher.
    with tempfile.TemporaryDirectory(prefix='app-clash-build-') as temporary:
        app = Path(temporary) / launcher_app_name
        macos = app / 'Contents/MacOS'
        macos.mkdir(parents=True)
        shutil.copy2(ROOT / 'src/launcher.zsh', macos / 'launcher')
        (macos / 'launcher').chmod(0o755)
        resources = app / 'Contents/Resources'
        resources.mkdir()
        shutil.copy2(icon, resources / 'AppIcon.icns')
        bundle_name = launcher_app_name[:-4] if launcher_app_name.endswith('.app') else launcher_app_name
        with (app / 'Contents/Info.plist').open('wb') as stream:
            plistlib.dump({
                'CFBundleName': bundle_name,
                'CFBundleIdentifier': f'{LAUNCHER_BUNDLE_ID_PREFIX}{config_key}',
                'CFBundleExecutable': 'launcher',
                'CFBundlePackageType': 'APPL',
                'CFBundleIconFile': 'AppIcon.icns',
                'CFBundleShortVersionString': '1.0.0',
                'AppViaClashConfigKey': config_key,
            }, stream)
        proc = run(['/bin/zsh', '-n', str(macos / 'launcher')])
        if proc.returncode:
            raise ValueError('启动脚本语法检查失败')
        # Existing files are backed up above; only the exact app target is replaced.
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(app, destination)
    persisted = dict(config, LauncherPath=str(destination))
    with config_file.open('wb') as stream:
        plistlib.dump(persisted, stream)
    config_file.chmod(0o600)
    destination.touch()
    return {
        'installed': str(destination),
        'config': str(config_file),
        'backup': str(backup) if backup else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['doctor', 'install', 'verify'])
    parser.add_argument('--app', help='目标 .app 路径或应用名称（例如 "/Applications/Codex.app" 或 Codex）')
    parser.add_argument('--http-port', type=port, help='Clash HTTP 代理端口')
    parser.add_argument('--socks-port', type=port, help='Clash SOCKS5 代理端口')
    parser.add_argument('--proxy-flags', choices=['auto', 'on', 'off'],
                        help='是否附加 --proxy-server 等 Electron/Chromium 参数（默认 auto 自动检测）')
    parser.add_argument('--test-host', action='append', dest='test_hosts',
                        help='自定义代理连通性探测域名（可多次指定）')
    args = parser.parse_args()
    if sys.platform != 'darwin':
        parser.error('此工具仅支持 macOS')
    if args.command == 'doctor':
        print('已发现的 macOS 应用候选：', json.dumps(candidates(), ensure_ascii=False, indent=2))
        print('已配置的启动器：', json.dumps([cfg for _, cfg in list_configs()], ensure_ascii=False, indent=2))
        print('已启用的本地系统代理端口候选：', system_ports())
        proc = run(['/usr/sbin/lsof', '-nP', '-iTCP', '-sTCP:LISTEN'])
        print('Clash/Mihomo 监听候选（权限不足时可能为空）：')
        print('\n'.join(line for line in proc.stdout.splitlines()
                        if re.search('clash|mihomo|verge', line, re.I)))
        if args.app:
            print('指定目标应用详情：', json.dumps(resolve_app(args.app), ensure_ascii=False, indent=2))
        for value, socks in ((args.http_port, False), (args.socks_port, True)):
            if value:
                print(json.dumps({'port': value, 'socks': socks,
                                  'results': proxy_test(value, socks, hosts=args.test_hosts)},
                                 ensure_ascii=False))
        return
    if args.command == 'install':
        config = select_install_config(args)
        report = {'settings': config, 'transport': check(config, hosts=args.test_hosts)}
        report.update(install(config))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print('HTTP 状态码仅表示传输层获得响应；请从新启动器启动应用后进行实际功能验收。')
        return
    configs = select_verify_configs(args)
    proc = run(['/bin/ps', '-axo', 'args='])
    ps_lines = proc.stdout.splitlines()
    reports = []
    for config in configs:
        transport = check(config, hosts=args.test_hosts)
        launcher_path = verify_launcher(config)
        meta = app_info(config['AppPath'])
        target = meta['executable']
        running = any(target in line for line in ps_lines)
        item = {
            'settings': config,
            'launcher': str(launcher_path),
            'transport': transport,
            'target_running': running,
        }
        if config.get('UseElectronFlags', True):
            expected = f'--proxy-server=http://127.0.0.1:{config["HTTPPort"]}'
            item['running_with_proxy_argument'] = any(
                target in line and expected in line for line in ps_lines)
        else:
            item['running_with_proxy_argument'] = None
        item['acceptance'] = '待用户验证实际网络请求、长连接与重启；HTTP 状态不代表应用层通过'
        reports.append(item)
    output = reports[0] if len(reports) == 1 else {'verified': reports}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    print('401/403/404 等状态仅表示收到 HTTP 响应；请检查访问限制并进行真实功能验收。')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.TimeoutExpired, plistlib.InvalidFileException) as error:
        print(f'错误：{error}', file=sys.stderr)
        sys.exit(1)
