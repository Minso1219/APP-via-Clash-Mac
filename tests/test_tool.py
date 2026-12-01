import importlib.util
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('tool', Path(__file__).resolve().parents[1] / 'scripts/tool.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='app via clash test ')
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.apps_dir = self.home / 'Applications'
        self.apps_dir.mkdir()
        self.support_root = self.home / 'Library/Application Support/APP via Clash'

        self.app = self._make_fake_app(
            name='Fake Electron App',
            bundle_id='com.example.electron',
            executable='FakeElectron',
            electron=True,
            icon_name='icon.icns',
            icon_bytes=b'electron icon fixture',
        )
        self.native_app = self._make_fake_app(
            name='Fake Native App',
            bundle_id='com.example.native',
            executable='FakeNative',
            electron=False,
            icon_name='AppIcon.icns',
            icon_bytes=b'native icon fixture',
        )

        install_patch = patch.object(tool, 'INSTALL_DIR', self.apps_dir)
        support_patch = patch.object(tool, 'SUPPORT_ROOT', self.support_root)
        install_patch.start()
        support_patch.start()
        self.addCleanup(install_patch.stop)
        self.addCleanup(support_patch.stop)

        self.config = {
            'AppPath': str(self.app),
            'BundleID': 'com.example.electron',
            'AppName': 'Fake Electron App',
            'HTTPPort': 12345,
            'SOCKSPort': 23456,
            'UseElectronFlags': True,
            'ProxyFlagsMode': 'auto',
        }

    def _make_fake_app(self, name, bundle_id, executable, electron, icon_name, icon_bytes):
        app = self.home / 'Targets' / f'{name}.app'
        macos = app / 'Contents/MacOS'
        macos.mkdir(parents=True)
        target = macos / executable
        target.write_text(
            '#!/bin/zsh\n'
            'print -r -- "$HTTP_PROXY|$HTTPS_PROXY|$ALL_PROXY|$NO_PROXY|$http_proxy|$https_proxy|$all_proxy|$no_proxy"\n'
            'printf "%s\\n" "$@"\n'
        )
        target.chmod(0o755)
        with (app / 'Contents/Info.plist').open('wb') as stream:
            plistlib.dump({
                'CFBundleIdentifier': bundle_id,
                'CFBundleExecutable': executable,
                'CFBundleName': name,
                'CFBundleIconFile': icon_name,
            }, stream)
        resources = app / 'Contents/Resources'
        resources.mkdir()
        (resources / icon_name).write_bytes(icon_bytes)
        if electron:
            (app / 'Contents/Frameworks/Electron Framework.framework').mkdir(parents=True)
        return app

    def test_app_info_and_electron_detection(self):
        electron_meta = tool.app_info(self.app)
        self.assertTrue(electron_meta['electron'])
        self.assertEqual(electron_meta['bundle_id'], 'com.example.electron')
        native_meta = tool.app_info(self.native_app)
        self.assertFalse(native_meta['electron'])
        with self.assertRaises(OSError):
            tool.app_info(self.home / 'missing.app')

    def test_ports_and_failure(self):
        for value in (0, 65536):
            with self.assertRaises(Exception):
                tool.port(value)
        with patch.object(tool, 'listening', return_value=False):
            with self.assertRaisesRegex(ValueError, '未监听'):
                tool.check(self.config)

    def test_separate_protocols_and_custom_hosts(self):
        with patch.object(tool, 'listening', return_value=True), \
                patch.object(tool, 'proxy_test', return_value=[{'transport_ok': True}]) as probe:
            tool.check(self.config, hosts=['https://api.example.com/v1', 'example.org'])
        self.assertEqual(probe.call_args_list[0].args, (12345, False))
        self.assertEqual(probe.call_args_list[1].args, (23456, True))
        self.assertEqual(probe.call_args_list[0].kwargs['hosts'], ['https://api.example.com/v1', 'example.org'])
        self.assertEqual(tool.normalize_hosts(['https://api.example.com/v1', 'example.org']),
                         ['api.example.com', 'example.org'])

    def test_multi_app_install_backup_and_launch(self):
        first = tool.install(self.config)
        self.assertIsNone(first['backup'])
        second = tool.install(self.config)
        self.assertTrue((Path(second['backup']) / 'config.plist').exists())
        self.assertTrue((Path(second['backup']) / 'Fake Electron App via Clash.app/Contents/Resources/AppIcon.icns').is_file())

        native_cfg = {
            'AppPath': str(self.native_app),
            'BundleID': 'com.example.native',
            'AppName': 'Fake Native App',
            'HTTPPort': 12345,
            'SOCKSPort': 23456,
            'UseElectronFlags': False,
            'ProxyFlagsMode': 'auto',
        }
        native_installed = tool.install(native_cfg)
        self.assertEqual(len(tool.list_configs()), 2)

        electron_launcher = Path(first['installed'])
        native_launcher = Path(native_installed['installed'])
        tool.verify_launcher(dict(self.config, LauncherPath=str(electron_launcher)))
        tool.verify_launcher(dict(native_cfg, LauncherPath=str(native_launcher)))
        self.assertEqual((electron_launcher / 'Contents/Resources/AppIcon.icns').read_bytes(), b'electron icon fixture')
        self.assertEqual((native_launcher / 'Contents/Resources/AppIcon.icns').read_bytes(), b'native icon fixture')

        with socket.socket() as a, socket.socket() as b:
            a.bind(('127.0.0.1', 0)); a.listen()
            b.bind(('127.0.0.1', 0)); b.listen()
            hp, sp = a.getsockname()[1], b.getsockname()[1]

            # Update Electron app config and launch
            e_cfg_file = Path(first['config'])
            e_settings = plistlib.loads(e_cfg_file.read_bytes())
            e_settings.update({'HTTPPort': hp, 'SOCKSPort': sp})
            e_cfg_file.write_bytes(plistlib.dumps(e_settings))
            proc_e = subprocess.run(
                ['/bin/zsh', str(electron_launcher / 'Contents/MacOS/launcher'), 'argument with spaces'],
                env=dict(os.environ, HOME=str(self.home)), text=True, capture_output=True, timeout=10
            )
            self.assertEqual(proc_e.returncode, 0, proc_e.stderr)
            expected_env = (
                f'http://127.0.0.1:{hp}|http://127.0.0.1:{hp}|socks5://127.0.0.1:{sp}|localhost,127.0.0.1,::1|'
                f'http://127.0.0.1:{hp}|http://127.0.0.1:{hp}|socks5://127.0.0.1:{sp}|localhost,127.0.0.1,::1'
            )
            self.assertIn(expected_env, proc_e.stdout)
            self.assertIn(f'--proxy-server=http://127.0.0.1:{hp}', proc_e.stdout)
            self.assertIn('--proxy-bypass-list=localhost,127.0.0.1,::1,*.local,<local>', proc_e.stdout)
            self.assertIn('argument with spaces', proc_e.stdout)

            # Update Native app config and launch (no Electron flags)
            n_cfg_file = Path(native_installed['config'])
            n_settings = plistlib.loads(n_cfg_file.read_bytes())
            n_settings.update({'HTTPPort': hp, 'SOCKSPort': sp})
            n_cfg_file.write_bytes(plistlib.dumps(n_settings))
            proc_n = subprocess.run(
                ['/bin/zsh', str(native_launcher / 'Contents/MacOS/launcher'), 'native arg'],
                env=dict(os.environ, HOME=str(self.home)), text=True, capture_output=True, timeout=10
            )
            self.assertEqual(proc_n.returncode, 0, proc_n.stderr)
            self.assertIn(expected_env, proc_n.stdout)
            self.assertNotIn('--proxy-server=', proc_n.stdout)
            self.assertIn('native arg', proc_n.stdout)

    def test_icon_fallback_order(self):
        resources = self.app / 'Contents/Resources'
        plist = self.app / 'Contents/Info.plist'
        info = plistlib.loads(plist.read_bytes())
        info['CFBundleIconFile'] = 'declared_custom'
        plist.write_bytes(plistlib.dumps(info))
        (resources / 'declared_custom.icns').write_bytes(b'declared icon')
        self.assertEqual(tool.app_icon(self.app).name, 'declared_custom.icns')
        (resources / 'declared_custom.icns').unlink()
        self.assertEqual(tool.app_icon(self.app).name, 'icon.icns')
        (resources / 'icon.icns').unlink()
        (resources / 'app.icns').write_bytes(b'app fallback')
        self.assertEqual(tool.app_icon(self.app).read_bytes(), b'app fallback')

    def test_missing_icon_preserves_install(self):
        res = tool.install(self.config)
        installed = Path(res['installed'])
        cfg_file = Path(res['config'])
        original_plist = (installed / 'Contents/Info.plist').read_bytes()
        original_cfg = cfg_file.read_bytes()
        (self.app / 'Contents/Resources/icon.icns').unlink()
        with self.assertRaisesRegex(ValueError, '缺少可用的'):
            tool.install(self.config)
        self.assertEqual((installed / 'Contents/Info.plist').read_bytes(), original_plist)
        self.assertEqual(cfg_file.read_bytes(), original_cfg)

    def test_cannot_wrap_generated_launcher(self):
        res = tool.install(self.config)
        with self.assertRaisesRegex(ValueError, '不能将已生成的 Clash 启动器'):
            tool.app_info(res['installed'])

    def test_verify_missing_icon(self):
        res = tool.install(self.config)
        installed = Path(res['installed'])
        (installed / 'Contents/Resources/AppIcon.icns').unlink()
        with self.assertRaisesRegex(ValueError, '图标资源缺失'):
            tool.verify_launcher(dict(self.config, LauncherPath=str(installed)))

    def test_unwritable_install_directory(self):
        with patch.object(tool.os, 'access', side_effect=lambda path, mode: False if mode == os.W_OK else True):
            with self.assertRaisesRegex(ValueError, '无法写入'):
                tool.install(self.config)
        self.assertFalse((self.apps_dir / 'Fake Electron App via Clash.app').exists())

    def test_select_install_and_verify_configs(self):
        parser_args = type('Args', (), {
            'app': str(self.app),
            'http_port': 7890,
            'socks_port': 7891,
            'proxy_flags': 'off',
        })()
        cfg = tool.select_install_config(parser_args)
        self.assertFalse(cfg['UseElectronFlags'])
        self.assertEqual(cfg['ProxyFlagsMode'], 'off')
        tool.install(cfg)

        verify_args = type('Args', (), {'app': None, 'http_port': None, 'socks_port': None})()
        loaded = tool.select_verify_configs(verify_args)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]['BundleID'], 'com.example.electron')
        self.assertFalse(loaded[0]['UseElectronFlags'])


if __name__ == '__main__':
    unittest.main()
