"""Use only your own freshly built archive; no remote download or deployment."""
from pathlib import Path
import sys,os,tempfile,subprocess,shutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sokurank import __version__
from sokurank.standalone import digest
from sokurank.recovery import read_json
from scripts.check_extracted import verify_and_extract

def validate_smoke(archive,report):
    d=read_json(report)
    expected=digest(archive)
    if (d.get("version")!=__version__ or d.get("status")!="pass" or
        d.get("stage")!="extracted_self_test_complete" or d.get("archive_sha256")!=expected):
        raise ValueError("Fresh extracted smoke test does not match ZIP")
    return expected

def start_local_trial(archive,report,root,*,runner=subprocess.Popen):
    if os.name!="nt":raise OSError("Windows required")
    archive=Path(archive).resolve(strict=True);root=Path(root).resolve()
    expected=validate_smoke(archive,report)
    root.mkdir(parents=True,exist_ok=True)
    dest=Path(tempfile.mkdtemp(prefix="trial-",dir=root))
    try:
        verify_and_extract(archive,dest)
        if digest(archive)!=expected:raise ValueError("ZIP changed")
        runner([str(dest/"SokuMatch.exe")],cwd=dest)
    except Exception:
        shutil.rmtree(dest,ignore_errors=True)
        raise
    return dest

if __name__=="__main__":
    if len(sys.argv)!=4:raise SystemExit("usage: start_local_trial.py ZIP SMOKE_JSON TRIAL_ROOT")
    try:
        start_local_trial(*sys.argv[1:])
        print("Launcher started from a new local trial folder. Select your own th123.exe.")
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        print("Trial launch failed:",type(exc).__name__)
        raise SystemExit(1)
