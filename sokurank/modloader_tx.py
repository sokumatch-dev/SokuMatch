"""Durable JSON launch transaction, independent of the old INI swap.

The upstream loader rewrites its generated INI *in place*. Backups are
independent byte copies, not hardlinks to a file the loader may truncate.
No settings or existing DLLs are silently discarded on conflict.
"""
import hashlib
import json
import re
from pathlib import Path
from . import modloader as ml
from .settings import atomic_write,extended_path
from .recovery import write_json
from .swrstoys import checked

def digest(raw):
    return None if raw is None else hashlib.sha256(raw).hexdigest()

def journal(session, record):
    write_json(Path(session) / "direct-launch.json", record)

def backup(session, name, raw):
    from .direct_launch import _new_file
    path = Path(session) / name
    if ml.present(path):
        if ml.bounded(path) != raw:
            raise ValueError("MOD設定の保存済みファイルが変更されています")
    else:
        _new_file(path, raw)
    if ml.bounded(path) != raw:
        raise ValueError("MOD設定のバックアップ検証失敗")
    return path

def archive(session, name, raw):
    if raw is not None:
        # Shorter name reduces path length. backup() verifies complete bytes;
        # a collision fails closed, never overwrites either archived value.
        backup(session, name + "-" + digest(raw)[:24] + ".retained", raw)

def paths(root, record):
    ident = record.get("id")
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{32}", ident):
        raise ValueError("Invalid ModLoader journal ID")
    if record.get("loader_kind") != "modloader" or record.get("mode") != "swrstoys" or record.get("default_ini") or record.get("compat_copy"):
        raise ValueError("Invalid ModLoader journal mode")
    tx = record["modloader_transaction"]
    if set(tx) != {"json_name", "ini_name", "json_sha256", "ini_sha256", "active_sha256"}:
        raise ValueError("Invalid ModLoader journal schema")
    for name, expected in (("json_name", ml.JSON_NAME), ("ini_name", ml.INI_NAME)):
        if not isinstance(tx[name], str) or tx[name].casefold() != expected.casefold():
            raise ValueError("Invalid ModLoader filename")
    for name in ("json_sha256", "ini_sha256", "active_sha256"):
        if name == "ini_sha256" and tx[name] is None:
            continue
        if not isinstance(tx[name], str) or not re.fullmatch(r"[0-9a-f]{64}", tx[name]):
            raise ValueError("Invalid ModLoader journal hash")
    root = checked(Path(root))
    # Resolve case-only renames without permitting an arbitrary journal path.
    cfg = ml.entry(root, tx["json_name"])
    ini = ml.entry(root, tx["ini_name"])
    lock = ml.entry(root, ml.LOCK_NAME)
    return tx, cfg, ini, lock

def originals(session, tx):
    original = ml.bounded(Path(session) / "ModLoaderSettings.original.json")
    active = ml.bounded(Path(session) / "ModLoaderSettings.session.json")
    prior_ini = None if tx["ini_sha256"] is None else ml.bounded(Path(session) / "SWRSToys.original.ini")
    if (digest(original), digest(prior_ini), digest(active)) != (tx["json_sha256"], tx["ini_sha256"], tx["active_sha256"]):
        raise ValueError("MOD設定バックアップの整合性が確認できません。変更しません。")
    return original, prior_ini, active

def begin(session, root, record, original, active, *, stopped):
    from .direct_launch import _new_file
    cfg, ini = ml.entry(root, ml.JSON_NAME), ml.entry(root, ml.INI_NAME)
    lock = ml.entry(root, ml.LOCK_NAME)
    stopped()
    ml.check_pending(root)
    if ml.present(lock):
        raise ValueError("前回のSokuModLoader設定復旧が必要です。元のSokuMatchから復旧してください。")
    if ml.snapshot(cfg) != original:
        raise ValueError("ModLoaderSettings.json が準備中に変更されました")
    prior_ini = ml.snapshot(ini)
    backup(session, "ModLoaderSettings.original.json", original)
    backup(session, "ModLoaderSettings.session.json", active)
    if prior_ini is not None:
        backup(session, "SWRSToys.original.ini", prior_ini)
    record["modloader_transaction"] = {"json_name": cfg.name, "ini_name": ini.name, "json_sha256": digest(original),
                                        "ini_sha256": digest(prior_ini), "active_sha256": digest(active)}
    journal(session, record)  # durable intent before the first game-root write
    _new_file(lock, record["id"].encode("ascii"))
    verify_prepared(session, root, record, installed=False)

def verify_prepared(session, root, record, *, installed=True):
    tx, cfg, ini, lock = paths(root, record)
    original, prior_ini, active = originals(session, tx)
    if ml.bounded(lock) != record["id"].encode("ascii"):
        raise ValueError("SokuModLoader設定ロックの所有者を確認できません")
    if ml.snapshot(cfg) != (active if installed else original) or ml.snapshot(ini) != prior_ini:
        raise ValueError("SokuModLoader設定が起動準備中に変更されました")
    ml.check_pending(root)
    ml.check_discovery(root)
    return active

def install(session, root, record, *, stopped):
    stopped()
    verify_prepared(session, root, record, installed=False)
    tx, cfg, _, _ = paths(root, record)
    _, _, active = originals(session, tx)
    atomic_write(cfg, active)
    verify_prepared(session, root, record)

def same_settings(raw, active):
    try:
        def canonical(value):
            data=ml.parse(value)
            # Windows path spelling is not an enable/disable change; retain all
            # other fields and exact values, including explicit priorities.
            data["modules"]={ml.key_for(ml.relative(k)).casefold():v for k,v in data["modules"].items()}
            return json.dumps(data,sort_keys=True,allow_nan=False)
        return canonical(raw)==canonical(active)
    except (ValueError, TypeError, RecursionError):
        return False

def generated_ini(raw, active):
    """Only accept the known loader's generated enabled-module projection.
    Other INI edits require explicit recovery consent.
    """
    if raw is None:
        return False
    try:
        text = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else raw.decode("cp932")
        if not any(line.strip().startswith(";") and "this file is autogenerated by sokumodloader." in line.casefold() for line in text.splitlines()):
            return False
        allowed = {ml.key_for(ml.relative(k)).casefold() for k, v in ml.parse(active)["modules"].items() if v["enabled"]}
        seen = set()
        indices = set()
        section = False
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(";"):
                continue
            if line.casefold() == "[module]" and not section:
                section = True
                continue
            key, sep, val = line.partition("=")
            key=key.strip().casefold()
            if not section or not sep or not re.fullmatch(r"mod[0-9]{1,6}", key) or int(key[3:]) in indices:
                return False
            indices.add(int(key[3:]))
            value = ml.key_for(ml.relative(val.strip())).casefold()
            if value not in allowed or value in seen:
                return False
            seen.add(value)
        return section and seen == allowed
    except (UnicodeError, ValueError, TypeError):
        return False

def restore(session, root, record, *, stopped, resolve_conflict=None):
    if "modloader_transaction" not in record:
        return
    tx, cfg, ini, lock = paths(root, record)
    original, prior_ini, active = originals(session, tx)
    current, current_ini = ml.snapshot(cfg), ml.snapshot(ini)
    if not ml.present(lock):
        # Recovery may have finished before DLL cleanup was interrupted.
        # A later user edit is not a change made during this older session.
        if record.get("modloader_restore_verified")==tx["json_sha256"]:return
        if (current, current_ini) != (original, prior_ini):
            raise ValueError("SokuModLoader設定ロックが見つかりません。変更しません。")
        return  # interrupted before lock acquisition, or after verified restore
    owner = record["id"].encode("ascii")
    if ml.bounded(lock) != owner:
        raise ValueError("他のSokuMatchがSokuModLoader設定を使用中です。変更しません。")
    json_ok = current == original or current == active or same_settings(current, active) or same_settings(current, original)
    # If the loader generated the INI from the changed JSON, ask about the
    # JSON once, not a second time about its identical projection.
    # Unknown/manual INI edits still require separate consent.
    ini_ok = current_ini == prior_ini or generated_ini(current_ini, active) or generated_ini(current_ini, current)
    for ok, path in ((json_ok, cfg), (ini_ok, ini)):
        if not ok and (resolve_conflict is None or resolve_conflict(session, path) is not True):
            raise ValueError(path.name + " が外部変更されました。元の設定と現在の設定を保持して停止します。")
    if current != original:
        archive(session, "ModLoaderSettings.current", current)
    if current_ini != prior_ini:
        archive(session, "SWRSToys.current", current_ini)
    # A loader crash marker is a useful diagnostic. Remove only our own
    # exact session marker after archiving; never clear another MOD's marker.
    marker = ml.entry(root, ml.MARKER_NAME)
    marker_raw = ml.snapshot(marker)
    own_marker = False
    if marker_raw is not None:
        archive(session, "currentModule", marker_raw)
        try:
            marker_key = ml.key_for(ml.relative(marker_raw.decode("utf-8").strip())).casefold()
            own_marker = marker_key in {ml.key_for(Path(record[k]).relative_to(root)).casefold() for k in ("giuroll", "rank_module")}
        except (UnicodeError, ValueError, KeyError):
            pass
    stopped()
    if ml.bounded(lock) != owner or originals(session, tx) != (original, prior_ini, active) or (ml.snapshot(cfg), ml.snapshot(ini), ml.snapshot(marker)) != (current, current_ini, marker_raw):
        raise ValueError("復旧確認中にMOD設定が変更されました。変更しません。")
    if current != original:
        atomic_write(cfg, original)
    if current_ini != prior_ini:
        if prior_ini is None:
            # No original INI: only remove the archived generated file.
            extended_path(ini).unlink()
        else:
            atomic_write(ini, prior_ini)
    if own_marker:
        extended_path(marker).unlink()
    if (ml.snapshot(cfg), ml.snapshot(ini)) != (original, prior_ini):
        raise ValueError("SokuModLoader設定復元検証に失敗しました")
    # Record successful restoration while the lock is still owned; a crash
    # after unlink must never reset newer, explicitly saved user preferences.
    record["modloader_restore_verified"]=tx["json_sha256"]
    journal(session,record)
    if ml.bounded(lock)!=owner or (ml.snapshot(cfg),ml.snapshot(ini))!=(original,prior_ini):
        raise ValueError("復旧完了確認中に設定が変更されました。")
    extended_path(lock).unlink()
