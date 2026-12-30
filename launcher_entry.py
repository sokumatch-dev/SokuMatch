import sys
from pathlib import Path
if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--apply-inplace":
        from sokurank.inplace_update import run
        sys.exit(run(sys.argv[2]))
    elif len(sys.argv)==3 and sys.argv[1]=="--self-test":
        from sokurank.buildcheck import self_test
        from sokurank.standalone import ROOT,VENDOR
        base=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT
        try:self_test(base,VENDOR,Path(sys.argv[2]))
        except Exception as exc:
            from sokurank.settings import atomic_write
            import json
            atomic_write(Path(sys.argv[2]),json.dumps({"status":"fail","error":type(exc).__name__}).encode())
            sys.exit(1)
    elif sys.argv[1:]==["--repair-swrstoys"]:
        from sokurank.ini_repair import main
        main()
    elif sys.argv[1:]==["--lan-host"]:
        from sokurank.lan_host_gui import main
        main()
    else:
        if getattr(sys,"frozen",False) and "--ranked-test" not in sys.argv[1:]:
            from sokurank.package_layout import hide_metadata
            from sokurank.inplace_update import cleanup_previous,cleanup_finished_helpers
            package=Path(sys.executable).resolve().parent
            cleanup_previous(package)
            cleanup_finished_helpers()
            hide_metadata(package)
        from sokurank.launcher_gui import main
        main()
