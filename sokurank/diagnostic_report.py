"""Explicit local-only, allowlisted diagnostic export. No network access."""
import configparser
import math
import time
from pathlib import Path
from . import __version__
from .recovery import read_small, write_json
from .settings import atomic_write

ENUMS = {
    "host_probe":"disabled checking local_port_busy host_port_busy verified server_declined timeout error",
    "direct_reason":"not_tried disabled peer_disabled no_key no_candidate verified probe_failed",
    "state": "idle waiting probing approval waiting_peer ready host_auto_wait host_confirm dispatching dispatched connected complete disputed cancelled expired failed rearming restart_required checking_rematch waiting_rematch maintenance",
    "mode": "none ranked free",
    "coordinator": "ready connecting reconnecting unavailable",
    "auth_state": "authenticated authenticating retry_available restart_required reconnecting",
    "route": "pending direct relay direct_lan",
    "transport": "ready connecting recovering reconnecting unavailable peer_unreachable direct relay -",
    "terminal_reason": "desync_reported game_interrupted result_confirmation_timeout server_restart peer_result_missing ranked_bo3_complete ranked_bo3_awaiting_return ranked_choice_pending ranked_choice_ready ranked_choice_end ranked_choice_awaiting_return",
    "message": "ready server_restart coordinator_unavailable bridge_error searching search_reconciling action_rejected probe_failed probe_retry native_request_failed native_rejected relay_reconnecting connection_failed_retry_relay connection_failed_retry rearm_timeout rearm_failed awaiting_battle_start awaiting_native_return observation_gap both_battle_starts_observed reviewing_result awaiting_peer_candidate awaiting_result_confirmation waiting_relay_gate search_changed_retry ranked_temporarily_closed ranked_set_finished_return ranked_choice_wait ranked_choice_ready sending_result checking_desync_before_result",
    "probe_failure": "none direct_quality insufficient_samples coordinator_rejected clock_unavailable route_changed",
    "last_issue": "none relay_registration_lost socket_error peer_timeout relay_timeout direct_fallback peer_mapping_changed direct_timeout direct_quality",
    "ping_policy": "unlimited ok over unmeasured invalid",
    "desync_detector": "none unavailable suspected clear",
    "recovery_stage": "none reporting restart_required return_to_menu retry_approved waiting_approval result_held waiting_peer_session",
    "rematch": "available unavailable waiting invited restart",
    "ranked_choice_own":"none continue end", "ranked_choice_peer":"none continue end",
}
LIMITS = {"probe_retries":2,"ping_limit":300,"rank_window":600,"ping":60000,"jitter":60000,"loss":100,"live_rtt":60000,"live_loss":100,
          "recovery_count":100000,"local_udp_errors":100000,"connected":1,"both_transport_ready":1,"host_ready":1,"host_gate_ready":1,"dispatch_sent":1,"dispatch_ack":1,"retry_attempts":1}

LIMITS.update({k:100000000 for k in ("game_direct_tx","game_direct_rx","game_relay_tx","game_relay_rx","local_game_rx","local_game_tx","gate_drops")})
LIMITS.update(host_open=1,direct_allowed=1,direct_samples=6,series_index=10000,observed_start_sent=1,observed_candidate_sent=1,own_result_confirmed=1,ranked_return_pending=1,ranked_choice_pending=1,ranked_choice_ready=1,ranked_choice_remaining=90,ranked_return_remaining=180,ranked_return_own=1,ranked_return_peer=1,ranked_set_own=2,ranked_set_peer=2,candidate_count=2,result_confirmation_count=2)

def connection_snapshot(folder, now=None):
    c=configparser.ConfigParser(interpolation=None)
    try:
        c.read_string(read_small(Path(folder)/"integration-status.ini").decode("utf-16"))
        d=c["Integration"]
        age=(time.time() if now is None else now)-int(d.get("updated_at",""))
        fresh=-2<=age<=10 and d.get("coordinator")=="ready"
    except (OSError,ValueError,UnicodeError,KeyError,configparser.Error):
        return {"snapshot":"unavailable"}
    result={"snapshot":"fresh" if fresh else "stale_or_disconnected"}
    for key, allowed in ENUMS.items():
        v=d.get(key)
        result[key]=v if v in allowed.split() else None
    for key, limit in LIMITS.items():
        try:
            v=float(d.get(key,""))
            result[key]=v if fresh and math.isfinite(v) and 0<=v<=limit else None
        except (ValueError,TypeError):
            result[key]=None
    return result

def record_event(folder):
    # Fixed enum/numeric projection only. Bound file size and never retain raw log text.
    path=Path(folder)/"connection-events.json"
    event=connection_snapshot(folder)
    if event.get("snapshot")!="fresh":return
    from collections import deque
    try:
        import json
        prior=json.loads(read_small(path,131072))
        if not isinstance(prior,list):prior=[]
    except (OSError,ValueError):prior=[]
    keys=("state","mode","route","transport","message","terminal_reason","both_transport_ready","host_ready","host_gate_ready","dispatch_sent","dispatch_ack","connected","retry_attempts","host_probe","direct_reason","direct_allowed","host_open","direct_samples","series_index","observed_start_sent","observed_candidate_sent","own_result_confirmed","ranked_return_pending","ranked_choice_pending","ranked_choice_ready","ranked_choice_own","ranked_choice_peer","ranked_return_own","ranked_return_peer","ranked_set_own","ranked_set_peer","candidate_count","result_confirmation_count")
    if prior and isinstance(prior[-1],dict) and all(prior[-1].get(k)==event.get(k) for k in keys):return
    event["at"]=int(time.time())
    write_json(path,(prior+[event])[-64:])

def battle_trace(session):
    """Bounded, read-only diagnostic for the native post-match/return transition.
    Do not export character IDs, allocation keys, raw text, absolute times or names.
    Scene IDs are observations, not proof of a safe native return operation.
    """
    import json
    from collections import deque
    try:
        raw=read_small(Path(session)/"battle-transitions.jsonl",1024*1024)
    except (OSError,ValueError):
        return []
    entries=deque(maxlen=128);last=None;origin=None
    for line in raw.splitlines()[:4096]:
        if len(line)>512:continue
        try:row=json.loads(line)
        except (UnicodeError,ValueError):continue
        if not isinstance(row,dict) or type(row.get("at")) is not int or not 0<=row["at"]<=10**15:continue
        at=row["at"];sample=row.get("sample")
        if type(row.get("allocation_changed")) is not bool:continue
        if sample is not None:
            if not isinstance(sample,list) or len(sample)!=7 or any(type(x) is not int or not -1<=x<=255 for x in sample):continue
            scene,comm,mode,_,_,left,right=sample
            if not (-1<=left<=2 and -1<=right<=2):continue
            data={"scene":scene,"comm":comm,"mode":mode,"left_rounds":left,"right_rounds":right}
        else:data={"unavailable":True}
        if origin is None:origin=at
        if at<origin or (last is not None and at<last):continue
        last=at
        entries.append(dict(data,elapsed_ms=min(at-origin,86400000),allocation_changed=row["allocation_changed"]))
    # Start elapsed time at the first exported observation, not session start.
    if entries:
        first=entries[0]["elapsed_ms"]
        for e in entries:e["elapsed_ms"]-=first
    return list(entries)

def export_share(session):
    session=Path(session);folder=session/"sokurank"
    from .windows_trial import session_evidence
    import json
    try:events=json.loads(read_small(folder/"connection-events.json",131072))
    except (OSError,ValueError):events=[]
    # Re-validate stored events; avoid importing arbitrary text into a share file.
    safe=[]
    for e in events[-64:] if isinstance(events,list) else []:
        if not isinstance(e,dict):continue
        item={k:e[k] for k,v in ENUMS.items() if isinstance(e.get(k),str) and e[k] in v.split()}
        item.update({k:e[k] for k,v in LIMITS.items() if type(e.get(k)) in (int,float) and math.isfinite(e[k]) and 0<=e[k]<=v})
        if type(e.get("at")) is int:item["at"]=e["at"]
        safe.append(item)
    write_json(session/"diagnostic-share.json",{"schema":2,"version":__version__,
       "purpose":"local_private_test_diagnostics","connection":connection_snapshot(folder),
       "connection_events":safe,"battle_transitions":battle_trace(session),"session_evidence":session_evidence(session)})

def service_request(session):
    """Consume only a fixed local marker, write a fixed sanitized report."""
    session=Path(session); folder=session/"sokurank"
    request=folder/"diagnostic-export-request.txt"
    try:
        if read_small(request,32)!=b"SRDIAG1\n":return False
    except (OSError,ValueError):return False
    try:
        export_share(session)
        status="saved"
    except (OSError,ValueError,TypeError,AttributeError,KeyError):
        status="failed"
    try:
        atomic_write(folder/"diagnostic-export-status.ini",f"[Diagnostic]\nstatus={status}\n".encode("utf-16"))
        request.unlink(missing_ok=True)
    except OSError:
        return False
    return status=="saved"
