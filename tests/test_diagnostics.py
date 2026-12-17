import pathlib
import unittest
from lupa import LuaRuntime

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / 'mod/Scripts'


class DiagnosticTests(unittest.TestCase):
    def runtime(self, enabled=True):
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute('package.path=... .. "/?.lua;" .. package.path', SCRIPTS.as_posix())
        lua.execute('''
          package.loaded.diagnostics_settings={Enabled=...,Run="round1",Player="P1",Role="host"}
          logs={}; registered={}; seconds=100; real=10; frames=600
          os.time=function() return seconds end
          function obj(address,props)
            local o=props or {}; o.IsValid=function() return true end
            o.GetAddress=function() return address end; return o
          end
          instance=obj(1)
          statics=obj(2,{GetRealTimeSeconds=function() return real end})
          system=obj(3,{GetFrameCount=function() return frames end})
          client1=obj(10,{LastReceiveTime=1}); client2=obj(11,{LastReceiveTime=2})
          server=obj(12,{LastReceiveTime=3})
          driver=obj(20,{ServerConnection=server,ClientConnections={client1,client2}})
          beacon=obj(30,{BeaconConnection=client1,NetDriver=driver,IsA=function() return true end})
          records={{kind="driver",object=driver},{kind="beacon",object=beacon}}
          session=obj(40,{bHandlingDisconnect=false})
          function FindFirstOf(name) if name=="AbramsGameInstance" then return instance else return session end end
          function StaticFindObject(path) if path:find("GameplayStatics") then return statics else return system end end
          function RegisterHook(name,cb) registered[name]=cb; return 1,2 end
          function param(v) return {get=function() return v end} end
          function tick() seconds=seconds+1; real=real+1; frames=frames+60; d.tick(records) end
          d=require("diagnostics"); d.start(function(s) logs[#logs+1]=s end)
        ''', enabled)
        return lua

    def test_disabled_does_not_hook_or_inspect(self):
        lua=self.runtime(False)
        lua.execute('tick()')
        self.assertEqual(lua.eval('#logs'),0)
        self.assertTrue(lua.eval('next(registered)==nil'))

    def test_all_driver_connections_and_shared_beacon_deduplicated(self):
        lua=self.runtime()
        lua.execute('tick()')
        lines=lua.eval('table.concat(logs,string.char(10))').splitlines()
        self.assertEqual(sum('diag=connection ' in s for s in lines),3)
        lua.execute('seconds=seconds+50; real=real+50; d.tick(records)')
        self.assertIn('diag=receive_stall',lua.eval('table.concat(logs)'))
        self.assertEqual(lua.eval('client1.LastReceiveTime'),1)

    def test_rpc_burst_aggregated_without_payload_access_or_mutation(self):
        lua=self.runtime()
        lua.execute('''
          tick(); countBefore=#logs
          packet=setmetatable({Header={FrameNumber=200,Ping=0.03,NextInputDelayCount=2}},
            {__index=function(_,k) error("payload must not be accessed") end})
          cb=registered["/Script/Abrams.GameOnlineBeaconClient:ClientReliableReceiveInput"]
          for i=1,1000 do assert(cb(param(beacon),param(packet))==nil) end
          countAfter=#logs
          tick()
        ''')
        self.assertEqual(lua.eval('countAfter'),lua.eval('countBefore'))
        self.assertIn('calls=1000',lua.eval('table.concat(logs)'))
        self.assertIn('frame=200',lua.eval('table.concat(logs)'))
        self.assertEqual(lua.eval('packet.Header.FrameNumber'),200)

    def test_idle_input_reports_stalled_progress_then_expires(self):
        lua=self.runtime()
        lua.execute('''
          tick()
          cb=registered["/Script/Abrams.GameOnlineBeaconClient:ClientReliableSendedInput"]
          cb(param(beacon),param(10)); tick()
          seconds=seconds+10; real=real+10; d.tick(records)
        ''')
        self.assertIn('calls=0',lua.eval('table.concat(logs)'))
        self.assertIn('idle_s=11',lua.eval('table.concat(logs)'))

    def test_reason_text_redacted_and_hook_return_untouched(self):
        lua=self.runtime()
        lua.execute('''
          tick()
          cb=registered["/Script/Engine.PlayerController:ClientReturnToMainMenu"]
          result=cb(nil,param("connection timed out private_user_123"))
        ''')
        text=lua.eval('table.concat(logs)')
        self.assertIn('category=timeout',text)
        self.assertNotIn('private_user_123',text)
        self.assertIsNone(lua.eval('result'))

    def test_clock_reset_avoids_false_frame_rate(self):
        lua=self.runtime()
        lua.execute('for i=1,6 do tick() end; real=0; seconds=seconds+1; d.tick(records)')
        text=lua.eval('table.concat(logs)')
        self.assertIn('engine_fps=60.0',text)
        self.assertIn('diag=world_clock_reset',text)
        self.assertNotIn('engine_fps=-',text)

    def test_loading_gap_not_hidden_by_frozen_world_time(self):
        lua=self.runtime()
        lua.execute('tick(); seconds=seconds+10; frames=frames+10; d.tick(records)')
        text=lua.eval('table.concat(logs)')
        self.assertIn('diag=sampling_gap',text)
        self.assertIn('engine_fps=1.0',text)

    def test_missing_hook_and_property_are_visible(self):
        lua=self.runtime()
        lua.execute('RegisterHook=function() error("unavailable") end; client1.LastReceiveTime=nil; for i=1,12 do tick() end')
        text=lua.eval('table.concat(logs)')
        self.assertIn('feature=LastReceiveTime',text)
        self.assertIn('feature=hook_HandleTravelError',text)

    def test_endplay_and_session_disconnect_events(self):
        lua=self.runtime()
        lua.execute('''
          tick()
          registered["/Script/Engine.Actor:ReceiveEndPlay"](param(beacon),param(0))
          session.bHandlingDisconnect=true
          tick()
        ''')
        text=lua.eval('table.concat(logs)')
        self.assertIn('diag=beacon_endplay',text)
        self.assertIn('handling=false',text)
        self.assertIn('handling=true',text)

if __name__=='__main__': unittest.main(verbosity=2)
