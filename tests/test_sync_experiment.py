import pathlib
import unittest
from lupa import LuaRuntime

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / 'mod' / 'Scripts'

class SyncExperimentTests(unittest.TestCase):
    def runtime(self, enabled=True):
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute('package.path = ... .. "/?.lua;" .. package.path', SCRIPTS.as_posix())
        lua.execute('''
            package.loaded.sync_settings={Enabled=...}
            now=100; calls=0; logs={}; managerReady=true; classCorrect=true
            os.time=function() return now end
            world={IsValid=function() return true end}
            manager={IsValid=function() return managerReady end,
                IsA=function() return classCorrect end, GetAddress=function() return 100 end,
                SetActorTickEnabled=function(self,v) assert(v==false) end,
                SetActorHiddenInGame=function(self,v) assert(v==true) end,
                SetActorEnableCollision=function(self,v) assert(v==false) end,
                K2_DestroyActor=function() destroyed=true end}
            instance={IsValid=function() return true end, GameDebugManager=manager,
                GetWorld=function() return world end}
            cls={IsValid=function() return true end}
            statics={IsValid=function() return true end,
                BeginDeferredActorSpawnFromClass=function(self,w,c,t,collision,owner)
                    assert(w==world and c==cls and t.Rotation.W==1 and collision==1 and owner==nil)
                    return manager
                end,
                FinishSpawningActor=function(self,a,t) assert(a==manager); return a end}
            widget={IsValid=function() return true end,
                OnSetDebugNetworkNoOutOfSyncError=function(self,value)
                    assert(value == true); calls=calls+1
                end}
            FindFirstOf=function(name) assert(name=="AbramsGameInstance"); return instance end
            StaticFindObject=function(path)
                if path=="/Script/Abrams.GameDebugManager" then return cls end
                if path=="/Script/Engine.Default__GameplayStatics" then return statics end
                assert(path=="/Script/Abrams.Default__DebugMenuWidget"); return widget
            end
            log=function(s) logs[#logs+1]=s end
            m=require("sync_experiment")
        ''', enabled)
        return lua

    def test_opt_in_required(self):
        lua=self.runtime(False)
        lua.execute('m.tick(log); now=200; m.tick(log)')
        self.assertEqual(lua.eval('calls'),0)

    def test_waits_for_baseline_then_calls_once(self):
        lua=self.runtime()
        lua.execute('m.tick(log); now=119; m.tick(log)')
        self.assertEqual(lua.eval('calls'),0)
        lua.execute('now=120; m.tick(log); now=200; m.tick(log)')
        self.assertEqual(lua.eval('calls'),1)
        self.assertIn('readback_required=true',lua.eval('table.concat(logs)'))

    def test_requires_live_manager_and_correct_class(self):
        lua=self.runtime()
        lua.execute('managerReady=false; m.tick(log); now=200; m.tick(log)')
        self.assertEqual(lua.eval('calls'),0)
        lua.execute('managerReady=true; classCorrect=false; m.tick(log); now=300; m.tick(log)')
        self.assertEqual(lua.eval('calls'),0)
        self.assertIn('call_failed',lua.eval('table.concat(logs)'))

    def test_recreated_manager_requires_new_baseline(self):
        lua=self.runtime()
        lua.execute('m.tick(log); now=120; m.tick(log); manager.GetAddress=function() return 200 end; m.tick(log)')
        self.assertEqual(lua.eval('calls'),1)
        lua.execute('now=140; m.tick(log)')
        self.assertEqual(lua.eval('calls'),2)

    def test_missing_manager_spawned_only_when_explicitly_enabled(self):
        lua=self.runtime()
        lua.execute('instance.GameDebugManager=nil; m.tick(log)')
        self.assertEqual(lua.eval('calls'),0)
        lua.execute('''
            package.loaded.sync_settings.CreateIfMissing=true
            m.tick(log); now=120; m.tick(log)
        ''')
        self.assertEqual(lua.eval('calls'),1)
        self.assertTrue(lua.eval('instance.GameDebugManager==manager'))

    def test_failed_spawn_completion_is_cleaned_up(self):
        lua=self.runtime()
        lua.execute('''
            package.loaded.sync_settings.CreateIfMissing=true
            instance.GameDebugManager=nil
            statics.FinishSpawningActor=function() error("test failure") end
            m.tick(log)
        ''')
        self.assertTrue(lua.eval('destroyed'))
        self.assertIsNone(lua.eval('instance.GameDebugManager'))
        self.assertEqual(lua.eval('calls'),0)

if __name__=='__main__': unittest.main(verbosity=2)
