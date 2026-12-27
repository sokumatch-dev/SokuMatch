"""Verify and smoke-test a freshly built local experimental Windows ZIP.
No network, no th123.exe, no user settings. Never run an untrusted ZIP.
"""
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import hashlib, json, os, stat, subprocess, sys, zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sokurank import __version__
from sokurank.recovery import write_json,read_json
from sokurank.standalone import digest

def safe_name(name):
    p=PurePosixPath(name)
    reserved={"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}
    return bool(name and not p.is_absolute() and p.as_posix()==name and all(
        q not in (".","..") and not any(c in q for c in '<>:"|?*\\') and not any(ord(c)<32 for c in q)
        and not q.endswith((".", " ")) and q.split(".")[0].upper() not in reserved for q in p.parts))

def verify_and_extract(archive,dest):
    dest=Path(dest)
    if any(dest.iterdir()):raise ValueError("extract destination not empty")
    with zipfile.ZipFile(archive) as z:
        infos=z.infolist()
        if len(infos)>20000 or sum(i.file_size for i in infos)>1024**3:raise ValueError("ZIP exceeds limits")
        names=[i.filename for i in infos]
        if len({n.casefold() for n in names})!=len(names):raise ValueError("duplicate ZIP entry")
        for i in infos:
            if not safe_name(i.filename) or i.is_dir() or stat.S_ISLNK(i.external_attr>>16) or i.flag_bits&1:raise ValueError("unsafe ZIP entry")
        manifest_info=z.getinfo("manifest.json")
        if manifest_info.file_size>4*1024**2:raise ValueError("manifest too large")
        manifest=json.loads(z.read(manifest_info))
        if manifest.get("version")!=__version__ or manifest.get("experimental") is not True:raise ValueError("manifest version mismatch")
        files=manifest["files"]
        entries={x["path"]:x for x in files}
        if len(entries)!=len(files) or set(entries)!=(set(names)-{"manifest.json"}):raise ValueError("manifest entries mismatch")
        if "SokuMatch.exe" not in entries:raise ValueError("launcher missing")
        for name,entry in entries.items():
            info=z.getinfo(name)
            if type(entry["size"]) is not int or entry["size"]!=info.file_size:raise ValueError("file size mismatch")
            target=dest.joinpath(*PurePosixPath(name).parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            h=hashlib.sha256()
            with z.open(info) as src,target.open("xb") as out:
                for chunk in iter(lambda:src.read(1024*1024),b""):
                    h.update(chunk);out.write(chunk)
            if h.hexdigest()!=entry["sha256"]:raise ValueError("file hash mismatch")
        return len(entries)

def check(archive,report,*,runner=subprocess.run):
    result={"schema":1,"version":__version__,"status":"fail","game_executed":False,"network_used":False,"release_validated":False}
    try:
        if os.name!="nt":raise OSError("Windows required")
        before=digest(archive)
        with TemporaryDirectory(prefix="SokuRank-smoke-") as tmp:
            root=Path(tmp);extracted=root/"extracted";extracted.mkdir()
            result["verified_files"]=verify_and_extract(archive,extracted)
            fresh=root/"fresh-self-test.json"
            result["stage"]="frozen_self_test"
            completed=runner([str(extracted/"SokuMatch.exe"),"--self-test",str(fresh)],cwd=extracted,timeout=90,check=False)
            if completed.returncode!=0:raise ValueError("extracted self-test exit failed")
            expected={"schema":1,"version":__version__,"status":"pass","native_exports":True,"runtime_imports":True}
            if read_json(fresh)!=expected:raise ValueError("fresh extracted smoke failed")
            if digest(archive)!=before:raise ValueError("ZIP changed during smoke test")
            result.update(status="pass",stage="extracted_self_test_complete",archive_sha256=before)
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile,subprocess.SubprocessError) as exc:
        result["error_type"]=type(exc).__name__
    write_json(report,result)
    return result

if __name__=="__main__":
    if len(sys.argv)!=3:raise SystemExit("usage: check_extracted.py ZIP REPORT")
    r=check(sys.argv[1],sys.argv[2]);print(json.dumps(r));raise SystemExit(0 if r["status"]=="pass" else 1)
