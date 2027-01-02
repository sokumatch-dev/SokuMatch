"""Game panel bridge for the private test coordinator.
Only bounded reconciliation and idle-session renewal; never replay match commands.
"""
import os
from pathlib import Path
import json,threading,time
from .integration import IntegrationLobby
from .matchmaking import MatchError,rank_window
from .lan_lobby import ClientVersionMismatch,CoordinatorUnavailable
from .match_policy import load_limit,next_limit,save_limit,assess_ping
from .connection import write_request,read_ack
from .probe import Echo,measure
from .settings import atomic_write
from .continuation import supported,request_rearm,finish_rearm
from .dashboard import render_snapshot
from .queue_activity import QueueActivity,OfferNotifier
from .result_delivery import ResultDelivery,rank_fields,settled_fields
AUTO_SEARCH_GRACE=8
NATIVE_DEPART_GRACE=8
from .recommendation import recommend
from .desync import read_signal
from .recovery import write_json, report_scope
from .recovery_resume import receipt, previous, reviewed, REASONS

def require_ranked_environment(identity,required):
    trial=identity.get("ranked_test_environment") is True
    if trial!=bool(required):
        raise MatchError("ranked test environment mismatch")
    if trial:
        from . import __version__
        if identity.get("required_client_version")!=__version__:
            raise ClientVersionMismatch("update test client or server")
    return trial

def initial_status(folder, *, failed=False, auth=None):
    """Presence of the status file prevents an accidental demo fallback."""
    d={"state":"failed" if failed else "checking_rematch","mode":"none","match_id":"-",
       "message":"coordinator_unavailable" if failed else "connecting_coordinator",
       "coordinator":"unavailable" if failed else "connecting","updated_at":int(time.time()),"used":int(failed)}
    if auth:d.update(auth)
    atomic_write(Path(folder)/"integration-status.ini",("[Integration]\n"+"".join(f"{k}={v}\n" for k,v in d.items())).encode("utf-16"))

class Bridge:
    def __init__(self,folder,config,process=None,host_detector=None):
        self.folder=Path(folder);self.config=config;self.friend_code=None;self.friend_capable=False;self.token=config["token"];self.process=process;self.exit_pending=False;self.leave_search_pending=False
        self.policy_path=config.get("match_policy_path")
        self.repeat_path=Path(self.policy_path).with_name("avoid-repeat.json") if self.policy_path else None
        self.avoid_repeat=False
        if self.repeat_path:
            try:self.avoid_repeat=json.loads(self.repeat_path.read_text(encoding="utf8")).get("avoid_repeat") is True
            except (OSError,ValueError,AttributeError):pass
        self.policy_error=False
        try:self.ping_limit=load_limit(self.policy_path)
        except (OSError,ValueError,UnicodeError):self.ping_limit=0;self.policy_error=True
        self.queue_activity=QueueActivity();self.offer_notifier=OfferNotifier()
        self.result_delivery=ResultDelivery();self.rank_stats={}
        self.queue_wait=None;self.last_transport={};self.retry_attempts=0;self.last_event=None;self.readiness_protocol=False
        self.lan="server_ip" in config;self.internet="relay_ip" in config;self.tunnel=None;self.route_reported=False;self.prefer_relay_next=False
        self.transport_pending=False;self.transport_preference=None;self.route_verdict=None;self.probe_retries=0;self.probe_retry_at=0;self.probe_failure="none"
        if self.lan:
            from .lan_lobby import LanClient
            from .host_ready import HostReady
            if self.internet:
                from .internet_lobby import InternetClient
                self.lobby=InternetClient(config)
            else:self.lobby=LanClient(config)
            identity=self.lobby.profile(self.token)
            self.ranked_test_environment=require_ranked_environment(identity,config.get("ranked_test_required",False))
            self.rank_stats=rank_fields(identity)
            if self.internet:self.queue_activity.observe(identity)
            self.friend_capable=self.internet and identity.get("friend_room_protocol")==1
            self.host_preference_capable=self.internet and identity.get("host_preference_protocol")==1
            self.readiness_protocol=self.internet and identity.get("transport_ready_protocol")==1
            if identity.get("result_protocol")!=2:raise MatchError("Phase 25 server required")
            if self.internet and config.get("invite_trusted"):
                from .signup import HOST
                from . import __version__
                if config.get("server_ip")==HOST and identity.get("required_client_version")!=__version__:
                    raise ClientVersionMismatch("update client or server")
            if config.get("invite_trusted") and (identity["id"]!=config["id"] or identity["name"]!=config["name"]):raise MatchError("identity mismatch")
            self.host_detector=host_detector or HostReady(folder,process.pid if process else -1)
        else:self.lobby=IntegrationLobby(config["lobby"])
        self.series_index=0
        self.ranked_route_retry_at=0
        self.candidate_sent=False;self.start_sent=False;self.abort_sent=False
        self.recovered=False;self.recovery_path=None;self.recovery_mid=None
        self.desync_signal="unavailable";self.desync_sent=False;self.candidate_seen=None
        self.mid=None;self.mode="none";self.state="idle";self.message="ready";self.search_started=None;self.notice_until=0
        self.probe=None;self.details=None;self.echo=None;self.stop_echo=None;self.worker=None
        self.ticket=None;self.ack=False;self.sent=False;self.used=False
        self.coordinator="ready";self._status_bytes=None;self._active_record=None;self.auto_search=False;self.next_action=None;self.rearm_started=None;self.rearm_sent=False;self.last_dashboard=0;self.dashboard_status="unavailable";self.last_idle_ping=0;self.dashboard_match=None;self.result_seen_at=0
        if self.lan:
            if process is None:self.resume(self.lobby.rematch_resume(self.token))
            else:self.state="checking_rematch";self.message="open_network_menu"
        if self.lan:self.refresh_dashboard(force=True)
        self.write_status()
    def refresh_dashboard(self,force=False):
        if not self.lan:return False
        now=time.monotonic()
        # Rate limit failed attempts too, including terminal-triggered refreshes.
        if now-self.last_dashboard<5 and (not force or self.dashboard_status=="failed"):
            return self.dashboard_status=="ready" and not force
        self.last_dashboard=now
        try:
            data=dict(self.lobby.dashboard(self.token))
            self.rank_stats=rank_fields(data.get("me")) or self.rank_stats
            pairs=data.pop("matchups",[])
            if not isinstance(pairs,list) or len(pairs)>400:raise ValueError("invalid matchups")
            lines=[]
            for row in pairs:
                if len(row)!=6 or not all(type(v)==int and 0<=v<=100000000 for v in row) or max(row[:2])>=20:raise ValueError("invalid matchup")
                lines.append(" ".join(map(str,row)))
            atomic_write(self.folder/"matchups42.txt",("\n".join(lines)+"\n").encode("ascii"))
            render_snapshot(self.folder,data)
        except (OSError,ValueError,KeyError,TypeError,OverflowError):
            self.dashboard_status="failed";return False
        self.dashboard_status="ready";return True
    def finish_recovery(self):
        if self.recovery_path:
            reviewed(self.recovery_path,self.recovery_mid,self.config)
        self.recovered=False;self.recovery_path=None;self.recovery_mid=None
    def restore_previous(self):
        found=previous(self.folder,self.config,self.lobby)
        if found:
            self.recovery_path,self.recovery_mid,d=found
        s=self.lobby.rematch_resume(self.token)
        if s["state"]=="idle" and found:
            self.mid=self.recovery_mid;self.details=d;self.mode=d["mode"]
            self.recovered=True;self.state="disputed";self.message="previous_match_recovered"
        else:self.resume(s)
    def resume(self,s):
        if s["state"]=="waiting_rematch":
            self.mid=s["id"];self.mode=s["mode"];self.state="waiting_rematch";self.message="waiting_fresh_peer"
            self.details=self.lobby.details(self.token,self.mid)
            self.friend_code=self.details.get("friend_room")
        elif s["state"]=="offered":
            self.finish_recovery()
            self.mid=s["id"];self.mode=s["mode"];self.details=self.lobby.details(self.token,self.mid)
            self.state="probing";self.start_echo(self.details)
        elif self.state in ("waiting_rematch","checking_rematch"):
            if self.state=="waiting_rematch":self.finish_recovery()
            self.message="rematch_expired" if self.state=="waiting_rematch" else "ready";self.mid=None;self.mode="none";self.state="idle";self.details=None
    def read_evidence(self,name,index=None):
        if index is None:index=getattr(self,"series_index",0)
        path=self.folder/"evidence"/self.ticket.request_id/(f"game-{index}" if index else ".")/name if self.ticket else self.folder/name
        if not path.is_file() and not supported(self.folder):path=self.folder/name
        if not path.is_file():return None
        with path.open("rb") as f:raw=f.read(8193)
        if len(raw)>8192:raise MatchError("evidence too large")
        return json.loads(raw)
    def rematch_eligible(self):
        return self.state=="complete" or (self.state=="disputed" and (self.details or {}).get("reason") in ("desync_reported","game_interrupted"))
    def rearm_available(self):
        return bool(self.lan and supported(self.folder) and self.ticket and self.ack and
                    self.state in ("complete","cancelled","expired","disputed") and
                    (self.details or {}).get("state")==self.state)
    def ping_assessment(self,probe):
        if getattr(self,"policy_error",False):return "invalid"
        return assess_ping(probe,getattr(self,"ping_limit",0))
    def fail_preflight_transport(self,d):
        # No native request has been sent. Abort only the exact offer; never
        # replay an uncertain command or issue a new ticket without confirmation.
        if d["state"]!="offered" or self.sent or self.ticket or self.used:return False
        self.auto_search=False;self.prefer_relay_next=True
        self.lobby.abort(self.token,self.mid)
        self.details=self.lobby.details(self.token,self.mid)
        if self.details["state"] not in ("cancelled","expired"):raise MatchError("abort not confirmed")
        self.state=self.details["state"];self.message="connection_failed_retry_relay"
        self.close_echo();self.close_tunnel();self.probe=None
        if getattr(self,"readiness_protocol",False) and self.retry_attempts<1:
            self.retry_attempts+=1;self.mid=None;self.details=None;self.join_search(self.mode)
        self.write_status();return True
    def write_status(self):
        d=self.details or {};t=d.get("ticket",{})
        if self.lan:
            # Persist a verified held match before deleting its active ticket.
            if self.ticket and self.mid and self.state=="disputed" and d.get("state")=="disputed" and d.get("reason") in REASONS:
                path=self.folder/"interruption-report.json"
                if self.recovery_mid!=self.mid:
                    write_json(path,receipt(self.config,self.mid,self.ticket.request_id,"reported",state="disputed"))
                    self.recovery_path=path;self.recovery_mid=self.mid
            active=receipt(self.config,self.mid,self.ticket.request_id) if self.ticket and self.mid and self.state not in ("complete","disputed","cancelled","expired","waiting_rematch","restart_required","rearming","maintenance") else None
            if active!=self._active_record:
                path=self.folder/"active-match.json"
                if active:write_json(path,active)
                else:path.unlink(missing_ok=True)
                self._active_record=active
        route=self.tunnel.route if self.tunnel else d.get("route","relay") if self.internet else "direct_lan"
        p=self.probe if not self.tunnel or (self.tunnel.probe_route==route and self.tunnel.health=="ready") else None;advice=recommend(p)
        diag=self.tunnel.diagnostics() if self.tunnel else getattr(self,"last_transport",{})
        if self.tunnel and self.tunnel.health!="ready":diag["live_rtt"]=None
        # Only structured status fields. Unicode BOM for native INI reader.
        recovery="none"
        if self.desync_signal=="suspected" and d.get("state")=="playing":recovery="reporting"
        if d.get("reason") in ("desync_reported","game_interrupted"):
            recovery="restart_required" if self.state=="restart_required" else "return_to_menu" if self.state=="rearming" else "retry_approved" if d.get("rematch")=="restart" else "waiting_approval" if d.get("rematch") in ("waiting","invited") else "result_held"
        if self.state=="waiting_rematch":recovery="waiting_peer_session"
        queued=max(0,int(time.monotonic()-self.search_started)) if self.state=="waiting" and self.search_started is not None else 0
        approval_remaining=max(0,int(d["deadline"]-time.time())) if d.get("state")=="offered" and isinstance(d.get("deadline"),(int,float)) else 0
        values={"friend_capable":int(getattr(self,"friend_capable",False)),"friend_room":getattr(self,"friend_code",None) or "-","avoid_repeat":int(getattr(self,"avoid_repeat",False)),"probe_failure":getattr(self,"probe_failure","none"),"probe_retries":getattr(self,"probe_retries",0),"search_elapsed":queued,"rank_window":rank_window(self.queue_wait) if self.state=="waiting" and self.mode=="ranked" and getattr(self,"queue_wait",None) is not None else "-","ping_limit":getattr(self,"ping_limit",0),"ping_policy":self.ping_assessment(p),"approval_remaining":approval_remaining,"desync_detector":self.desync_signal,"desync_source":d.get("desync_source","none"),"recovery_stage":recovery,"recovered":int(self.recovered),"rematch_remaining":d.get("rematch_remaining",0),"state":self.state,"mode":self.mode,"match_id":self.mid or "-","opponent":t.get("opponent_profile","-"),
            "role":t.get("role","-"),"ping":f"{p.median_ms:.1f}" if p and p.median_ms is not None else "-",
            "jitter":f"{p.jitter_ms:.1f}" if p and p.jitter_ms is not None else "-",
            "loss":f"{p.loss_pct:.1f}" if p else "-","peer_accepted":int(bool(d.get("other_accepted"))),
            "route":route,"transport":self.tunnel.peer_health() if self.tunnel else "-","recommended_delay":advice.delay if advice.delay is not None else "-","recommended_rollback":advice.rollback if advice.rollback is not None else "-","quality":advice.quality,
            "coordinator":self.coordinator,"updated_at":int(time.time()),"live_rtt":diag.get("live_rtt") if diag.get("live_rtt") is not None else "-",
            "live_loss":diag.get("live_loss") if diag.get("live_loss") is not None else "-","recovery_count":diag.get("recovery_count",0),
            "last_issue":diag.get("last_issue","-"),"local_udp_errors":diag.get("local_udp_errors",0),"terminal_reason":d.get("reason") or "-","rearm_available":int(self.rearm_available()),
            "candidate_count":d.get("candidate_count",0),"result_confirmation_count":d.get("result_confirmation_count",0),"result_review_remaining":d.get("result_review_remaining",0),"opponent_rating":d.get("opponent_rating","-"),
            "notice":"action_rejected" if time.monotonic()<getattr(self,"notice_until",0) else "-","dashboard_status":getattr(self,"dashboard_status","unavailable"),"auto_remaining":max(0,int(AUTO_SEARCH_GRACE-(time.monotonic()-self.result_seen_at)+.999)) if self.auto_search and self.state=="complete" and d.get("rematch") in ("available","unavailable") else 0,"message":self.message,"used":int(self.used),"continuous":int(self.lan and supported(self.folder)),"auto_search":int(self.auto_search),"connected":int(bool(d.get("connected"))),"rematch":d.get("rematch","unavailable"),
            "result":d.get("result") or "-","score_own":(d.get("score") or {}).get("own_rounds","-"),"score_peer":(d.get("score") or {}).get("opponent_rounds","-"),
            "rating_before":d.get("rating_before") if d.get("rating_before") is not None else "-","rating_after":d.get("rating_after") if d.get("rating_after") is not None else "-",
            "rating_delta":d.get("rating_delta") if d.get("rating_delta") is not None else "-"}
        if self.config.get("invite_reference"):
            values.update(auth_state="authenticated" if self.coordinator=="ready" else "reconnecting" if self.coordinator=="reconnecting" else "restart_required",
                          auth_profile=self.config["name"],force_relay=int(self.config["force_relay"]))
        # Numeric-only delivery projection, no ticket, profile, IP or result body.
        values.update(ranked_test_environment=int(bool(getattr(self,"ranked_test_environment",False))),
                      series_index=getattr(self,"series_index",0),
                      observed_start_sent=int(bool(getattr(self,"start_sent",False))),
                      observed_candidate_sent=int(bool(getattr(self,"candidate_sent",False))),
                      own_result_confirmed=int(bool(d.get("own_result_confirmed"))),
                      ranked_return_pending=int(bool(d.get("ranked_return_pending"))))
        if getattr(self,"ranked_test_environment",False) and d.get("ranked_choice_protocol"):
            values.update(ranked_choice_ticket=self.ticket.request_id if self.ticket and self.ack else "-",
                          ranked_choice_pending=int(bool(d.get("ranked_choice_pending"))),
                          ranked_choice_index=d.get("series_index",0),
                          ranked_choice_ready=int(bool(d.get("ranked_choice_ready"))),
                          ranked_choice_own=d.get("ranked_choice_own","none"),
                          ranked_choice_peer=d.get("ranked_choice_peer","none"),
                          ranked_choice_remaining=d.get("ranked_choice_remaining",0),
                          ranked_return_own=int(bool(d.get("ranked_return_own"))),
                          ranked_return_peer=int(bool(d.get("ranked_return_peer"))),
                          ranked_return_remaining=d.get("ranked_return_remaining",0),
                          ranked_set_own=d.get("ranked_set_own",0),
                          ranked_set_peer=d.get("ranked_set_peer",0))
        values["search_duration"]=f"{queued//60:02d}:{queued%60:02d}"
        if self.coordinator=="ready":
            self.rank_stats=rank_fields(d.get("rank_stats")) or getattr(self,"rank_stats",{})
            values.update(self.rank_stats)
            if not d.get("connected"):values.update(settled_fields(d.get("last_settled")))
        delivery=getattr(self,"result_delivery",None)
        if delivery and delivery.current(self.mid,self.ticket,getattr(self,"series_index",0)) and not delivery.acknowledged:
            values["delivery_pending"]=1
        values.update(getattr(self,"host_diagnostics",{}))
        activity=getattr(self,"queue_activity",None)
        if activity:values.update(activity.fields(self.coordinator=="ready" and self.state!="maintenance"))
        values.update({k:diag.get(k,"-") for k in ("direct_reason","direct_samples","game_direct_tx","game_direct_rx","game_relay_tx","game_relay_rx","local_game_rx","local_game_tx","gate_drops")})
        values.update(host_open=int(bool(d.get("host_open"))),direct_allowed=int(bool(d.get("direct_allowed"))),both_transport_ready=int(bool(d.get("both_transport_ready"))),host_ready=int(bool(d.get("host_ready"))),host_gate_ready=int(bool(d.get("host_gate_ready"))),dispatch_sent=int(self.sent),dispatch_ack=int(self.ack),retry_attempts=getattr(self,"retry_attempts",0))
        data=("[Integration]\n"+"".join(f"{k}={v}\n" for k,v in values.items())).encode("utf-16")
        if data!=self._status_bytes:
            try:atomic_write(self.folder/"integration-status.ini",data)
            except OSError as exc:
                if getattr(exc,"winerror",None) not in (5,32,33):raise
                # Retain prior generation; next tick will publish again.
                try:(self.folder/"integration-write-status.txt").write_text("status_replace_busy\n",encoding="ascii")
                except OSError:pass
                return
            self._status_bytes=data
            if self.internet:
                from .diagnostic_report import record_event
                try:record_event(self.folder)
                except (OSError,ValueError,TypeError):pass
    def close_echo(self):
        if self.stop_echo:self.stop_echo.set();self.worker.join(timeout=1)
        if self.echo:self.echo.close()
        self.echo=self.stop_echo=self.worker=None
    def close_tunnel(self):
        if self.tunnel:
            self.last_transport=self.tunnel.diagnostics();self.tunnel.close();self.tunnel=None
        self.transport_pending=False;self.transport_preference=None
    def close(self):
        self.close_echo();self.close_tunnel()
        try:
            if self.mid:
                if self.exit_pending:return self.lobby.close()
                if self.lan and self.state=="waiting_rematch":self.lobby.rematch_depart(self.token,self.mid)
                self.lobby.stop(self.token,self.mid)
            else:self.lobby.cancel_queue(self.token)
        except (MatchError,OSError):pass
        self.lobby.close()
    def start_echo(self,d):
        if self.internet:
            if d.get("friend_room"):
                self.friend_code=d["friend_room"]
            from .relay import Tunnel
            from .connection import Ticket
            self.transport_pending=True
            if self.transport_preference is None:
                self.transport_preference=not (self.config.get("force_relay",False) or self.prefer_relay_next)
            if self.tunnel is None:
                # A lost response is retried with the exact same preference.
                self.lobby.route_preference(self.token,self.mid,self.transport_preference)
                d=self.lobby.details(self.token,self.mid)
                self.tunnel=Tunnel(Ticket(**d["ticket"]),bytes.fromhex(d["relay_key"]),self.config["relay_ip"],self.config["relay_port"],bytes.fromhex(d["direct_key"]) if d.get("direct_key") else None,host_open=d.get("host_open",False))
                self.prefer_relay_next=False;self.route_reported=False;self.route_verdict=None;self.post_consent_verdict=None;self.post_consent_reported=False;self.recovery_epoch=0
                self.probe_retries=0;self.probe_retry_at=0
                try:self.tunnel.start(allow_pending=True)
                except OSError:
                    if self.tunnel.stop.is_set() and self.fail_preflight_transport(d):return
                    raise
            if self.tunnel.stop.is_set():
                if self.fail_preflight_transport(d):return
                raise OSError("UDP tunnel stopped")
            if not self.tunnel.registered.is_set():return
            self.lobby.echo_ready(self.token,self.mid);self.transport_pending=False;return
        self.echo=Echo(d["local_ip"],d["local_probe_port"],d["ticket"]["peer_ip"],bytes.fromhex(d["probe_key"]))
        self.stop_echo=threading.Event()
        self.worker=threading.Thread(target=self.echo.serve,args=(self.stop_echo,90),daemon=True);self.worker.start()
        self.lobby.echo_ready(self.token,self.mid)
    def returned_before_battle(self,d):
        if d.get("series_index"):return False
        if not self.lan or not self.ticket or not self.ack or self.start_sent or d.get("connected"):
            return False
        if self.read_evidence("bound-start.json"):return False
        return Bridge.native_root_returned(self)
    def native_root_returned(self):
        # Ticket-bound native root observation, not an inferred KO or timer.
        if not self.ticket or not self.ack:return False
        try:
            with (self.folder/"connect-return-status.txt").open("rb") as f:raw=f.read(129)
            fields=raw.decode("ascii").splitlines()
            if len(raw)>128 or len(fields)!=3 or fields[:2]!=["SRRETURN1",self.ticket.request_id]:return False
            if not -2<=time.time()-int(fields[2])<=5:return False
        except (OSError,ValueError,UnicodeError):return False
        return True
    def observed_return(self,expected,state,index=None):
        if not self.ticket or not self.ack:return False
        try:
            marker=self.read_evidence("bound-return.json",index) if index is not None else self.read_evidence("bound-return.json")
            if not isinstance(marker,dict):return False
            return (marker.get("match_id"),marker.get("request_id"),marker.get("game_id"),marker.get("state"))==(
                self.ticket.match_id,self.ticket.request_id,expected.get("game_id"),state) and -1<=time.time()-marker["observed_at"]<=2
        except (OSError,ValueError,KeyError,TypeError):return False
    def depart_returned(self,d):
        """Wait for sustained exact native-root evidence; allow in-flight results to settle."""
        key=(self.ticket.request_id,d.get("series_index",0)) if self.ticket and self.ack else None
        now=time.monotonic()
        if not key or not self.native_root_returned():
            self.depart_key=None;self.depart_since=None;return False
        if getattr(self,"depart_key",None)!=key:
            self.depart_key=key;self.depart_since=now
        delivery=getattr(self,"result_delivery",None)
        if now-self.depart_since<60:
            if delivery and delivery.current(self.mid,self.ticket,d.get("series_index",0)) and not delivery.acknowledged:return False
            # A KO may have been observed during the outage, before capture.
            # Delay departure only for an exact ticket-bound current candidate.
            if not self.candidate_sent:
                ev=self.read_evidence("bound-candidate.json")
                if isinstance(ev,dict) and (ev.get("match_id"),ev.get("request_id"),ev.get("role"))==(self.mid,self.ticket.request_id,self.ticket.role):return False
        if d.get("candidate_count",0)>=2 or now-self.depart_since<NATIVE_DEPART_GRACE:return False
        self.auto_search=False
        self.lobby.series_depart(self.token,self.mid,*key)
        self.details=self.lobby.details(self.token,self.mid)
        if self.details["state"] not in ("complete","cancelled","expired","disputed"):return False
        self.state=self.details["state"];self.message=self.details.get("reason") or self.state
        self.result_seen_at=now;self.close_echo();self.close_tunnel();self.write_status()
        return True
    def cancel_returned(self,d):
        # Exact match only; no result submission and no reuse of a dispatched ticket.
        self.lobby.stop(self.token,self.mid)
        self.details=self.lobby.details(self.token,self.mid)
        if self.details["state"] not in ("cancelled","expired"):return
        self.finish_connection_failure(d)
    def finish_connection_failure(self,d):
        route=self.tunnel.route if self.tunnel else d.get("route")
        self.prefer_relay_next=False
        self.state=self.details["state"];self.message="connection_failed_retry_relay" if self.prefer_relay_next else "connection_failed_retry"
        self.auto_search=False;self.close_echo();self.close_tunnel()
        if self.internet and getattr(self,"readiness_protocol",False) is True and getattr(self,"retry_attempts",1)<1 and self.rearm_available() and not d.get("connected"):
            self.retry_attempts+=1;self.prefer_relay_next=False;self.begin_rearm("search")
        self.write_status()
    def begin_rearm(self,action):
        if not self.rearm_available() or (action=="rematch" and not self.rematch_eligible()):raise MatchError("continuous rearm unavailable")
        self.next_action=action;self.rearm_started=time.monotonic();self.rearm_sent=False
        self.state="rearming";self.message="return_to_network_menu"
    def advance_rearm(self):
        if time.monotonic()-self.rearm_started>120:
            self.state="restart_required" if self.next_action=="rematch" else "failed";self.message="rearm_timeout";self.auto_search=False;return
        try:
            if not self.rearm_sent:
                if self.ticket.role=="host" and self.host_detector.bound(self.ticket):return
                request_rearm(self.folder,self.ticket);self.rearm_sent=True
            if not finish_rearm(self.folder,self.ticket):return
        except (OSError,ValueError):
            self.state="restart_required" if self.next_action=="rematch" else "failed";self.message="rearm_failed";self.auto_search=False;self.used=True;return
        action=self.next_action;mode=getattr(self,"next_mode",None) or self.mode;parent=self.mid;details=self.details
        if action!="rematch":self.finish_recovery()
        self.close_echo();self.close_tunnel();self.mid=None;self.details=None;self.probe=None;self.ticket=None
        self.series_index=0
        self.ranked_route_retry_at=0
        self.result_delivery=ResultDelivery()
        self.ack=self.sent=self.used=self.start_sent=self.candidate_sent=self.abort_sent=False
        self.desync_signal="unavailable";self.desync_sent=False;self.candidate_seen=None
        self.rearm_sent=False;self.rearm_started=None;self.next_action=None;self.next_mode=None
        self.depart_key=None;self.depart_since=None
        self.state="idle";self.message="ready"
        if action=="idle":self.mode="none";self.friend_code=None
        if action=="rematch":
            self.mid=parent;self.details=details;self.state="waiting_rematch";self.message="waiting_fresh_peer"
            # An interrupted HTTP response can be reconciled by next tick; never rearm again.
            self.resume(self.lobby.rematch_resume(self.token))
        elif action=="search":
            self.join_search(mode)
    def join_search(self,mode):
        from .lan_lobby import CoordinatorUnavailable
        self.last_transport={};self.probe_failure="none";self.mode=mode;self.state="waiting";self.message="searching";self.search_started=time.monotonic();self.queue_wait=None
        try:
            if self.internet and getattr(self,"host_preference_capable",False):
                old=self.lobby.cancel_queue(self.token) if getattr(self,"readiness_protocol",False) else {}
                if old.get("id"):
                    if old.get("state")!="offered":raise MatchError("active match requires completion")
                    self.lobby.abort(self.token,old["id"])
                from .host_probe import check
                direct=not (self.config.get("force_relay",False) or self.prefer_relay_next)
                self.host_diagnostics={"host_probe":"disabled"}
                proof=check(self.lobby,self.token,self.config["server_ip"],self.host_diagnostics) if direct else None
                result=self.lobby.join_network(self.token,mode,bool(getattr(self,"avoid_repeat",False)),getattr(self,"friend_code",None),direct,proof)
                if result.get("state")=="offered" and result.get("mode")!=mode:
                    self.lobby.abort(self.token,result["id"]);self.state="cancelled";self.message="search_changed_retry";return
            elif self.internet and getattr(self,"friend_code",None):self.lobby.join_friend(self.token,self.friend_code)
            elif self.lan and (getattr(self,"repeat_path",None) or getattr(self,"avoid_repeat",False)):self.lobby.join_with_preferences(self.token,mode,self.avoid_repeat)
            else:self.lobby.join(self.token,mode)
        except CoordinatorUnavailable as exc:
            # The server may have queued or paired us. Poll that state; never repeat join.
            exc.retry_safe=True;self.message="search_reconciling";raise
        except MatchError as exc:
            if str(exc) not in ("maintenance","ranked_temporarily_closed"):raise
            self.auto_search=False;self.state="cancelled";self.message=str(exc);self.write_status()
    def route_editable(self):
        # This is a preference for the NEXT match; never change a live tunnel.
        if self.auto_search:return False
        if self.state=="complete":
            return (self.details or {}).get("rematch") in ("available","unavailable")
        return not self.used and self.state in ("idle","cancelled","expired","failed")

    def leave_search(self):
        """Cancel only a queue or an unclaimed offer, never an active battle."""
        self.auto_search=False
        if self.state=="rearming" and self.next_action=="search":
            self.next_action="idle";self.next_mode=None
        if not self.used and not self.sent and self.state in ("waiting","probing","approval","waiting_peer","ready"):
            if self.state=="waiting":
                try:state=self.lobby.cancel_queue(self.token)
                except CoordinatorUnavailable as exc:
                    # Queue removal is idempotent; reconcile an uncertain result.
                    exc.retry_safe=True;raise
                mid=state.get("id")
            else:mid=self.mid
            if mid:
                try:self.lobby.abort(self.token,mid)
                except CoordinatorUnavailable as exc:
                    # Retain the intent and retry only through the guarded abort API.
                    exc.retry_safe=True;raise
                except ClientVersionMismatch:raise
                except MatchError:
                    # A peer may have already claimed the game; never force stop.
                    self.mid=mid;self.details=self.lobby.details(self.token,mid)
                    self.state={"offered":"probing","ready":"ready","playing":"dispatched"}.get(self.details["state"],self.details["state"])
                    self.leave_search_pending=False;return
            self.close_echo();self.close_tunnel()
            self.mid=None;self.details=None;self.probe=None;self.ticket=None
            self.mode="none";self.friend_code=None;self.search_started=None;self.queue_wait=None
            self.state="cancelled";self.message="cancelled"
        self.leave_search_pending=False

    def consume_leave_search(self):
        marker=self.folder/"leave-search-request.txt"
        try:
            with marker.open("rb") as f:raw=f.read(129)
        except FileNotFoundError:return
        if raw==b"leave_search\n-\n":
            self.leave_search_pending=True
            self.leave_search()
            self.write_status()
        marker.unlink(missing_ok=True)

    def reconcile_ranked_wait_route(self,d):
        """Continue synchronizing P2P -> relay while waiting for consent/return.
        The wait branches don't enter the normal transport reconciliation below.
        Do not close the tunnel or invent a match result when transport is lost.
        """
        tunnel=self.tunnel
        if (not self.internet or not tunnel or tunnel.stop.is_set() or d.get("state")!="playing" or
                not any(d.get(k) for k in ("ranked_choice_pending","ranked_choice_ready","ranked_return_pending"))):
            return d
        if d.get("route")=="direct" and tunnel.fell_back:
            now=time.monotonic()
            if now>=getattr(self,"ranked_route_retry_at",0):
                self.ranked_route_retry_at=now+2
                try:self.lobby.route_fallback(self.token,self.mid)
                except MatchError:
                    # May have raced the peer's return or a deadline. Check
                    # the actual server state instead of killing the bridge.
                    pass
                d=self.lobby.details(self.token,self.mid);self.details=d
        if d.get("state")=="playing" and d.get("route")=="relay" and tunnel.route=="direct":
            tunnel.fallback()
        return d

    def ranked_choice_command(self,action,match_id):
        # Match AND round from the displayed snapshot; never apply an old click
        # to the next game. The server authenticates the role/ticket again.
        if not getattr(self,"ranked_test_environment",False) or not self.ticket or not self.ack or match_id!=self.mid:
            raise MatchError("invalid ranked trial action")
        choice,index=action.removeprefix("ranked_choice_").split("_")
        index=int(index)
        d=self.lobby.details(self.token,self.mid);self.details=d
        if (d.get("state")!="playing" or d.get("series_index")!=index or
                not (d.get("ranked_choice_pending") or (choice=="end" and d.get("ranked_choice_ready")))):
            raise MatchError("stale ranked choice")
        # If the native game already started, never authorize it retroactively.
        # Once BOTH consented, an unreported local start may already be in flight:
        # don't cut an active game via a stale end button/hotkey.
        started=self.read_evidence("bound-start.json",index) if choice=="continue" or d.get("ranked_choice_ready") else None
        if d.get("ranked_choice_ready") and started:
            raise MatchError("next game already observed locally")
        if choice=="continue" and (self.native_root_returned() or started):
            choice="end"
        self.auto_search=False
        self.lobby.series_choice(self.token,self.mid,self.ticket.request_id,index,choice)
        self.tick()
    def command(self,action,match_id):
        if action in ("ranked_choice_continue_1","ranked_choice_continue_2","ranked_choice_end_1","ranked_choice_end_2"):
            return self.ranked_choice_command(action,match_id)
        from .maintenance import ACTIONS,online_idle,grant
        if action in ACTIONS:
            if self.mid and self.lan and self.state in ("complete","cancelled","expired"):
                self.details=self.lobby.details(self.token,self.mid)
            if match_id!="-" or not online_idle(self):raise MatchError("maintenance requires idle")
            grant(self.folder,action);self.maintenance_previous=self.state;self.state="maintenance";self.write_status();return
        if self.state=="maintenance":raise MatchError("maintenance in progress")
        if action=="leave_search" and match_id=="-":
            self.leave_search_pending=True
            self.leave_search()
            self.write_status();return
        if action in ("route_relay","route_direct"):
            if not (self.internet and self.config.get("invite_reference") and match_id=="-" and self.route_editable()):
                raise MatchError("route setting requires idle")
            from .internet_room import set_route_preference
            direct=action=="route_direct"
            try:set_route_preference(self.config["invite_reference"],direct)
            except (OSError,ValueError) as exc:raise MatchError("route save failed") from exc
            self.config["force_relay"]=not direct
            self.write_status();return
        if self.lan and action=="avoid_repeat_toggle":
            if match_id!="-" or self.state not in ("idle","cancelled","expired","failed") or self.used:raise MatchError("repeat policy requires idle")
            new=not self.avoid_repeat
            if self.repeat_path:atomic_write(self.repeat_path,json.dumps({"avoid_repeat":new}).encode("utf8"))
            self.avoid_repeat=new;self.write_status();return
        if self.lan and action=="ping_limit_next":
            if match_id!="-" or self.state not in ("idle","cancelled","expired","failed") or self.used:raise MatchError("ping policy requires inactive game")
            v=next_limit(self.ping_limit)
            try:save_limit(self.policy_path,v)
            except OSError as exc:raise MatchError("ping policy save failed") from exc
            self.ping_limit=v;self.policy_error=False;self.write_status();return
        if self.lan and action=="dashboard" and match_id=="-":
            self.refresh_dashboard();return
        if self.lan and action=="auto_off" and match_id==(self.mid or "-"):
            self.auto_search=False
            if self.state=="rearming" and self.next_action=="search":self.next_action="idle"
            self.write_status();return
        if self.lan and action=="auto_on" and match_id==(self.mid or "-") and self.state in ("idle","complete") and supported(self.folder):
            self.auto_search=True;self.tick();return
        if self.lan and action=="next" and match_id==self.mid and self.rearm_available() and ((not self.rematch_eligible()) or (self.details or {}).get("rematch") in ("available","unavailable")):
            if self.state!="complete":self.auto_search=False
            self.begin_rearm("search");self.write_status();return
        if action=="recovery_dismiss":
            if not(self.recovered and self.state=="disputed" and match_id==self.mid):raise MatchError("no recovered match")
            self.details=self.lobby.details(self.token,self.mid)
            if self.details.get("rematch") not in ("available","unavailable"):raise MatchError("cancel pending rematch first")
            self.finish_recovery();self.mid=None;self.details=None;self.mode="none";self.state="idle";self.used=False;self.auto_search=False
            self.message="ready";self.write_status();return
        if action=="start_friend":
            import re
            if not (getattr(self,"friend_capable",False) and re.fullmatch(r"[0-9]{8}",match_id) and match_id!="00000000" and not self.used and self.state in ("idle","waiting","cancelled","expired","failed")):raise MatchError("invalid friend room start")
            self.close_echo();self.close_tunnel();self.mid=None;self.probe=None;self.details=None;self.mode="free";self.auto_search=False;self.friend_code=match_id;self.retry_attempts=0
            self.join_search("free");self.tick();return
        if action in ("start_ranked","start_free"):
            if match_id=="-" and self.rearm_available() and (not self.rematch_eligible() or (self.details or {}).get("rematch") in ("available","unavailable")):
                self.auto_search=False;self.friend_code=None;self.retry_attempts=0
                self.next_mode=action[6:];self.begin_rearm("search");self.write_status();return
            if match_id!="-" or self.used or self.state not in ("idle","waiting","cancelled","expired","failed"):raise MatchError("invalid start")
            self.friend_code=None;self.retry_attempts=0
            self.close_echo();self.close_tunnel();self.mid=None;self.probe=None;self.details=None;self.mode=action[6:]
            self.join_search(self.mode)
        elif action=="cancel" and self.state=="waiting" and match_id=="-":
            # cancel only before pairing; if paired concurrently, stop that exact offer
            state=self.lobby.cancel_queue(self.token)
            if state.get("id"):self.lobby.abort(self.token,state["id"])
            self.state="cancelled";self.message="cancelled";self.auto_search=False
        else:
            if match_id!=self.mid or not self.mid:raise MatchError("stale match action")
            if self.lan and action=="report_desync" and self.state in ("connected","dispatched") and self.ticket and self.ack:
                self.auto_search=False;self.lobby.report_desync(self.token,self.mid,self.ticket.request_id)
            elif self.lan and action=="restart_retry" and not self.recovered and self.state in ("disputed","rearming","restart_required") and (self.details or {}).get("reason") in ("desync_reported","game_interrupted"):
                self.details=self.lobby.details(self.token,self.mid)
                if self.details.get("rematch")!="restart":raise MatchError("both retry votes required")
                self.auto_search=False;self.next_action="rematch";self.message="exit_game_then_restart"
                if self.process is None:
                    self.state="restart_required"  # headless test/manual clients retain the old protocol
                else:
                    grant(self.folder,"maintenance_retry")
                    self.maintenance_previous="restart_required";self.state="maintenance"
            elif self.lan and action=="rematch" and self.rematch_eligible():self.auto_search=False;self.lobby.rematch_vote(self.token,self.mid)
            elif self.lan and action=="rematch_cancel" and (self.rematch_eligible() or self.state in ("waiting_rematch","restart_required","rearming")):
                self.lobby.rematch_cancel(self.token,self.mid)
                if self.state=="waiting_rematch":self.finish_recovery();self.mid=None;self.state="idle";self.mode="none";self.details=None
                elif self.state in ("rearming","restart_required"):self.next_action="idle";self.state="restart_required";self.message="retry_cancelled_restart_game"
            elif action=="accept" and self.state=="approval":
                if self.ping_assessment(self.probe) not in ("ok","unlimited"):raise MatchError("ping policy blocks approval")
                if self.tunnel and (self.tunnel.health!="ready" or self.tunnel.route!=self.tunnel.probe_route or self.lobby.details(self.token,self.mid)["route"]!=self.tunnel.route):
                    self.tick();raise MatchError("route changed; review new RTT")
                if self.tunnel:self.lobby.route_accept(self.token,self.mid,self.tunnel.route)
                else:self.lobby.respond(self.token,self.mid,True)
            elif action=="decline" and self.state in ("probing","approval","waiting_peer"):
                self.auto_search=False;self.lobby.respond(self.token,self.mid,False)
            elif action=="cancel" and self.state in ("ready","probing","approval","waiting_peer"):
                self.auto_search=False;self.lobby.abort(self.token,self.mid)
            elif action=="host_ready" and self.state=="host_confirm" and not self.lan:self.lobby.confirm_host_ready(self.token,self.mid)
            else:raise MatchError("action unavailable")
        self.tick()
    def tick(self):
        if self.process is not None and self.process.poll() is not None:return
        self.consume_leave_search()
        if getattr(self,"leave_search_pending",False):self.leave_search()
        if self.state=="maintenance":
            from .maintenance import released
            if released(self.folder):self.state=self.maintenance_previous;self.message="ready"
            self.write_status();return
        if self.state=="restart_required":
            if self.mid:self.details=self.lobby.details(self.token,self.mid)
            self.write_status();return
        if self.state=="rearming":
            self.advance_rearm();self.write_status();return
        if self.lan and self.state=="checking_rematch":
            if not (self.folder/"menu-status.txt").is_file():self.write_status();return
            self.restore_previous();self.write_status();return
        if self.lan and self.state=="waiting_rematch":
            self.resume(self.lobby.rematch_resume(self.token))
            self.write_status();return
        if self.lan and self.mid and self.state in ("complete","disputed","expired","cancelled") and self.dashboard_match!=self.mid:
            if self.refresh_dashboard(force=True):self.dashboard_match=self.mid
        if self.lan and self.rematch_eligible():
            self.details=self.lobby.details(self.token,self.mid)
            if self.details.get("reason")=="desync_reported" and self.ticket and self.ack and not self.desync_sent and read_signal(self.folder,self.ticket)=="suspected":
                self.desync_signal="suspected";self.lobby.report_giuroll_desync(self.token,self.mid,self.ticket.request_id);self.desync_sent=True
            if self.recovered and self.details.get("rematch")=="restart":
                # Already a fresh game: never replay old ticket or request native rearm.
                self.state="waiting_rematch";self.resume(self.lobby.rematch_resume(self.token));self.write_status();return
            if supported(self.folder) and self.rearm_available():
                if self.details.get("rematch")=="restart":self.begin_rearm("rematch")
                elif self.state=="complete" and self.auto_search and time.monotonic()-self.result_seen_at>=AUTO_SEARCH_GRACE and self.details.get("rematch") in ("available","unavailable"):self.begin_rearm("search")
            self.write_status();return
        if self.lan and (self.state=="idle" or (self.internet and self.state in ("cancelled","expired"))) and time.monotonic()-self.last_idle_ping>=5:
            identity=self.lobby.profile(self.token);self.last_idle_ping=time.monotonic()
            self.rank_stats=rank_fields(identity) or getattr(self,"rank_stats",{})
            if self.internet:self.queue_activity.observe(identity)
        if self.state=="waiting":
            s=self.lobby.poll(self.token)
            if self.internet:self.queue_activity.observe(s)
            if s["state"]=="waiting":
                q=s.get("wait_seconds");self.queue_wait=q if type(q) is int and q>=0 else None
            if s["state"]=="idle":self.state="cancelled";self.message="queue_expired";self.auto_search=False
            elif s["state"]=="offered":
                self.mid=s["id"];self.details=self.lobby.details(self.token,self.mid);self.state="probing"
                if self.internet:self.offer_notifier.offer(self.mid,self.details,self.process)
                self.start_echo(self.details)
        if self.mid and self.state not in ("cancelled","expired","failed","complete","disputed") and (self.lan or self.state!="dispatched"):
            d=self.lobby.details(self.token,self.mid);self.details=d
            d=Bridge.reconcile_ranked_wait_route(self,d)
            if d.get("ranked_return_pending") and d["state"]=="playing":
                self.auto_search=False
                self.state="connected";self.message="ranked_set_finished_return"
                if not d.get("ranked_return_own") and self.native_root_returned():
                    self.lobby.series_depart(self.token,self.mid,self.ticket.request_id,d["series_index"])
                self.write_status();return
            if d.get("ranked_choice_ready") and d["state"]=="playing" and self.native_root_returned():
                self.auto_search=False;self.state="connected";self.message="ranked_set_finished_return"
                self.lobby.series_depart(self.token,self.mid,self.ticket.request_id,d["series_index"])
                self.details=self.lobby.details(self.token,self.mid)
                self.write_status();return
            if d.get("ranked_choice_pending") and d["state"]=="playing":
                self.auto_search=False;self.state="connected";self.message="ranked_choice_wait"
                index=d["series_index"]
                if self.native_root_returned():
                    self.lobby.series_depart(self.token,self.mid,self.ticket.request_id,index)
                elif self.read_evidence("bound-start.json",index):
                    # Native replay started before the coordinator authorized it.
                    # Preserve prior results and request a normal menu return.
                    self.lobby.series_choice(self.token,self.mid,self.ticket.request_id,index,"end")
                self.write_status();return
            if self.tunnel and self.tunnel.stop.is_set() and self.fail_preflight_transport(d):return
            if self.internet and self.transport_pending and d["state"]=="offered":
                self.start_echo(d)
                if self.state in ("cancelled","expired"):return
                if self.transport_pending:
                    self.state="probing";self.message="relay_reconnecting";self.write_status();return
                d=self.lobby.details(self.token,self.mid);self.details=d
            if self.tunnel and d["state"] in ("offered","ready","playing"):
                if self.tunnel.stop.is_set():raise OSError("UDP tunnel stopped")
                if self.tunnel.recovery_epoch!=self.recovery_epoch:
                    epoch=self.tunnel.recovery_epoch
                    if d["state"]=="offered":
                        self.probe=None;self.probe_retries=0;self.probe_retry_at=0
                        self.lobby.route_reprobe(self.token,self.mid);d=self.lobby.details(self.token,self.mid);self.details=d
                    self.recovery_epoch=epoch
                if d["state"]=="offered" and self.probe and not d.get("own_probed",True):self.probe=None
                if self.tunnel.fell_back and d["route"]=="direct":
                    self.lobby.route_fallback(self.token,self.mid);d=self.lobby.details(self.token,self.mid);self.details=d
                if d["route"]=="relay" and self.tunnel.route=="direct":self.tunnel.fallback()
                if self.probe and self.tunnel.probe_route!=self.tunnel.route and d["state"]=="offered" and not d["accepted"]:self.probe=None
            if d["state"] in ("cancelled","expired","disputed","complete"):
                # The server explicitly discarded the offer during its restart;
                # only when no native ticket was acquired may we clear the old
                # offer and permit a manual search without restarting the game.
                if (self.lan and d["state"]=="disputed" and d.get("reason")=="server_restart"
                        and not self.ticket and not self.sent and not self.used):
                    self.state="cancelled";self.message="server_restart";self.mid=None
                    self.auto_search=False;self.close_echo();self.close_tunnel();self.write_status();return
                if self.lan and d["state"] in ("complete","disputed"):
                    self.state=d["state"];self.message=d.get("reason") or self.state;self.result_seen_at=time.monotonic()
                    if self.state=="disputed":self.auto_search=False
                    self.close_tunnel();self.write_status();return
                if self.lan and self.ack and not self.start_sent and d["state"] in ("cancelled","expired") and not d.get("connected") and not d.get("series_index"):
                    self.finish_connection_failure(d);return
                self.state="expired" if d["state"]=="expired" else "cancelled";self.message=d.get("reason") or d["state"];self.auto_search=False;self.close_echo();self.close_tunnel()
                if not self.sent:self.ticket=None;self.used=False
            elif d["state"]=="offered":
                if self.tunnel and self.tunnel.health!="ready":
                    self.state="probing";self.message="relay_reconnecting";self.write_status();return
                if d["both_echo"] and self.tunnel and not self.route_reported:
                    # Both preferences are stored before either marks echo ready.
                    if self.route_verdict is None:
                        if d.get("direct_allowed") and self.transport_preference:
                            self.tunnel.direct_key=bytes.fromhex(d["direct_key"])
                            try:self.route_verdict=self.tunnel.try_direct()
                            except OSError:
                                if self.tunnel.stop.is_set() and self.fail_preflight_transport(d):return
                                raise
                        else:
                            self.tunnel.direct_reason="disabled" if not self.transport_preference else "peer_disabled"
                            self.route_verdict=False
                    self.lobby.route_report(self.token,self.mid,self.route_verdict);self.route_reported=True
                    self.write_status();return
                if d["both_echo"] and self.tunnel and d["route"]=="pending":
                    self.write_status();return
                if d["both_echo"] and self.probe is None:
                    if self.tunnel and time.monotonic()<self.probe_retry_at:
                        self.state="probing";self.message="probe_retry";self.write_status();return
                    if self.tunnel:self.tunnel.select_route(d["route"])
                    t=d["ticket"]
                    try:self.probe=self.tunnel.measure() if self.internet else measure(t["peer_ip"],t["peer_probe_port"],bytes.fromhex(d["probe_key"]),bind_ip=d["local_ip"])
                    except OSError:
                        if self.tunnel and self.tunnel.stop.is_set() and self.fail_preflight_transport(d):return
                        raise
                    if self.tunnel and self.tunnel.probe_route=="direct" and (self.probe.received<3 or self.tunnel.fell_back or self.ping_assessment(self.probe)=="over"):
                        self.probe_failure="direct_quality";self.tunnel.fallback("direct_quality");self.probe=None;self.probe_retries=0;self.probe_retry_at=0
                        self.lobby.route_fallback(self.token,self.mid)
                        self.state="probing";self.message="probe_retry";self.write_status();return
                    if self.tunnel and self.probe.received<3 and self.probe_retries<2 and d["deadline"]-time.time()>3:
                        self.probe_failure="insufficient_samples";self.probe_retries+=1;self.probe=None;self.probe_retry_at=time.monotonic()+.5
                        self.state="probing";self.message="probe_retry";self.write_status();return
                    try:
                        if self.tunnel:self.lobby.route_probe(self.token,self.mid,self.tunnel.probe_route,self.probe)
                        else:self.lobby.submit_probe(self.token,self.mid,self.probe)
                    except MatchError as exc:
                        self.probe_failure="clock_unavailable" if str(exc)=="server clock unavailable" else "coordinator_rejected"
                        if self.tunnel:
                            latest=self.lobby.details(self.token,self.mid);self.details=latest
                            if latest["state"]!="offered":
                                self.probe=None;self.state=latest["state"];self.message=latest.get("reason") or self.state;self.close_echo();self.close_tunnel();self.write_status();return
                            if latest["route"]!=self.tunnel.probe_route:
                                self.probe_failure="route_changed";self.probe=None;self.state="probing";self.message="probe_retry";self.write_status();return
                            if latest["deadline"]-time.time()>3:
                                if self.tunnel.probe_route=="direct":
                                    self.tunnel.fallback("direct_quality");self.lobby.route_fallback(self.token,self.mid)
                                    self.probe_retries=0;self.probe_retry_at=0
                                    self.probe=None;self.state="probing";self.message="probe_retry";self.write_status();return
                                if self.probe_retries<2:
                                    self.probe_retries+=1;self.probe_retry_at=time.monotonic()+.5
                                    self.probe=None;self.state="probing";self.message="probe_retry";self.write_status();return
                        self.lobby.stop(self.token,self.mid);self.state="failed";self.message="probe_failed";self.probe=None;self.close_echo();self.close_tunnel();self.write_status();return
                    # Check the post-submit state, not cached pre-submit approval.
                    d=self.lobby.details(self.token,self.mid);self.details=d
                    if d["state"]!="offered" or (self.tunnel and (d["route"]!=self.tunnel.probe_route or not d.get("own_probed",True))):
                        self.probe=None;self.state="probing";self.message="probe_retry";self.write_status();return
                self.state="waiting_peer" if d["accepted"] else "approval" if d["both_probed"] and self.probe else "probing"
                self.message=self.state
            elif d["state"]=="ready":
                self.close_echo()
                if self.tunnel and d.get("post_consent_route") and not self.sent:
                    if d["route"]=="pending":
                        if not getattr(self,"post_consent_reported",False):
                            if getattr(self,"post_consent_verdict",None) is None:
                                result=False
                                if d.get("direct_allowed") and self.transport_preference and d.get("direct_key"):
                                    self.tunnel.direct_key=bytes.fromhex(d["direct_key"])
                                    try:
                                        if self.tunnel.try_direct():
                                            sample=self.tunnel.measure(route="direct")
                                            result=bool(sample.received>=3 and self.ping_assessment(sample) in ("ok","unlimited") and self.probe and sample.median_ms<=self.probe.median_ms+10 and sample.loss_pct<=self.probe.loss_pct+20 and not self.tunnel.fell_back)
                                    except OSError:result=False
                                self.post_consent_verdict=result
                            self.lobby.route_report(self.token,self.mid,self.post_consent_verdict)
                            self.post_consent_reported=True
                        self.state="ready";self.message="relay_reconnecting";self.write_status();return
                    if d["route"]=="direct" and self.tunnel.route!="direct":
                        self.tunnel.select_route("direct")
                        if self.tunnel.route!="direct":
                            self.lobby.route_fallback(self.token,self.mid);self.write_status();return
                if self.tunnel and getattr(self,"readiness_protocol",False):
                    if self.tunnel.path_ready(d["route"]):
                        self.lobby.transport_ready(self.token,self.mid,d["route"],self.tunnel.game_gate_ready())
                    elif not self.sent:
                        self.state="ready";self.message="relay_reconnecting";self.write_status();return
                if self.tunnel and not self.sent and self.tunnel.health!="ready":
                    self.state="ready";self.message="relay_reconnecting";self.write_status();return
                if self.sent:
                    ack=read_ack(self.folder,self.ticket)
                    if not self.ack and ack:
                        self.lobby.native_ack(self.token,self.mid,ack);self.ack=True
                        if ack!="dispatched":self.state="failed";self.message="native_rejected";self.close_tunnel();self.write_status();return
                    if self.returned_before_battle(d):
                        self.cancel_returned(d);return
                    if self.ack and self.ticket.role=="host" and self.lan:
                        if self.host_detector.observed(self.ticket):self.lobby.host_observed(self.token,self.mid,self.ticket.request_id)
                        self.state="host_auto_wait"
                    elif self.ack and self.ticket.role=="host" and not d["host_ready"]:self.state="host_confirm"
                    else:self.state="dispatching"
                else:
                    reservation=self.lobby.reserve(self.token,self.mid)
                    if reservation:
                        self.ticket,probe=reservation;self.used=True
                        try:
                            if self.lan and self.ticket.role=="host" and not self.host_detector.prepare(self.ticket):raise ValueError("host UDP baseline unavailable or already bound")
                            if self.internet:
                                self.tunnel.enable_game()
                                if getattr(self,"readiness_protocol",False) and self.ticket.role=="guest" and not (self.tunnel.game_gate_ready() and d.get("host_gate_ready")):
                                    self.state="ready";self.message="waiting_relay_gate";self.write_status();return
                            write_request(self.folder,self.ticket,probe,user_accepted=True,host_ready=(self.lan and self.ticket.role=="guest") or d["host_ready"],deadline=d["deadline"])
                        except (OSError,ValueError):
                            self.lobby.stop(self.token,self.mid);self.state="failed";self.message="native_request_failed";self.close_tunnel();self.write_status();return
                        self.sent=True;self.state="dispatching"
                    else:self.state="ready"
                self.message=self.state
            elif d["state"]=="playing":
                if self.lan and not self.ack:
                    if not self.ticket or not self.sent or not d.get("acked") or read_ack(self.folder,self.ticket)!="dispatched":raise MatchError("cannot reconcile native acknowledgment")
                    self.ack=True
                self.state="dispatched";self.message="not_connection_verified"
                if self.lan:
                    self.message="awaiting_battle_start"
                    if self.returned_before_battle(d):
                        self.cancel_returned(d);return
                    self.desync_signal=read_signal(self.folder,self.ticket) if self.ack else "unavailable"
                    if self.desync_signal=="suspected" and not self.desync_sent:
                        # Report before starting, aborting or submitting a candidate. Retry-safe, exact ticket.
                        self.auto_search=False;self.message="desync_reporting";self.write_status()
                        self.lobby.report_giuroll_desync(self.token,self.mid,self.ticket.request_id)
                        self.desync_sent=True
                        self.details=self.lobby.details(self.token,self.mid)
                        if self.details["state"] in ("disputed","complete","cancelled","expired"):
                            self.state=self.details["state"];self.message=self.details.get("reason") or self.state
                            self.result_seen_at=time.monotonic();self.close_tunnel()
                        self.write_status();return
                    if self.internet and d.get("series_enabled") and d["series_index"]>self.series_index:
                        self.series_index=d["series_index"]
                        self.result_delivery=ResultDelivery()
                        self.start_sent=self.candidate_sent=self.abort_sent=False
                        self.candidate_seen=None
                    if self.internet and "series_index" in d and self.depart_returned(d):return
                    if not self.start_sent:
                        start=self.read_evidence("bound-start.json")
                        if start:
                            if "series_index" not in d:start.pop("series_index",None)
                            self.lobby.battle_start(self.token,self.mid,start);self.start_sent=True
                        elif getattr(self,"series_index",0):
                            previous=self.series_index-1
                            last=self.read_evidence("bound-candidate.json",previous) or {}
                            self.state="connected";self.message="ranked_choice_ready" if d.get("ranked_choice_ready") else "awaiting_native_return"
                            if self.observed_return(last,"complete_candidate",previous):
                                self.lobby.series_end(self.token,self.mid,self.ticket.request_id,self.series_index)
                            self.write_status();return
                    if not self.desync_sent and read_signal(self.folder,self.ticket)=="suspected":
                        self.desync_signal="suspected";self.write_status();return
                    if not self.abort_sent and not self.candidate_sent:
                        abort=self.read_evidence("bound-abort.json")
                        if abort:
                            if self.internet and not self.observed_return(abort,abort.get("reason")):
                                self.message="observation_gap";self.auto_search=False;self.write_status();return
                            self.lobby.abort_observed(self.token,self.mid,{k:v for k,v in abort.items() if k!="game_id"});self.abort_sent=True
                            self.write_status();return
                    if d.get("connected") or (self.internet and d.get("series_enabled") and self.series_index>0 and self.start_sent):
                        if d.get("connected"):self.state="connected";self.message="both_battle_starts_observed"
                        if not self.candidate_sent:
                            delivery=getattr(self,"result_delivery",None)
                            if delivery is None:self.result_delivery=delivery=ResultDelivery()
                            pending=delivery.current(self.mid,self.ticket,self.series_index)
                            result=json.loads(delivery.raw) if pending else self.read_evidence("bound-candidate.json")
                            if result:
                                # Give the native detector time to publish a late KO-time flag.
                                if self.desync_signal in ("armed","waiting_baseline"):
                                    if self.candidate_seen is None:self.candidate_seen=time.monotonic()
                                    if time.monotonic()-self.candidate_seen<1:
                                        self.message="checking_desync_before_result";self.write_status();return
                                if read_signal(self.folder,self.ticket)=="suspected" and not self.desync_sent:
                                    self.desync_signal="suspected";self.write_status();return
                                if self.process is not None and self.process.poll() is not None:return
                                delivery.capture(self.mid,self.ticket,self.series_index,result)
                                self.message="sending_result"
                                delivery.submit(self.lobby,self.token,self.mid,self.ticket,self.series_index,d)
                                self.candidate_sent=True
                        if self.candidate_sent:
                            self.message="awaiting_peer_candidate"
                            if d.get("candidate_count")==2:
                                self.message="reviewing_result"
                                if d.get("result_confirm_ready"):
                                    # Recheck exact ticket immediately before the idempotent final vote.
                                    if not d.get("own_result_confirmed"):
                                        if read_signal(self.folder,self.ticket)=="suspected":
                                            self.desync_signal="suspected";self.write_status();return
                                        if self.process is not None and self.process.poll() is not None:return
                                        if self.internet and d.get("series_enabled"):
                                            delivery=getattr(self,"result_delivery",None)
                                            gid=delivery.game_id if delivery and delivery.current(self.mid,self.ticket,self.series_index) else self.read_evidence("bound-candidate.json")["game_id"]
                                            self.lobby.series_confirm(self.token,self.mid,self.ticket.request_id,self.series_index,gid)
                                            self.message="awaiting_result_confirmation";self.write_status();return
                                        # Legacy settlement revokes the relay gate for BOTH peers. Never
                                        # vote while the native game still needs the UDP path.
                                        if self.internet and not self.observed_return(self.read_evidence("bound-candidate.json") or {},"complete_candidate"):
                                            self.message="awaiting_native_return";self.write_status();return
                                        self.lobby.confirm_result(self.token,self.mid,self.ticket.request_id)
                                    self.message="awaiting_result_confirmation"
        self.write_status()
    def consume(self):
        self.consume_leave_search()
        request=self.folder/"integration-request.txt";claimed=self.folder/"integration-processing.txt"
        if claimed.exists():return
        try:request.rename(claimed)
        except FileNotFoundError:return
        try:
            with claimed.open("rb") as f:raw=f.read(129)
            if len(raw)>128:raise MatchError("invalid length")
            cmd=raw.decode("ascii").splitlines()
            if len(cmd)!=2:raise MatchError("command format")
            self.command(*cmd)
        except ClientVersionMismatch:raise
        except (UnicodeError,MatchError) as exc:
            self.notice_until=time.monotonic()+5;self.message="maintenance" if str(exc)=="maintenance" else "action_rejected";self.write_status()
        finally:claimed.unlink(missing_ok=True)

def report_interruption(b):
    # Only exact, claimed local ticket. Do not submit any post-exit candidate.
    if not b.lan or not b.ticket or not b.mid or b.state in ("maintenance","complete","disputed","cancelled","expired","waiting_rematch","restart_required","rearming"):
        return
    b.auto_search=False;b.exit_pending=True
    report=receipt(b.config,b.mid,b.ticket.request_id)
    path=b.folder/"interruption-report.json"
    write_json(path,report)
    try:
        result=b.lobby.report_game_exit(b.token,b.mid,b.ticket.request_id)
        report["status"]="reported";report["state"]=result
        write_json(path,report);b.exit_pending=False
        b.details=b.lobby.details(b.token,b.mid);b.state=b.details["state"];b.message=b.details.get("reason") or b.state;b.write_status()
    except (ValueError,OSError):
        # No fallback stop that could erase the recovery opportunity. Retry from launcher.
        b.message="interruption_report_pending";b.write_status()

# This handoff is deliberately narrower than "not currently playing".
# An uncertain join, outstanding offer, rearm, result or interruption must
# keep its original session / receipt. Server v0.27 also rejects busy logins.
REAUTHENTICATE="reauthenticate_idle"
def idle_renewable(b):
    return bool(b and b.config.get("invite_trusted") and b.config.get("invite_reference")
                and b.state=="idle" and not b.mid and not b.ticket and not b.used
                and not b.exit_pending and not b.recovered)

def renewal_due(b,now=None):
    expiry=b.config.get("expires_at")
    return idle_renewable(b) and type(expiry) in (float,int) and expiry<=(time.time() if now is None else now)+60

def discard_request(folder):
    # While status is not ready, actions based on the old snapshot are stale.
    # No replay of a join, approval, rating vote or maintenance command.
    (Path(folder)/"integration-request.txt").unlink(missing_ok=True)

def run_invited_bridge(folder,process,config,*,stop_event=None):
    """Authenticate after game launch; retry only before any match is dispatched."""
    from .internet_room import load_invite,login_invite
    folder=Path(folder)
    request=folder/"integration-request.txt"
    claimed=folder/"integration-processing.txt"
    ref=config["invite_reference"]
    policy_path=config.get("match_policy_path")
    ranked_test_required=config.get("ranked_test_required") is True
    renewal=None;attempts=0
    def active():return process.poll() is None and not (stop_event and stop_event.is_set())
    def wait():
        if stop_event:stop_event.wait(.2)
        else:time.sleep(.2)
    while active():
        initial_status(folder,auth={"auth_state":"authenticating","auth_profile":config["name"],"force_relay":int(config["force_relay"])})
        try:
            fresh=load_invite(ref)
            if ranked_test_required:
                from .signup import HOST,PORT,PIN
                if (fresh["server_ip"],fresh["server_port"])==(HOST,PORT) or Path(fresh["ca_file"]).name=="online-ca-"+PIN+".pem":raise ValueError("production endpoint forbidden")
            from .recovery_vault import reconcile,save,identity
            if renewal and identity(fresh)!=renewal[0]:
                raise ValueError("renewal invitation changed")
            config=fresh
            if os.name=="nt":
                try:reconcile(folder,config)
                except (OSError,ValueError):pass
            ready=login_invite(config)
            if ready.get("invite_trusted"):ready["recovery_identity"]=identity(config)
            if renewal and (ready["id"]!=renewal[1] or ready["recovery_identity"]!=renewal[0]):
                raise ValueError("renewal account changed")
            if os.name=="nt":
                try:save(folder,config,ready)
                except (OSError,ValueError,KeyError):pass
        except Exception:
            # Up to three automatic attempts after an idle handoff, then explicit retry.
            # Limit rate even when the server rejects login immediately.
            if renewal and attempts<2 and active():
                attempts+=1
                discard_request(folder)
                deadline=time.monotonic()+5*attempts
                while active() and time.monotonic()<deadline:wait()
                continue
            # Do not log credentials, do not silently enter demo mode.
            discard_request(folder)
            while active():
                initial_status(folder,failed=True,auth={"auth_state":"retry_available","auth_profile":config["name"],"force_relay":int(config["force_relay"])})
                try:request.rename(claimed)
                except FileNotFoundError:wait();continue
                try:
                    with claimed.open("rb") as f:raw=f.read(129)
                    retry=raw==b"auth_retry\n-\n"
                    from .maintenance import ACTIONS,grant,released
                    for action in ACTIONS:
                        if raw==(action+"\n-\n").encode("ascii"):
                            grant(folder,action)
                            initial_status(folder,failed=True,auth={"auth_state":"maintenance","auth_profile":config["name"],"force_relay":int(config["force_relay"])})
                            while active() and not released(folder):wait()
                            break
                finally:claimed.unlink(missing_ok=True)
                if retry:break
                wait()
            continue
        ready["invite_reference"]=ref
        ready["ranked_test_required"]=ranked_test_required
        if policy_path is not None:ready["match_policy_path"]=policy_path
        discard_request(folder)
        if not active():return
        outcome=run_bridge(folder,process,ready,stop_event=stop_event)
        if outcome!=REAUTHENTICATE:return
        renewal=(ready["recovery_identity"],ready["id"]);attempts=0

def run_bridge(folder,process,config,*,stop_event=None):
    from .lan_lobby import CoordinatorUnavailable
    b=None;failure_since=None;delay=.5;renewing=False
    try:
        initial_status(folder)
        if config.get("invite_trusted"):
            # No match command has been submitted yet; safe to retry startup only.
            started=time.monotonic()
            while process.poll() is None and not (stop_event and stop_event.is_set()):
                try:b=Bridge(folder,config,process);break
                except CoordinatorUnavailable:
                    if time.monotonic()-started>=30:raise
                    initial_status(folder)
                    if stop_event:stop_event.wait(1)
                    else:time.sleep(1)
            if b is None:return
        else:b=Bridge(folder,config,process)
        while process.poll() is None and not (stop_event and stop_event.is_set()):
            try:
                if renewal_due(b):
                    b.coordinator="reconnecting";b.auto_search=False;b.write_status()
                    discard_request(folder);renewing=True;return REAUTHENTICATE
                # Reconcile the server first after an outage. No stale input is executed.
                if failure_since is not None:
                    discard_request(folder)
                    b.lobby.profile(b.token)
                else:b.consume()
                if process.poll() is not None or (stop_event and stop_event.is_set()):break
                b.tick()
                if failure_since is not None:discard_request(folder)
                failure_since=None;delay=.5
                if b.coordinator!="ready":b.coordinator="ready";b.write_status()
                if stop_event:stop_event.wait(.2)
                else:time.sleep(.2)
            except CoordinatorUnavailable as exc:
                if not exc.retry_safe:raise
                now=time.monotonic()
                if failure_since is None:failure_since=now
                b.coordinator="reconnecting";b.auto_search=False;b.write_status()
                if getattr(b,"queue_activity",None):b.queue_activity.observe({})
                if now-failure_since>=(60 if b.ticket and b.mid else 30):
                    if idle_renewable(b):
                        discard_request(folder);renewing=True;return REAUTHENTICATE
                    raise
                if stop_event:stop_event.wait(delay)
                else:time.sleep(delay)
                delay=min(4,delay*2)
            except ClientVersionMismatch:raise
            except MatchError:
                # v0.27 returns HTTP 400 for rejected/expired tokens. Only a
                # proven idle session can recover via fresh invite authentication.
                if not idle_renewable(b):raise
                b.coordinator="reconnecting";b.auto_search=False;b.write_status()
                discard_request(folder);renewing=True;return REAUTHENTICATE
        # Process exit is a hard boundary: never submit stale KO evidence here.
        if b and process.poll() is not None:report_interruption(b)
    except ClientVersionMismatch:
        # Stop further match operations without treating the incompatibility as
        # invalid Discord credentials. A restart runs the updater again.
        discard_request(folder)
        if b:
            b.auto_search=False;b.coordinator="unavailable";b.state="failed";b.message="version_mismatch";b.used=True
            b.write_status()
        else:
            initial_status(folder,failed=True,auth={"message":"version_mismatch","auth_state":"restart_required"})
    except Exception as exc:
        # Exception strings can contain environment paths or untrusted response data.
        try:(Path(folder)/"integration-error.txt").write_text(type(exc).__name__,encoding="utf-8")
        except OSError:pass
        if b and process.poll() is not None and not b.exit_pending:
            try:report_interruption(b)
            except (OSError,ValueError):pass
        if b is None:initial_status(folder,failed=True,auth={"auth_state":"restart_required","auth_profile":config["name"],"force_relay":int(config["force_relay"])} if config.get("invite_reference") else None)
        if b:
            b.coordinator="unavailable";b.auto_search=False
        if b and b.state not in ("complete","disputed"):
            if b.ticket and b.mid and b.state not in ("cancelled","expired","maintenance","rearming","restart_required","waiting_rematch"):
                b.exit_pending=True
                try:write_json(b.folder/"interruption-report.json",receipt(b.config,b.mid,b.ticket.request_id))
                except (OSError,ValueError):pass
            b.state="failed";b.message="coordinator_unavailable" if isinstance(exc,CoordinatorUnavailable) else "bridge_error";b.used=True
        if b:b.write_status()
    finally:
        if b:
            try:
                if renewing:
                    # No cancel_queue: a new login itself checks server-side inactivity.
                    b.close_echo();b.close_tunnel();b.lobby.close()
                else:b.close()
            except (OSError,ValueError):pass
            if not b.exit_pending:
                try:(Path(folder)/"recovery-token.bin").unlink(missing_ok=True)
                except OSError:pass

def load_config(path):
    with Path(path).open("rb") as f:raw=f.read(4097)
    if len(raw)>4096:raise ValueError("config too large")
    d=json.loads(raw)
    if not isinstance(d,dict):raise ValueError("invalid integration config")
    if set(d)=={"id","name","token","local_ip","server_ip","server_port","ca_file"}:
        from .lan_lobby import LanClient
        d["ca_file"]=str((Path(path).resolve().parent/d["ca_file"]).resolve(strict=True))
        client=LanClient(d);player=client.profile(d["token"])
        if player["id"]!=d["id"] or player["name"]!=d["name"]:raise ValueError("identity mismatch")
        return d
    if set(d)!={"id","name","token","lobby"}:raise ValueError("invalid integration config")
    with IntegrationLobby(d["lobby"]) as lobby:
        player=lobby.profile(d["token"])
        if player["id"]!=d["id"] or player["name"]!=d["name"]:raise ValueError("identity mismatch")
    return d

def main():
    import argparse
    p=argparse.ArgumentParser(description="Local loopback test lobby, no network service")
    sub=p.add_subparsers(dest="cmd",required=True)
    init=sub.add_parser("init");init.add_argument("folder")
    add=sub.add_parser("player");add.add_argument("folder");add.add_argument("--name",required=True)
    add.add_argument("--probe-port",type=int,required=True);add.add_argument("--game-port",type=int,default=10800)
    add.add_argument("--out",required=True)
    a=p.parse_args()
    if a.cmd=="init":
        with IntegrationLobby.initialize(a.folder):pass
    else:
        with IntegrationLobby(a.folder) as lobby:d=lobby.create_endpoint(a.name,a.probe_port,a.game_port)
        with Path(a.out).open("x",encoding="utf-8") as f:json.dump(d,f,ensure_ascii=False,indent=2)
if __name__=="__main__":main()
