"""Live, ticket-scoped immutable result retry and authenticated receipt reconciliation."""
import hashlib,json
from .matchmaking import MatchError

class ResultDelivery:
    def __init__(self):
        self.scope=None
        self.raw=None
        self.acknowledged=False

    def capture(self,mid,ticket,index,result):
        scope=(mid,ticket.request_id,index)
        if (result.get("match_id"),result.get("request_id"),result.get("role"))!=(mid,ticket.request_id,ticket.role):
            raise MatchError("result ticket mismatch")
        if type(index) is not int or index<0 or not isinstance(result.get("game_id"),str) or not result["game_id"]:
            raise MatchError("invalid result scope")
        raw=json.dumps(result,sort_keys=True,ensure_ascii=False)
        if self.scope==scope and self.raw!=raw:
            raise MatchError("immutable local result changed")
        if self.scope!=scope:
            self.scope=scope;self.raw=raw;self.acknowledged=False

    def current(self,mid,ticket,index):
        return ticket is not None and self.scope==(mid,ticket.request_id,index) and self.raw is not None

    def submit(self,lobby,token,mid,ticket,index,details):
        if not self.current(mid,ticket,index) or details.get("state")!="playing" or details.get("series_index",0)!=index:
            raise MatchError("stale result scope")
        receipt=details.get("own_candidate_sha256")
        if receipt is not None:
            if receipt!=hashlib.sha256(self.raw.encode("utf8")).hexdigest():
                raise MatchError("server candidate differs")
        else:
            # The outer bridge reconnects with bounded backoff, re-reading server
            # state before calling this again. Exactly the original JSON is sent.
            lobby.candidate(token,mid,json.loads(self.raw))
        self.acknowledged=True

    @property
    def game_id(self):
        return json.loads(self.raw)["game_id"] if self.raw else None

def rank_fields(data):
    if not isinstance(data,dict):return {}
    vals=[data.get(k) for k in ("rating","wins","losses")]
    if not all(type(v) is int and 0<=v<=100000000 for v in vals):return {}
    rating,w,l=vals
    return dict(rank_rating=rating,rank_wins=w,rank_losses=l,rank_rate=f"{100*w/(w+l):.1f}%" if w+l else "-")

def settled_fields(data):
    if not isinstance(data,dict) or data.get("result") not in ("win","loss"):return {}
    keys=("index","own_rounds","opponent_rounds","rating_before","rating_after","rating_delta")
    if not all(type(data.get(k)) is int and -100000000<=data[k]<=100000000 for k in keys):return {}
    if data["index"]<0 or (data["own_rounds"],data["opponent_rounds"]) not in ((2,0),(2,1),(0,2),(1,2)):return {}
    if (data["own_rounds"]==2)!=(data["result"]=="win") or data["rating_after"]!=data["rating_before"]+data["rating_delta"]:return {}
    return {"settled_game":data["index"]+1,"settled_result":data["result"],"settled_own":data["own_rounds"],"settled_peer":data["opponent_rounds"],"settled_delta":data["rating_delta"],"settled_rating":data["rating_after"]}
