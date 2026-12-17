"""Run with Python + lupa. Mock tests do not establish in-game compatibility."""
import pathlib
import unittest
from lupa import LuaRuntime

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'mod' / 'Scripts'

class ModTests(unittest.TestCase):
    def setup_runtime(self, mode='Observe'):
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute('package.path = ... .. "/?.lua;" .. package.path', SCRIPTS.as_posix())
        lua.execute('''
            logs, notifications, registered, queue = {}, {}, {}, {}
            clock = 1000
            os.time = function() return clock end
            os.date = function() return "2026-12-15T00:00:00Z" end
            print = function(s) logs[#logs+1] = s end
            local mode = ...
            package.loaded.settings = { Mode=mode, GraceSeconds=60 }
            function object(name, address, props)
                local data = props or {}
                data.alive = true
                local methods = {
                    IsValid=function() return data.alive end,
                    GetAddress=function() return address end,
                    GetFullName=function() return name end,
                }
                local proxy = setmetatable({}, {
                    __index=function(_, k)
                        if methods[k] then return methods[k] end
                        if data[k] == nil then error("missing property") end
                        return data[k]
                    end,
                    __newindex=function(_,k,v)
                        if data[k] == nil then error("missing property") end
                        data[k] = v
                    end
                })
                return proxy, data
            end
            driver, driverData = object("SteamNetDriver Transient.Beacon", 1, {
                NetDriverName={ToString=function() return "BeaconNetDriver" end},
                ConnectionTimeout=10, InitialConnectTimeout=90, bNoTimeouts=false,
            })
            beacon, beaconData = object("GameOnlineBeaconClient Transient.Client", 2, {
                BeaconConnectionTimeout=15, BeaconConnectionInitialTimeout=0,
                ConnectionState=3,
            })
            replay, replayData = object("DemoNetDriver Transient.Replay", 3, {
                NetDriverName={ToString=function() return "DemoNetDriver" end},
                ConnectionTimeout=10, InitialConnectTimeout=10,
            })
            function FindAllOf(name)
                if name == "NetDriver" then return {driver,replay} end
                return {beacon}
            end
            function NotifyOnNewObject(name, cb) notifications[name]=cb end
            function RegisterHook(name, cb)
                registered[name]=cb
                return 1,2
            end
            function ExecuteInGameThread(cb) queue[#queue+1]=cb end
            function LoopAsync(ms, cb) timer=cb end
            function tick()
                clock=clock+2
                timer()
                local work=queue
                queue={}
                for _,cb in ipairs(work) do cb() end
            end
            function param(value) return {get=function() return value end} end
        ''', mode)
        lua.execute((SCRIPTS / 'main.lua').read_text())
        return lua

    def test_observe_never_mutates(self):
        lua = self.setup_runtime()
        lua.execute('tick()')
        self.assertEqual(lua.eval('driverData.ConnectionTimeout'), 10)
        self.assertEqual(lua.eval('beaconData.BeaconConnectionTimeout'), 15)
        self.assertFalse(lua.eval('driverData.bNoTimeouts'))

    def test_grace_only_raises_known_positive_timeouts(self):
        lua = self.setup_runtime('Grace')
        lua.execute('tick()')
        self.assertEqual(lua.eval('driverData.ConnectionTimeout'), 60)
        self.assertEqual(lua.eval('driverData.InitialConnectTimeout'), 90)
        self.assertEqual(lua.eval('beaconData.BeaconConnectionTimeout'), 60)
        self.assertEqual(lua.eval('beaconData.BeaconConnectionInitialTimeout'), 0)
        self.assertEqual(lua.eval('replayData.ConnectionTimeout'), 10)
        self.assertFalse(lua.eval('driverData.bNoTimeouts'))

    def test_bounded_queue(self):
        lua = self.setup_runtime('Grace')
        lua.execute('for i=1,100 do timer() end')
        self.assertEqual(lua.eval('#queue'), 1)
        self.assertEqual(lua.eval('driverData.ConnectionTimeout'), 10)
        lua.execute('queue[1]()')
        self.assertEqual(lua.eval('driverData.ConnectionTimeout'), 60)

    def test_network_error_logged_without_overriding_return(self):
        lua = self.setup_runtime()
        lua.execute('tick()')
        result = lua.eval('registered["/Script/Engine.GameInstance:HandleNetworkError"]')(None, lua.eval('param(4)'), lua.eval('param(false)'))
        self.assertIsNone(result)
        self.assertIn('type=ConnectionTimeout', lua.eval('table.concat(logs)'))

    def test_missing_property_and_destroyed_objects(self):
        lua = self.setup_runtime('Grace')
        lua.execute('driverData.ConnectionTimeout=nil; tick(); beaconData.alive=false; tick()')
        text = lua.eval('table.concat(logs)')
        self.assertIn('unavailable_property=ConnectionTimeout', text)
        self.assertIn('removed', text)

    def test_new_object_is_discovered(self):
        lua = self.setup_runtime('Grace')
        lua.execute('''
            tick()
            beacon, beaconData = object("GameOnlineBeaconClient Transient.New", 4, {
                BeaconConnectionTimeout=5, BeaconConnectionInitialTimeout=15, ConnectionState=2,
            })
            notifications["/Script/OnlineSubsystemUtils.OnlineBeacon"](beacon)
            tick()
        ''')
        self.assertEqual(lua.eval('beaconData.BeaconConnectionTimeout'),60)

    def test_missing_hooks_retried_then_reported(self):
        lua = self.setup_runtime()
        lua.execute('RegisterHook=function() error("not available") end; for i=1,60 do tick() end')
        self.assertIn('hook_unavailable=', lua.eval('table.concat(logs)'))

    def test_policy_rejects_nonfinite_and_out_of_bounds(self):
        lua = self.setup_runtime()
        lua.execute('p=require("policy")')
        for expression in ['p.target(0/0,"Grace",60)', 'p.target(math.huge,"Grace",60)',
                           'p.target(10,"Grace",1000)', 'p.target(0,"Grace",60)',
                           'p.target(-1,"Grace",60)', 'p.target(10,"Observe",60)']:
            self.assertIsNone(lua.eval(expression)[0])

    def test_unknown_driver_observed_and_linked_driver_adjusted(self):
        lua = self.setup_runtime('Grace')
        lua.execute('''
            driverData.NetDriverName={ToString=function() return "CustomBeaconDriver_1" end}
            tick()
        ''')
        self.assertEqual(lua.eval('driverData.ConnectionTimeout'),10)
        self.assertIn('property=ConnectionTimeout value=10', lua.eval('table.concat(logs)'))
        lua.execute('beaconData.NetDriver=driver; tick()')
        self.assertEqual(lua.eval('driverData.ConnectionTimeout'),60)

    def test_receive_stall_resume_and_close_are_reported(self):
        lua = self.setup_runtime()
        lua.execute('''
            connection, connectionData=object("SteamNetConnection Transient.C", 5, {LastReceiveTime=10})
            beaconData.BeaconConnection=connection
            for i=1,5 do tick() end
            connectionData.LastReceiveTime=12
            tick()
            beaconData.ConnectionState=1
            tick()
        ''')
        text = lua.eval('table.concat(logs)')
        self.assertIn('receive_counter_unchanged_seconds=6',text)
        self.assertIn('receive_counter_resumed after_seconds=10',text)
        self.assertIn('receive_counter_age_at_state_change=2',text)
        self.assertEqual(lua.eval('connectionData.LastReceiveTime'),12)

    def test_new_connection_resets_receive_age(self):
        lua = self.setup_runtime()
        lua.execute('''
            connection=object("SteamNetConnection Transient.C", 5, {LastReceiveTime=10})
            beaconData.BeaconConnection=connection
            for i=1,5 do tick() end
            connection=object("SteamNetConnection Transient.D", 6, {LastReceiveTime=10})
            beaconData.BeaconConnection=connection
            beaconData.ConnectionState=2
            tick()
        ''')
        self.assertIn('receive_counter_age_at_state_change=0',lua.eval('table.concat(logs)'))

if __name__ == '__main__':
    unittest.main(verbosity=2)
