"""Optional read-only queue summary and one-shot Windows offer notification."""
import os
import re
import time

MAX_COUNT = 1000000
MAX_AGE = 8.0

class QueueActivity:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.counts = None
        self.received = 0.0

    def observe(self, response):
        # Missing fields on an older coordinator are NOT zero.
        value = response.get("queue_activity") if isinstance(response, dict) else None
        if (not isinstance(value, dict) or set(value) != {"ranked", "free"}
                or any(type(n) is not int or not 0 <= n <= MAX_COUNT for n in value.values())):
            self.counts = None
            return
        self.counts = dict(value)
        self.received = self.clock()

    def fields(self, connected):
        valid = connected and self.counts is not None and 0 <= self.clock()-self.received <= MAX_AGE
        return {"queue_ranked": self.counts["ranked"] if valid else "-",
                "queue_free": self.counts["free"] if valid else "-"}

def notify_windows(process):
    """Best-effort system sound and taskbar flash; no focus change or dialog."""
    if os.name != "nt" or process is None or process.poll() is not None:
        return
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except (OSError, RuntimeError):
        pass
    try:
        import ctypes as c
        from ctypes import wintypes as w
        user = c.WinDLL("user32", use_last_error=True)
        callback_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        class Flash(c.Structure):
            _fields_ = [("cbSize", w.UINT), ("hwnd", w.HWND), ("dwFlags", w.DWORD),
                        ("uCount", w.UINT), ("dwTimeout", w.DWORD)]
        user.EnumWindows.argtypes = [callback_type, w.LPARAM]
        user.EnumWindows.restype = w.BOOL
        user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
        user.GetWindowThreadProcessId.restype = w.DWORD
        user.IsWindowVisible.argtypes = [w.HWND]
        user.IsWindowVisible.restype = w.BOOL
        user.GetForegroundWindow.restype = w.HWND
        user.FlashWindowEx.argtypes = [c.POINTER(Flash)]
        user.FlashWindowEx.restype = w.BOOL
        windows = []
        @callback_type
        def collect(hwnd, _):
            pid = w.DWORD()
            if user.GetWindowThreadProcessId(hwnd, c.byref(pid)) and pid.value == process.pid and user.IsWindowVisible(hwnd):
                windows.append(hwnd)
            return True
        user.EnumWindows(collect, 0)
        if windows and user.GetForegroundWindow() not in windows and process.poll() is None:
            info = Flash(c.sizeof(Flash), windows[0], 2, 3, 0)  # FLASHW_TRAY, three flashes
            user.FlashWindowEx(c.byref(info))
    except (OSError, RuntimeError, ValueError, AttributeError):
        pass

class OfferNotifier:
    def __init__(self, notify=notify_windows):
        self.last_id = None
        self.notify = notify

    def offer(self, match_id, details, process):
        # Only an exact server-confirmed offer following a search. Never notify
        # for a stale/cancelled offer, demo, ordinary status refresh or recovery.
        if (not isinstance(match_id, str) or not re.fullmatch(r"[0-9a-f]{32}", match_id)
                or not isinstance(details, dict) or details.get("state") != "offered"
                or match_id == self.last_id):
            return False
        self.last_id = match_id
        try:
            self.notify(process)
        except Exception:
            # Notification is supplementary. It cannot interrupt matchmaking.
            pass
        return True
