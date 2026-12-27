from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sokurank.buildcheck import verify_native
verify_native(Path(sys.argv[1]),Path("vendor/giuroll"))
print("Native x86 exports and pinned Giuroll verified")

from sokurank import display_version
for dll in ("d3d9.dll","SokuRankModule.dll"):
    if ("v"+display_version()+"\0").encode("utf-16le") not in (Path(sys.argv[1])/dll).read_bytes():
        raise SystemExit("Version text missing in "+dll)
print("Native version labels verified")
