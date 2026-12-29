"""Windows-only adapter derived from Tensokukan Rev.14 offsets.
ReadProcessMemory only; no injection, writes, sockets or game commands.
"""
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import hashlib
from .engine import Sample, BATTLE

class ReadError(Exception):
    pass

class WinReader:
    def __init__(self, game_exe, expected_hash, compatibility, expected_pid=None):
        if os.name != "nt":
            raise OSError("Live observation requires Windows")
        self.path = Path(game_exe).resolve(strict=True)
        if self.path.name.lower() != "th123.exe":
            raise ValueError("Select th123.exe")
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        if digest != expected_hash.lower():
            raise ValueError("Game SHA-256 differs; refused to attach")
        self.digest = digest
        self.compatibility = compatibility
        self.expected_pid=expected_pid
        self.k = C.WinDLL("kernel32",use_last_error=True)
        self.u = C.WinDLL("user32",use_last_error=True)
        self.u.FindWindowW.argtypes = [W.LPCWSTR,W.LPCWSTR]
        self.u.FindWindowW.restype = W.HWND
        self.u.GetWindowThreadProcessId.argtypes = [W.HWND,C.POINTER(W.DWORD)]
        self.u.GetWindowThreadProcessId.restype = W.DWORD
        self.k.OpenProcess.argtypes = [W.DWORD,W.BOOL,W.DWORD]
        self.k.OpenProcess.restype = W.HANDLE
        self.k.CloseHandle.argtypes = [W.HANDLE]
        self.k.CloseHandle.restype = W.BOOL
        self.k.QueryFullProcessImageNameW.argtypes = [W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)]
        self.k.QueryFullProcessImageNameW.restype = W.BOOL
        self.k.ReadProcessMemory.argtypes = [W.HANDLE,C.c_void_p,C.c_void_p,C.c_size_t,C.POINTER(C.c_size_t)]
        self.k.ReadProcessMemory.restype = W.BOOL
        self.k.WaitForSingleObject.argtypes = [W.HANDLE,W.DWORD]
        self.k.WaitForSingleObject.restype = W.DWORD
        self.h = None
        self.pid = None

    def close(self):
        if self.h:
            self.k.CloseHandle(self.h)
        self.h = None
        self.pid = None

    def attach(self):
        pid = W.DWORD(self.expected_pid or 0)
        if self.expected_pid is None:
            hwnd = self.u.FindWindowW("th123_110a",None)
            if not hwnd or not self.u.GetWindowThreadProcessId(hwnd,C.byref(pid)):
                return False
        # PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
        h = self.k.OpenProcess(0x00101010,False,pid.value)
        if not h:
            raise ReadError("Cannot open game read-only; do not run as administrator automatically")
        self.h = h
        self.pid = pid.value
        try:
            buf = C.create_unicode_buffer(32768)
            size = W.DWORD(len(buf))
            if not self.k.QueryFullProcessImageNameW(h,0,buf,C.byref(size)):
                raise ReadError("Cannot verify process path")
            if os.path.normcase(str(Path(buf.value).resolve())) != os.path.normcase(str(self.path)):
                raise ReadError("Process path does not match selected game")
            # Reject relocated base / non-PE memory. Exact binary hash is user pinned,
            # not an upstream whitelist or proof of compatibility.
            if self.read(0x400000,2) != b"MZ":
                raise ReadError("Expected fixed game image base not available")
            # Match the actual loaded header to selected file's header prefix.
            with self.path.open("rb") as f:
                disk = f.read(64)
            if self.read(0x400000,len(disk)) != disk:
                raise ReadError("Memory header mismatch")
            return True
        except Exception:
            self.close()
            raise

    def read(self, addr, size):
        if not self.h or not 0x10000 <= addr <= 0xffffffff-size or not 1<=size<=64:
            raise ReadError("Invalid read")
        buf = C.create_string_buffer(size)
        n = C.c_size_t()
        if not self.k.ReadProcessMemory(self.h,C.c_void_p(addr),buf,size,C.byref(n)) or n.value!=size:
            raise ReadError("Read failed")
        return buf.raw

    def u32(self,addr):
        return int.from_bytes(self.read(addr,4),"little")
    def byte(self,addr):
        return self.read(addr,1)[0]
    def profile(self,net,offset):
        return self.read(net+offset,32).split(b"\0",1)[0].decode("cp932",errors="replace")
    def sample(self):
        if self.h and self.k.WaitForSingleObject(self.h,0)!=258:
            self.close()
            return None
        if not self.h and not self.attach():
            return None
        scene = self.u32(0x008A0044)
        comm = self.u32(0x00898690)
        if scene not in BATTLE or comm != BATTLE[scene]:
            return Sample(scene,comm)
        bm = self.u32(0x0047579C if self.compatibility=="giuroll-hagb" else 0x008985E4)
        mode = self.u32(bm+0x88)
        lc,rc = self.u32(bm+0x0c),self.u32(bm+0x10)
        lid,rid = self.u32(0x00899D10),self.u32(0x00899D30)
        lw,rw = self.byte(lc+0x573),self.byte(rc+0x573)
        net = self.u32(0x008986A0)
        ln,rn = self.profile(net,4),self.profile(net,0x24)
        # Multi-read snapshot is not atomic; discard if scene/role/KO changes.
        if (scene,comm,bm,mode,lw,rw) != (self.u32(0x008A0044),self.u32(0x00898690),
                self.u32(0x0047579C if self.compatibility=="giuroll-hagb" else 0x008985E4),
                self.u32(bm+0x88),self.byte(lc+0x573),self.byte(rc+0x573)):
            raise ReadError("Snapshot changed during read")
        if (lc,rc,lid,rid,net)!=(self.u32(bm+0x0c),self.u32(bm+0x10),self.u32(0x00899D10),self.u32(0x00899D30),self.u32(0x008986A0)):
            raise ReadError("Battle identity changed during read")
        return Sample(scene,comm,mode,lid,rid,lw,rw,ln,rn,(bm,lc,rc))
