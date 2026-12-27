"""Generate the native UI version from the actual package version."""
import re
import sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from sokurank import __version__,display_version
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",__version__):
    raise SystemExit("invalid release version")
(root/"native/version_text.hpp").write_text(
    '#pragma once\ninline constexpr wchar_t SOKUMATCH_VERSION_TEXT[]=L"v'+display_version()+'";\n',
    encoding="ascii")
