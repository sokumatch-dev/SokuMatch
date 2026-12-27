import sys,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sokurank.buildcheck import pe_info
from sokurank.giuroll_live import EXPORTS
from sokurank.standalone import digest
p=Path(sys.argv[1]);root=Path(__file__).resolve().parents[1]
machine,exports=pe_info(p)
if machine!=0x14c or not EXPORTS|{"Initialize","InitializeByLoader","CheckVersion","getVersionString","is_likely_desynced"}<=exports:raise ValueError("Missing patched exports")
shutil.copyfile(p,root/"vendor/giuroll/giuroll-live.dll")
(root/"sokurank/giuroll_live_pin.py").write_text("LIVE_SHA256 = "+repr(digest(p))+"\n",encoding="ascii")
