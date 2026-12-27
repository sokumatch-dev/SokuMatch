"""Confidential OAuth2 authorization-code flow; secrets never enter launcher."""
import hashlib,json,re,secrets,time,urllib.parse,urllib.request,ssl
from .matchmaking import MatchError
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def valid_id(s):return isinstance(s,str) and re.fullmatch(r"[0-9]{17,20}",s) is not None
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def request_json(req):
    opener=urllib.request.build_opener(NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(req,timeout=8) as r:
        raw=r.read(65537)
    if len(raw)>65536:raise MatchError("provider response too large")
    return json.loads(raw)
class DiscordOAuth:
    def __init__(self,client_id,secret,redirect_uri,*,clock=time.monotonic,exchange=None):
        u=urllib.parse.urlsplit(redirect_uri)
        if not valid_id(client_id) or not secret or u.scheme!="https" or not u.hostname or u.username or u.password or u.path!="/v1/discord/callback" or u.query or u.fragment:
            raise ValueError("invalid Discord OAuth settings")
        self.client_id=client_id;self.secret=secret;self.redirect_uri=redirect_uri
        self.clock=clock;self.exchange=exchange or self.exchange_identity;self.flows={};self.polls={}
    def clean(self):
        for k,v in list(self.flows.items()):
            if self.clock()>=v["expires"]:
                self.flows.pop(k);self.polls.pop(v["poll"],None)
    def start(self,ip):
        self.clean()
        if len(self.flows)>=128 or sum(f["ip"]==ip for f in self.flows.values())>=5:raise MatchError("OAuth busy")
        state=secrets.token_urlsafe(32);poll=secrets.token_urlsafe(32)
        k=digest(state);p=digest(poll)
        self.flows[k]={"poll":p,"expires":self.clock()+180,"ip":ip,"status":"pending"}
        self.polls[p]=k
        params=dict(client_id=self.client_id,response_type="code",redirect_uri=self.redirect_uri,scope="identify",state=state,prompt="consent")
        return {"url":"https://discord.com/oauth2/authorize?"+urllib.parse.urlencode(params),"poll":poll,"expires_in":180}
    def callback(self,state,code):
        self.clean()
        if not isinstance(state,str) or len(state)>128:raise MatchError("invalid OAuth state")
        flow=self.flows.get(digest(state))
        if not flow or flow["status"]!="pending":raise MatchError("invalid OAuth state")
        flow["status"]="failed"  # consumed before provider exchange
        if not isinstance(code,str) or not 1<=len(code)<=2048:return False
        try:
            identity=self.exchange(code)
            if not valid_id(identity):return False
        except Exception:return False
        flow["identity"]=identity;flow["status"]="verified";return True
    def poll(self,poll,issue):
        self.clean()
        if not isinstance(poll,str) or not 20<=len(poll)<=128:raise MatchError("invalid OAuth poll")
        k=self.polls.get(digest(poll));flow=self.flows.get(k)
        if not flow:raise MatchError("expired OAuth flow")
        if flow["status"]=="pending":return {"status":"pending"}
        self.flows.pop(k);self.polls.pop(flow["poll"])
        if flow["status"]!="verified":return {"status":"failed"}
        try:return {"status":"complete","session":issue(flow["identity"])}
        except MatchError:return {"status":"failed"}
    def exchange_identity(self,code):
        data=urllib.parse.urlencode(dict(client_id=self.client_id,client_secret=self.secret,grant_type="authorization_code",code=code,redirect_uri=self.redirect_uri)).encode()
        token=request_json(urllib.request.Request("https://discord.com/api/v10/oauth2/token",data,{"Content-Type":"application/x-www-form-urlencoded"}))
        if token.get("token_type","").lower()!="bearer" or not isinstance(token.get("access_token"),str):raise MatchError("invalid provider token")
        user=request_json(urllib.request.Request("https://discord.com/api/v10/users/@me",headers={"Authorization":"Bearer "+token["access_token"]}))
        return user.get("id")
