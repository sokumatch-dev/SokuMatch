"""Conservative local host-ready observation, no network packets sent to game port."""
import ctypes as C,os,socket,struct,time
from pathlib import Path
from .connection import uid
# Microsoft IP Helper GetExtendedUdpTable(AF_INET, UDP_TABLE_OWNER_PID).
def windows_udp_rows():
    if os.name!="nt":raise OSError("Windows UDP owner table unavailable")
    api=C.WinDLL("iphlpapi").GetExtendedUdpTable
    api.argtypes=[C.c_void_p,C.POINTER(C.c_uint32),C.c_int,C.c_uint32,C.c_int,C.c_uint32]
    api.restype=C.c_uint32
    size=C.c_uint32(0)
    if api(None,C.byref(size),0,2,1,0)!=122:raise OSError("UDP table size unavailable")
    for _ in range(3):
        if not 4<=size.value<=16*1024*1024:raise OSError("UDP table size invalid")
        buf=C.create_string_buffer(size.value)
        code=api(buf,C.byref(size),0,2,1,0)
        if code==122:continue
        if code!=0:raise OSError("UDP table unavailable")
        return parse_udp_table(buf.raw[:size.value])
    raise OSError("UDP table changed repeatedly")

def parse_udp_table(raw):
    if len(raw)<4:raise ValueError("short UDP table")
    n=struct.unpack_from("<I",raw)[0]
    if n>(len(raw)-4)//12:raise ValueError("truncated UDP table")
    out=[]
    for pos in range(4,4+n*12,12):
        ip=socket.inet_ntoa(raw[pos:pos+4])
        port=struct.unpack_from("!H",raw,pos+4)[0]
        pid=struct.unpack_from("<I",raw,pos+8)[0]
        out.append((ip,port,pid))
    return out

class HostReady:
    def __init__(self,folder,pid,rows=windows_udp_rows,clock=time.time):
        self.folder=Path(folder);self.pid=pid;self.rows=rows;self.clock=clock
        self.request=None;self.clear=False;self.count=0
    def bound(self,t):
        return any(port==t.game_port and ip in ("0.0.0.0",t.host_ip) and pid==self.pid for ip,port,pid in self.rows())
    def prepare(self,t):
        # Refuse pre-existing socket ownership or unavailable table.
        self.request=t.request_id;self.count=0
        try:self.clear=not self.bound(t)
        except (OSError,ValueError):self.clear=False
        return self.clear
    def observed(self,t):
        if not self.clear or self.request!=t.request_id:return False
        try:
            with (self.folder/"host-menu-status.txt").open("rb") as f:raw=f.read(129)
            fields=raw.decode("ascii").splitlines()
            if len(fields)!=4 or fields[:3]!=["SRHOST1",t.request_id,"host_menu"] or not 0<=self.clock()-int(fields[3])<=3 or not self.bound(t):
                self.count=0;return False
        except (OSError,ValueError,UnicodeError):self.count=0;return False
        self.count=min(3,self.count+1)
        return self.count>=3
