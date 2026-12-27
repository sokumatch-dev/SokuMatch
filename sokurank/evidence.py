"""Bind observed games to an explicitly dispatched LAN test ticket.
All outputs remain unverified and ineligible for real rank changes.
"""
import uuid
from .connection import Ticket

ABORT_DETAILS={"process_or_read_lost","left_battle_without_candidate","not_network_battle","invalid_snapshot","player_or_character_changed","identity_mismatch","invalid_result","duplicate_ko_suspected","unexpected_game","unknown"}

class MatchEvidence:
    def __init__(self,ticket, require_start_identity=False,variable_profiles=False):
        self.variable_profiles=variable_profiles
        self.names=(ticket.self_profile,ticket.opponent_profile)
        self.t=ticket
        self.game=None
        self.state="awaiting_dispatch"
        self.result=None
        self.start=None
        self.detail="unknown"
        self.require_start_identity=require_start_identity
    def dispatch(self,ack):
        if self.state!="awaiting_dispatch":return
        self.state="awaiting_game" if ack=="dispatched" else "aborted"
    def abort(self):
        if self.state not in ("complete_candidate","aborted","review"):self.state="aborted"
    def feed(self,event):
        if self.state not in ("awaiting_game","observing"):return None
        kind=event.get("event")
        role="host" if self.t.role=="host" else "client"
        gid=event.get("game_id")
        if kind=="game_observed":
            if self.state!="awaiting_game" or event.get("role")!=role or not isinstance(gid,str):
                self.state="review";self.detail="identity_mismatch";return None
            a,b=event.get("self_character_id"),event.get("opponent_character_id")
            names=(event.get("self_profile"),event.get("opponent_profile"))
            if self.variable_profiles:
                if not all(isinstance(n,str) and n.strip() and n.isprintable() and len(n)<=64 for n in names):
                    self.state="review";self.detail="identity_mismatch";return None
                self.names=names
            valid=names==self.names and all(type(x) is int and 0<=x<20 for x in (a,b))
            if self.require_start_identity and not valid:self.state="review";self.detail="identity_mismatch";return None
            if valid:self.start=dict(match_id=self.t.match_id,request_id=self.t.request_id,game_id=gid,role=self.t.role,own_profile=self.names[0],opponent_profile=self.names[1],own_character=a,opponent_character=b)
            self.game=gid;self.state="observing";return None
        if kind=="observation_aborted":
            self.detail=event.get("reason") if event.get("reason") in ABORT_DETAILS else "unknown";self.abort();return None
        if kind not in ("result_candidate","duplicate_ko_suspected"):return None
        if self.state!="observing" or gid!=self.game or event.get("role")!=role:
            self.state="review";self.detail="identity_mismatch";return None
        if event.get("self_profile")!=self.names[0] or event.get("opponent_profile")!=self.names[1]:
            self.state="review";self.detail="identity_mismatch";return None
        own,opp=event.get("self_rounds"),event.get("opponent_rounds")
        a,b=event.get("self_character_id"),event.get("opponent_character_id")
        if type(own) is not int or type(opp) is not int or (own,opp) not in ((2,0),(2,1),(0,2),(1,2)) or any(type(x) is not int or not 0<=x<20 for x in (a,b)):
            self.state="review";self.detail="identity_mismatch";return None
        if self.start and (a,b)!=(self.start["own_character"],self.start["opponent_character"]):
            self.state="review";self.detail="identity_mismatch";return None
        if kind=="duplicate_ko_suspected":
            self.state="review";self.detail="duplicate_ko_suspected";return None
        self.state="complete_candidate"
        self.result={"match_id":self.t.match_id,"request_id":self.t.request_id,"game_id":gid,"role":self.t.role,
            "own_profile":self.names[0],"opponent_profile":self.names[1],"own_rounds":own,"opponent_rounds":opp,
            "own_character":a,"opponent_character":b,"verified":False,"ranked":False,"source":"lan_test_observer"}
        return dict(self.result)

def compare_candidates(host,guest):
    """Concordance only: does not authenticate players or prove fairness."""
    required={"match_id","request_id","game_id","role","own_profile","opponent_profile","own_rounds","opponent_rounds","own_character","opponent_character","verified","ranked","source"}
    if not isinstance(host,dict) or not isinstance(guest,dict) or not required<=host.keys() or not required<=guest.keys():return "review"
    if any(r["source"]!="lan_test_observer" or r["verified"] is not False or r["ranked"] is not False for r in (host,guest)):return "review"
    if host["role"]!="host" or guest["role"]!="guest" or host["match_id"]!=guest["match_id"] or host["request_id"]==guest["request_id"]:return "review"
    for row in (host,guest):
        if (row["own_rounds"],row["opponent_rounds"]) not in ((2,0),(2,1),(0,2),(1,2)) or any(type(row[k]) is not int or not 0<=row[k]<20 for k in ("own_character","opponent_character")):return "review"
    for a,b in (("own_profile","opponent_profile"),("own_rounds","opponent_rounds"),("own_character","opponent_character")):
        if host[a]!=guest[b] or host[b]!=guest[a]:return "review"
    return "matching_candidates_unverified"


class TitleReturn:
    """Independent, ticket-scoped observation of the title scene after a result/abort.
    Never authorizes native menu dispatch or substitutes for matching candidates.
    """
    def __init__(self):
        self.since=None
    def feed(self,sample,evidence,now):
        if (sample is None or sample.scene!=2 or evidence is None
            or evidence.state not in ("complete_candidate","aborted","review")):
            self.since=None
            return False
        if self.since is None:self.since=now
        if now-self.since<1:return False
        return True

def return_record(evidence,now):
    return dict(match_id=evidence.t.match_id,request_id=evidence.t.request_id,
                game_id=evidence.game,state=evidence.state,observed_at=now)
