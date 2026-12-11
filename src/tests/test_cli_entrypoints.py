"""
 @file
 @brief Executable dispatch, AppImage launch contracts, and Windows console streams.

 @section LICENSE

 Copyright (c) 2008-2026 OpenShot Studios, LLC
 (http://www.openshotstudios.com). This file is part of
 OpenShot Video Editor (http://www.openshot.org), an open-source project
 dedicated to delivering high quality video editing and animation solutions
 to the world.

 OpenShot Video Editor is free software: you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation, either version 3 of the License, or
 (at your option) any later version.

 OpenShot Video Editor is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.

 You should have received a copy of the GNU General Public License
 along with OpenShot Library.  If not, see <http://www.gnu.org/licenses/>.
 """
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess  # nosec B404 - Launch controlled local processes without a shell.
import sys
import tempfile
import unittest
from unittest.mock import patch

from classes.agent.protocol import CommandError, cli_command


class CommonEntryTests(unittest.TestCase):
    def test_legacy_project_profile_options_target_the_selected_session(self):
        from classes.agent import client
        from cli import main

        cases = (
            ['--session', 'project', 'project', 'profile', '--width', '1280', '--height', '720'],
            ['--session=project', 'project', 'profile', '--width=1280', '--height=720'],
            ['--session', 'project', 'project', 'profile', 'set', '--width=1280', '--height=720'],
        )
        for argv in cases:
            with self.subTest(argv=argv), contextlib.redirect_stdout(io.StringIO()):
                with patch.object(client, 'select') as select, patch.object(client, 'request', return_value={}) as request:
                    self.assertEqual(main(argv), 0)
                    select.assert_called_once_with('project')
                    request.assert_called_once_with(
                        select.return_value, 'project.profile.set',
                        {'create_custom': False, 'width': 1280, 'height': 720}, 30)

    def test_legacy_project_profile_matches_explicit_set_with_root_separator(self):
        from classes.agent import client
        from cli import main

        command = ['--session', 'project', '--', 'project', 'profile']
        dimensions = ['--width=1280', '--height=720']

        def invoke(argv):
            with patch.object(client, 'select', return_value='session'):
                with patch.object(client, 'request', return_value={}) as request:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        try:
                            status = main(argv)
                        except SystemExit as exc:
                            status = exc.code
                return status, request.call_args_list

        # Argparse versions differ on a separator before the top-level subcommand.
        self.assertEqual(invoke(command + dimensions), invoke(command + ['set'] + dimensions))

    def test_legacy_project_profile_keeps_literal_help_option_value(self):
        from classes.agent import client
        from cli import main

        argv = ['project', 'profile', '--height', '720', '--from-file', 'help']
        with contextlib.redirect_stdout(io.StringIO()):
            with patch.object(client, 'select') as select, patch.object(client, 'request', return_value={}) as request:
                self.assertEqual(main(argv), 0)
                request.assert_called_once_with(
                    select.return_value, 'project.profile.set',
                    {'create_custom': False, 'height': 720, 'from_file': 'help'}, 30)

    def test_legacy_project_profile_does_not_reinterpret_a_literal_dimension(self):
        from classes.agent import client
        from cli import main

        with patch.object(client, 'request') as request, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                main(['project', 'profile', '--', '--width=1280'])
            self.assertEqual(error.exception.code, 2)
            request.assert_not_called()

    def test_legacy_project_profile_preserves_explicit_help(self):
        from cli import main

        cases = (
            (['get', '--help'], 'Return full current profile settings'),
            (['--help'], 'Inspect or change the project profile'),
        )
        for args, description in cases:
            with self.subTest(args=args), contextlib.redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as error:
                    main(['project', 'profile', *args, '--width=1280'])
                self.assertEqual(error.exception.code, 0)
                self.assertIn(description, output.getvalue())

    def test_project_destinations_are_resolved_in_the_client(self):
        from classes.agent import client
        from cli import main

        cases = (
            (['project', 'save', 'edit.osp'], 'project.save',
             {'path': str(Path('edit.osp').resolve()), 'overwrite': False}),
            (['session', 'close', '--save', 'edit.osp', '--overwrite'], 'session.close',
             {'save': str(Path('edit.osp').resolve()), 'overwrite': True, 'discard': False}),
            (['session', 'close', '--save', '~/edit.osp'], 'session.close',
             {'save': str((Path.home() / 'edit.osp').resolve()), 'overwrite': False, 'discard': False}),
            (['session', 'close', '--discard'], 'session.close',
             {'overwrite': False, 'discard': True}),
            (['project', 'collect', 'portable', '--name', 'edit.osp'], 'project.collect',
             {'directory': str(Path('portable').resolve()), 'name': 'edit.osp'}),
        )
        for argv, method, params in cases:
            with self.subTest(argv=argv), contextlib.redirect_stdout(io.StringIO()):
                with patch.object(client, 'select') as select, patch.object(client, 'request', return_value={}) as request:
                    self.assertEqual(main(argv), 0)
                    request.assert_called_once_with(select.return_value, method, params, 30)

    def test_empty_project_destinations_reach_session_validation(self):
        from classes.agent import client
        from classes.agent.validation import arguments
        from cli import main

        def validate_request(_record, method, params, _timeout):
            arguments(method, params)
            return {}

        cases = ((['session', 'close', '--save', ''], 'params.save'),
                 (['project', 'collect', ''], 'params.directory'))
        for argv, field in cases:
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as stderr:
                with patch.object(client, 'select'), patch.object(client, 'request', side_effect=validate_request):
                    self.assertEqual(main(argv), 1)
                error = json.loads(stderr.getvalue())['error']
                self.assertEqual(error['code'], 'validation_error')
                self.assertEqual(error['details']['path'], field)

    def test_unresolvable_project_destinations_report_a_client_error(self):
        from classes.agent import client
        from cli import main

        cases = (
            (['session', 'close', '--save', '~unknown/edit.osp'], 'expanduser', 'Cannot determine home directory'),
            (['project', 'collect', 'loop'], 'resolve', 'Symlink loop'),
        )
        for argv, operation, message in cases:
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as stderr:
                with patch.object(client, 'select') as select, patch.object(client, 'request') as request:
                    with patch.object(Path, operation, side_effect=RuntimeError(message)):
                        self.assertEqual(main(argv), 1)
                    select.assert_not_called()
                    request.assert_not_called()
                self.assertEqual(json.loads(stderr.getvalue())['error'], {'code': 'client_error', 'message': message})

    def test_source_and_installed_cli_help_without_native_or_qt(self):
        source = Path(__file__).resolve().parents[1]
        for installed in (False, True):
            with self.subTest(installed=installed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                package = root / 'openshot_qt'
                (package / 'classes' / 'agent').mkdir(parents=True)
                (package / 'windows' / 'views' / 'timeline_backend').mkdir(parents=True)
                for name in ('__init__.py', 'launch.py', 'cli.py', 'classes/__init__.py',
                             'classes/cli_console.py', 'classes/windows_dlls.py', 'classes/user_paths.py',
                             'classes/easing.py', 'classes/agent/__init__.py', 'classes/agent/protocol.py',
                             'classes/look_presets.py', 'classes/color_presets.py', 'classes/film_grain_presets.py',
                             'windows/__init__.py', 'windows/views/__init__.py', 'windows/views/timeline_backend/__init__.py',
                             'windows/views/timeline_backend/enums.py'):
                    shutil.copy2(source / name, package / name)
                # Missing native/Qt dependencies must not matter to --cli help.
                for name in ('openshot.py', 'qt_api.py'):
                    (package / name).write_text('raise AssertionError("GUI/native initialization during CLI help")\n')
                env = dict(os.environ, PYTHONPATH=str(root))
                if installed:
                    command = [sys.executable, '-c', 'from openshot_qt.launch import main; main()']
                else:
                    command = [sys.executable, str(package / 'launch.py')]
                result = subprocess.run(command + ['--cli', 'clip', 'keyframe', 'help'], cwd=directory,  # nosec B603 - Fixed test executable and argument array; no shell.
                                        env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('keyframe', result.stdout)
                self.assertIn('transform', result.stdout)
                result = subprocess.run(command + ['--cli', 'intro'], cwd=directory,  # nosec B603 - Fixed test executable and argument array; no shell.
                                        env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Keep the two clocks straight', result.stdout)
                self.assertNotIn('commands:', result.stdout)
                self.assertLessEqual(max(map(len, result.stdout.splitlines())), 68)
                result = subprocess.run(command + ['--cli', 'effects', 'keyframe', 'presets'],  # nosec B603 - Fixed test executable and argument array; no shell.
                                        cwd=directory, env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('ease-in-out', {row['id'] for row in json.loads(result.stdout)['result']})
                result = subprocess.run(command + ['--cli', 'not-a-command'], cwd=directory,  # nosec B603 - Fixed test executable and argument array; no shell.
                                        env=env, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('invalid choice', result.stderr)

    def test_dedicated_alias_accepts_common_prefix(self):
        cli = Path(__file__).resolve().parents[1] / 'cli.py'
        outputs = []
        for args in ([], ['help'], ['--help'], ['--cli'], ['--cli', 'help'], ['--cli', '--help']):
            result = subprocess.run([sys.executable, str(cli), *args], capture_output=True,  # nosec B603 - Fixed test executable and argument array; no shell.
                                    text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append(result.stdout)
        for output in outputs:
            self.assertEqual(outputs[0], output)
        self.assertIn('Workflow:', outputs[0])

    def test_json_file_accepts_utf8_with_or_without_bom(self):
        from cli import read_json

        payload = {'title': 'Caf\u00e9 \ud55c\uae00'}
        data = json.dumps(payload, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'edits.json'
            for encoding in ('utf-8', 'utf-8-sig'):
                with self.subTest(encoding=encoding):
                    path.write_bytes(data.encode(encoding))
                    self.assertEqual(read_json('@' + str(path)), payload)

    def test_json_file_falls_back_to_locale_encoding(self):
        from cli import read_json

        payload = {'title': 'Caf\u00e9'}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'edits.json'
            path.write_bytes(json.dumps(payload, ensure_ascii=False).encode('cp1252'))
            with patch('cli.locale.getpreferredencoding', return_value='cp1252'):
                self.assertEqual(read_json('@' + str(path)), payload)

    def test_frozen_resource_paths_match_platform_packaging(self):
        info = Path(__file__).resolve().parents[1] / 'classes/info.py'
        script = """
import os,sys
import qt_api  # Load the host binding before simulating another platform.
source = open(sys.argv[1], encoding='utf-8').read()
sys.frozen = True
sys.executable = sys.argv[2]
sys.platform = sys.argv[3]
root = os.path.dirname(sys.executable)
namespace = {'__file__': os.path.join(root, 'lib', 'classes', 'info.pyc')}
import classes.user_paths
classes.user_paths.__file__ = os.path.join(root, 'lib', 'classes', 'user_paths.pyc')
exec(compile(source, namespace['__file__'], 'exec'), namespace)
expected = sys.argv[4]
assert os.path.samefile(namespace['PATH'], expected), (namespace['PATH'], expected)
for name, folder in (('EXPORT_PRESETS_PATH', 'presets'), ('PROFILES_PATH', 'profiles'),
                     ('RESOURCES_PATH', 'resources'), ('IMAGES_PATH', 'images')):
    assert os.path.samefile(namespace[name], os.path.join(expected, folder)), name
assert os.path.isfile(os.path.join(namespace['EXPORT_PRESETS_PATH'], 'videotoolbox.xml'))
"""
        layouts = [('win32', False), ('linux', False), ('darwin', False)]
        if os.name != 'nt':
            layouts.append(('darwin', True))  # DMG layout uses POSIX symlinks.
        for platform, relocated in layouts:
            with self.subTest(platform=platform, relocated=relocated), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                if platform == 'darwin' and os.name != 'nt':
                    # Reproduce macOS's /var -> /private/var temp-directory alias.
                    (root / 'real').mkdir()
                    (root / 'alias').symlink_to(root / 'real', target_is_directory=True)
                    root = root / 'alias'
                if platform == 'darwin':
                    root = root / 'OpenShot.app/Contents/MacOS'
                bytecode = root / 'lib/classes'
                if relocated:
                    expected = root.parent / 'Resources'
                    (expected / 'classes').mkdir(parents=True)
                    bytecode.parent.mkdir(parents=True)
                    bytecode.symlink_to('../../Resources/classes', target_is_directory=True)
                else:
                    bytecode.mkdir(parents=True)
                    expected = root / 'lib' if platform == 'darwin' else root
                for folder in ('presets', 'profiles', 'resources', 'images'):
                    (expected / folder).mkdir()
                (expected / 'presets/videotoolbox.xml').write_text('<export-option/>')
                env = dict(os.environ, PYTHONPATH=str(info.parent.parent))
                result = subprocess.run([sys.executable, '-c', script, str(info),  # nosec B603 - Fixed interpreter and test source; no shell.
                                         str(root / 'openshot-qt'), platform, str(expected)],
                                        capture_output=True, text=True, timeout=20, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_frozen_console_help_does_not_require_file_global(self):
        cli = Path(__file__).resolve().parents[1] / 'cli.py'
        script = """
import sys
source = open(sys.argv[1], encoding='utf-8').read()
sys.frozen = True
sys.argv = ['openshot-cli.exe', '--help']
exec(compile(source, 'frozen-cli', 'exec'), {'__name__': '__main__'})
"""
        env = dict(os.environ, PYTHONPATH=str(cli.parent))
        result = subprocess.run([sys.executable, '-c', script, str(cli)],  # nosec B603 - Fixed interpreter and test source; no shell.
                                capture_output=True, text=True, timeout=20, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Workflow:', result.stdout)

    @unittest.skipUnless(os.name == 'nt', 'Requires Windows native standard handles')
    def test_windows_gui_style_missing_streams_preserve_redirected_io(self):
        script = '''
import sys
from classes.cli_console import ensure_standard_streams
original = (sys.stdin, sys.stdout, sys.stderr)
sys.stdin = sys.stdout = sys.stderr = None
ensure_standard_streams()
print('stdout:' + sys.stdin.readline().strip())
print('stderr:ready', file=sys.stderr)
'''
        interpreter = Path(sys.executable).with_name('pythonw.exe')
        if not interpreter.is_file():
            interpreter = Path(sys.executable)
        result = subprocess.run([str(interpreter), '-c', script], input='input text\n',  # nosec B603 - Fixed test executable and argument array; no shell.
                                capture_output=True, text=True, timeout=20,
                                env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1])))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'stdout:input text')
        self.assertEqual(result.stderr.strip(), 'stderr:ready')


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux AppImage launcher')
class AppImageEntryTests(unittest.TestCase):
    def setUp(self):
        from tests.source_tree import source_path
        self.temp = tempfile.TemporaryDirectory(prefix='openshot appimage test ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bundle = self.root / 'bundle with spaces.AppDir'
        self.bin = self.bundle / 'usr' / 'bin'
        self.bin.mkdir(parents=True)
        self.work = self.root / 'user project'
        self.work.mkdir()
        shutil.copy2(source_path('installer/AppRun'), self.bundle / 'AppRun')
        shutil.copy2(source_path('installer/launch-linux.sh'), self.bin / 'openshot-qt-launch')
        for path in (self.bundle / 'AppRun', self.bin / 'openshot-qt-launch'):
            path.chmod(0o755)
        probe = self.bin / 'openshot-qt'
        probe.write_text('#!' + sys.executable + '\n' + '''
import json, os, sys
print(json.dumps({'args': sys.argv[1:], 'cwd': os.getcwd(),
                  'appdir': os.environ['APPDIR'], 'appimage': os.environ.get('APPIMAGE'), 'libraries': os.environ['LD_LIBRARY_PATH'],
                  'plugins': os.environ['QT_PLUGIN_PATH'], 'data': os.environ['XDG_DATA_DIRS'],
                  'theme': os.environ.get('QT_QPA_PLATFORMTHEME'),
                  'platform': os.environ.get('QT_QPA_PLATFORM')}))
if '--stdin' in sys.argv:
    print(sys.stdin.read(), end='')
if '--error' in sys.argv:
    print('cli failure', file=sys.stderr)
    sys.exit(7)
''')
        probe.chmod(0o755)
        self.env = dict(os.environ, APPDIR='/old/parent/mount', APPIMAGE='/old/parent.AppImage')
        self.env.pop('QT_QPA_PLATFORMTHEME', None)
        self.env.pop('XDG_DATA_DIRS', None)

    def run_bundle(self, *args, **kwargs):
        return subprocess.run([str(self.bundle / 'AppRun'), *args], cwd=self.work,  # nosec B603 - Fixed test executable and argument array; no shell.
                              env=self.env, capture_output=True, text=True, timeout=20, **kwargs)

    def test_gui_and_cli_keep_arguments_paths_and_environment(self):
        for args in ([], ['my project.osp'], ['--cli', 'file', 'import', 'a clip; $(literal).mp4'],
                     ['--cli', 'edit', 'apply', '--json', '@my edits.json']):
            with self.subTest(args=args):
                result = self.run_bundle(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)
                self.assertEqual(data['args'], args)
                self.assertEqual(data['cwd'], str(self.work))
                self.assertEqual(data['appdir'], str(self.bundle))
                self.assertIsNone(data['appimage'])
                self.assertEqual(data['libraries'], str(self.bin))
                self.assertEqual(data['plugins'], str(self.bin))
                self.assertEqual(data['data'], str(self.bundle / 'usr' / 'share') + ':/usr/local/share:/usr/share')

    def test_stdin_stderr_exit_status_and_portal_override(self):
        result = self.run_bundle('--cli', '--stdin', input='{"commands":[]}\n')
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout.endswith('{"commands":[]}\n'))
        result = self.run_bundle('--cli', '--error')
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stderr, 'cli failure\n')
        (self.bin / 'platformthemes').mkdir()
        (self.bin / 'platformthemes' / 'libqxdgdesktopportal.so').touch()
        self.assertEqual(json.loads(self.run_bundle('--cli').stdout)['theme'], 'xdgdesktopportal')
        self.env['QT_QPA_PLATFORMTHEME'] = 'custom'
        self.assertEqual(json.loads(self.run_bundle('--cli').stdout)['theme'], 'custom')

    def test_native_wayland_for_gui_preserves_platform_overrides_and_headless_cli(self):
        self.env.pop('QT_QPA_PLATFORM', None)
        self.env['WAYLAND_DISPLAY'] = 'wayland-test'
        self.assertIsNone(json.loads(self.run_bundle().stdout)['platform'])
        (self.bin / 'platforms').mkdir()
        (self.bin / 'platforms' / 'libqwayland-generic.so').touch()
        self.assertEqual(json.loads(self.run_bundle().stdout)['platform'], 'wayland')
        self.assertIsNone(json.loads(self.run_bundle('--cli', 'session', 'start').stdout)['platform'])
        self.env['QT_QPA_PLATFORM'] = 'xcb'
        self.assertEqual(json.loads(self.run_bundle().stdout)['platform'], 'xcb')
        self.env.pop('QT_QPA_PLATFORM')
        self.env.pop('WAYLAND_DISPLAY')
        self.assertIsNone(json.loads(self.run_bundle().stdout)['platform'])

    def test_frozen_workers_reopen_image_instead_of_using_client_mount(self):
        image = self.root / 'OpenShot with spaces.AppImage'
        image.write_text('#!/bin/sh\nexit 0\n')
        image.chmod(0o755)
        with patch('sys.frozen', True, create=True), patch('sys.executable', str(self.bin / 'openshot-qt')), patch.dict(os.environ, {'APPIMAGE': str(image), 'APPDIR': str(self.bundle)}):
            for args in [('session', 'serve'), ('--_export-worker', str(self.root / 'job with spaces'))]:
                self.assertEqual(cli_command(*args), [str(image), '--cli', *args])
            image.unlink()
            with self.assertRaises(CommandError) as error:
                cli_command('session', 'serve')
            self.assertEqual(error.exception.code, 'missing_appimage')

    def test_extracted_and_unrelated_frozen_builds_use_local_cli(self):
        alias = self.bin / 'openshot-cli'
        alias.touch()
        with patch('sys.frozen', True, create=True), patch('sys.executable', str(self.bin / 'openshot-qt')):
            with patch.dict(os.environ, {'APPIMAGE': '', 'APPDIR': str(self.bundle)}):
                self.assertEqual(cli_command('session', 'serve'), [str(alias), 'session', 'serve'])
            with patch.dict(os.environ, {'APPIMAGE': '/other.AppImage', 'APPDIR': '/unrelated'}):
                self.assertEqual(cli_command('--help'), [str(alias), '--help'])

    def test_source_checkout_ignores_inherited_appimage_environment(self):
        with patch.dict(os.environ, {'APPIMAGE': '/other.AppImage', 'APPDIR': '/unrelated'}):
            self.assertEqual(cli_command('--help')[0], sys.executable)

    def test_windows_console_companion_command(self):
        from pathlib import PosixPath
        companion = self.bin / 'openshot-qt-cmd.exe'
        companion.touch()
        with patch('sys.frozen', True, create=True), patch('sys.platform', 'win32'), patch('sys.executable', str(self.bin / 'openshot-qt.exe')), patch('classes.agent.protocol.Path', PosixPath), patch('os.name', 'nt'):
            self.assertEqual(cli_command('session', 'serve'), [str(companion), '--cli', 'session', 'serve'])
