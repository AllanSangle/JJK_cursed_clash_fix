"""Windows installer integration tests using disposable game directories."""
import hashlib
import json
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORK = ROOT.parents[1] / 'work' / 'installer-tests'
WORK.mkdir(parents=True, exist_ok=True)

class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='game-', dir=WORK)
        self.game = pathlib.Path(self.temp.name)
        self.originals = {'Jujutsu Kaisen CC.exe': b'fixture-exe',
                          'winmm.dll': b'existing-loader', 'OnlineFix64.dll': b'existing-network-layer'}
        for name, content in self.originals.items():
            (self.game / name).write_bytes(content)

    def tearDown(self):
        for name, content in self.originals.items():
            self.assertEqual((self.game / name).read_bytes(), content)
        self.temp.cleanup()

    def run_manager(self, action, mode='Observe', success=True, extra=(), game_dir=None, user_input=None):
        proc = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
            '-File', str(ROOT/'Manage.ps1'), '-Action', action, '-Mode', mode,
            '-GameDir', str(game_dir or self.game), *extra], capture_output=True, text=True, input=user_input)
        if success:
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        else:
            self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def test_full_install_switch_collect_remove_reinstall(self):
        self.run_manager('Install')
        self.assertTrue((self.game/'dwmapi.dll').is_file())
        self.assertEqual((self.game/'ue4ss/Mods/mods.txt').read_text().strip(), 'JJKNetLab : 1')
        self.assertFalse((self.game/'ue4ss/Mods/CheatManagerEnablerMod').exists())
        self.run_manager('Mode', 'Grace')
        settings = self.game/'ue4ss/Mods/JJKNetLab/Scripts/settings.lua'
        self.assertIn('"Grace"', settings.read_text())
        (self.game/'ue4ss/UE4SS.log').write_text('unrelated PRIVATE_INFO\n[JJKNetLab] test-event\n')
        result = self.run_manager('Collect')
        report = pathlib.Path(result.stdout.split('Report saved: ')[1].splitlines()[0])
        self.assertEqual((report/'JJKNetLab-events.log').read_text(), '[JJKNetLab] test-event')
        metadata = json.loads((report/'metadata.json').read_text())
        self.assertEqual(metadata['eventLines'],1)
        self.assertNotIn(str(self.game), (report/'metadata.json').read_text())
        self.run_manager('Remove')
        self.assertFalse((self.game/'dwmapi.dll').exists())
        self.assertFalse((self.game/'ue4ss').exists())
        self.assertTrue(list(self.game.glob('JJKNetLab-logs-*/UE4SS.log')))
        self.run_manager('Install')
        self.run_manager('Remove')

    def test_existing_proxy_preserved(self):
        (self.game/'dwmapi.dll').write_bytes(b'other-mod')
        result = self.run_manager('Install', success=False)
        self.assertIn('will not overwrite', result.stderr)
        self.assertEqual((self.game/'dwmapi.dll').read_bytes(),b'other-mod')
        self.assertFalse((self.game/'JJKNetLab-install.json').exists())

    def test_changed_file_blocks_removal_before_any_delete(self):
        self.run_manager('Install')
        (self.game/'ue4ss/Mods/JJKNetLab/Scripts/main.lua').write_text('user modification')
        result = self.run_manager('Remove', success=False)
        self.assertIn('preserving', result.stderr)
        self.assertTrue((self.game/'dwmapi.dll').exists())

    def test_path_escape_in_record_rejected(self):
        self.run_manager('Install')
        record_path = self.game/'JJKNetLab-install.json'
        record = json.loads(record_path.read_text())
        record['files'][0]['path'] = '../outside.txt'
        record_path.write_text(json.dumps(record))
        result = self.run_manager('Remove', success=False)
        self.assertIn('leaves its intended directory', result.stderr)
        self.assertTrue((self.game/'dwmapi.dll').exists())

    def test_update_preserves_ownership_and_supports_removal(self):
        self.run_manager('Install')
        record_path = self.game/'JJKNetLab-install.json'
        record = json.loads(record_path.read_text())
        record['version']='0.1.0'
        record_path.write_text(json.dumps(record))
        self.run_manager('Update')
        record = json.loads(record_path.read_text())
        self.assertEqual(record['version'],'0.1.4')
        self.assertEqual(record['mode'],'Observe')
        self.run_manager('Remove')

    def test_update_refuses_edited_files(self):
        self.run_manager('Install')
        script = self.game/'ue4ss/Mods/JJKNetLab/Scripts/main.lua'
        script.write_text('user edit')
        self.run_manager('Update',success=False)
        self.assertEqual(script.read_text(),'user edit')

    def test_setup_installs_then_updates_existing_install(self):
        self.run_manager('Setup')
        record_path = self.game/'JJKNetLab-install.json'
        record = json.loads(record_path.read_text())
        record['version'] = '0.1.3'
        record_path.write_text(json.dumps(record))
        self.run_manager('Setup')
        self.assertEqual(json.loads(record_path.read_text())['version'], '0.1.4')
        self.run_manager('Remove')

    def test_experiment_rejects_wrong_build_before_install_or_update(self):
        result = self.run_manager('Setup', success=False, extra=['-SyncErrorExperiment'])
        self.assertIn('restricted to the inspected game executable', result.stderr)
        self.assertFalse((self.game/'JJKNetLab-install.json').exists())
        self.assertFalse((self.game/'dwmapi.dll').exists())
        self.run_manager('Setup')
        before = {p.relative_to(self.game):p.read_bytes() for p in self.game.rglob('*') if p.is_file()}
        self.run_manager('Setup', success=False, extra=['-SyncErrorExperiment'])
        after = {p.relative_to(self.game):p.read_bytes() for p in self.game.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_accepts_executable_path(self):
        self.run_manager('Setup', game_dir=self.game/'Jujutsu Kaisen CC.exe')
        self.assertTrue((self.game/'dwmapi.dll').exists())
        self.run_manager('Remove')

    def test_interactive_folder_fallback_and_cancel(self):
        self.run_manager('Setup', game_dir=self.game/'missing', extra=['-Interactive'],
                         user_input='"'+str(self.game)+'"\n')
        self.assertTrue((self.game/'dwmapi.dll').exists())
        self.run_manager('Remove')
        result = self.run_manager('Setup', game_dir=self.game/'missing', extra=['-Interactive'],
                                  user_input='\n', success=False)
        self.assertIn('Cancelled',result.stderr)
        self.assertFalse((self.game/'JJKNetLab-install.json').exists())

if __name__ == '__main__':
    unittest.main(verbosity=2)
