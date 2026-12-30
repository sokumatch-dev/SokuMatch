"""Read-only observation state machine. No authoritative rank results."""
from dataclasses import dataclass
from datetime import datetime, timezone
import uuid
import time

CHARS = ("霊夢","魔理沙","咲夜","アリス","パチュリー","妖夢","レミリア","幽々子","紫","萃香","鈴仙","文","小町","衣玖","天子","早苗","チルノ","美鈴","空","諏訪子")
PRE = {8:4, 9:5, 10:4, 11:5}
BATTLE = {13:4,14:5}
@dataclass(frozen=True)
class Sample:
    scene: int
    comm: int
    mode: int = -1
    left_id: int = -1
    right_id: int = -1
    left_win: int = -1
    right_win: int = -1
    left_name: str = ""
    right_name: str = ""
    # Local-only battle allocation identity; never serialized into an event.
    battle_key: tuple = ()

class Observer:
    def __init__(self, stable_samples=3, dedup_window_seconds=0, clock=time.monotonic, ko_stable_seconds=0,read_grace_seconds=0,start_identity=None,start_stable_seconds=0,continuous_replay=False):
        if stable_samples < 2:
            raise ValueError("stable_samples >= 2")
        self.stable_samples = stable_samples
        if dedup_window_seconds < 0:
            raise ValueError("dedup_window_seconds >= 0")
        self.dedup_window_seconds = dedup_window_seconds
        if not 0<=ko_stable_seconds<=5 or not 0<=read_grace_seconds<=2:raise ValueError("invalid stabilization interval")
        self.ko_stable_seconds=ko_stable_seconds;self.read_grace_seconds=read_grace_seconds
        self.clock = clock
        self.start_identity=start_identity;self.start_stable_seconds=start_stable_seconds
        self.continuous_replay=continuous_replay
        # Preserve the last KO notification across observed game boundaries.
        self.last_ko_notice = None
        self.events = []
        self.reset()

    def reset(self):
        self.ready = False
        self.pre_role = None
        self.active = False
        self.game_id = None
        self.identity = None
        self.ko = None
        self.count = 0
        self.emitted = False
        self.ko_since=None;self.missing_since=None
        self.start_seen=None;self.start_since=None
        self.completed_key=();self.replay_seen=None;self.replay_since=None
        self.replay_zero=None;self.replay_progress=None;self.replay_progress_since=None
        self.replay_zero_duration=0.;self.replay_last=None;self.replay_gap_since=None

    def event(self, kind, **fields):
        result = dict(event=kind, observed_at=datetime.now(timezone.utc).isoformat(),
                      game_id=self.game_id, **fields)
        self.events.append(result)
        return result

    def clear_replay_proof(self):
        self.replay_seen=self.replay_since=None
        self.replay_zero=self.replay_progress=self.replay_progress_since=None
        self.replay_zero_duration=0.;self.replay_last=None;self.replay_gap_since=None

    def feed(self, s):
        out = []
        if s is None:
            # A short sampling gap after a final KO must not itself create a new game.
            if self.continuous_replay and self.active and self.emitted:
                # Keep a completed anchor through transitional reads. Never
                # infer a new game from a read gap or a reset scoreboard alone.
                # Keep only accumulated valid zero samples across a brief
                # read outage. No unseen time contributes to proof; a long
                # or identity-changing outage invalidates it completely.
                now=self.clock()
                if self.replay_gap_since is None:self.replay_gap_since=now
                if now-self.replay_gap_since>.25:self.clear_replay_proof()
                self.replay_last=None
                self.replay_progress=self.replay_progress_since=None
                return out
            if self.start_identity and self.ready and not self.active:
                self.start_seen=None;self.start_since=None
                now=self.clock()
                if self.missing_since is None:self.missing_since=now
                if now-self.missing_since<self.read_grace_seconds:return out
            if self.active and not self.emitted and self.read_grace_seconds:
                now=self.clock()
                if self.missing_since is None:self.missing_since=now
                # A gap invalidates consecutive KO observations even if the game identity survives.
                self.ko=None;self.count=0;self.ko_since=None
                if now-self.missing_since<self.read_grace_seconds:return out
            if self.active and not self.emitted:
                out.append(self.event("observation_aborted", reason="process_or_read_lost"))
            self.reset()
            return out

        # Transitional snapshots may contain blank names, invalid character IDs
        # or a transient mode. Treat them as read gaps, not immediate match aborts.
        if self.start_identity and self.active and not self.emitted and s.scene in BATTLE:
            if (s.comm!=BATTLE[s.scene] or not 0<=s.left_id<20 or not 0<=s.right_id<20
                or not 0<=s.left_win<=2 or not 0<=s.right_win<=2 or s.mode<0
                or (s.comm,s.left_id,s.right_id,s.left_name,s.right_name)!=self.identity):
                return self.feed(None)
        if self.missing_since is not None:
            if self.clock()-self.missing_since>=(2 if self.continuous_replay and self.emitted and self.completed_key else self.read_grace_seconds):
                if self.active and not self.emitted:out.append(self.event("observation_aborted",reason="process_or_read_lost"))
                self.reset()
            self.missing_since=None

        if s.scene in PRE and s.comm == PRE[s.scene]:
            if self.active and not self.emitted:
                out.append(self.event("observation_aborted", reason="left_battle_without_candidate"))
            self.reset()
            self.ready = True
            self.pre_role = s.comm
            return out

        if s.scene not in BATTLE or s.comm != BATTLE[s.scene]:
            if self.continuous_replay and self.active and self.emitted and s.scene!=2:
                return self.feed(None)
            if self.active and not self.emitted:
                out.append(self.event("observation_aborted", reason="not_network_battle"))
            self.reset()
            return out

        valid = (0 <= s.left_id < 20 and 0 <= s.right_id < 20
                 and 0 <= s.left_win <= 2 and 0 <= s.right_win <= 2
                 and s.mode >= 0)
        if not valid:
            if self.continuous_replay and self.active and self.emitted:
                return self.feed(None)
            if self.start_identity and self.ready and not self.active:
                self.start_seen=None;self.start_since=None
                return out
            if self.active and not self.emitted:
                out.append(self.event("observation_aborted", reason="invalid_snapshot"))
            self.reset()
            return out
        identity = (s.comm,s.left_id,s.right_id,s.left_name,s.right_name)
        proven_replay=False
        if self.continuous_replay and self.active and self.emitted:
            # Direct rematches can reuse all three allocation addresses.
            # Distinct allocation: retain the existing stable-zero proof.
            # Reused allocation: require an observed stable zero followed by
            # stable first-round progress, not a lone score reset/repeated KO.
            old,new=self.completed_key,s.battle_key
            valid_keys=len(old)==len(new)==3 and all(type(v) is int and v>0 for v in (*old,*new))
            changed=valid_keys and (old[0]!=new[0] or (old[1]!=new[1] and old[2]!=new[2]))
            names=(s.left_name,s.right_name)
            valid_names=all(isinstance(n,str) and n.strip() and n.isprintable() and len(n)<=64 for n in names)
            if not valid_keys or not valid_names or s.comm!=self.identity[0] or names!=self.identity[3:]:
                self.clear_replay_proof()
                return out
            now=self.clock();key=(identity,new)
            if self.replay_gap_since is not None and now-self.replay_gap_since>.25:self.clear_replay_proof()
            self.replay_gap_since=None
            score=(s.left_win,s.right_win)
            if score==(0,0) and s.mode!=5:
                if self.replay_seen!=key or self.replay_progress is not None:
                    self.clear_replay_proof()
                    self.replay_seen=key;self.replay_since=now
                if self.replay_last is not None:
                    elapsed=now-self.replay_last
                    # Scheduler stalls are not observations either.
                    if 0<=elapsed<=.25:self.replay_zero_duration+=elapsed
                    else:self.replay_zero_duration=0.;self.replay_zero=None
                self.replay_last=now
                if changed and self.replay_zero_duration>=max(.5,self.start_stable_seconds):
                    proven_replay=True
                elif self.replay_zero_duration>=2:
                    self.replay_zero=key
            elif self.replay_zero==key and score in ((1,0),(0,1)):
                self.replay_last=None
                if self.replay_progress!=score:
                    self.replay_progress=score;self.replay_progress_since=now
                if now-self.replay_progress_since>=.5:
                    proven_replay=True
            else:
                self.clear_replay_proof()
            if not proven_replay:return out
            self.reset();self.ready=True;self.pre_role=s.comm
            self.start_seen=identity;self.start_since=now-self.start_stable_seconds-.001
        if not self.active:
            if not (self.ready and self.pre_role == s.comm and
                    (proven_replay or ((s.left_win,s.right_win)==(0,0) and s.mode != 5))):
                return out
            if self.start_identity:
                names=(s.left_name,s.right_name) if s.comm==4 else (s.right_name,s.left_name)
                if (self.start_identity=="observed" and not all(isinstance(n,str) and n.strip() and n.isprintable() and len(n)<=64 for n in names)) or (self.start_identity!="observed" and names!=self.start_identity):
                    self.start_seen=None;self.start_since=None
                    return out
                now=self.clock()
                if self.start_seen!=identity:
                    self.start_seen=identity;self.start_since=now
                if now-self.start_since<self.start_stable_seconds:return out
            self.ready = False
            self.active = True
            self.game_id = str(uuid.uuid4())
            self.identity = identity
            own=(s.left_id,s.left_name) if s.comm==4 else (s.right_id,s.right_name)
            opp=(s.right_id,s.right_name) if s.comm==4 else (s.left_id,s.left_name)
            out.append(self.event("game_observed", role="host" if s.comm==4 else "client",
                self_profile=own[1],opponent_profile=opp[1],self_character_id=own[0],opponent_character_id=opp[0]))
        elif self.identity != identity:
            if not self.emitted:
                out.append(self.event("observation_aborted",reason="player_or_character_changed"))
            self.reset()
            return out

        if self.emitted:
            return out
        # A KO with one side at exactly 2 rounds is a candidate only.
        final = s.mode == 5 and ((s.left_win == 2) != (s.right_win == 2))
        key = (s.left_win,s.right_win) if final else None
        if key is None:
            self.ko, self.count = None,0;self.ko_since=None
            return out
        if self.ko == key:
            self.count += 1
        else:
            self.ko, self.count = key,1;self.ko_since=self.clock()
        if self.count >= self.stable_samples and self.clock()-self.ko_since>=self.ko_stable_seconds:
            self.emitted = True
            self.completed_key=s.battle_key
            # Source normalizes host/client to self/opponent (p1/p2), not physical sides.
            if s.comm == 4:
                own = (s.left_id,s.left_name,s.left_win)
                opp = (s.right_id,s.right_name,s.right_win)
            else:
                own = (s.right_id,s.right_name,s.right_win)
                opp = (s.left_id,s.left_name,s.left_win)
            kind = "result_candidate"
            extra = {}
            if self.dedup_window_seconds:
                now = self.clock()
                signature = (own, opp)
                previous = self.last_ko_notice
                if previous is not None:
                    prev_signature, prev_time, prev_game_id = previous
                    elapsed = now - prev_time
                    if signature == prev_signature and 0 <= elapsed <= self.dedup_window_seconds:
                        kind = "duplicate_ko_suspected"
                        extra = dict(previous_game_id=prev_game_id,
                                     dedup_elapsed_ms=round(elapsed * 1000),
                                     dedup_window_ms=round(self.dedup_window_seconds * 1000),
                                     reason="same_ko_within_window")
                # A duplicate notice also refreshes the baseline; raw samples do not.
                self.last_ko_notice = (signature, now, self.game_id)
            out.append(self.event(kind,
                role="host" if s.comm==4 else "client",
                self_character_id=own[0],self_character=CHARS[own[0]],self_profile=own[1],self_rounds=own[2],
                opponent_character_id=opp[0],opponent_character=CHARS[opp[0]],opponent_profile=opp[1],opponent_rounds=opp[2],
                result="win" if own[2]==2 else "loss",
                ranked=False, verified=False, stable_samples=self.count, **extra))
        return out
