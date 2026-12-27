"""Offline INI/JSON recovery of verified direct-launch records; no network or login."""
from pathlib import Path
from .direct_launch import assert_game_stopped,recover_direct
from .swrstoys import checked
from .front_dialog import messagebox,filedialog

def confirm_restore(session,ini):
    name=Path(ini).name
    return messagebox.askyesno(
        name+" の安全復旧",
        "前回の起動中に "+name+" が外部変更されました。\n"
        "天則・MOD設定ツールを全て終了してから続けてください。\n\n"
        "「はい」：起動前の設定を復元し、元の設定と変更後の設定を両方ローカル保存します。"
        "変更後の設定は自動合成しません。\n"
        "「いいえ」：設定を変更せず停止します。\n\n"
        "対象: "+str(ini)+"\n保存先: "+str(session),
        default="no")

def repair_install(executable,*,stopped=assert_game_stopped,resolve_conflict=confirm_restore):
    exe=checked(Path(executable).absolute())
    if exe.name.casefold()!="sokumatch.exe" or not exe.is_file():
        raise ValueError("旧版の SokuMatch.exe を選択してください")
    root=checked(exe.parent)
    config=checked(root/"userdata")
    sessions=checked(config/"sessions")
    if not sessions.is_dir():raise ValueError("旧版のセッションフォルダーがありません")
    stopped()
    # Same per-installation byte lock as the normal launcher. Do not race
    # a launcher that has prepared files but has not yet started th123.
    lockpath=config/"launcher.lock"
    if lockpath.exists() or lockpath.is_symlink():checked(lockpath)
    import msvcrt
    with lockpath.open("a+b") as lock:
        if lock.tell()==0:lock.write(b"0");lock.flush()
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:raise ValueError("旧版SokuMatchを完全に終了してください") from exc
        stopped()
        recover_direct(sessions,stopped=stopped,resolve_conflict=resolve_conflict)

def main():
    import tkinter as tk
    root=tk.Tk();root.withdraw()
    try:
        messagebox.showinfo("SokuMatch MOD設定復旧","天則・SokuMatch・MOD設定ツールを全て終了してください。\n次に起動できない旧版フォルダーの SokuMatch.exe を選択します。")
        path=filedialog.askopenfilename(parent=root,title="起動できない旧版 SokuMatch.exe を選択",filetypes=[("SokuMatch","SokuMatch.exe")])
        if not path:return
        repair_install(path)
        messagebox.showinfo("復旧確認","セッションの復旧が完了しました。\n旧版のSokuMatch.exeを起動すると、公開済みの最新版に自動更新できます。")
    except (OSError,ValueError,TypeError,KeyError) as exc:
        messagebox.showerror("復旧を停止しました",str(exc)+"\nロックやバックアップを削除せず、サポートへご連絡ください。")
    finally:root.destroy()
