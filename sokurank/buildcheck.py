"""Offline PE/export and frozen launcher self-test, no game or network needed."""
from pathlib import Path
import struct, sys, json
from .standalone import GIUROLL_SHA256, digest
from . import __version__

def pe_info(path):
    path=Path(path)
    if path.stat().st_size>128*1024*1024:raise ValueError("PE too large")
    data=path.read_bytes()
    def u16(i):return struct.unpack_from("<H",data,i)[0]
    def u32(i):return struct.unpack_from("<I",data,i)[0]
    if len(data)<64 or data[:2]!=b"MZ":raise ValueError("invalid MZ")
    off=u32(60)
    if off<64 or off+24>len(data) or data[off:off+4]!=b"PE\0\0":raise ValueError("invalid PE")
    machine=u16(off+4);count=u16(off+6);opt_size=u16(off+20);opt=off+24
    if not 1<=count<=96 or opt+opt_size+40*count>len(data):raise ValueError("invalid sections")
    magic=u16(opt)
    dirs=opt+(96 if magic==0x10b else 112 if magic==0x20b else 1000000)
    if dirs+8>opt+opt_size:raise ValueError("invalid optional header")
    sections=[]
    for i in range(count):
        p=opt+opt_size+i*40;va=u32(p+12);rawsize=u32(p+16);raw=u32(p+20)
        if raw+rawsize>len(data):raise ValueError("truncated section")
        sections.append((va,rawsize,raw))
    def at(rva,length):
        for va,n,raw in sections:
            if va<=rva and rva-va+length<=n:return raw+rva-va
        raise ValueError("invalid RVA")
    names=set();export=u32(dirs)
    if export:
        e=at(export,40);n=u32(e+24)
        if n>8192:raise ValueError("too many exports")
        if n:
            table=at(u32(e+32),4*n)
            for i in range(n):
                p=at(u32(table+4*i),1);end=data.find(b"\0",p,min(len(data),p+256))
                if end<0:raise ValueError("invalid export name")
                names.add(data[p:end].decode("ascii"))
    return machine,names

def verify_native(base,vendor):
    base=Path(base);vendor=Path(vendor)
    requirements={base/"d3d9.dll":{"Direct3DCreate9"},base/"SokuRankModule.dll":{"Initialize","CheckVersion"},
                  vendor/"giuroll.dll":{"Initialize","InitializeByLoader","CheckVersion","getVersionString","is_likely_desynced"}}
    for path,want in requirements.items():
        machine,names=pe_info(path)
        if machine!=0x14c or not want<=names:raise ValueError("x86/export validation failed: "+path.name)
    if digest(vendor/"giuroll.dll")!=GIUROLL_SHA256:raise ValueError("Giuroll hash mismatch")
    from .giuroll_live import LIVE_SHA256,EXPORTS,select
    if LIVE_SHA256:
        path,_=select(vendor)
        machine,exports=pe_info(path)
        if machine!=0x14c or not EXPORTS|requirements[vendor/"giuroll.dll"]<=exports:raise ValueError("Live Giuroll ABI mismatch")
    if not (vendor/"giuroll-default.ini").is_file():raise ValueError("Giuroll INI missing")
    return True

def self_test(package,vendor,out):
    from .settings import render_ini,NetworkSettings
    import tkinter,ssl,cryptography
    verify_native(Path(package)/"build",vendor)
    render_ini((Path(vendor)/"giuroll-default.ini").read_bytes(),NetworkSettings())
    # No GUI display, authentication, network or game execution.
    tkinter.Tcl()
    # Exercise packaged crypto, room database and invitation parser offline.
    import tempfile
    from .lan_room import create_room, parse_invite
    with tempfile.TemporaryDirectory() as d:
        room=create_room(Path(d)/"room","192.168.250.10","192.168.250.11","Host","Guest")
        guest=parse_invite((room/"guest-invite.json").read_bytes())
        if guest["name"]!="Guest":raise ValueError("LAN invite smoke failed")
    from .internet_room import create_room as create_online_room,parse_invite as parse_online
    with tempfile.TemporaryDirectory() as d:
        room=create_online_room(Path(d)/"room","127.0.0.1",["Host","Guest"])
        guest=parse_online((room/"invite-02.json").read_bytes())
        if guest["name"]!="Guest":raise ValueError("Internet invite smoke failed")
    from .discord_account import account_valid,AccountError
    assert account_valid({"server":"S09","valid":True}) is True
    assert account_valid({"server":"S09","valid":False}) is False
    try:account_valid({"server":"S99","valid":True})
    except AccountError:pass
    else:raise ValueError("unknown account version accepted")
    result={"schema":1,"version":__version__,"status":"pass","native_exports":True,"runtime_imports":True}
    from .settings import atomic_write
    atomic_write(out,json.dumps(result).encode("utf-8"))
    return result
