"""Keep metadata at the v0.43 updater-compatible locations, hidden on Windows."""
from pathlib import Path
import os
def hide_metadata(root):
    if os.name!="nt":return
    import ctypes
    from ctypes import wintypes
    get=ctypes.windll.kernel32.GetFileAttributesW
    get.argtypes=[wintypes.LPCWSTR];get.restype=wintypes.DWORD
    set_=ctypes.windll.kernel32.SetFileAttributesW
    set_.argtypes=[wintypes.LPCWSTR,wintypes.DWORD];set_.restype=wintypes.BOOL
    for name in ("manifest.json","release-receipt.json"):
        path=Path(root)/name
        if path.is_symlink() or not path.is_file():continue
        attr=get(str(path))
        if attr!=0xffffffff and not attr&0x400:set_(str(path), (attr&~0x80)|2)
