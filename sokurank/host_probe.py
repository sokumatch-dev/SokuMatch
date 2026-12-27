"""Bounded host detection; failures are diagnostic, not a direct-route veto."""
import socket,re,time
from .matchmaking import MatchError
PORT=10800
def check(lobby,token,server_ip,diagnostics=None):
    def report(value):
        if diagnostics is not None:diagnostics["host_probe"]=value
    report("checking")
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as local:
            try:local.bind(("127.0.0.1",10801))
            except OSError:report("local_port_busy");return None
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            try:sock.bind(("0.0.0.0",PORT))
            except OSError:report("host_port_busy");return None
            for _ in range(2):
                if not lobby.host_check(token).get("attempted"):
                    report("server_declined");return None
                end=time.monotonic()+1.5
                while time.monotonic()<end:
                    sock.settimeout(max(.01,end-time.monotonic()))
                    try:data,addr=sock.recvfrom(96)
                    except socket.timeout:break
                    if addr[0]==server_ip and re.fullmatch(rb"SMHOST1:[a-f0-9]{32}",data):
                        report("verified");return data[8:].decode("ascii")
            report("timeout")
    except (OSError,MatchError,ValueError,AttributeError):report("error")
    return None
