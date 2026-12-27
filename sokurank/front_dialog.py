"""Windows launcher dialogs: foreground only for the lifetime of the prompt."""
import os
import ctypes
from tkinter import messagebox as _tk_messagebox, filedialog as _tk_filedialog

MB_TOPMOST=0x40000
MB_SETFOREGROUND=0x10000
MB_TASKMODAL=0x2000

def flags(kind,default=None):
    kinds={"showinfo":0x40,"showwarning":0x30,"showerror":0x10,
           "askyesno":0x04|0x20,"askyesnocancel":0x03|0x20}
    s=kinds[kind]|MB_TOPMOST|MB_SETFOREGROUND|MB_TASKMODAL
    if default=="no":s|=0x100
    elif default=="cancel" and kind=="askyesnocancel":s|=0x200
    return s

def _native(kind,title,message,default=None):
    # No foreign-process window ownership: the game retains its own lifecycle.
    # Task-modal disables this launcher's windows only while the prompt runs.
    api=ctypes.windll.user32.MessageBoxW
    api.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint]
    api.restype=ctypes.c_int
    result=api(None,str(message),str(title),flags(kind,default))
    if kind=="askyesno":return result==6
    if kind=="askyesnocancel":return True if result==6 else False if result==7 else None
    return "ok" if result==1 else None

class FrontMessages:
    def __getattr__(self,name):
        if name not in ("showinfo","showwarning","showerror","askyesno","askyesnocancel"):
            raise AttributeError(name)
        def show(title,message,**kw):
            if os.name=="nt":return _native(name,title,message,kw.get("default"))
            return getattr(_tk_messagebox,name)(title,message,**kw)
        return show

class FrontFiles:
    def askopenfilename(self,**kw):
        return self._file("askopenfilename",**kw)

    def asksaveasfilename(self,**kw):
        return self._file("asksaveasfilename",**kw)

    def _file(self,name,**kw):
        dialog=getattr(_tk_filedialog,name)
        if os.name!="nt":return dialog(**kw)
        import tkinter as tk
        owner=kw.get("parent") or tk._default_root
        if owner is None:return dialog(**kw)
        previous=owner.attributes("-topmost")
        try:
            owner.attributes("-topmost",True)
            owner.update_idletasks()
            kw["parent"]=owner
            return dialog(**kw)
        finally:
            try:owner.attributes("-topmost",previous)
            except tk.TclError:pass

messagebox=FrontMessages()
filedialog=FrontFiles()
