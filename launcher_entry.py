import sys
from pathlib import Path
if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--self-test":
        from sokurank.buildcheck import self_test
        from sokurank.standalone import ROOT,VENDOR
        base=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT
        try:self_test(base,VENDOR,Path(sys.argv[2]))
        except Exception as exc:
            from sokurank.settings import atomic_write
            import json
            atomic_write(Path(sys.argv[2]),json.dumps({"status":"fail","error":type(exc).__name__}).encode())
            sys.exit(1)
    else:
        # Only local MOD diagnostics. Ignore all other entry modes, fail closed.
        if sys.argv[1:] not in ([],["--setup"],["--setup","--mod-safe"]):
            sys.exit("MOD compatibility trial: local setup only")
        sys.argv.append("--mod-compat-test")
        from sokurank.launcher_gui import main
        main()
