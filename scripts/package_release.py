"""Validate a local Windows onedir build and create a private ZIP; no uploads."""
from pathlib import Path
import hashlib,json,struct,zipfile,argparse,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sokurank.standalone import GIUROLL_SHA256
from sokurank import __version__
GUIDE_FILES=("README.txt","README.en.txt","README.zh-CN.txt",
             "困ったときは.txt","Troubleshooting.en.txt","Troubleshooting.zh-CN.txt")
def sha256(p):
    with Path(p).open("rb") as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def pe_machine(path):
    with Path(path).open("rb") as f:
        head=f.read(64)
        if len(head)!=64 or head[:2]!=b"MZ":raise ValueError("invalid PE")
        offset=struct.unpack_from("<I",head,60)[0]
        if not 64<=offset<=16*1024*1024:raise ValueError("invalid PE offset")
        f.seek(offset);hdr=f.read(6)
        if len(hdr)!=6 or hdr[:4]!=b"PE\0\0":raise ValueError("invalid PE signature")
        return struct.unpack_from("<H",hdr,4)[0]
def package(dist,out,giuroll_digest=GIUROLL_SHA256,*,strict=True):
    dist=Path(dist).resolve(strict=True);out=Path(out).resolve()
    if dist==out or dist in out.parents:raise ValueError("ZIP must be outside distribution")
    if pe_machine(dist/"SokuMatch.exe") not in (0x14c,0x8664):raise ValueError("Windows launcher required")
    if pe_machine(dist/"build"/"d3d9.dll")!=0x14c:raise ValueError("x86 D3D9 proxy required")
    if pe_machine(dist/"build"/"SokuRankModule.dll")!=0x14c:raise ValueError("x86 SWRSToys module required")
    vendor=dist/"_internal"/"vendor"/"giuroll"
    if not vendor.exists():vendor=dist/"vendor"/"giuroll"
    if sha256(vendor/"giuroll.dll")!=giuroll_digest or pe_machine(vendor/"giuroll.dll")!=0x14c:raise ValueError("Giuroll validation failed")
    for p in (vendor/"giuroll-default.ini",*(dist/name for name in GUIDE_FILES),dist/"licenses"/"TENSOKUKAN_LICENSE.txt",dist/"licenses"/"INGAMEHOSTLIST_LICENSE.txt",dist/"licenses"/"LICENSE-giuroll.txt",dist/"licenses"/"SOKULIB_LICENSE.txt"):
        if not p.is_file():raise ValueError("missing distribution file: "+p.name)
    if strict:
        for name in ("OPEN_SETUP.bat","MOD_SAFE.bat","DISCORD_LOGIN.bat","Repair-SWRSToys.bat"):
            if not (dist/"tools"/name).is_file():raise ValueError("missing troubleshooting tool: "+name)
        if {x.name for x in dist.iterdir() if x.is_file()}!={"SokuMatch.exe",*GUIDE_FILES}:
            raise ValueError("unexpected user-facing root files")
        from sokurank.buildcheck import verify_native
        verify_native(dist/"build",vendor)
        smoke=json.loads((dist/"build"/"build-self-test.json").read_text(encoding="utf-8"))
        if smoke!={"schema":1,"version":__version__,"status":"pass","native_exports":True,"runtime_imports":True}:raise ValueError("Frozen self-test missing or failed")
    manifest=dist/"manifest.json"
    files=[]
    for p in sorted(dist.rglob("*")):
        if p.is_symlink() or getattr(p.lstat(),"st_file_attributes",0)&0x400:raise ValueError("symlink/reparse not allowed")
        if not p.is_file() or p==manifest:continue
        rel=p.relative_to(dist);name=p.name.lower()
        if name in ("th123.exe","th123a.dat","th123b.dat","th123c.dat","score123.dat","config123.ini","configex123.ini","swrstoys.ini","windowresizer.dll","windowresizer.ini","swrstoys.dll","update-config.json","previous-release.json") or p.suffix.lower() in (".pem",".sqlite",".sqlite3",".db",".key",".pfx",".p12",".env") or any(q.lower() in ("userdata","sessions",".git","updates") for q in rel.parts):
            raise ValueError("prohibited distribution file: "+str(rel))
        files.append({"path":rel.as_posix(),"size":p.stat().st_size,"sha256":sha256(p)})
    manifest.write_text(json.dumps({"version":__version__,"experimental":True,"files":files},indent=2)+"\n",encoding="utf-8")
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists():raise FileExistsError("remove previous ZIP explicitly")
    with zipfile.ZipFile(out,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        order={name:i for i,name in enumerate(("SokuMatch.exe",*GUIDE_FILES))}
        for item in sorted(files,key=lambda i: (order.get(i["path"],len(order)),i["path"])):z.write(dist/item["path"],item["path"])
        z.write(manifest,"manifest.json")
    with zipfile.ZipFile(out) as z:
        bad=z.testzip()
        if bad:raise ValueError("ZIP CRC failed")
        for item in files:
            with z.open(item["path"]) as f:
                h=hashlib.sha256()
                for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
                if h.hexdigest()!=item["sha256"]:raise ValueError("ZIP hash mismatch")
    return sha256(out)
def main():
    p=argparse.ArgumentParser();p.add_argument("dist");p.add_argument("out");a=p.parse_args()
    result=package(a.dist,a.out,strict=True);print("SHA256",result)
    Path(a.out+".sha256").write_text(result+"  "+Path(a.out).name+"\n",encoding="ascii")
if __name__=="__main__":main()
