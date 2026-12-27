"""Dedicated isolated preview entry. Never starts the production launcher.
This file is for a validation-only branch, NOT the normal release.
"""
import base64
import hashlib
import json
import os
import re
import stat
import sys
import time
from pathlib import Path, PurePosixPath

from sokurank import __version__

PREVIEW_KEY = "+LXvUEpmzP8+2yOIIYMBTYz+CCqQyAFBAo//cK4NDcM="
CHANNEL = "prerelease-validation"
AUDIENCE = "SokuMatch-isolated-test"
AUTH = "preview-authorization.json"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def safe_file(path):
    st = path.lstat()
    if path.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400 or not stat.S_ISREG(st.st_mode):
        raise ValueError("unsafe file")
    return st


def safe_directory(path):
    st = path.lstat()
    if path.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400 or not stat.S_ISDIR(st.st_mode):
        raise ValueError("unsafe folder")


def read_bounded(path, limit):
    if safe_file(path).st_size > limit:
        raise ValueError("oversized input")
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("oversized input")
    return raw


def verify_package(root, *, public_key=PREVIEW_KEY, now=None):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from sokurank.updater import safe_name
    root = Path(root).absolute()
    safe_directory(root)
    a = json.loads(read_bounded(root / AUTH, 16384))
    if not isinstance(a, dict) or set(a) != {"manifest", "signature"}:
        raise ValueError("invalid authorization")
    m = a["manifest"]
    required = {"schema", "audience", "channel", "version", "manifest_sha256", "archive_sha256", "issued_at", "expires_at"}
    if not isinstance(m, dict) or set(m) != required:
        raise ValueError("invalid authorization manifest")
    Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True)).verify(
        base64.b64decode(a["signature"], validate=True), canonical(m))
    if type(m["schema"]) is not int or m["schema"] != 1 or m["channel"] != CHANNEL or m["audience"] != AUDIENCE or m["version"] != __version__:
        raise ValueError("wrong channel or version")
    now = int(time.time()) if now is None else now
    issued, expires = m["issued_at"], m["expires_at"]
    if any(type(t) is not int for t in (issued, expires, now)) or not 0 < issued <= now < expires or not 0 < expires - issued <= 14 * 86400:
        raise ValueError("authorization time invalid")
    for key in ("manifest_sha256", "archive_sha256"):
        if not isinstance(m[key], str) or not re.fullmatch("[a-f0-9]{64}", m[key]):
            raise ValueError("invalid digest")
    raw = read_bounded(root / "manifest.json", 4 * 1024 * 1024)
    if hashlib.sha256(raw).hexdigest() != m["manifest_sha256"]:
        raise ValueError("package manifest changed")
    manifest = json.loads(raw)
    files = manifest.get("files")
    if manifest.get("version") != __version__ or manifest.get("experimental") is not True or not isinstance(files, list) or not 1 <= len(files) <= 8000:
        raise ValueError("invalid package manifest")
    wanted = {}
    total = 0
    for row in files:
        if not isinstance(row, dict) or set(row) != {"path", "size", "sha256"}:
            raise ValueError("invalid file record")
        name = safe_name(row["path"]).as_posix()
        if name.casefold() in wanted or name.casefold() in {"manifest.json", AUTH} or type(row["size"]) is not int or row["size"] < 0 or not isinstance(row["sha256"], str) or not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
            raise ValueError("invalid file record")
        total += row["size"]
        wanted[name.casefold()] = (name, row["size"], row["sha256"])
    if total > 700 * 1024 * 1024 or not {"sokumatch.exe", "build/d3d9.dll", "build/sokurankmodule.dll"} <= wanted.keys():
        raise ValueError("invalid package files")
    actual = set()
    for directory, dirs, names in os.walk(root, followlinks=False):
        for d in dirs:
            safe_directory(Path(directory) / d)
        for n in names:
            path = Path(directory) / n
            st = safe_file(path)
            rel = path.relative_to(root).as_posix()
            key = rel.casefold()
            if key in actual:
                raise ValueError("duplicate file")
            actual.add(key)
            if rel in ("manifest.json", AUTH):
                continue
            if key not in wanted:
                raise ValueError("unexpected file")
            expected, length, digest = wanted[key]
            if rel != expected or st.st_size != length:
                raise ValueError("file length or name mismatch")
            h = hashlib.sha256()
            size = 0
            with path.open("rb") as f:
                for data in iter(lambda: f.read(1024 * 1024), b""):
                    size += len(data)
                    if size > length:
                        raise ValueError("file grew")
                    h.update(data)
            if size != length or h.hexdigest() != digest:
                raise ValueError("file hash mismatch")
    if actual != set(wanted) | {"manifest.json", AUTH}:
        raise ValueError("missing package file")
    return {"version": __version__, "verified_files": len(wanted), "archive_sha256": m["archive_sha256"]}


def offline_adapter_check():
    # An additional fail-closed check, NOT a substitute for a disconnected VM.
    # No adapter changes, no ping, no HTTP, no credentials.
    import subprocess
    if os.name != "nt":
        return False
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    cmd = "$ErrorActionPreference='Stop'; if (@(Get-NetIPInterface -ErrorAction Stop | Where-Object { $_.InterfaceIndex -ne 1 -and $_.ConnectionState -eq 'Connected' }).Count -eq 0) { 'ISOLATED' } else { 'CONNECTED' }"
    try:
        q = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", cmd], capture_output=True, text=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return q.returncode == 0 and q.stdout.strip() == "ISOLATED"
    except (OSError, subprocess.SubprocessError):
        return False


def preview_gui(package):
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog
    import tempfile, shutil, threading
    root = tk.Tk()
    root.title("SokuMatch 1.0.7 — 検証専用 / 本番非接続")
    root.geometry("570x330")
    status = tk.StringVar(value="署名と配布ファイルを確認中…")
    ttk.Label(root, text="SokuMatch 検証専用版", font=("Segoe UI", 19, "bold")).pack(pady=12)
    ttk.Label(root, text="本番の自動更新・Discord認証・実対戦・レート送信は使用しません。\nゲーム検証はネットワークを切断したVM内でのみ行ってください。", wraplength=530).pack(padx=16)
    ttk.Label(root, textvariable=status, wraplength=530).pack(pady=16, padx=16)
    run = {"process": None, "temp": None, "thread": None, "stop": None}
    confirmed = tk.BooleanVar(value=False)
    ttk.Checkbutton(root, text="ネットワークを切断した検証用VMで実行しています", variable=confirmed).pack()
    button = ttk.Button(root, text="ローカルデモでゲーム起動", state="disabled")
    button.pack(pady=12)
    def close():
        p = run["process"]
        if p is not None and p.poll() is None:
            messagebox.showinfo("終了", "先に検証用ゲームを終了してください。")
            return
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    def poll():
        p = run["process"]
        if p is None:
            return
        if p.poll() is None:
            if not offline_adapter_check():
                status.set("ネットワーク接続を検知しました。検証用ゲームを停止します。")
                try: p.terminate()
                except OSError: pass
            root.after(2000, poll)
            return
        if run["stop"]: run["stop"].set()
        if run["thread"]: run["thread"].join(timeout=2)
        # Keep the private session for inspection; never delete a user's source game.
        status.set("検証用ゲーム終了。元のゲームは変更していません。")
        run["process"] = None
        button.configure(state="normal")
    def start():
        if not confirmed.get() or not offline_adapter_check():
            messagebox.showwarning("検証を停止", "ネットワークを切断したVMであることを確認してください。オンラインでは起動しません。")
            return
        try:
            verify_package(package)
        except Exception:
            status.set("署名またはファイル検証に失敗しました。")
            button.configure(state="disabled")
            return
        game = filedialog.askopenfilename(title="所有している th123.exe を選択", filetypes=[("th123.exe", "th123.exe")])
        if not game:
            return
        if not offline_adapter_check():
            return
        button.configure(state="disabled")
        try:
            from sokurank.standalone import prepare_session, launch_session
            from sokurank.settings import NetworkSettings
            from sokurank.direct_launch import assert_game_stopped
            from sokurank.match_demo import run_bridge
            assert_game_stopped()
            private = Path(tempfile.mkdtemp(prefix="SokuMatch-offline-preview-"))
            run["temp"] = private
            dest = prepare_session(game, private / "game", NetworkSettings(), package / "build/d3d9.dll", swrstoys=False)
            if not offline_adapter_check():
                raise ValueError("network connected")
            # No third-party DLLs or production profile; local simulation only.
            process = launch_session(dest, lan_test=False)
            run["process"] = process
            stop = threading.Event()
            run["stop"] = stop
            thread = threading.Thread(target=run_bridge, args=(dest / "sokurank", process), kwargs={"stop_event": stop}, daemon=True)
            thread.start()
            run["thread"] = thread
            status.set("オフラインデモ実行中（仮想対戦・標準構成のみ）")
            root.after(100, poll)
        except Exception:
            if run["process"] is not None:
                root.after(100, poll)
            else:
                status.set("ゲーム準備に失敗しました。元のゲームは変更していません。")
                button.configure(state="normal")
    button.configure(command=start)
    def initial():
        try:
            result = verify_package(package)
            status.set(f"署名検証・{result['verified_files']}ファイルの整合性確認：成功")
            button.configure(state="normal")
        except Exception:
            status.set("検証用署名がない、期限切れ、またはファイルが一致しません。起動を停止しました。")
    root.after(100, initial)
    root.mainloop()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    from sokurank.standalone import ROOT, VENDOR
    package = Path(sys.executable).absolute().parent if getattr(sys, "frozen", False) else ROOT
    if len(argv) == 2 and argv[0] == "--self-test":
        # Existing offline CI smoke only; never opens a game or bypasses preview verification.
        from sokurank.buildcheck import self_test
        try:
            self_test(package, VENDOR, Path(argv[1]))
        except Exception:
            return 1
        return 0
    if len(argv) == 2 and argv[0] == "--preview-check":
        out = Path(argv[1]).absolute()
        if package == out or package in out.parents:
            return 2  # Do not alter the authenticated package.
        try:
            result = {"status": "pass", **verify_package(package), "network_used": False, "game_executed": False}
            with out.open("x", encoding="utf-8") as f:
                json.dump(result, f, indent=2)
            return 0
        except Exception:
            return 1
    if argv:
        return 2  # --setup, --lan-host, --apply-inplace and other normal routes are not available.
    preview_gui(package)
    return 0


if __name__ == "__main__":
    sys.exit(main())
