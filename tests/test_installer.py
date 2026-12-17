"""Windows installer integration tests using disposable game directories."""
import hashlib
import json
import pathlib
import subprocess
import tempfile
import unittest
import zipfile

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
        self.assertEqual(record['version'],'0.2.0')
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
        self.assertEqual(json.loads(record_path.read_text())['version'], '0.2.0')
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

    def seed_shared_runtime(self, names=None):
        names = names or ['dwmapi.dll', 'ue4ss/UE4SS.dll', 'ue4ss/UE4SS-settings.ini',
                          'ue4ss/LICENSE', 'ue4ss/UE4SS_SDK_Backends/UE4SS.json']
        with zipfile.ZipFile(ROOT/'vendor/UE4SS_v4.0.0.zip') as archive:
            for name in names:
                destination = self.game/name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.read(name))

    def snapshot(self):
        return {str(p.relative_to(self.game)):p.read_bytes() for p in self.game.rglob('*') if p.is_file()}

    def assert_snapshot_preserved(self, before):
        for relative, content in before.items():
            self.assertEqual((self.game/relative).read_bytes(), content, relative)

    def test_shared_ue4ss_install_update_remove_preserves_settings_and_other_mods(self):
        self.seed_shared_runtime()
        mods = self.game/'ue4ss/Mods'
        (mods/'OtherMod/Scripts').mkdir(parents=True)
        (mods/'OtherMod/Scripts/main.lua').write_text('-- existing mod')
        (mods/'mods.txt').write_bytes(b'; preserve comments and line endings\r\nOtherMod : 1\r\nJJKNetLab : 0\r\n')
        settings = self.game/'ue4ss/UE4SS-settings.ini'
        settings.write_bytes(settings.read_bytes().replace(b'GuiConsoleEnabled = 0', b'GuiConsoleEnabled = 1'))
        before = self.snapshot()
        result = self.run_manager('Setup')
        self.assertIn('Recognized existing UE4SS', result.stdout)
        self.assert_snapshot_preserved(before)
        state = json.loads((self.game/'JJKNetLab-install.json').read_text())
        self.assertEqual(state['runtimeOwnership'], 'shared')
        self.assertEqual(len(state['files']), 8)
        self.assertTrue(all(f['path'].startswith('ue4ss\\Mods\\JJKNetLab\\') for f in state['files']))
        self.assertTrue((mods/'JJKNetLab/enabled.txt').exists())
        self.run_manager('Setup')
        self.assert_snapshot_preserved(before)
        (mods/'JJKNetLab/sync-experiment-status.json').write_text('{}')
        self.run_manager('Remove')
        self.assert_snapshot_preserved(before)
        self.assertFalse((mods/'JJKNetLab').exists())
        self.assertFalse((self.game/'JJKNetLab-install.json').exists())
        self.assertTrue(list(self.game.glob('JJKNetLab-logs-*/sync-experiment-status.json')))
        self.run_manager('Setup')
        self.run_manager('Remove')
        self.assert_snapshot_preserved(before)

    def test_known_proxy_only_completes_runtime_and_keeps_it_on_uninstall(self):
        self.seed_shared_runtime(['dwmapi.dll'])
        before = self.snapshot()
        self.run_manager('Setup')
        self.assert_snapshot_preserved(before)
        self.assertTrue((self.game/'ue4ss/UE4SS.dll').exists())
        self.run_manager('Remove')
        self.assert_snapshot_preserved(before)
        self.assertTrue((self.game/'ue4ss/UE4SS.dll').exists())

    def test_known_runtime_without_proxy_completed(self):
        self.seed_shared_runtime(['ue4ss/UE4SS.dll'])
        before = self.snapshot()
        self.run_manager('Setup')
        self.assert_snapshot_preserved(before)
        self.assertTrue((self.game/'dwmapi.dll').exists())
        self.run_manager('Remove')
        self.assertTrue((self.game/'dwmapi.dll').exists())

    def test_unknown_binary_beside_known_runtime_never_overwritten(self):
        self.seed_shared_runtime()
        for relative in ['dwmapi.dll', 'ue4ss/UE4SS.dll']:
            target = self.game/relative
            original = target.read_bytes()
            target.write_bytes(b'unrecognized binary')
            before = self.snapshot()
            result = self.run_manager('Setup', success=False)
            self.assertIn('SHA256:', result.stderr)
            self.assertEqual(self.snapshot(), before)
            target.write_bytes(original)

    def test_custom_mod_directory_not_silently_ignored(self):
        self.seed_shared_runtime()
        settings = self.game/'ue4ss/UE4SS-settings.ini'
        settings.write_text('[Overrides]\nModsFolderPath = ../MyCustomMods\n')
        before = self.snapshot()
        result = self.run_manager('Setup', success=False)
        self.assertIn('custom mod directories', result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_existing_unmanaged_jjk_mod_preserved(self):
        self.seed_shared_runtime()
        script = self.game/'ue4ss/Mods/JJKNetLab/Scripts/main.lua'
        script.parent.mkdir(parents=True)
        script.write_text('-- user copy')
        before = self.snapshot()
        result = self.run_manager('Setup', success=False)
        self.assertIn('without an installation record', result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_shared_runtime_change_blocks_update_but_not_mod_removal(self):
        self.seed_shared_runtime()
        self.run_manager('Setup')
        (self.game/'ue4ss/UE4SS.dll').write_bytes(b'user updated UE4SS')
        before = self.snapshot()
        self.run_manager('Setup', success=False)
        self.assertEqual(self.snapshot(), before)
        self.run_manager('Remove')
        self.assertEqual((self.game/'ue4ss/UE4SS.dll').read_bytes(), b'user updated UE4SS')

    def test_diagnostic_baseline_config_and_collection(self):
        self.run_manager('Setup',extra=['-Diagnostics','-TestRun','round1','-PlayerLabel','P2','-PlayerRole','client'])
        scripts=self.game/'ue4ss/Mods/JJKNetLab/Scripts'
        self.assertIn('Enabled = true', (scripts/'diagnostics_settings.lua').read_text())
        self.assertIn('round1',(scripts/'diagnostics_settings.lua').read_text())
        self.assertIn('Enabled = false',(scripts/'sync_settings.lua').read_text())
        result=self.run_manager('Collect')
        folder=pathlib.Path(result.stdout.split('Report saved: ')[1].splitlines()[0])
        metadata=json.loads((folder/'metadata.json').read_text())
        self.assertTrue(metadata['diagnosticsConfigured'])
        self.assertFalse(metadata['syncExperimentConfigured'])
        self.run_manager('Setup')
        self.assertIn('Enabled = false',(scripts/'diagnostics_settings.lua').read_text())

    def test_upgrade_pre_diagnostic_manifest_adds_new_owned_files(self):
        self.run_manager('Setup')
        path=self.game/'JJKNetLab-install.json'
        record=json.loads(path.read_text())
        record['version']='0.1.5'
        keep=[]
        for entry in record['files']:
            if pathlib.PureWindowsPath(entry['path']).name in ('diagnostics.lua','diagnostics_settings.lua'):
                (self.game/entry['path']).unlink()
            else: keep.append(entry)
        record['files']=keep
        record.pop('runtimeOwnership',None)
        path.write_text(json.dumps(record))
        self.run_manager('Setup',extra=['-Diagnostics'])
        record=json.loads(path.read_text())
        self.assertTrue(any(e['path'].endswith('diagnostics.lua') for e in record['files']))
        self.run_manager('Remove')

if __name__ == '__main__':
    unittest.main(verbosity=2)
