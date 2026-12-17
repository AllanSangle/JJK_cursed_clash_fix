"""Read-only verification for the exact inspected Windows executable.

This diagnostic is optional and never needed to install or run the mod.
"""
import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
from pathlib import Path
import struct
import sys

EXPECTED_SHA256 = 'd12ee78171007e841008a8de41d29148c3a29125fd9f488d64f895120b3b804d'


def verify(pid):
    if sys.platform != 'win32' or c.sizeof(c.c_void_p) != 8:
        raise RuntimeError('Use 64-bit Python on Windows.')
    kernel = c.WinDLL('kernel32', use_last_error=True)
    psapi = c.WinDLL('psapi', use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    kernel.QueryFullProcessImageNameW.restype = w.BOOL
    kernel.ReadProcessMemory.argtypes = [w.HANDLE, c.c_void_p, c.c_void_p, c.c_size_t, c.POINTER(c.c_size_t)]
    kernel.ReadProcessMemory.restype = w.BOOL
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.CloseHandle.restype = w.BOOL
    psapi.EnumProcessModulesEx.argtypes = [w.HANDLE, c.POINTER(w.HMODULE), w.DWORD, c.POINTER(w.DWORD), w.DWORD]
    psapi.EnumProcessModulesEx.restype = w.BOOL
    # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ. No write/injection rights.
    handle = kernel.OpenProcess(0x0400 | 0x0010, False, pid)
    if not handle:
        raise c.WinError(c.get_last_error())

    def read(address, size):
        if not address:
            raise RuntimeError('Null object pointer; retry in a stable main menu.')
        buffer = c.create_string_buffer(size)
        count = c.c_size_t()
        if not kernel.ReadProcessMemory(handle, address, buffer, size, c.byref(count)) or count.value != size:
            raise c.WinError(c.get_last_error())
        return buffer.raw

    def u64(address):
        return struct.unpack('<Q', read(address, 8))[0]

    def fname(obj, base):
        index = struct.unpack('<I', read(obj + 0x18, 4))[0]
        block = u64(base + 0x6413BC0 + 0x10 + (index >> 16) * 8)
        entry = block + (index & 0xFFFF) * 2
        header = struct.unpack('<H', read(entry, 2))[0]
        length = header >> 6
        if not 0 < length <= 1024:
            raise RuntimeError('Invalid FName length; cannot verify the object.')
        wide = bool(header & 1)
        return read(entry + 2, length * (2 if wide else 1)).decode('utf-16-le' if wide else 'utf-8')

    try:
        buffer = c.create_unicode_buffer(32768)
        size = w.DWORD(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, c.byref(size)):
            raise c.WinError(c.get_last_error())
        executable = Path(buffer.value)
        if executable.name.lower() != 'jujutsu kaisen cc.exe':
            raise RuntimeError('PID is not Jujutsu Kaisen CC.exe; no memory was read.')
        with executable.open('rb') as source:
            digest = hashlib.sha256()
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(chunk)
        if digest.hexdigest() != EXPECTED_SHA256:
            raise RuntimeError('Unsupported executable hash; no memory was read.')
        modules = (w.HMODULE * 1024)()
        needed = w.DWORD()
        if not psapi.EnumProcessModulesEx(handle, modules, c.sizeof(modules), c.byref(needed), 0x03):
            raise c.WinError(c.get_last_error())
        base = modules[0]
        if not base:
            raise RuntimeError('Could not locate the executable base address.')
        index, serial = struct.unpack('<ii', read(base + 0x637D0E8, 8))
        count = struct.unpack('<i', read(base + 0x64D6CF4, 4))[0]
        if not serial or not 0 <= index < count:
            raise RuntimeError('No valid game-instance singleton; retry at the main menu.')
        chunks = u64(base + 0x64D6CE0)
        chunk = u64(chunks + (index // 65536) * 8)
        item = read(chunk + (index % 65536) * 24, 24)
        instance, flags, _, actual_serial = struct.unpack_from('<Qiii', item)
        if serial != actual_serial or flags & 0x30200000:
            raise RuntimeError('Stale game-instance reference; retry at the main menu.')
        instance_class = fname(u64(instance + 0x10), base)
        instance_flags = struct.unpack('<I', read(instance + 8, 4))[0]
        if instance_class != 'AbramsGameInstance' or instance_flags & 0x10:
            raise RuntimeError('Unexpected singleton class or class-default object.')
        manager = u64(instance + 0x268)
        result = {'exe_sha256': EXPECTED_SHA256, 'singleton_class': instance_class,
                  'serial_matches': True, 'debug_manager_present': bool(manager)}
        if not manager:
            result['verified_enabled'] = False
            return result
        manager_class = fname(u64(manager + 0x10), base)
        if manager_class != 'GameDebugManager':
            raise RuntimeError('Unexpected debug-manager class; flag not read.')
        value, snapshot = read(manager + 0x776, 2)
        result.update(debug_manager_class=manager_class, NoOutOfSyncError=value,
                      adjacent_snapshot=snapshot, verified_enabled=value == 1)
        return result
    finally:
        kernel.CloseHandle(handle)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int, required=True, help='Current game process ID from Task Manager')
    args = parser.parse_args()
    try:
        result = verify(args.pid)
        print(json.dumps(result, indent=2))
        sys.exit(0 if result['verified_enabled'] else 2)
    except (OSError, RuntimeError, ValueError) as error:
        print(f'Could not verify: {error}', file=sys.stderr)
        sys.exit(1)
