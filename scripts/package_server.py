"""Package an independent Windows server runtime, verify frozen app from extracted ZIP."""
from pathlib import Path
import hashlib,json,subprocess,tempfile,zipfile,sys
dist=Path(sys.argv[1]).resolve();out=Path(sys.argv[2]).resolve()
assert (dist/"SokuRankServer.exe").read_bytes()[:2]==b"MZ"
assert not out.exists()
with zipfile.ZipFile(out,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for p in sorted(dist.rglob("*")):
        if not p.is_file():continue
        rel=p.relative_to(dist)
        assert not p.is_symlink() and not getattr(p.lstat(),"st_file_attributes",0)&0x400
        assert not any(x.lower() in ("userdata","server-userdata","sessions","giuroll.dll","th123.exe","th123a.dat","th123b.dat","th123c.dat","score123.dat") for x in rel.parts)
        assert p.suffix.lower() not in (".sqlite",".db",".key",".pem")
        z.write(p,rel.as_posix())
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        z.extractall(root)
    report=root/"smoke.json"
    subprocess.run([str(root/"SokuRankServer.exe"),"--self-test",str(report)],check=True,timeout=90)
    data=json.loads(report.read_text())
    assert data=={"status":"pass","version":"0.27.0","loopback_tls":True,"udp_bound":True,"game_executed":False,"external_network_used":False}
    data["archive_sha256"]=hashlib.sha256(out.read_bytes()).hexdigest()
    (out.parent/"server-smoke.json").write_text(json.dumps(data,indent=2))
print(json.dumps(data))
