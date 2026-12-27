"""Frozen server runtime test, local-only and using ephemeral credentials."""
import json,socket,tempfile
from pathlib import Path
from .internet_room import create_room,parse_invite,remember_invite,load_invite,login_invite
from .server_admin import Manager
from .internet_lobby import InternetClient
from .settings import atomic_write
def free(kind):
    with socket.socket(socket.AF_INET,kind) as s:s.bind(("127.0.0.1",0));return s.getsockname()[1]
def smoke(out):
    import tkinter
    tkinter.Tcl()
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);room=create_room(root/"room","127.0.0.1",["Host","Guest"],free(socket.SOCK_STREAM),free(socket.SOCK_DGRAM))
        m=Manager();m.start(room,"127.0.0.1")
        try:
            p=room/"invite-01.json";i=parse_invite(p.read_bytes());ref=root/"ref.json"
            remember_invite(ref,p,i["fingerprint"]);s=login_invite(load_invite(ref))
            assert InternetClient(s).profile(s["token"])["rating"]==1500
            assert m.snapshot(room)["players"][0]["name"] in ("Host","Guest")
        finally:m.stop()
    atomic_write(out,json.dumps({"status":"pass","version":"0.27.0","loopback_tls":True,"udp_bound":True,"game_executed":False,"external_network_used":False}).encode())
