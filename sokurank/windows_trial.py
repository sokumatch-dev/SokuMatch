"""Local Windows trial preflight and privacy-minimized evidence export."""
import os, shutil, platform, struct, json
from pathlib import Path
from . import __version__
from .standalone import validate_game, VENDOR, digest, GIUROLL_SHA256
from .buildcheck import pe_info, verify_native
from .recovery import startup_status, read_json, write_json, read_small
from .compatibility import menu_evidence
from .swrstoys import module_ini
from .display import windowresizer_registered

CHECKLIST = {
    "oi_overlay_f8":"OIOverlay有効・F8でSokuMatch表示",
    "oi_overlay_f9":"OIOverlay有効・F9で画面保存",
    "oi_overlay_ip":"OIOverlayのIP入力欄も表示・操作可能",
    "mod_individual_toggle":"OIOverlayだけOFF、ScoreTransferはONを維持",
    "mod_persist_restart":"再起動後に個別MOD設定が維持される",
    "mod_restore_prompt":"正常終了後に外部変更の復旧確認が繰り返されない",
    "launcher":"EXEの初回起動・ゲームパス再利用",
    "network_menu":"ネットワーク画面に追加メニュー表示",
    "controller":"標準方向・決定・戻る／コントローラー",
    "normal_netplay":"従来のIP接続・ホスト待受",
    "giuroll":"内蔵Giuroll・ディレイ設定適用",
    "swrstoys":"SWRSToys・既存MODの併用",
    "windowresizer":"WindowResizerのAlt+Enter・Alt+Tab",
    "tensokukan":"天則観の勝敗・重複照合",
    "lan_match":"2台LANで検索・承認・接続・勝敗",
    "rematch":"再戦・連続対戦",
    "interruption":"強制終了後の中断・復旧",
    "display":"従来画面・任意ボーダーレス・復帰",
    "internet_direct":"別回線でP2P接続・双方向対戦",
    "internet_relay":"別回線でリレー強制・対戦",
    "ranked_settlement":"ランク戦双方の勝敗・レート一度だけ反映",
    "free_settlement":"フリー戦レート不変・履歴反映",
    "server_restart":"待機中／検索中のサーバー再起動",
    "desync_recovery":"同期ズレ中断・復旧（レート変動なし）",
    "continuous_20":"各20試合以上・60分以上連続対戦",
    "process_exit":"正常終了・異常終了後にプロセス残留なし",
}
STATES=("not_tested","pass","fail","not_applicable")

def preflight(package,game,use_swrstoys, data_root, vendor=VENDOR):
    package=Path(package); checks={}
    def attempt(key,fn):
        try:checks[key]="ok" if fn() else "fail"
        except (OSError,ValueError,TypeError,KeyError,struct.error):checks[key]="fail"
    checks["windows"]="ok" if os.name=="nt" else "fail"
    checks["python_bits"]=struct.calcsize("P")*8
    game_path=None
    try:game_path=validate_game(game);checks["stock_game"]="ok"
    except (OSError,ValueError,TypeError):checks["stock_game"]="fail"
    checks["archives"]="not_checked"
    checks["swrstoys_registration"]="not_applicable" if not use_swrstoys else "not_checked"
    checks["disk_headroom"]="not_checked"
    if game_path:
        root=game_path.parent
        archives=[root/n for n in ("th123a.dat","th123b.dat","th123c.dat")]
        attempt("archives",lambda:all(p.is_file() and not p.is_symlink() for p in archives))
        if use_swrstoys:
            def registration():
                from .modloader import detected, plan
                if detected(root):
                    _,_,rows,_,_=plan(root)
                    return all(r["decision"]!="block" for r in rows.values())
                proxy=root/"d3d9.dll"
                from .swrstoys import checked, pe_x86
                checked(root/"SWRSToys.ini");pe_x86(proxy)
                module_ini(read_small(root/"SWRSToys.ini",131072),allow_duplicate_paths=True,allow_root_legacy=True)
                return True
            attempt("swrstoys_registration",registration)
        def space():
            base=Path(data_root).resolve()
            while not base.exists():base=base.parent
            size=sum(p.stat().st_size for p in archives if p.is_file())
            return shutil.disk_usage(base).free>=256*1024**2 and shutil.disk_usage(root).free>=16*1024**2
        attempt("disk_headroom",space)
    attempt("native_exports",lambda:verify_native(package/"build",vendor))
    attempt("bundled_giuroll",lambda:digest(Path(vendor)/"giuroll.dll")==GIUROLL_SHA256)
    return {"schema":1,"version":__version__,"platform":platform.system() if platform.system() in ("Windows","Linux","Darwin") else "other",
            "mode":"swrstoys" if use_swrstoys else "standalone","checks":checks,
            "ready_for_manual_trial":all(v=="ok" for k,v in checks.items() if k!="python_bits" and not(k=="swrstoys_registration" and not use_swrstoys)),
            "game_executed":False}

def validate_manual(values):
    if not isinstance(values,dict) or set(values)!=set(CHECKLIST) or any(v not in STATES for v in values.values()):
        raise ValueError("invalid manual checklist")
    return dict(values)

def default_manual():
    return dict.fromkeys(CHECKLIST,"not_tested")

def _bounded_int(x):
    return x if type(x) is int and 0<=x<=10**9 else None

def _bool(x):
    return x if type(x) is bool else None

def _enum(x,allowed):
    return x if isinstance(x,str) and x in allowed else "unknown"

def _menu_discovery(folder):
    """Only fixed enum/counter fields from native discovery telemetry."""
    result={}
    allowed={
        "menu-discovery.txt": {"reason":("not_observed","scene","active","object","submenu","stack_other","ready"),
                               "source":("none","stack","callback"),"process_calls":None,"render_calls":None,"root_calls":None,
                               **dict.fromkeys(("scene_rejections","active_rejections","object_rejections","submenu_rejections","stack_rejections","input_missing","input_unreadable","input_changed","input_implausible","input_verified"))},
        "overlay-discovery.txt":{"state":("not_attempted","device_pointer","end_scene_pointer","window_pointer","attached","hook_original_missing","hook_conflict","device_unready","mode_unknown","swap_failed"),"attempts":None}}
    for name,fields in allowed.items():
        try:
            with (folder/name).open("rb") as f:raw=f.read(2049)
            if len(raw)>2048:continue
            values=dict(line.split("=",1) for line in raw.decode("ascii").splitlines() if "=" in line)
            if values.get("schema")!="1":continue
            item={}
            for field,options in fields.items():
                v=values.get(field,"")
                if options is None:
                    if v.isascii() and v.isdigit() and len(v)<=10:item[field]=_bounded_int(int(v))
                elif v in options:item[field]=v
            result[name.removesuffix(".txt")]=item
        except (OSError,UnicodeError,ValueError):continue
    try:
        with (folder/"menu-acquisition-status.txt").open("rb") as f:raw=f.read(2049)
        if len(raw)<=2048:
            values=dict(line.split("=",1) for line in raw.decode("ascii").splitlines() if "=" in line)
            if values.get("source")=="stock_selected_keymap":
                item={"source":"stock_selected_keymap"}
                if values.get("gate") in ("not_observed","menu_hook","end_scene_slot","window_not_visible","render_callback","render_mode","ready"):
                    item["gate"]=values["gate"]
                if values.get("route") in ("none","end_scene","present"):item["route"]=values["route"]
                for key in ("valid_frames","invalid_frames","acquisitions","unavailable_frames","unfocused_frames","held_frames","unavailable_hooks","unavailable_end_slot","unavailable_window","unavailable_mode","end_scene_calls","f8_edges","f9_edges","present_calls","present_fallback_calls","present_probe_failures"):
                    v=values.get(key, "")
                    if v.isascii() and v.isdigit() and len(v)<=10:item[key]=_bounded_int(int(v))
                result["menu-acquisition-status"]=item
    except (OSError,UnicodeError,ValueError):pass
    return result

def session_evidence(session):
    """Construct an allowlisted projection, never export logs or raw strings."""
    session=Path(session);folder=session/"sokurank"
    st=startup_status(folder);menu=menu_evidence(session)
    try:d=read_json(session/"session-state.json")
    except (OSError,ValueError):d={}
    try:mods=read_json(session/"module-check.json")
    except (OSError,ValueError):mods={}
    try:tsk=read_json(session/"compatibility-check.json").get("tensokukan")
    except (OSError,ValueError):tsk=None
    try:probe=read_json(session/"startup-probe.json")
    except (OSError,ValueError):probe={}
    from .startup_probe import STATES,TRACES
    conf=mods.get("configured_modules")
    conf=conf if isinstance(conf,list) else []
    loaded=sum(m.get("loaded") is True for m in conf if isinstance(m,dict))
    def known_mod(name):
        flags=[m.get("loaded") for m in conf if isinstance(m,dict) and isinstance(m.get("key"),str)
               and m["key"].casefold()==name.casefold()]
        if not mods:return "unobserved"
        if not flags:return "not_registered"
        if any(v is True for v in flags):return "loaded"
        if all(v is False for v in flags):return "not_loaded"
        return "unobserved"
    exit_data=d.get("exit") if isinstance(d.get("exit"),dict) else {}
    from .recovery import EXIT_CODES
    try:wr=windowresizer_registered(session)
    except (OSError,ValueError,TypeError,AttributeError):wr=None
    return {"phase":_enum(d.get("phase"),("prepared","running","ended")),
            "startup":_enum(st.get("stage"),("native_error","network_menu","giuroll_ready","starting","startup_timeout")),
            "loader_ready":_bool(st.get("loader_ready")),
            "exit_kind":_enum(exit_data.get("kind"),tuple(EXIT_CODES.values())+("normal_exit","exit_during_match","exit_before_initialization","abnormal_exit","user_forced_stop","launch_failed","launcher_lost")),
            "menu_discovery":_menu_discovery(folder),
            "menu":{k:_bool(menu.get(k)) for k in ("render_evidence","input_evidence","return_evidence")},
            "menu_counts":{k:_bounded_int(menu["counts"].get(k)) for k in ("frames","failures","actions","returns")},
            "menu_hook":_enum(menu.get("hook_status"),("exclusive_ready","conflict_or_unsupported","install_failed","hook_lost_runtime")),
            "menu_owner":_enum(menu.get("ownership",{}).get("owner"),("native","opening","rank","drain")),
            "native_updates_blocked":_bounded_int(menu.get("ownership",{}).get("blocked_native_updates")),
            "menu_released_frames":_bounded_int(menu.get("ownership",{}).get("released_frames")),
            "capture_status":_enum(menu.get("capture_status"),("saved","unavailable")),
            "display":_enum(menu.get("display"),("original_or_unknown","waiting_window","waiting_windowed","borderless_applied","borderless_failed_restored","borderless_restore_failed")),
            "windowresizer_registered":wr,
            "startup_probe":{"state":_enum(probe.get("state"),STATES),"trace":_enum(probe.get("trace"),TRACES),
                             "visible_window_observed":_bool(probe.get("visible_window_observed")),
                             "init_return_observed":_bool(probe.get("init_return_observed"))},
            "known_mods":{"OIOverlay":known_mod("OIOverlay"),"ScoreTransfer":known_mod("ScoreTransfer")},
            "module_snapshot_present":bool(mods),"default_ini":_bool(mods.get("default_ini")),
            "loader_kind":_enum(mods.get("loader_kind"),("modloader","legacy")),"safe_mode":_bool(mods.get("safe_mode")),
            "launch_mode":_enum(mods.get("mode"),("swrstoys","standalone")),
            "proxy_loaded":_bool(mods.get("proxy_loaded")),
            "sokumatch_module_loaded":_bool(mods.get("sokurank_module_loaded")),
            "other_alias_giuroll_count":_bounded_int(mods.get("other_alias_giuroll_count")),
            "builtin_giuroll_loaded":_bool(mods.get("builtin_giuroll_loaded")),
            "other_named_giuroll_count":_bounded_int(mods.get("other_named_giuroll_count")),
            "configured_modules_count":len(conf) if mods else None,"configured_modules_loaded":loaded if mods else None,
            "tensokukan":{k:_bounded_int(tsk.get(k)) for k in ("sokurank_candidates","tsk_rows_in_session","unique_matches","ambiguous_matches","unmatched_sokurank","unused_tsk_rows","sokurank_duplicate_suspicions")} if isinstance(tsk,dict) else None}

def export_trial(out,preflight_result,manual,session=None):
    # The source preflight is internally generated; enforce the exact manual fields.
    checks=preflight_result["checks"]
    allowed=("windows","stock_game","archives","swrstoys_registration","disk_headroom","native_exports","bundled_giuroll")
    data={"schema":1,"version":__version__,"purpose":"manual_windows_trial",
          "preflight":{k:_enum(checks.get(k),("ok","fail","not_checked","not_applicable")) for k in allowed},
          "mode":_enum(preflight_result.get("mode"),("swrstoys","standalone")),
          "manual_self_report":validate_manual(manual),"session_evidence":session_evidence(session) if session else None,
          "release_validated":False,"ranked":False}
    write_json(out,data);return data
