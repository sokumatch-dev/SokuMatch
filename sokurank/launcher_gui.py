"""Windows launcher with local game/session diagnostics."""
import json, os, subprocess, sys, threading, time, webbrowser
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, simpledialog
from .front_dialog import messagebox, filedialog
from . import __version__,display_version
from .settings import NetworkSettings, load_settings, save_settings, atomic_write, apply_game_pending
from .standalone import prepare_session, prepare_runtime, launch_session, validate_game, ROOT
from .direct_launch import prepare_direct, launch_direct, cleanup_direct, recover_direct, assert_game_stopped
from .mod_plan import auto_launch_mode
from .engine import Observer
from .winreader import WinReader, ReadError
from .mod_inventory import inspect_existing, summary as mod_summary
from . import recovery as rec
from .display import load_mode,save_mode
from .shutdown import ExitDrain, write_shutdown_diagnostic

# Frozen EXE can be moved with its package; user data lives alongside it.
PACKAGE=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT
RANKED_TEST_MODE="--ranked-test" in sys.argv[1:]
MOD_COMPAT_TEST="--mod-compat-test" in sys.argv[1:]
CONFIG=PACKAGE/("userdata-mod-compat-test" if MOD_COMPAT_TEST else "userdata-ranked-test" if RANKED_TEST_MODE else "userdata")
SETTINGS=CONFIG/"network.json"
GAME_PATH=CONFIG/"game.json"
DISPLAY_PATH=CONFIG/"display.json"
LAUNCH_PATH=CONFIG/"direct-launch-preference.json"
LAN_REFERENCE=CONFIG/"discord-live.json"

def launch_preference(path, settings_path=None):
    """The approval applies to exactly one original game path."""
    try:
        data=json.loads(Path(settings_path or LAUNCH_PATH).read_text(encoding="utf-8"))
        if data.get("schema")!=1 or data.get("game")!=str(path) or type(data.get("swrstoys")) is not bool:return None
        h=data.get("winmm_sha256")
        if h is not None and (not isinstance(h,str) or len(h)!=64 or any(c not in "0123456789abcdef" for c in h)):return None
        return data
    except (OSError,ValueError,TypeError,AttributeError):return None

def remember_launch(path,swrstoys,winmm,settings_path=None,*,compat_copy=False,default_ini=False,loader_sha=None):
    atomic_write(Path(settings_path or LAUNCH_PATH),(json.dumps({"schema":1,"game":str(path),"swrstoys":bool(swrstoys),"winmm_sha256":winmm,"compat_copy":bool(compat_copy),"default_ini":bool(default_ini),"loader_sha256":loader_sha},ensure_ascii=False)+"\n").encode("utf-8"))


def prefers_default_ini(game,loader_sha,settings_path=None):
    data=launch_preference(game,settings_path)
    return bool(data and data.get("swrstoys") is True and data.get("default_ini") is True
                and data.get("loader_sha256")==loader_sha)

def missing_internal_modules(record,probe,modules):
    return bool(record.get("mode")=="swrstoys" and record.get("loader_kind")!="modloader" and not record.get("default_ini")
                and not record.get("compat_copy") and probe.get("state")=="waiting_for_module"
                and modules.get("mode")=="swrstoys" and modules.get("proxy_loaded") is True
                and modules.get("builtin_giuroll_loaded") is False and modules.get("sokurank_module_loaded") is False
                and modules.get("other_named_giuroll_count")==0 and modules.get("other_alias_giuroll_count")==0)


def remember_missing_modules(session,settings_path=None):
    """Use the verified process snapshot even if the user exits before timeout.
    Never infer a loader failure from missing diagnostics or a hidden window.
    """
    try:
        session=Path(session)
        if rec.startup_status(session/"sokurank").get("loader_ready"):return False
        record=rec.read_json(session/"direct-launch.json")
        modules=rec.read_json(session/"module-check.json")
        probe=rec.read_json(session/"startup-probe.json")
        if probe.get("visible_window_observed") is not True or not missing_internal_modules(record,probe,modules):return False
        game=Path(record["source_game"])
        saved=launch_preference(game,settings_path) or {}
        loader_sha=record["load_hashes"][record["proxy"]]
        if not isinstance(loader_sha,str) or len(loader_sha)!=64 or any(c not in "0123456789abcdef" for c in loader_sha):return False
        from .standalone import digest
        from .modloader import detected
        if detected(game.parent):return False
        if digest(game.parent/"d3d9.dll")!=loader_sha:return False
        remember_launch(game,True,saved.get("winmm_sha256"),settings_path,default_ini=True,loader_sha=loader_sha)
        return True
    except (OSError,ValueError,KeyError,TypeError,AttributeError):return False


def discover_game(package=PACKAGE):
    # Deliberately no drive-wide scan.
    for path in (package/"th123.exe",package.parent/"th123.exe",package/"game"/"th123.exe"):
        try:return validate_game(path)
        except (OSError,ValueError):pass
    return None

def saved_game():
    try:
        data=json.loads(GAME_PATH.read_text(encoding="utf-8"))
        return validate_game(data["path"])
    except (OSError,ValueError,TypeError,KeyError):return None if MOD_COMPAT_TEST else discover_game()

def remember_game(path):
    p=validate_game(path)
    atomic_write(GAME_PATH,(json.dumps({"path":str(p)},ensure_ascii=False)+"\n").encode("utf-8"))
    return p

def confirm_selective_mods(parent, proposal):
    """Explicit, default-cancel consent to exactly the proposal's exclusions."""
    reasons = {"missing_or_invalid_dll": "DLLが存在しない、または形式・配置が不正",
               "known_hook_conflict": "フック競合候補"}
    lines = [f"{path} — {reasons[reason]}" for path, reason in proposal.blocked]
    intro = ("次の問題のある登録MODだけを今回の起動で無効にします。\n"
             "他の既存MODは通常の互換性判定に従って維持し、ゲーム終了後は元の設定を復元します。\n"
             "実機での互換性を保証するものではありません。")
    class Consent(simpledialog.Dialog):
        def body(self, master):
            ttk.Label(master, text=intro, wraplength=610, justify="left").pack(anchor="w", padx=8, pady=8)
            frame=ttk.Frame(master);frame.pack(fill="both",expand=True,padx=8,pady=4)
            detail=tk.Text(frame,width=72,height=min(12,len(lines)*2),wrap="word")
            bar=ttk.Scrollbar(frame,orient="vertical",command=detail.yview)
            detail.configure(yscrollcommand=bar.set)
            bar.pack(side="right",fill="y");detail.pack(side="left",fill="both",expand=True)
            detail.insert("1.0","\n".join("・"+line for line in lines));detail.configure(state="disabled")
            return detail
        def buttonbox(self):
            box=ttk.Frame(self);box.pack(pady=8)
            yes=ttk.Button(box,text="今回だけ除外して起動",command=self.ok);yes.pack(side="left",padx=6)
            no=ttk.Button(box,text="キャンセル",command=self.cancel);no.pack(side="left",padx=6)
            self.bind("<Escape>",self.cancel);self.after_idle(no.focus_set)
        def apply(self):
            self.result=True
    return Consent(parent,title="MODの一時除外確認").result is True


class Launcher:
    def __init__(self,root,*,direct=False):
        self.direct=direct;self.root=root; self.process=None; self.monitor=None; self.bridge_thread=None; self.restart_mid=None; self.session=None; self.loader_seen=False
        root.title(f"SokuMatch v{display_version()} — MOD併用テスト専用" if MOD_COMPAT_TEST else f"SokuMatch v{display_version()}")
        self.update_busy=False
        self.exit_drain=ExitDrain();self.stop_workers=threading.Event();self.finalizing=False;self.hard_exit_requested=False
        self.started_at=0;self.hung_since=None;self.forced_stop=False;self.last_session=None;self.recovery_busy=False
        root.minsize(540,460)
        root.geometry(f"600x{min(850,max(460,root.winfo_screenheight()-130))}")
        self.game=tk.StringVar(value=str(saved_game() or ""))
        self.mod_status=tk.StringVar(value="")
        self.status=tk.StringVar(value="初回はゲームの場所を指定してください")
        self.transport_status=tk.StringVar(value="")
        self.recovery_status=tk.StringVar(value="")
        self.startup_probe_status=tk.StringVar(value="起動・通信エンジン実測: 未観測")
        self.next_startup_probe=0;self.startup_probe_done=False
        try:self.settings=load_settings(SETTINGS)
        except (OSError,ValueError,TypeError) as exc:
            self.settings=NetworkSettings()
            messagebox.showwarning("設定の読み込み",f"初期値を表示します。保存するまで元の設定は変更しません。\n{exc}")
        # The launcher has grown beyond a single 720p screen: keep every control reachable.
        shell=ttk.Frame(root);shell.pack(fill="both",expand=True)
        canvas=tk.Canvas(shell,highlightthickness=0)
        scrollbar=ttk.Scrollbar(shell,orient="vertical",command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right",fill="y");canvas.pack(side="left",fill="both",expand=True)
        f=ttk.Frame(canvas,padding=24)
        frame_id=canvas.create_window((0,0),window=f,anchor="nw")
        f.bind("<Configure>",lambda _:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(frame_id,width=e.width))
        def scroll(e):
            target=root.winfo_containing(e.x_root,e.y_root)
            if target and (str(target).startswith(str(canvas))):
                # Spinboxes keep their own wheel semantics.
                if target.winfo_class() not in ("TSpinbox","Spinbox"):canvas.yview_scroll(-int(e.delta/120),"units")
        root.bind("<MouseWheel>",scroll,add="+")
        ttk.Label(f,text="SokuMatch",font=("Segoe UI",22,"bold")).pack(anchor="w")
        ttk.Label(f,text="MOD併用テスト専用・ローカルデモ（正式レート・認証・更新なし）" if MOD_COMPAT_TEST else "SWRSToys / SokuModLoader対応・内蔵通信エンジン ｜ Windows",wraplength=500).pack(anchor="w",pady=(2,16))
        official=ttk.LabelFrame(f,text="SokuMatch 開発・お知らせ",padding=6)
        official.pack(fill="x",pady=(0,12))
        ttk.Button(official,text="公式サイト",command=lambda:webbrowser.open("https://sokumatch-official.vercel.app")).pack(side="left",padx=(0,8))
        ttk.Button(official,text="公式X",command=lambda:webbrowser.open("https://x.com/TenSokuMatch")).pack(side="left",padx=(0,8))
        ttk.Button(official,text="YouTube / @SokuMatch",command=lambda:webbrowser.open("https://www.youtube.com/@SokuMatch")).pack(side="left")
        privacy=ttk.LabelFrame(f,text="プライバシー・アカウント",padding=6);privacy.pack(fill="x",pady=(0,12))
        ttk.Button(privacy,text="プライバシーポリシー",command=lambda:__import__("sokurank.privacy_policy",fromlist=["show"]).show(self.root)).pack(side="left")
        ttk.Button(privacy,text="利用規約",command=lambda:__import__("sokurank.privacy_policy",fromlist=["show"]).show(self.root,document="terms")).pack(side="left",padx=8)
        ttk.Button(privacy,text="アカウント削除",command=self.delete_account).pack(side="left",padx=8)
        ttk.Label(f,text="非想天則 1.10a（th123.exe）").pack(anchor="w")
        line=ttk.Frame(f);line.pack(fill="x")
        self.game_entry=ttk.Entry(line,textvariable=self.game);self.game_entry.pack(side="left",fill="x",expand=True)
        self.choose_button=ttk.Button(line,text="参照",command=self.choose);self.choose_button.pack(side="left",padx=(6,0))
        self.controls=[self.game_entry,self.choose_button]
        ttk.Label(f,textvariable=self.mod_status,wraplength=500).pack(anchor="w",pady=(4,0))
        self.swt=tk.BooleanVar(value=False)
        self.auto_mode_status=tk.StringVar(value="起動方式: 自動判定")
        ttk.Label(f,textvariable=self.auto_mode_status,wraplength=500).pack(anchor="w")
        self.safe_mode=tk.BooleanVar(value="--mod-safe" in sys.argv[1:])
        self.allow_ap=tk.BooleanVar(value=False)
        ap=ttk.Checkbutton(f,text="今回の自動接続でもAutopunchを併用する（比較用）",variable=self.allow_ap)
        ap.pack(anchor="w");self.controls.append(ap)
        from .tsk_setup import dialog
        tsk=ttk.Button(f,text="天則観の多重記録対策（設定確認・修正）",command=dialog)
        tsk.pack(anchor="w");self.controls.append(tsk)
        self.compat_force=tk.BooleanVar(value=False)
        compat=ttk.Checkbutton(f,text="SWRSToys互換直接起動（旧INI方式のみ・JSON環境では無効）",variable=self.compat_force);compat.pack(anchor="w");self.controls.append(compat)
        safe=ttk.Checkbutton(f,text="今回のみ既存登録MODを除外（切り分け）",variable=self.safe_mode);safe.pack(anchor="w");self.controls.append(safe)
        ttk.Button(f,text="MOD構成を診断（起動しない）",command=self.mod_preflight).pack(anchor="w")
        mod_edit=ttk.Button(f,text="MODのオン・オフを保存（SokuModLoader）",command=self.edit_mod_settings)
        mod_edit.pack(anchor="w");self.controls.append(mod_edit)
        self.game.trace_add("write",lambda *_:self.refresh_mod_status())
        self.refresh_mod_status()
        try:mode=load_mode(DISPLAY_PATH)
        except (ValueError,OSError):mode="original"
        self.display_mode=tk.StringVar(value=mode)
        display=ttk.LabelFrame(f,text="画面モード（次回起動時）",padding=4);display.pack(fill="x",pady=6)
        for value,label in (("original","天則・既存MODの画面設定を維持"),("borderless","内蔵ボーダーレス（実験・4:3）")):
            control=ttk.Radiobutton(display,text=label,value=value,variable=self.display_mode);control.pack(anchor="w");self.controls.append(control)
        ttk.Label(display,text="WindowResizer が有効なら自動優先。他の画面調整MOD利用時は「維持」を選択してください。",wraplength=480).pack(anchor="w")
        self.display_status=tk.StringVar(value="")
        ttk.Label(display,textvariable=self.display_status,wraplength=480).pack(anchor="w")
        ttk.Separator(f).pack(fill="x",pady=8)
        ttk.Label(f,text="通信設定",font=("Segoe UI",13,"bold")).pack(anchor="w")
        grid=ttk.Frame(f);grid.pack(fill="x",pady=8)
        self.delay=tk.IntVar(value=self.settings.default_delay)
        self.rollback=tk.IntVar(value=self.settings.max_rollback_preference)
        self.target=tk.IntVar(value=self.settings.auto_delay_rollback)
        self.auto=tk.BooleanVar(value=self.settings.enable_auto_delay)
        self.stats=tk.BooleanVar(value=False)
        for i,(label,v,lo,hi) in enumerate([("デフォルトディレイ (F)",self.delay,0,8),("最大ロールバック希望値 (F)",self.rollback,0,15),("自動調整目標 (F)",self.target,1,3)]):
            ttk.Label(grid,text=label).grid(row=i,column=0,sticky="w",pady=6)
            spin=ttk.Spinbox(grid,from_=lo,to=hi,textvariable=v,width=8,wrap=False);spin.grid(row=i,column=1,sticky="e");self.controls.append(spin)
        grid.columnconfigure(0,weight=1)
        auto=ttk.Checkbutton(f,text="ディレイ自動調整",variable=self.auto);auto.pack(anchor="w");self.controls.append(auto)
        self.integration_config=None
        self.lan_error=False
        if MOD_COMPAT_TEST:
            self.lan=tk.BooleanVar(value=False)
            self.status.set("検証用の天則フォルダーを指定してください。オンライン機能は無効です。")
            official.pack_forget();privacy.pack_forget();ap.pack_forget();tsk.pack_forget()
        else:
            from .lan_room import load_invite
            try:
                if LAN_REFERENCE.exists() and json.loads(LAN_REFERENCE.read_text(encoding="utf-8")).get("schema")=="sokurank-invited-internet-v1":
                    from .internet_room import load_invite as load_online
                    self.integration_config=load_online(LAN_REFERENCE)
                else:self.integration_config=load_invite(LAN_REFERENCE)
            except Exception:
                self.lan_error=True
                if direct and LAN_REFERENCE.is_file():
                    # Broken registration remains online (never demo); allow repair inside game.
                    self.integration_config={"invite_reference":str(LAN_REFERENCE.resolve()),"name":"未確認","force_relay":True}
                    self.lan_error=False
            self.lan=tk.BooleanVar(value=LAN_REFERENCE.exists() or self.lan_error)
            if self.lan_error:self.status.set("Discordに再ログインしてください。")
            elif self.integration_config:self.status.set("オンライン登録済み: "+self.integration_config["name"])
            lan=ttk.Checkbutton(f,text="ネット対戦自動接続",variable=self.lan);lan.pack(anchor="w");self.controls.append(lan)
            public=ttk.Button(f,text="限定テスト招待を選択" if RANKED_TEST_MODE else "Discordでログイン",command=self.join_online);public.pack(anchor="w");self.controls.append(public)
        self.host_ready_button=ttk.Button(f,text="ホスト待受を目視確認・相手の接続を許可",command=self.confirm_host_waiting)
        self.host_ready_button.pack(anchor="w");self.host_ready_button.state(["disabled"])
        self.rematch_button=ttk.Button(f,text="再戦を希望する",command=lambda:self.rematch_action("rematch"))
        self.rematch_button.pack(anchor="w");self.rematch_button.state(["disabled"])
        self.cancel_rematch_button=ttk.Button(f,text="再戦を取り消す",command=lambda:self.rematch_action("rematch_cancel"))
        self.cancel_rematch_button.pack(anchor="w");self.cancel_rematch_button.state(["disabled"])
        self.desync_button=ttk.Button(f,text="同期ズレを報告・対戦結果を保留",command=self.report_desync);self.desync_button.pack(anchor="w");self.desync_button.state(["disabled"])
        self.recovery_frame=ttk.LabelFrame(f,text="同期ズレ復旧",padding=8)
        ttk.Label(self.recovery_frame,textvariable=self.recovery_status,wraplength=480).pack(anchor="w")
        self.restart_retry_button=ttk.Button(self.recovery_frame,text="再起動して再戦する",command=self.restart_retry)
        self.restart_retry_button.pack(anchor="w")
        self.ranked_choice_context=None
        self.ranked_choice_text=tk.StringVar(value="")
        self.ranked_choice_frame=ttk.LabelFrame(f,text="ランクセット（限定テスト）",padding=8)
        ttk.Label(self.ranked_choice_frame,textvariable=self.ranked_choice_text,wraplength=480).pack(anchor="w")
        self.ranked_continue=ttk.Button(self.ranked_choice_frame,text="次の試合に同意",command=lambda:self.ranked_choice_action("continue"))
        self.ranked_continue.pack(side="left",padx=4)
        self.ranked_end=ttk.Button(self.ranked_choice_frame,text="ここで終了",command=lambda:self.ranked_choice_action("end"))
        self.ranked_end.pack(side="left",padx=4)
        self.next_button=ttk.Button(f,text="次の対戦を検索",command=lambda:self.rematch_action("next"));self.next_button.pack(anchor="w");self.next_button.state(["disabled"])
        self.auto_button=ttk.Button(f,text="自動再検索 OFF",command=self.toggle_auto);self.auto_button.pack(anchor="w");self.auto_button.state(["disabled"])
        buttons=ttk.Frame(f);buttons.pack(fill="x",pady=15)
        save=ttk.Button(buttons,text="設定を保存",command=self.save);save.pack(side="left");self.controls.append(save)
        self.start=ttk.Button(buttons,text="ゲーム起動",command=self.launch)
        self.start.pack(side="right")
        diag=ttk.Frame(f);diag.pack(fill="x")
        self.diag_button=ttk.Button(diag,text="起動診断・前回ログ",command=self.show_diagnostics);self.diag_button.pack(side="left")
        self.compat_button=ttk.Button(f,text="MOD・天則観 併用確認",command=self.check_compatibility);self.compat_button.pack(anchor="w")
        ttk.Button(f,text="Windows実機テスト・診断出力",command=self.windows_test).pack(anchor="w")
        ttk.Button(f,text="ゲーム画面の保存先を開く",command=self.open_capture_folder).pack(anchor="w")
        self.force_button=ttk.Button(diag,text="応答なし：終了する",command=self.force_stop);self.force_button.pack(side="right");self.force_button.state(["disabled"])
        self.retry_button=ttk.Button(f,text="中断対戦の復旧・再戦予約",command=self.retry_interrupted);self.retry_button.pack(anchor="w");self.retry_button.state(["disabled"])
        self.update_button=ttk.Button(f,text="更新を確認",command=lambda:self.check_updates(manual=True));self.update_button.pack(anchor="w",pady=(0,8))
        if MOD_COMPAT_TEST:self.update_button.pack_forget();self.retry_button.pack_forget()
        if not MOD_COMPAT_TEST and (PACKAGE/"previous-release.json").is_file():ttk.Button(f,text="前のバージョンを起動",command=self.rollback_update).pack(anchor="w")
        ttk.Label(f,textvariable=self.status,wraplength=500).pack(anchor="w")
        ttk.Label(f,textvariable=self.startup_probe_status,wraplength=500).pack(anchor="w")
        ttk.Label(f,textvariable=self.transport_status,wraplength=500).pack(anchor="w")
        ttk.Label(f,text="ゲーム内操作：天則の方向・A/B。通常のネット対戦を選択すると元の画面へ。カード切替（またはF8）で独自メニューへ。F9でネットワーク画面をローカル保存。独自メニューはウィンドウ／ボーダーレスのみ。",wraplength=500).pack(anchor="w",pady=6)
        root.protocol("WM_DELETE_WINDOW",self.close)
        if direct:root.after(100,self.startup_update)
        else:
            root.after(100,self.ask_if_missing)
            root.after(200,self.scan_recovery)
            if getattr(sys,"frozen",False) and (PACKAGE/"update-config.json").is_file():root.after(1500,lambda:self.check_updates())
    def delete_account(self):
        if MOD_COMPAT_TEST or RANKED_TEST_MODE:
            messagebox.showinfo("限定テスト","正式アカウントの操作はできません。");return
        from .discord_account import delete_account,prompt
        if self.process or self.update_busy or getattr(self,"auth_busy",False):
            prompt(self.root,"アカウント削除","ゲームと認証・更新を終了してから操作してください。",cancel=False);return
        self.auth_busy=True
        try:
            if delete_account(LAN_REFERENCE,self.root):
                self.integration_config=None;self.lan.set(False);self.status.set("アカウント削除済み")
        except Exception as exc:
            from .discord_account import AccountError
            prompt(self.root,"削除確認",str(exc) if isinstance(exc,AccountError) else "削除を確認できません。通信を確認してください。",cancel=False)
        finally:self.auth_busy=False
    def join_online(self,force=True):
        if MOD_COMPAT_TEST:return False
        if RANKED_TEST_MODE:
            from .internet_room import load_invite,parse_invite,remember_invite
            from .lan_room import bounded
            from .signup import HOST,PORT,PIN
            try:
                if force or not LAN_REFERENCE.is_file():
                    selected=filedialog.askopenfilename(title="限定テスト招待JSON",filetypes=[("JSON","*.json")])
                    if not selected:return False
                    invite=parse_invite(bounded(Path(selected)))
                    if invite["fingerprint"]==PIN or (invite["server_ip"],invite["server_port"])==(HOST,PORT):raise ValueError("正式接続先は禁止")
                    if not messagebox.askyesno("限定テスト","正式レートとは別のテスト環境へ接続します。\n証明書指紋: "+invite["fingerprint"]+"\n管理者から受け取った指紋と一致しますか？",default="no"):return False
                    CONFIG.mkdir(parents=True,exist_ok=True)
                    remember_invite(LAN_REFERENCE,selected,invite["fingerprint"],allow_direct=False)
                cfg=load_invite(LAN_REFERENCE)
                if (cfg["server_ip"],cfg["server_port"])==(HOST,PORT) or Path(cfg["ca_file"]).name=="online-ca-"+PIN+".pem":raise ValueError("正式接続先は禁止")
                self.integration_config=cfg;self.lan_error=False;self.lan.set(True);self.status.set("限定テスト専用（正式レートに反映しません）")
                return True
            except (OSError,ValueError,KeyError,TypeError):
                messagebox.showerror("限定テスト","招待設定を検証できません。正式サーバーへは接続しません。");return False
        from .discord_account import connect,AccountError,prompt
        from .signup import SignupError
        if getattr(self,"auth_busy",False):return False
        self.auth_busy=True
        try:
            from .privacy_policy import accept
            if not accept(self.root,CONFIG/"privacy-consent.txt"):return False
            cfg=connect(LAN_REFERENCE,self.root,force)
            if not cfg:return False
            self.integration_config=cfg;self.lan_error=False;self.lan.set(True)
            self.status.set("Discord 連携済み　"+cfg["name"])
            return True
        except (AccountError,SignupError) as exc:prompt(self.root,"Discord",str(exc),cancel=False)
        except Exception:
            prompt(self.root,"Discord","認証できませんでした。通信、証明書とDiscordの設定を確認してください。",cancel=False)
        finally:self.auth_busy=False
        return False
    def startup_update(self):
        if MOD_COMPAT_TEST:return
        # Before OAuth or th123 launch, no game/session is active.
        import queue
        from .public_release import startup
        # Resolve local INI conflicts before checking the feed. Keep UI on
        # the main thread; updater itself remains conservative and noninteractive.
        from .ini_repair import confirm_restore
        try:
            assert_game_stopped()
            recover_direct(CONFIG/"sessions",resolve_conflict=confirm_restore)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            messagebox.showerror("起動環境の復旧",str(exc))
            self.root.destroy();return
        if RANKED_TEST_MODE:
            self.direct_start();return
        self.update_busy=True
        q=queue.Queue()
        win=tk.Toplevel(self.root);win.title(f"SokuMatch v{display_version()}")
        win.attributes("-topmost",True)
        ttk.Label(win,text=f"実行中：v{display_version()}\n最新版を確認しています…",padding=18).pack()
        win.protocol("WM_DELETE_WINDOW",lambda:None)
        def worker():
            try:q.put(("ok",startup(PACKAGE)))
            except Exception as exc:
                from .public_release import UpdateError,STAGES
                stage=exc.stage if isinstance(exc,UpdateError) and exc.stage in STAGES else "unknown"
                q.put(("error",stage))
        def poll():
            try:result,target=q.get_nowait()
            except queue.Empty:self.root.after(150,poll);return
            self.update_busy=False;win.destroy()
            if result=="error":
                self.startup_update_failed(target);return
            if target is not None:
                try:
                    from .inplace_update import start
                    start(PACKAGE,target,sys.argv[1:])
                    self.root.destroy();return
                except OSError as exc:
                    self.startup_update_failed("launch");return
            self.direct_start()
        threading.Thread(target=worker,daemon=True).start();self.root.after(150,poll)
    def startup_update_failed(self,reason):
        # Do not silently start an outdated executable after a failed update.
        # Never log provider credentials, exception strings or local paths.
        from .discord_account import prompt
        try:
            atomic_write(CONFIG/"update-status.json",json.dumps({"version":__version__,"status":"failed","stage":reason}).encode())
        except OSError:pass
        description={"feed":"更新情報の取得","feed_transport":"更新サーバーとの通信","feed_certificate":"サーバー証明書の検証","feed_response":"更新サーバーの応答","feed_invalid":"更新情報の形式・署名検証","feed_stale":"署名済み更新情報が実行中の版より古い","game_running":"ゲーム終了確認","local_cleanup":"以前の起動環境の復旧","pending_match_recovery":"未確認の中断対戦","download":"ZIPダウンロード","verify_package":"ZIP整合性検証","existing_target":"同名の更新先フォルダーの検証","save_release":"更新先への保存","launch":"新版の起動"}.get(reason,"原因不明")
        guidance={"feed_stale":"配信中の版と実行中の版が一致していません。検証版の利用可否を配布元に確認してください。","feed_invalid":"署名または更新情報を検証できません。配布元に確認してください。","feed_certificate":"証明書を検証できません。PCの時刻と配布元の案内を確認してください。","feed_transport":"通信環境と更新サーバーの稼働状況を確認してください。","feed_response":"更新サーバーの応答を確認できません。配布元に確認してください。"}.get(reason,"全ゲームを終了し、書き込み可能な場所と通信を確認してください。")
        retry=prompt(self.root,"更新確認に失敗",f"実行中：v{__version__}\n更新に失敗しました（{description} / {reason}）。対戦を開始しません。\n{guidance}",ok="再試行")
        if retry:self.root.after(100,self.startup_update)
        else:self.root.destroy()
    def direct_start(self):
        if self.lan_error and not RANKED_TEST_MODE and "--discord-login" not in sys.argv:
            messagebox.showerror("Discord","以前の設定が壊れています。SokuMatch.exe --discord-login で再認証してください。")
            self.root.destroy();return
        if not self.game.get():self.choose()
        if not self.game.get() or not self.join_online("--discord-login" in sys.argv):
            self.root.destroy();return
        self.launch()
        if not self.process:self.root.destroy()

    def open_capture_folder(self):
        dest=self.session or self.last_session
        if not dest:
            messagebox.showinfo("画面保存","先にSokuMatchで天則を起動してください。");return
        folder=dest/"sokurank"
        if not (folder/"menu-capture.bmp").is_file():
            messagebox.showinfo("画面保存","ゲームのネットワーク画面をアクティブにしてF9を押してください。保存されない場合はウィンドウモードでお試しください。");return
        try:os.startfile(str(folder))
        except (OSError,AttributeError):messagebox.showwarning("画面保存","保存フォルダーを開けませんでした。")
    def refresh_mod_status(self):
        try:self.mod_status.set(mod_summary(inspect_existing(self.game.get())).replace("確認のみ・現版では読み込まない","SWRSToys利用可・Giurollは内蔵版を優先"))
        except (OSError,ValueError):self.mod_status.set("既存MOD構成: 確認できません")
        try:self.select_launch_mode()
        except (OSError,ValueError) as exc:
            self.swt.set(False);self.auto_mode_status.set("起動方式: 要確認 — "+str(exc))
    def select_launch_mode(self):
        mode=auto_launch_mode(self.game.get())
        self.swt.set(mode in ("swrstoys","modloader"))
        self.auto_mode_status.set("起動方式: "+({"modloader":"SokuModLoader / JSON専用","swrstoys":"既存SWRSToys / MOD併用","standalone":"SokuMatch単独"}[mode])+"（自動判定）")
        return mode
    def edit_mod_settings(self):
        if self.update_busy or self.recovery_busy or self.process is not None or self.finalizing:return
        from .modloader import editable_settings,save_editable_settings
        from .ini_repair import confirm_restore
        try:
            assert_game_stopped()
            recover_direct(CONFIG/"sessions",resolve_conflict=confirm_restore)
            game=validate_game(self.game.get())
            if self.select_launch_mode()!="modloader":raise ValueError("SokuModLoaderのJSON環境のみ対応しています。")
            original,values=editable_settings(game.parent,stopped=assert_game_stopped)
        except (OSError,ValueError,TypeError) as exc:
            messagebox.showwarning("MOD設定",str(exc));return
        class Editor(simpledialog.Dialog):
            def body(dialog,master):
                ttk.Label(master,text="天則・他のMOD設定ツールは終了したままにしてください。\n保存すると元のModLoaderSettings.jsonの有効/無効だけを変更します。",wraplength=590).pack(anchor="w",pady=6)
                frame=ttk.Frame(master);frame.pack(fill="both",expand=True)
                dialog.table=ttk.Treeview(frame,columns=("file","enabled"),show="headings",selectmode="extended",height=13)
                dialog.table.heading("file",text="登録MOD");dialog.table.column("file",width=460)
                dialog.table.heading("enabled",text="状態");dialog.table.column("enabled",width=75)
                bar=ttk.Scrollbar(frame,orient="vertical",command=dialog.table.yview)
                dialog.table.configure(yscrollcommand=bar.set);bar.pack(side="right",fill="y");dialog.table.pack(fill="both",expand=True)
                dialog.keys=list(values);dialog.enabled=dict(values)
                for i,key in enumerate(dialog.keys):dialog.table.insert("","end",iid=str(i),values=(key,"ON" if values[key] else "OFF"))
                def toggle(state):
                    for item in dialog.table.selection():
                        key=dialog.keys[int(item)];dialog.enabled[key]=state
                        dialog.table.item(item,values=(key,"ON" if state else "OFF"))
                buttons=ttk.Frame(master);buttons.pack(pady=6)
                ttk.Button(buttons,text="選択をON",command=lambda:toggle(True)).pack(side="left",padx=4)
                ttk.Button(buttons,text="選択をOFF",command=lambda:toggle(False)).pack(side="left",padx=4)
                return dialog.table
            def buttonbox(dialog):
                buttons=ttk.Frame(dialog);buttons.pack(pady=6)
                ttk.Button(buttons,text="保存",command=dialog.ok).pack(side="left",padx=5)
                cancel=ttk.Button(buttons,text="キャンセル",command=dialog.cancel);cancel.pack(side="left",padx=5)
                dialog.bind("<Escape>",dialog.cancel);dialog.after_idle(cancel.focus_set)
            def validate(dialog):
                return dialog.enabled==values or messagebox.askyesno("MOD設定の保存","変更した有効/無効を今後の通常起動にも反映します。\n元のJSONはバックアップします。続けますか？",parent=dialog,default="no")
            def apply(dialog):dialog.result=dialog.enabled
        chosen=Editor(self.root,title="SokuModLoader MOD設定").result
        if chosen is None:return
        try:
            if validate_game(self.game.get())!=game:raise ValueError("ゲームの場所が変更されました。")
            backup=save_editable_settings(game.parent,original,chosen,CONFIG/"mod-settings-backups",stopped=assert_game_stopped)
            if backup:
                self.refresh_mod_status()
                messagebox.showinfo("MOD設定","保存しました。次回の起動に反映されます。\n一括除外をOFFにして確認してください。")
        except (OSError,ValueError,TypeError) as exc:messagebox.showwarning("MOD設定",str(exc))

    def mod_preflight(self):
        from .mod_plan import preflight
        try:self.select_launch_mode()
        except (OSError,ValueError) as exc:
            messagebox.showwarning("MOD構成診断",str(exc));return
        result=preflight(self.game.get(),safe=self.safe_mode.get(),use_swrstoys=self.swt.get(),isolate_ap=self.lan.get() and not self.allow_ap.get())
        labels={"keep":"維持（実機未確認）","skip":"今回のみ除外","block":"要修正"}
        reasons={"autopunch_isolated":"自動接続時の通信競合予防","existing_giuroll_name":"既存Giuroll","existing_giuroll_hash":"同一Giuroll","existing_giuroll_exports":"Giuroll ABI一致","known_hook_conflict":"フック競合候補","duplicate_path":"同一DLL登録の重複","unsafe_dll_alias":"DLLの別名・ハードリンク競合","missing_or_invalid_dll":"存在しない／形式不正","reserved_key":"既存SokuMatch登録","safe_mode":"切り分け起動","unverified_existing_mod":"構成のみ確認","already_disabled":"元の設定で無効","stale_sokumatch_session":"過去のSokuMatch登録","reserved_priority":"優先順位の競合"}
        dlg=tk.Toplevel(self.root);dlg.title("MOD構成診断");dlg.geometry("720x430");dlg.attributes("-topmost",True)
        ttk.Label(dlg,text="起動前の構成確認（DLLは実行しません）").pack(anchor="w",padx=10,pady=8)
        frame=ttk.Frame(dlg);frame.pack(fill="both",expand=True,padx=10)
        table=ttk.Treeview(frame,columns=("module","decision","reason"),show="headings")
        for key,title,width in (("module","登録名 / DLL",300),("decision","今回の扱い",150),("reason","理由",170)):
            table.heading(key,text=title);table.column(key,width=width)
        bar=ttk.Scrollbar(frame,orient="vertical",command=table.yview);table.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y");table.pack(side="left",fill="both",expand=True)
        for row in result["modules"]:
            table.insert("","end",values=(row["key"]+" / "+row["file"],labels[row["decision"]],reasons.get(row["reason"],row["reason"])))
        ttk.Label(dlg,text=("起動条件: 構成上OK（実機未検証）" if result["ready"] else "起動条件: 要確認 "+", ".join(result["blocked"]))+("\nwinmm.dll は切り分け時も別途承認が必要" if result.get("winmm_present") else ""),wraplength=690).pack(anchor="w",padx=10,pady=8)
        if result.get("selective_exclusion_available"):
            ttk.Label(dlg,text="通常起動時に問題のある登録MODだけを今回限り除外できます（要同意）。",wraplength=690).pack(anchor="w",padx=10,pady=3)
        def export():
            path=filedialog.asksaveasfilename(parent=dlg,initialfile="SokuMatch-MOD-plan.json",defaultextension=".json",filetypes=[("JSON","*.json")])
            if not path:return
            try:rec.write_json(path,result);messagebox.showinfo("診断保存","ローカルに保存しました。外部送信はしていません。",parent=dlg)
            except (OSError,ValueError):messagebox.showwarning("診断保存","保存できませんでした。",parent=dlg)
        ttk.Button(dlg,text="診断JSONを保存",command=export).pack(anchor="e",padx=10,pady=8)
    def rollback_update(self):
        if MOD_COMPAT_TEST or RANKED_TEST_MODE:return
        if self.update_busy or self.recovery_busy or self.process is not None:return
        from .updater import rollback_target
        try:
            old=rollback_target(PACKAGE)
            if messagebox.askyesno("旧版を起動","旧版のファイルを検証しました。現在の版を残して旧版を起動しますか？"):
                subprocess.Popen([str(old/"SokuMatch.exe")],cwd=str(old));self.root.destroy()
        except (OSError,ValueError,TypeError,KeyError):messagebox.showerror("旧版","旧版の検証または起動に失敗しました。現在の版は変更されていません。")
    def check_updates(self,manual=False):
        if MOD_COMPAT_TEST or RANKED_TEST_MODE:return
        from .public_release import startup
        import queue
        if self.update_busy or self.recovery_busy or self.process is not None:return
        self.update_busy=True;self.start.state(["disabled"]);self.update_button.state(["disabled"])
        q=queue.Queue();self.status.set("SokuMatchの更新を確認中…")
        def worker():
            try:q.put(("ok",startup(PACKAGE)))
            except Exception:q.put(("error",None))
        def poll():
            try:result,target=q.get_nowait()
            except queue.Empty:self.root.after(150,poll);return
            self.update_busy=False;self.start.state(["!disabled"]);self.update_button.state(["!disabled"])
            if target is not None:
                try:
                    from .inplace_update import start
                    start(PACKAGE,target,["--setup"]);self.root.destroy();return
                except OSError:pass
            self.status.set("更新を確認しました。" if result=="ok" else "更新を確認できませんでした。現在の版を維持します。")
        threading.Thread(target=worker,daemon=True).start();self.root.after(150,poll)
    def ask_if_missing(self):
        if not self.game.get():self.choose()
    def choose(self):
        path=filedialog.askopenfilename(title="非想天則の th123.exe を指定",filetypes=[("非想天則","th123.exe"),("EXE","*.exe")])
        if path:
            try:
                self.game.set(str(remember_game(path)));self.status.set("ゲームの場所を保存しました")
            except (OSError,ValueError) as e:messagebox.showerror("ゲーム検証",str(e))
    def confirm_host_waiting(self):
        import configparser
        if not self.session or not self.process or self.process.poll() is not None:return
        p=configparser.ConfigParser(interpolation=None)
        try:
            p.read(self.session/"sokurank"/"integration-status.ini",encoding="utf-16")
            if p["Integration"]["state"]!="host_confirm":return
            if not messagebox.askyesno("ホスト待受確認","ゲーム画面でホスト待受開始を確認しましたか？\n確認した場合にのみ相手の接続を許可します。"):return
            if any((self.session/"sokurank"/name).exists() for name in ("integration-request.txt","integration-processing.txt")):return
            # Atomic publish. Native screen is unavailable while hosting.
            atomic_write(self.session/"sokurank"/"integration-request.txt",("host_ready\n"+p["Integration"]["match_id"]+"\n").encode("ascii"))
        except (OSError,ValueError,KeyError,configparser.Error):pass
    def toggle_auto(self):
        import configparser
        if not self.session:return
        p=configparser.ConfigParser(interpolation=None)
        try:
            p.read(self.session/"sokurank"/"integration-status.ini",encoding="utf-16")
            self.rematch_action("auto_off" if p.get("Integration","auto_search",fallback="0")=="1" else "auto_on")
        except (OSError,ValueError,configparser.Error):pass
    def report_desync(self):
        if messagebox.askyesno("同期ズレ報告","現在の対戦で同期ズレが発生しましたか？\n勝敗を確定せず要確認にします。相手にも通知されます。既に確定した結果は変更できません。"):
            self.rematch_action("report_desync")
    def restart_retry(self):
        # Reserve first; no terminate(), simulated keystrokes or game memory writes.
        import configparser,time
        if not self.session or not self.process or self.process.poll() is not None:return
        p=configparser.ConfigParser(interpolation=None)
        try:
            p.read(self.session/"sokurank"/"integration-status.ini",encoding="utf-16")
            d=p["Integration"]
            if time.time()-d.getint("updated_at",0)>10 or d.get("terminal_reason") not in ("desync_reported","game_interrupted") or d.get("rematch")!="restart":return
            if not messagebox.askyesno("再起動して再戦","双方の再戦承認を確認しました。\n再起動予約後、天則をご自身で終了してください。\n新しいゲームを起動してネットワーク画面へ進むと再戦準備を行います。"):return
            if self.rematch_action("restart_retry"):self.restart_mid=d["match_id"]
        except (OSError,ValueError,KeyError,configparser.Error):return
    def ranked_choice_action(self,choice):
        if not RANKED_TEST_MODE or not self.ranked_choice_context:return
        mid,index=self.ranked_choice_context
        self.rematch_action(f"ranked_choice_{choice}_{index}",expected_match=mid)
    def rematch_action(self,action,expected_match=None):
        import configparser,tempfile
        if not self.session or not self.process or self.process.poll() is not None:return
        folder=self.session/"sokurank";p=configparser.ConfigParser(interpolation=None)
        temp=None
        try:
            p.read(folder/"integration-status.ini",encoding="utf-16")
            state=p["Integration"]["state"];status=p["Integration"]["rematch"]
            if action.startswith("ranked_choice_"):
                if not RANKED_TEST_MODE or not expected_match or p.get("Integration","match_id",fallback="")!=expected_match:return
                pending=p.get("Integration","ranked_choice_pending",fallback="0")=="1"
                ready=p.get("Integration","ranked_choice_ready",fallback="0")=="1"
                if not (pending or (ready and action.startswith("ranked_choice_end_"))) or p.get("Integration","coordinator",fallback="")!="ready":return
                if not -2<=time.time()-p.getint("Integration","updated_at",fallback=0)<=10:return
                if action.rsplit("_",1)[1]!=p.get("Integration","ranked_choice_index",fallback=""):return
            eligible=state=="complete" or (state=="disputed" and p.get("Integration","terminal_reason",fallback="") in ("desync_reported","game_interrupted"))
            if action=="report_desync" and state not in ("connected","dispatched"):return
            if action=="auto_on" and not(state in ("complete","idle") and p.get("Integration","continuous",fallback="0")=="1"):return
            if action=="next" and (p.get("Integration","rearm_available",fallback="0")!="1" or (eligible and status not in ("available","unavailable"))):return
            if action=="rematch" and not(eligible and status in ("available","invited")):return
            if action=="restart_retry" and not(state in ("disputed","rearming","restart_required") and status=="restart" and p.get("Integration","terminal_reason",fallback="") in ("desync_reported","game_interrupted")):return
            if action=="rematch_cancel" and not(state=="waiting_rematch" or ((eligible or state in ("rearming","restart_required")) and status in ("waiting","restart","invited"))):return
            if any((folder/x).exists() for x in ("integration-request.txt","integration-processing.txt")):return
            fd,temp=tempfile.mkstemp(dir=folder,prefix=".rematch-")
            with os.fdopen(fd,"wb") as f:f.write((action+"\n"+p["Integration"]["match_id"]+"\n").encode("ascii"));f.flush();os.fsync(f.fileno())
            # On Windows rename refuses to replace an existing command.
            os.rename(temp,folder/"integration-request.txt");return True
        except (OSError,ValueError,KeyError,configparser.Error):pass
        finally:
            if temp:Path(temp).unlink(missing_ok=True)
    def save(self):
        try:
            s=NetworkSettings(self.delay.get(),self.rollback.get(),self.auto.get(),self.target.get(),self.stats.get())
            save_settings(SETTINGS,s);save_mode(DISPLAY_PATH,self.display_mode.get());self.settings=s
            self.status.set("保存しました。次回起動時に適用されます。")
            return True
        except (ValueError,OSError,tk.TclError) as e:messagebox.showerror("設定",str(e));return False
    def scan_recovery(self):
        try:
            sessions=rec.recover_sessions(CONFIG/"sessions")
            if sessions:
                self.last_session=sessions[0][0]
                for folder,d in sessions:
                    if (folder/"sokurank/interruption-report.json").is_file():
                        self.last_session=folder;self.retry_button.state(["!disabled"]);break
                if any(d.get("phase")=="running" for _,d in sessions):
                    self.status.set("前回の天則が起動中、または確認不能です。終了を確認してから起動してください。")
                elif (sessions[0][1].get("exit") or {}).get("kind") not in (None,"normal_exit"):
                    self.status.set("前回の終了情報を検出しました。起動診断から確認・再起動できます。")
        except (OSError,ValueError):self.status.set("前回セッションの確認に失敗しました。")
    def show_diagnostics(self):
        dest=self.session or self.last_session
        if not dest:messagebox.showinfo("起動診断","まだ専用セッションがありません。");return
        try:
            d=rec.read_json(dest/"session-state.json")
            s=rec.startup_status(dest/"sokurank",time.monotonic()-self.started_at if self.started_at else 0)
            info=d.get("exit") or {}
            try:probe=rec.read_json(dest/"startup-probe.json").get("state","unknown")
            except (OSError,ValueError):probe="未観測"
            messagebox.showinfo("起動診断",f"起動状態: {s['stage']}\n診断: {s['detail'] or '-'}\n通信エンジン実測: {probe}\n終了理由: {info.get('kind','-')} {info.get('hex') or ''}\nログ: {dest}")
        except (OSError,ValueError) as exc:messagebox.showwarning("起動診断",str(exc))
    def windows_test(self):
        from .windows_trial import CHECKLIST,preflight,default_manual,export_trial
        from . import __version__
        try:self.select_launch_mode()
        except (OSError,ValueError) as exc:
            messagebox.showwarning("Windows実機テスト",str(exc));return
        result=preflight(PACKAGE,self.game.get(),self.swt.get(),CONFIG)
        dlg=tk.Toplevel(self.root);dlg.title("Windows実機テスト "+__version__);dlg.transient(self.root);dlg.attributes("-topmost",True)
        dlg.geometry("570x"+str(min(700,max(440,self.root.winfo_screenheight()-140))))
        outer=ttk.Frame(dlg,padding=10);outer.pack(fill="both",expand=True)
        labels={"windows":"Windows","stock_game":"天則1.10a","archives":"ゲームデータ","swrstoys_registration":"SWRSToys基本設定","disk_headroom":"空き容量目安","native_exports":"ネイティブDLL","bundled_giuroll":"内蔵Giuroll"}
        states={"ok":"確認OK","fail":"要確認","not_checked":"未確認","not_applicable":"対象外"}
        ttk.Label(outer,text="起動前チェック（ゲーム・DLLは未実行）").pack(anchor="w")
        for key,label in labels.items():
            ttk.Label(outer,text=label+" : "+states.get(result["checks"].get(key),"未確認")).pack(anchor="w")
        ttk.Separator(outer).pack(fill="x",pady=5)
        ttk.Label(outer,text="Phase 40 Beta: 実機で観察した結果だけを記録してください。").pack(anchor="w")
        # Scrollable checklist, so a small display still exposes export/close.
        frm=ttk.Frame(outer);frm.pack(fill="both",expand=True)
        cv=tk.Canvas(frm,highlightthickness=0);sb=ttk.Scrollbar(frm,orient="vertical",command=cv.yview)
        cv.configure(yscrollcommand=sb.set);sb.pack(side="right",fill="y");cv.pack(side="left",fill="both",expand=True)
        rows=ttk.Frame(cv);iid=cv.create_window((0,0),window=rows,anchor="nw")
        rows.bind("<Configure>",lambda _:cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>",lambda e:cv.itemconfigure(iid,width=e.width))
        options={"not_tested":"未実施","pass":"成功","fail":"失敗","not_applicable":"対象外"}
        variables={}
        for i,(key,label) in enumerate(CHECKLIST.items()):
            v=tk.StringVar(value="未実施");variables[key]=v
            ttk.Label(rows,text=label).grid(row=i,column=0,sticky="w",pady=4)
            ttk.Combobox(rows,textvariable=v,values=list(options.values()),state="readonly",width=9).grid(row=i,column=1,sticky="e",padx=3)
        rows.columnconfigure(0,weight=1)
        def save_report():
            path=filedialog.asksaveasfilename(parent=dlg,title="ローカル診断JSONを保存",initialfile="SokuMatch-Windows-trial.json",defaultextension=".json",filetypes=[("JSON","*.json")])
            if not path:return
            manual={k:next(s for s,l in options.items() if l==v.get()) for k,v in variables.items()}
            try:
                export_trial(path,result,manual,self.session or self.last_session)
                messagebox.showinfo("診断保存","診断JSONを保存しました。外部送信はしていません。共有する場合は内容をご確認ください。",parent=dlg)
            except (OSError,ValueError,TypeError,KeyError):messagebox.showwarning("診断保存","診断を保存できませんでした。",parent=dlg)
        ttk.Button(outer,text="診断JSONを保存",command=save_report).pack(anchor="e",pady=4)
        ttk.Label(outer,text="自動検証ではありません。対戦ログ・IP・認証情報は出力しません。",wraplength=520).pack(anchor="w")
        dlg.grab_set()
    def check_compatibility(self):
        dest=self.session or self.last_session
        if not dest:messagebox.showinfo("併用確認","先にSokuMatchで天則を起動してください。");return
        db=None
        if messagebox.askyesno("天則観との照合","天則観の対戦履歴DBと読み取り専用で照合しますか？\nいいえの場合はMODとメニューの状態のみ確認します。"):
            db=filedialog.askopenfilename(title="天則観のDBを選択",filetypes=[("SQLite","*.db"),("すべて","*.*")])
            if not db:return
        from .compatibility import report
        try:
            pid=self.process.pid if self.process and self.process.poll() is None and dest==self.session else None
            result=report(dest,db,live_pid=pid)
            mods=result["module_snapshot"] or {};menu=result["menu"];tsk=result["tensokukan"]
            text=f"内蔵Giurollロード確認: {mods.get('builtin_giuroll_loaded','未観測')}\n他Giuroll名DLL数: {mods.get('other_named_giuroll_count','未観測')}\n別名Giuroll候補: {mods.get('other_alias_giuroll_count','未観測')}\nメニュー描画通知: {menu['render_evidence']}\n標準入力操作通知: {menu['input_evidence']}\n通常メニュー復帰通知: {menu['return_evidence']}"
            if mods:text+=f"\n登録DLLロード: {sum(m.get('loaded') is True for m in mods.get('configured_modules',[]))}/{len(mods.get('configured_modules',[]))}\n未登録のゲーム内DLL: {len(mods.get('unexpected_local_dlls',[]))}"
            if "autopunch_named_count" in mods:
                text+="\nAutopunch名の読み込みDLL数: "+str(mods["autopunch_named_count"])
                if mods.get("autopunch_isolation") and mods["autopunch_named_count"]:text+="（除外設定中も検出）"
            if tsk:text+=f"\n天則観との一意一致: {tsk['unique_matches']}/{tsk['sokurank_candidates']}\n要確認: {tsk['ambiguous_matches']+tsk['unmatched_sokurank']}\n余分な天則観記録: {tsk['unused_tsk_rows']}"
            messagebox.showinfo("併用確認（診断情報）",text+"\n目視確認が必要です。ログをセッションフォルダへ保存しました。")
        except (OSError,ValueError,KeyError,__import__("sqlite3").Error) as exc:messagebox.showwarning("併用確認",str(exc))
    def force_stop(self):
        if not self.process or self.process.poll() is not None or self.hung_since is None or time.monotonic()-self.hung_since<10:return
        if not messagebox.askyesno("応答なしの天則を終了","SokuMatchで起動した天則だけを強制終了します。未確定対戦を中断扱いにします。続けますか？"):return
        try:self.forced_stop=True;self.process.terminate()
        except OSError as exc:self.forced_stop=False;messagebox.showwarning("終了",str(exc))
    def retry_interrupted(self):
        if MOD_COMPAT_TEST:return
        if self.recovery_busy or self.process is not None:return
        dest=self.last_session or self.session
        if not dest or not (dest/"sokurank/interruption-report.json").is_file():return
        if not self.integration_config or "server_ip" not in self.integration_config:
            messagebox.showinfo("復旧","前回と同じ統合テスト設定・アカウントを選択してください。");return
        choice=messagebox.askyesnocancel("中断対戦","はい: 中断報告を確認し、再戦を予約して再起動\nいいえ: 中断報告の確認のみ\nキャンセル: 何もしない")
        if choice is None:return
        self.recovery_busy=True;self.start.state(["disabled"]);self.retry_button.state(["disabled"])
        import queue
        result=queue.Queue();cfg=dict(self.integration_config)
        def worker():
            try:result.put((rec.retry_interruption(dest/"sokurank",cfg,vote=choice),None))
            except Exception as exc:result.put((None,str(exc)))
        threading.Thread(target=worker,daemon=True).start()
        def check():
            try:details,error=result.get_nowait()
            except queue.Empty:self.root.after(200,check);return
            self.recovery_busy=False;self.start.state(["!disabled"]);self.retry_button.state(["!disabled"])
            if error:messagebox.showwarning("復旧",error);return
            self.status.set("中断報告確認済み: "+str(details.get("state")))
            if choice:self.launch()
        self.root.after(100,check)
    def launch(self):
        if getattr(self,"auth_busy",False) or self.update_busy or self.recovery_busy or self.finalizing or self.process is not None:return
        if MOD_COMPAT_TEST:
            self.lan.set(False);self.integration_config=None;self.lan_error=False
            if not messagebox.askyesno("MOD併用テスト","天則の検証用コピーを選択していますか？\n通常のネット対戦・実対戦は行わずF8/F9とMOD設定だけを確認してください。",default="no"):return
        if RANKED_TEST_MODE and not self.join_online(False):return
        if not RANKED_TEST_MODE and not self.direct and self.lan.get() and not self.join_online(False):return
        if self.lan.get() and (self.lan_error or not self.integration_config):
            messagebox.showerror("試験モード","有効な試験設定を登録するか、試験モードを解除してください。");return
        try:
            if any(d.get("phase")=="running" for _,d in rec.recover_sessions(CONFIG/"sessions")):
                messagebox.showwarning("前回のゲーム","前回の天則を終了してから起動してください。");return
        except (OSError,ValueError):return
        if self.lan.get() and self.integration_config and "invite_reference" in self.integration_config:
            from .internet_room import load_invite
            try:self.integration_config=load_invite(LAN_REFERENCE)
            except (OSError,ValueError):
                # Keep the last trusted reference; game UI shows auth failure.
                pass
        if not self.save():return
        try:
            # Clean positively identified leftovers before detecting this launch's environment.
            from .ini_repair import confirm_restore
            assert_game_stopped();recover_direct(CONFIG/"sessions",resolve_conflict=confirm_restore)
            selected_mode=self.select_launch_mode()
        except (OSError,ValueError) as exc:
            messagebox.showerror("起動できません",str(exc));return
        if self.safe_mode.get() and selected_mode not in ("swrstoys","modloader"):
            messagebox.showerror("MOD切り分け起動","SWRSToys環境でのみ利用できます。");return
        proxy=PACKAGE/"build"/"d3d9.dll"
        module=PACKAGE/"build"/"SokuRankModule.dll"
        if not (module if self.swt.get() else proxy).is_file():
            messagebox.showinfo("ビルドが必要","Windows x86ネイティブビルドが未配置です。配布ZIPを新しいフォルダーに全て展開してください。困ったときは.txt を参照してください。")
            return
        dest=None
        try:
            game=remember_game(self.game.get())
            trusted_winmm=None
            if self.swt.get():
                from .swrstoys import winmm_candidate
                candidate=winmm_candidate(game.parent)
                if candidate:_,trusted_winmm=candidate
            safe_mode=self.safe_mode.get()
            isolate_ap=self.lan.get() and not self.allow_ap.get()
            selective_approval=None
            if selected_mode=="modloader" and not safe_mode:
                from .modloader import selective_candidate
                proposal=selective_candidate(game.parent,isolate_ap=isolate_ap)
                if proposal is not None:
                    if not confirm_selective_mods(self.root,proposal):
                        self.status.set("MOD一時除外をキャンセルしました。ゲームは起動しません。")
                        return
                    selective_approval=proposal
            if selected_mode=="modloader" and trusted_winmm is not None:
                if not messagebox.askyesno("既存 winmm.dll の確認",
                    "ゲームフォルダーの winmm.dll は登録MODの一時除外・切り分けの対象外です。\n"
                    "このDLLが読み込まれる可能性があります。形式確認のみで、互換性や安全性は未検証です。\n"
                    "信頼済みのDLLであることを確認できる場合に限り続行してください。\nSHA-256: "+trusted_winmm,
                    default="no"):
                    self.status.set("winmm.dll の確認をキャンセルしました。ゲームは起動しません。")
                    return
            # Existing user-installed MODs in the explicitly selected game directory
            # are used by default. Retain all path/PE/hash checks and the final
            # auto-mode recheck; prepare_direct rejects unsupported combinations.
            if auto_launch_mode(game)!=selected_mode:
                raise ValueError("MOD構成が起動直前に変わりました。もう一度起動してください。")
            from .standalone import digest
            loader_sha=digest(game.parent/"d3d9.dll") if self.swt.get() else None
            fallback=selected_mode=="swrstoys" and (self.compat_force.get() or prefers_default_ini(game,loader_sha))
            dest=prepare_direct(game,CONFIG/"sessions",self.settings,proxy,swrstoys=self.swt.get(),module=module,trusted_winmm=trusted_winmm,stock_giuroll="--stock-giuroll" in sys.argv[1:],safe_mode=safe_mode,default_ini=fallback,isolate_ap=isolate_ap,selective_approval=selective_approval)
            self.session=dest; self.last_session=dest; self.loader_seen=False
            self.next_startup_probe=0;self.startup_probe_done=False;self.startup_warning_shown=False
            self.startup_probe_status.set("起動・通信エンジン実測: 確認待ち")
            self.hung_since=None;self.forced_stop=False;self.started_at=time.monotonic()
            record=rec.read_json(dest/"direct-launch.json");disabled=record["disabled_count"]
            rec.begin_session(dest,"swrstoys" if self.swt.get() else "standalone",self.lan.get(),game_path=record["game"])
            from .display import windowresizer_registered
            from .maintenance import status as maintenance_status
            self.windowresizer_active=windowresizer_registered(dest)
            self.maintenance_action=None;self.maintenance_started=0;self.maintenance_ref=None
            maintenance_status(dest/"sokurank","ready",self.display_mode.get(),self.windowresizer_active)
            if not safe_mode and selective_approval is None:remember_launch(game,self.swt.get(),trusted_winmm,default_ini=fallback,loader_sha=loader_sha)
            self.exit_drain=ExitDrain(timeout=15.0 if self.lan.get() and self.integration_config else 5.0)
            self.stop_workers=threading.Event()
            if self.lan.get():
                from .integration_bridge import initial_status
                initial_status(dest/"sokurank")
            self.process=launch_direct(dest,lan_test=self.lan.get(),display_mode=self.display_mode.get())
            # Install the life-cycle callback immediately after Popen returns:
            # failures in later UI/worker initialization must not orphan the child.
            self.root.after(100,self.poll)
            if self.lan.get() and not RANKED_TEST_MODE:
                from .public_release import refresh_announcements
                threading.Thread(target=refresh_announcements,args=(dest/"sokurank",self.stop_workers),daemon=True).start()
            try:rec.mark_running(dest,self.process.pid)
            except (OSError,ValueError):self.status.set("セッション記録に失敗しました。ゲーム終了までランチャーを閉じないでください。")
            self.status.set(f"内蔵通信エンジン の初期化通知待ち（既存登録 {disabled} 件無効化）。")
            self.start.state(["disabled"])
            self.game_controls(False)
            self.monitor=threading.Thread(target=self.observe,args=(dest,self.process,bool(self.lan.get() and self.integration_config and "server_ip" in self.integration_config)),kwargs={"stop_event":self.stop_workers},daemon=True);self.monitor.start()
            if self.lan.get() and self.integration_config:
                from .integration_bridge import run_bridge,run_invited_bridge
                if "invite_reference" in self.integration_config:run_bridge=run_invited_bridge
                self.bridge_thread=threading.Thread(target=run_bridge,args=(dest/"sokurank",self.process,{**self.integration_config,"match_policy_path":str(CONFIG/"match-policy.json"),"ranked_test_required":RANKED_TEST_MODE}),kwargs={"stop_event":self.stop_workers},daemon=True);self.bridge_thread.start()
            else:
                from .match_demo import run_bridge
                self.bridge_thread=threading.Thread(target=run_bridge,args=(dest/"sokurank",self.process),kwargs={"stop_event":self.stop_workers},daemon=True);self.bridge_thread.start()
        except (OSError,ValueError,subprocess.SubprocessError,RuntimeError,tk.TclError) as e:
            if dest and self.process is None:
                try:rec.mark_launch_failed(dest,e)
                except (OSError,ValueError):pass
                try:cleanup_direct(dest)
                except (OSError,ValueError):pass
            if self.process is not None:
                write_shutdown_diagnostic(dest,"worker_start",e)
                # The child is already running; supervisor remains responsible
                # for its lifecycle. Never stop or mark the live child ended.
                self.status.set("ゲームは起動済みですが後処理の初期化に失敗しました。")
            else:messagebox.showerror("起動できません",str(e)+"\n\n困ったときは.txt を参照してください。")
    def observe(self,dest,process,continuous=False,*,stop_event=None):
        # Observer writes only local evidence, not ranked results.
        try:
            from .standalone import digest
            game=rec.expected_game(dest);reader=WinReader(game,digest(game),"giuroll-hagb",expected_pid=process.pid)
            observer=Observer(dedup_window_seconds=12,ko_stable_seconds=.6,read_grace_seconds=.3)
            from .connection import Ticket,read_ack
            from .evidence import MatchEvidence,TitleReturn,return_record
            from .continuation import supported
            from .settings import atomic_write
            evidence=None
            evidence_folder=None
            title_return=TitleReturn();return_written=0
            last_sample=None;sample_count=0
            folder=dest/"sokurank"
            try:
                from contextlib import ExitStack
                with ExitStack() as stack:
                    f=stack.enter_context((dest/"observation.jsonl").open("x",encoding="utf-8"))
                    try:trace=stack.enter_context((dest/"battle-transitions.jsonl").open("x",encoding="utf-8"))
                    except OSError:trace=None
                    while process.poll() is None and not (stop_event and stop_event.is_set()):
                        if (folder/"connection-ticket.json").exists() and (folder/"connect-result.txt").exists():
                            try:
                                ticket=Ticket(**json.loads((folder/"connection-ticket.json").read_text(encoding="utf-8")))
                                ack=read_ack(folder,ticket)
                                if ack and (evidence is None or ticket.request_id!=evidence.t.request_id):
                                    evidence=MatchEvidence(ticket,require_start_identity=True,variable_profiles=True);evidence.dispatch(ack)
                                    evidence_folder=folder/"evidence"/ticket.request_id if continuous and supported(folder) else folder
                                    evidence_folder.mkdir(parents=True,exist_ok=True)
                                    base_folder=evidence_folder
                                    series_index=0
                                    gap_games=[];gap_results=[]
                                    series_capable=continuous and supported(folder)
                                    # Discard pre-dispatch observations and retain Giuroll duplicate baseline.
                                    last=observer.last_ko_notice;observer=Observer(dedup_window_seconds=12,ko_stable_seconds=.6,read_grace_seconds=.6,start_identity="observed",start_stable_seconds=.15,continuous_replay=series_capable);observer.last_ko_notice=last
                                    title_return=TitleReturn();return_written=0
                            except (OSError,ValueError,TypeError,KeyError):pass
                        try:
                            sample=reader.sample()
                            if reader.pid not in (None,process.pid):
                                reader.close();sample=None
                        except ReadError:sample=None
                        # Bounded diagnostic only: no pointers, profile names, credentials or network data.
                        signature=(sample.scene,sample.comm,sample.mode,sample.left_id,sample.right_id,sample.left_win,sample.right_win, sample.battle_key) if sample else None
                        if trace is not None and signature!=last_sample and sample_count<4096:
                            changed=bool(signature and last_sample and signature[-1]!=last_sample[-1])
                            try:
                                trace.write(json.dumps({"at":int(time.time()*1000),"sample":list(signature[:-1]) if signature else None,"allocation_changed":changed})+"\n")
                                trace.flush();sample_count+=1
                            except OSError:trace=None
                        last_sample=signature
                        for event in observer.feed(sample):
                            f.write(json.dumps(event,ensure_ascii=False)+"\n");f.flush()
                            if evidence:
                                if series_capable and evidence.state in ("aborted","review"):
                                    # Do not shift later observed games onto an unresolved server index.
                                    # Retain their identities for diagnosis without submitting a guessed result.
                                    gid=event.get("game_id")
                                    if isinstance(gid,str) and gid!=evidence.game:
                                        if event.get("event")=="game_observed" and len(gap_games)<128 and gid not in gap_games:gap_games.append(gid)
                                        if event.get("event")=="result_candidate" and gid in gap_games and gid not in gap_results:gap_results.append(gid)
                                        try:atomic_write(base_folder/"series-gap.json",json.dumps({"unresolved_index":series_index,"detail":evidence.detail,"later_game_ids":gap_games,"later_candidate_ids":gap_results},ensure_ascii=True).encode("ascii"))
                                        except OSError:pass
                                if series_capable and event.get("event")=="game_observed" and evidence.state=="complete_candidate":
                                    series_index+=1
                                    evidence_folder=base_folder/f"game-{series_index}"
                                    evidence_folder.mkdir(parents=True,exist_ok=True)
                                    evidence=MatchEvidence(evidence.t,require_start_identity=True,variable_profiles=True)
                                    evidence.dispatch("dispatched")
                                    title_return=TitleReturn();return_written=0
                                candidate=evidence.feed(event)
                                if evidence.start and not (evidence_folder/"bound-start.json").exists():atomic_write(evidence_folder/"bound-start.json",json.dumps(dict(evidence.start,series_index=series_index) if series_capable else evidence.start,ensure_ascii=False).encode("utf-8"))
                                if evidence.state in ("aborted","review") and not (evidence_folder/"bound-abort.json").exists():atomic_write(evidence_folder/"bound-abort.json",json.dumps({"match_id":evidence.t.match_id,"request_id":evidence.t.request_id,"reason":evidence.state,"detail":evidence.detail,"game_id":evidence.game}).encode("utf-8"))
                                if candidate:atomic_write(evidence_folder/"bound-candidate.json",json.dumps(candidate,ensure_ascii=False,indent=2).encode("utf-8"))
                                atomic_write(evidence_folder/"evidence-state.txt",(evidence.state+"\n").encode("ascii"))
                        if evidence and evidence_folder:
                            marker=evidence_folder/"bound-return.json"
                            now=time.monotonic()
                            if title_return.feed(sample,evidence,now):
                                if now-return_written>=.5:
                                    try:atomic_write(marker,json.dumps(return_record(evidence,time.time())).encode("utf-8"));return_written=now
                                    except OSError:pass
                            else:
                                try:marker.unlink(missing_ok=True)
                                except OSError:pass
                                return_written=0
                        observer.events.clear()
                        if stop_event:stop_event.wait(.05)
                        else:time.sleep(.05)
            finally:reader.close()
        except Exception as exc:
            (dest/"observation-error.txt").write_text(str(exc),encoding="utf-8")
    def game_controls(self, enabled):
        for control in self.controls:control.state(["!disabled" if enabled else "disabled"])
    def poll(self):
        # Lifecycle is independent of optional UI/probe rendering.
        if self.process is None:return
        try:code=self.process.poll()
        except OSError as exc:
            write_shutdown_diagnostic(self.session,"process_poll",exc)
            self.root.after(500,self.poll);return
        if code is None:
            try:self._poll_running()
            except Exception as exc:
                write_shutdown_diagnostic(self.session,"running_poll",exc)
            finally:
                self.root.after(500,self.poll)
            return
        if not self.finalizing:
            # Popen's handle reports real child exit, unlike a missing window.
            self.finalizing=True
            self.stop_workers.set()
        decision=self.exit_drain.check(self.monitor,self.bridge_thread,now=time.monotonic())
        if decision=="waiting":
            self.root.after(100,self.poll);return
        timed_out=decision=="timeout"
        if timed_out:
            self.hard_exit_requested=True
            write_shutdown_diagnostic(self.session,"worker_timeout")
        self._finish_after_exit(code,timed_out)

    def _poll_maintenance(self):
        from . import maintenance as m
        folder=self.session/"sokurank"
        def status(value):m.status(folder,value,self.display_mode.get(),self.windowresizer_active)
        def cancel(value):
            if getattr(self,"maintenance_ref",None):
                self.maintenance_ref.unlink(missing_ok=True)
            self.maintenance_ref=None;self.maintenance_action=None
            m.release(folder);status(value)
        if getattr(self,"maintenance_action",None):
            if not m.posted(folder) and time.monotonic()-self.maintenance_started>30:cancel("cancelled")
            return
        try:action=m.read_grant(folder)
        except (ValueError,OSError,UnicodeError):cancel("error");return
        if not action:return
        try:
            # All actions are granted by the bridge only when no match is active.
            # Wait for confirmed game-menu close, never terminate the process.
            if (folder/"pending-network.txt").exists() or (folder/"processing-network.txt").exists():
                cancel("blocked");return
            if action=="maintenance_borderless" and self.windowresizer_active:
                cancel("blocked");return
            status("dialog")
            if action=="maintenance_invite" or ((RANKED_TEST_MODE or MOD_COMPAT_TEST) and action=="maintenance_logout"):cancel("blocked");return
            elif action=="maintenance_logout":
                if not messagebox.askyesno("ログアウト","このPCからログアウトし、再起動後はデモモードにしますか？\nサーバーのアカウント・戦績は削除しません。",default="no"):
                    cancel("cancelled");return
            if not messagebox.askyesno("天則の再起動","設定を適用するため天則を通常終了し、再起動しますか？\n対戦中の強制終了は行いません。",default="yes"):
                cancel("cancelled");return
            if self.process.poll() is not None:cancel("cancelled");return
            self.maintenance_action=action;self.maintenance_started=time.monotonic()
            m.approve(folder);status("closing")
        except Exception:
            cancel("error")

    def _commit_maintenance(self,dest,code,timed_out,failed):
        from . import maintenance as m
        action=getattr(self,"maintenance_action",None)
        ref=getattr(self,"maintenance_ref",None)
        try:
            if not action or not m.can_commit(dest/"sokurank",code,timed_out,failed,self.forced_stop):return False
            if action=="maintenance_invite" or (MOD_COMPAT_TEST and action=="maintenance_logout"):return False
            elif action=="maintenance_logout":
                from .discord_account import device
                device().unlink(missing_ok=True)
                LAN_REFERENCE.unlink(missing_ok=True);self.integration_config=None;self.lan_error=False;self.lan.set(False)
            elif action in ("maintenance_original","maintenance_borderless"):
                mode=action.removeprefix("maintenance_")
                save_mode(DISPLAY_PATH,mode);self.display_mode.set(mode)
            return True
        finally:
            if ref:ref.unlink(missing_ok=True)
            self.maintenance_ref=None;self.maintenance_action=None

    def _persist_display(self):
        folder=self.session/"sokurank"
        mode=rec.read_marker(folder,"display-preference.txt")
        if mode not in ("original","borderless"):return
        if mode=="borderless" and self.windowresizer_active:return
        save_mode(DISPLAY_PATH,mode);self.display_mode.set(mode)
        from .maintenance import status
        if not getattr(self,"maintenance_action",None):status(folder,"ready",mode,self.windowresizer_active)
        (folder/"display-preference.txt").unlink(missing_ok=True)

    def _poll_running(self):
        from .diagnostic_report import service_request
        service_request(self.session)
        try:self._persist_display()
        except (OSError,ValueError):pass
        try:
            pending=apply_game_pending(self.session/"sokurank"/"pending-network.txt",SETTINGS)
            if pending:
                self.settings=pending
                self.delay.set(pending.default_delay);self.rollback.set(pending.max_rollback_preference)
                self.target.set(pending.auto_delay_rollback);self.auto.set(pending.enable_auto_delay);self.stats.set(pending.enable_network_stats_by_default)
        except (OSError,ValueError,UnicodeError):pass  # request remains available for retry
        self._poll_maintenance()
        diag=rec.startup_status(self.session/"sokurank",time.monotonic()-self.started_at)
        if self.windowresizer_active:
            self.display_status.set("WindowResizer登録あり：SokuMatch内蔵ボーダーレスは無効。ゲームのウィンドウモードで Alt+Enter。")
        elif self.display_mode.get()=="borderless":
            state=rec.read_marker(self.session/"sokurank","display-status.txt")
            self.display_status.set({"waiting_windowed":"天則を通常のウィンドウモードへ切替後、ネットワーク画面へ。","waiting_window":"前景の通常ウィンドウを待っています。","borderless_applied":"ボーダーレス適用通知あり（4:3）。","borderless_failed_restored":"適用失敗。元のウィンドウに復元。","borderless_restore_failed":"復元失敗。天則を通常終了してください。"}.get(state,"ネットワーク画面で適用します。"))
        else:self.display_status.set("天則・既存MODの画面制御を維持します。")
        try:hung=rec.hung_window(self.process.pid)
        except (OSError,ValueError):hung=False
        if hung:
            if self.hung_since is None:self.hung_since=time.monotonic()
        else:self.hung_since=None
        stalled=self.hung_since is not None and time.monotonic()-self.hung_since>=10
        self.force_button.state(["!disabled" if stalled else "disabled"])
        from .render_health import observe
        try:
            render_health=observe(self.session/"sokurank",self.process.pid,hung=stalled)
            if render_health["state"] in ("render_gap","window_hung"):
                path=self.session/"render-diagnostic.json"
                if not path.exists() or stalled:
                    if not stalled or not (self.session/"hung-diagnostic.json").exists():
                        rec.write_json(path,{"schema":1,**render_health})
        except (OSError,ValueError):render_health={"state":"unobserved"}
        try:
            self.loader_seen=(self.session/"sokurank"/"loader-status.txt").read_text(encoding="ascii")=="giuroll=0.6.18\ninitialized=1\n"
            if self.loader_seen:self.status.set("内蔵通信エンジン ローダー通知を受信。ゲーム内ネットワーク画面へ。")
        except (OSError,UnicodeError):pass
        if not self.startup_probe_done and time.monotonic()>=self.next_startup_probe:
            self.next_startup_probe=time.monotonic()+3
            from .startup_probe import capture
            try:
                probe=capture(self.session,self.process.pid)
                state=probe["state"]
                label={"native_error":"ネイティブ起動エラー","duplicate_named_giuroll":"Giuroll重複疑い",
                       "waiting_for_module":"対象DLLまたはローダー通知待ち","waiting_for_window":"ゲームウィンドウ待ち",
                       "standalone_init_observed":"対象DLLロード・初期化成功戻り値・ウィンドウを観測",
                       "swrstoys_loaded_abi_only":"SWRSToys経由のDLLロード・ABI・ウィンドウを観測（内部初期化は別途確認）",
                       "loader_notification_only":"ローダー通知あり（初期化の直接証跡なし）",
                       "inspection_unavailable":"モジュール／ウィンドウの取得不可","process_unavailable":"対象プロセスなし"}
                self.startup_probe_status.set("起動・通信エンジン実測: "+label.get(state,"未確認"))
                self.startup_probe_done=state in ("standalone_init_observed","swrstoys_loaded_abi_only")
                if not self.startup_probe_done and not getattr(self,"startup_warning_shown",False) and time.monotonic()-self.started_at>=30:
                    self.startup_warning_shown=True
                    self.status.set("内蔵通信エンジン / SokuMatchの読み込みを確認できません。")
                    advice="ゲームを終了して起動診断を確認してください。"
                    if remember_missing_modules(self.session):
                        advice="既存SWRSToysで内蔵2モジュールが未読込です。ゲームを通常終了してSokuMatchを再起動すると、元のINIを一時切替する互換直接起動へ自動変更します。ゲームのコピーは作成しません。"
                    messagebox.showwarning("SokuMatch 起動未確認","内蔵通信エンジン / SokuMatchの読み込みを30秒以内に確認できませんでした。"+advice+"\n診断ログ: userdata/sessions")
            except (OSError,ValueError,TypeError):self.startup_probe_status.set("起動・通信エンジン実測: 診断取得失敗")
        import configparser
        p=configparser.ConfigParser(interpolation=None)
        try:
            p.read(self.session/"sokurank"/"integration-status.ini",encoding="utf-16")
            state=p.get("Integration","state",fallback="")
            ready=state=="host_confirm"
            rematch=p.get("Integration","rematch",fallback="unavailable")
            continuous=p.get("Integration","continuous",fallback="0")=="1"
            auto=p.get("Integration","auto_search",fallback="0")=="1"
            rearm=p.get("Integration","rearm_available",fallback="0")=="1"
            route=p.get("Integration","route",fallback="-")
            trans=p.get("Integration","transport",fallback="-")
            coord=p.get("Integration","coordinator",fallback="-")
            rtt=p.get("Integration","live_rtt",fallback="-")
            loss=p.get("Integration","live_loss",fallback="-")
            reason=p.get("Integration","terminal_reason",fallback="-")
            last_issue=p.get("Integration","last_issue",fallback="-")
            if time.time()-p.getint("Integration","updated_at",fallback=0)>10:coord="status_stale"
            eligible=state=="complete" or (state=="disputed" and reason in ("desync_reported","game_interrupted"))
            stage=p.get("Integration","recovery_stage",fallback="none")
            detector=p.get("Integration","desync_detector",fallback="unavailable")
            remaining=p.get("Integration","rematch_remaining",fallback="0")
            mid=p.get("Integration","match_id",fallback="-")
            pending=RANKED_TEST_MODE and coord=="ready" and p.get("Integration","ranked_choice_pending",fallback="0")=="1"
            return_pending=RANKED_TEST_MODE and p.get("Integration","ranked_return_pending",fallback="0")=="1"
            index=p.getint("Integration","ranked_choice_index",fallback=0)
            if pending and index in (1,2) and mid!="-":
                self.ranked_choice_context=(mid,index)
                own_choice="同意済み" if p.get("Integration","ranked_choice_own",fallback="none")=="continue" else "未選択"
                peer_choice="同意済み" if p.get("Integration","ranked_choice_peer",fallback="none")=="continue" else "未選択"
                self.ranked_choice_text.set(f"セット {p.get('Integration','ranked_set_own')} - {p.get('Integration','ranked_set_peer')} ｜ 残り {p.get('Integration','ranked_choice_remaining')} 秒\n自分：{own_choice} ／ 相手：{peer_choice}\n双方が同意するまでゲーム側で再戦しないでください。")
                self.ranked_continue.state(["disabled" if p.get("Integration","ranked_choice_own",fallback="none")=="continue" else "!disabled"])
                self.ranked_end.state(["!disabled"])
                if not self.ranked_choice_frame.winfo_ismapped():self.ranked_choice_frame.pack(anchor="w",fill="x",before=self.next_button,pady=4)
            elif RANKED_TEST_MODE and coord=="ready" and p.get("Integration","ranked_choice_ready",fallback="0")=="1" and index in (1,2) and mid!="-":
                self.ranked_choice_context=(mid,index)
                self.ranked_choice_text.set(f"双方が同意しました。残り {p.get('Integration','ranked_choice_remaining',fallback='-')} 秒以内にゲーム側で再戦を選択してください。\n開始前ならここで終了できます。")
                self.ranked_continue.state(["disabled"]);self.ranked_end.state(["!disabled"])
                if not self.ranked_choice_frame.winfo_ismapped():self.ranked_choice_frame.pack(anchor="w",fill="x",before=self.next_button,pady=4)
            elif return_pending:
                self.ranked_choice_context=None
                own="復帰済み" if p.get("Integration","ranked_return_own",fallback="0")=="1" else "未確認"
                peer="復帰済み" if p.get("Integration","ranked_return_peer",fallback="0")=="1" else "未確認"
                self.ranked_choice_text.set(f"セット終了 {p.get('Integration','ranked_set_own',fallback='-')} - {p.get('Integration','ranked_set_peer',fallback='-')} ｜ 自分：{own} ／ 相手：{peer}\nネット対戦メニューへ戻ってください。残り {p.get('Integration','ranked_return_remaining',fallback='-')} 秒")
                self.ranked_continue.state(["disabled"]);self.ranked_end.state(["disabled"])
                if not self.ranked_choice_frame.winfo_ismapped():self.ranked_choice_frame.pack(anchor="w",fill="x",before=self.next_button,pady=4)
            elif RANKED_TEST_MODE:
                # Local/demo and ordinary modes must not operate the ranked-only panel.
                self.ranked_choice_context=None;self.ranked_choice_frame.pack_forget()
            if self.restart_mid and (mid!=self.restart_mid or rematch!="restart"):self.restart_mid=None
            if reason in ("desync_reported","game_interrupted") or stage=="reporting" or stage=="waiting_peer_session":
                if not self.recovery_frame.winfo_ismapped():self.recovery_frame.pack(anchor="w",fill="x",before=self.next_button,pady=4)
                message={"reporting":"Giurollが同期ズレを疑っています。結果保留を確認中です。","result_held":"対戦結果は保留です。レート変動はありません。再戦か別の相手を選択してください。","waiting_approval":"再戦承認待ち。","retry_approved":"双方承認済み。ネットワーク画面へ戻るか再起動してください。","return_to_menu":"ネットワーク画面へ戻ってください。戻れない場合は再起動を選択。","restart_required":"再起動が必要です。","waiting_peer_session":"相手がネットワーク画面へ戻るのを待っています。"}.get(stage,"対戦結果保留")
                if reason=="game_interrupted" and stage in ("result_held","waiting_approval"):message="対戦中断：レート変動なし。再戦の双方承認を待ちます。"
                if self.restart_mid==mid and stage=="restart_required":message="再起動予約済み。天則を通常終了してください。"
                if stage=="result_held" and p.get("Integration","desync_source",fallback="")=="giuroll_suspected":message="Giuroll自動検出（疑い）: "+message
                if rematch in ("waiting","invited","restart"):message+=f" 予約残り {remaining} 秒"
                if coord!="ready":message+="（サーバー通信状態を確認してください）"
                self.recovery_status.set(message)
                self.restart_retry_button.state(["!disabled" if coord=="ready" and reason in ("desync_reported","game_interrupted") and rematch=="restart" and state in ("disputed","rearming","restart_required") and not self.restart_mid else "disabled"])
            else:self.recovery_frame.pack_forget()
            self.transport_status.set(f"経路 {route} ｜ RTT {rtt} ms / 損失 {loss}% ｜ {trans} / {coord} ｜ 同期監視 {detector}" + (f" ｜ 終了理由 {reason}" if reason!="-" else f" ｜ 最終障害 {last_issue}" if last_issue not in ("-","none") else ""))
            if state in ("host_auto_wait","dispatched","connected","complete","disputed","failed","expired","waiting_rematch","rearming","restart_required"):
                msg=p.get("Integration","message",fallback="")
                if state=="complete":
                    result="勝利" if p.get("Integration","result",fallback="")=="win" else "敗北"
                    score=p.get("Integration","score_own",fallback="-")+"-"+p.get("Integration","score_peer",fallback="-")
                    rating=p.get("Integration","rating_after",fallback="-")
                    delta=p.get("Integration","rating_delta",fallback="-")
                    suffix={"restart":"両者承認済み。ネットワークメニューへ戻ってください。" if continuous else "両者承認済み。ゲームを終了して再起動してください。","waiting":"相手の再戦承認待ち","invited":"相手から再戦希望が届きました"}.get(rematch,"")
                    self.status.set(f"{result} {score} ｜ レート {rating} ({delta}) ｜ {suffix}")
                else:self.status.set({"restart_required":"再戦のためにゲーム再起動が必要","rearming":"次の対戦準備中。ネットワークメニューへ戻ってください。","host_auto_wait":"ホストの待受を自動確認中","disputed":"観測不一致・要確認","failed":"統合テスト失敗","expired":"期限切れ","waiting_rematch":"再戦：相手の新規起動待ち","connected":"相手の勝敗候補を待機中" if msg=="awaiting_peer_candidate" else "双方のネット対戦開始を観測","dispatched":"接続命令発行済み・対戦開始待ち"}[state])
        except (OSError,ValueError,configparser.Error):
            ready=False;state="";rematch="unavailable";continuous=False;auto=False;rearm=False;eligible=False
            self.restart_retry_button.state(["disabled"])
            self.ranked_choice_context=None;self.ranked_choice_frame.pack_forget()
        self.host_ready_button.state(["!disabled" if ready else "disabled"])
        self.rematch_button.state(["!disabled" if eligible and rematch in ("available","invited") else "disabled"])
        self.cancel_rematch_button.state(["!disabled" if state=="waiting_rematch" or ((eligible or state in ("rearming","restart_required")) and rematch in ("waiting","restart","invited")) else "disabled"])
        self.desync_button.state(["!disabled" if state in ("connected","dispatched") else "disabled"])
        self.next_button.state(["!disabled" if rearm and (not eligible or rematch in ("available","unavailable")) else "disabled"])
        self.auto_button.configure(text="自動再検索 ON" if auto else "自動再検索 OFF")
        self.auto_button.state(["!disabled" if continuous and (state in ("complete","idle") or auto) else "disabled"])
        if stalled:
            try:rec.write_json(self.session/"hung-diagnostic.json",{"schema":1,"pid":self.process.pid,"device":rec.read_marker(self.session/"sokurank","device-status.txt"),"display":rec.read_marker(self.session/"sokurank","display-status.txt"),"render":render_health}) if not (self.session/"hung-diagnostic.json").exists() else None
            except OSError:pass
            self.status.set("天則が10秒以上応答していません。必要な場合は終了ボタンを使用できます。")
            if self.direct and self.root.state()=="withdrawn":self.root.deiconify()
        elif diag["stage"]=="native_error":self.status.set("起動診断: "+diag["detail"])
        elif diag["stage"]=="startup_timeout":self.status.set("Giuroll初期化通知がありません。起動診断・ゲーム画面を確認してください。")
    def _finish_after_exit(self,code,timed_out):
        # Session state and pending settings are independent best-effort writes.
        # No modal dialogs in direct mode after the child has exited.
        dest=self.session
        result={}
        pending=None
        failed=False
        restart=False
        try:
            if dest:
                try:result=rec.finish_session(dest,code,requested=self.forced_stop)
                except Exception as exc:
                    failed=True;write_shutdown_diagnostic(dest,"finish_session",exc)
                self.last_session=dest
                # A normal exit before the warning timer must not discard confirmed loader failure.
                remember_missing_modules(dest)
                from .diagnostic_report import export_share
                try:export_share(dest)
                except (OSError,ValueError,TypeError,KeyError):pass
                try:self._persist_display()
                except (OSError,ValueError):pass
                try:
                    pending=apply_game_pending(dest/"sokurank"/"pending-network.txt",SETTINGS)
                except Exception as exc:
                    pending=None;failed=True;write_shutdown_diagnostic(dest,"save_pending",exc)
                if pending:
                    self.settings=pending
                    self.delay.set(pending.default_delay);self.rollback.set(pending.max_rollback_preference)
                    self.target.set(pending.auto_delay_rollback);self.auto.set(pending.enable_auto_delay);self.stats.set(pending.enable_network_stats_by_default)
                if self.restart_mid and not timed_out and not failed and not self.forced_stop:
                    try:
                        import configparser
                        p=configparser.ConfigParser(interpolation=None)
                        p.read(dest/"sokurank"/"integration-status.ini",encoding="utf-16")
                        d=p["Integration"]
                        restart=(code==0 and d.get("match_id")==self.restart_mid
                                 and d.get("state")=="restart_required" and d.get("rematch")=="restart")
                    except (OSError,ValueError,KeyError,configparser.Error):pass
                self.restart_mid=None
                if not timed_out:
                    try:cleanup_direct(dest)
                    except (OSError,ValueError) as exc:failed=True;write_shutdown_diagnostic(dest,"direct_cleanup",exc)
                if getattr(self,"maintenance_action",None):
                    try:restart=self._commit_maintenance(dest,code,timed_out,failed)
                    except Exception as exc:
                        failed=True;restart=False;write_shutdown_diagnostic(dest,"maintenance_commit",exc)
            # In setup mode as well as direct mode, never auto-restart after
            # a failed settings restoration or incomplete session cleanup.
            if failed:restart=False
            self.process=None
            self.finalizing=False
            # Do not reuse this process after a worker timeout; a late worker
            # belongs to the ended session. Normal direct exit always closes.
            if timed_out or (self.direct and not restart):
                return
            self.monitor=None;self.bridge_thread=None
            self.force_button.state(["disabled"])
            if dest and (dest/"sokurank/interruption-report.json").is_file():self.retry_button.state(["!disabled"])
            self.recovery_frame.pack_forget()
            self.desync_button.state(["disabled"]);self.transport_status.set("");self.start.state(["!disabled"]);self.game_controls(True)
            for button in (self.host_ready_button,self.rematch_button,self.cancel_rematch_button,self.next_button,self.auto_button):button.state(["disabled"])
            if pending:
                self.delay.set(pending.default_delay);self.rollback.set(pending.max_rollback_preference)
                self.target.set(pending.auto_delay_rollback);self.auto.set(pending.enable_auto_delay);self.stats.set(pending.enable_network_stats_by_default)
            info=result.get("exit") or {}
            if failed:self.status.set("終了時の保存に失敗しました。専用セッションの終了診断を確認してください。")
            elif info.get("kind") not in (None,"normal_exit"):
                self.status.set(f"天則終了: {info.get('kind')} {info.get('hex') or ''}。診断ログを保存しました。")
            else:self.status.set("ゲーム終了。ログはテスト版の専用userdata内に保存されます。")
            if restart:self.root.after(100,self.restart_after_exit)
        except Exception as exc:
            failed=True;restart=False
            write_shutdown_diagnostic(dest,"finalize_ui",exc)
        finally:
            # If finishing fails, direct mode must not silently remain hidden.
            if timed_out or (self.direct and (not restart or failed)):
                self.root.destroy()

    def restart_after_exit(self):
        self.launch()
        if self.direct and self.process is None:self.root.destroy()

    def close(self):
        if self.recovery_busy or self.finalizing or (self.process is not None and self.process.poll() is not None):
            messagebox.showinfo("終了処理","対戦情報の保存を待ってください。");return
        if self.update_busy:
            messagebox.showinfo("更新","更新確認または保存処理が完了するまでお待ちください。");return
        if self.process and self.process.poll() is None:
            messagebox.showinfo("ゲームを終了してください","先に非想天則を終了してください。");return
        self.root.destroy()

def main():
    root=tk.Tk()
    direct=getattr(sys,"frozen",False) and "--setup" not in sys.argv[1:] and not RANKED_TEST_MODE and not MOD_COMPAT_TEST
    if direct:root.withdraw()
    lock=None
    launcher=None
    try:
        if os.name=="nt":
            import msvcrt
            CONFIG.mkdir(parents=True,exist_ok=True)
            lock=(CONFIG/"launcher.lock").open("a+b")
            if lock.tell()==0:lock.write(b"0");lock.flush()
            lock.seek(0)
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                messagebox.showinfo("SokuMatch","この配布フォルダーのランチャーは既に起動しています。");root.destroy();return
        launcher=Launcher(root,direct=direct);root.mainloop()
    finally:
        if lock:lock.close()
    # Last resort only after the owned game has exited and the bounded drain
    # expired: the session and pending settings were handled before this point,
    # and the OS launch lock has been released. Exit only our frozen process,
    # never terminate any other processes.
    if launcher is not None and launcher.hard_exit_requested and getattr(sys,"frozen",False):
        os._exit(0)
if __name__=="__main__":main()

