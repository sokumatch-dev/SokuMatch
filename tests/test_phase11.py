import json,tempfile,unittest,urllib.parse
from pathlib import Path
from sokurank.discord_oauth import DiscordOAuth
from sokurank.internet_lobby import InternetLobby
from sokurank.matchmaking import MatchError
from sokurank.ranking_export import snapshot,publish
ID="123456789012345678"
class Phase11Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)/"db"
        self.l=InternetLobby.initialize(self.root);self.addCleanup(self.l.close)
        self.l.create_account("alpha","Alpha","validpassword1")
        self.clock=[1]
        self.oauth=DiscordOAuth(ID,"test-secret","https://example.com/v1/discord/callback",clock=lambda:self.clock[0],exchange=lambda code:ID)
    def start(self):
        f=self.oauth.start("127.0.0.1")
        state=urllib.parse.parse_qs(urllib.parse.urlsplit(f["url"]).query)["state"][0]
        return f,state
    def test_oauth_one_time_and_linked(self):
        self.l.link_discord("alpha",ID)
        f,state=self.start()
        self.assertNotIn(f["poll"],f["url"])
        self.assertEqual(self.oauth.poll(f["poll"],self.l.login_discord),{"status":"pending"})
        with self.assertRaises(MatchError):self.oauth.callback("wrong","code")
        self.assertTrue(self.oauth.callback(state,"code"))
        with self.assertRaises(MatchError):self.oauth.callback(state,"code")
        r=self.oauth.poll(f["poll"],self.l.login_discord)
        self.assertEqual(r["status"],"complete");self.assertEqual(self.l.auth(r["session"]["token"])["name"],"Alpha")
        with self.assertRaises(MatchError):self.oauth.poll(f["poll"],self.l.login_discord)
    def test_unlinked_and_expired(self):
        f,state=self.start();self.assertTrue(self.oauth.callback(state,"code"))
        self.assertEqual(self.oauth.poll(f["poll"],self.l.login_discord),{"status":"failed"})
        f,state=self.start();self.clock[0]+=181
        with self.assertRaises(MatchError):self.oauth.callback(state,"code")
    def test_cancel_and_link_unique(self):
        self.l.link_discord("alpha",ID)
        with self.assertRaises(MatchError):self.l.link_discord("alpha","123456789012345679")
        f,state=self.start();self.assertFalse(self.oauth.callback(state,None))
        self.assertEqual(self.oauth.poll(f["poll"],self.l.login_discord),{"status":"failed"})
    def test_snapshot_projection_and_rest(self):
        data=snapshot(self.l)
        self.assertEqual(data["players"],[{"name":"Alpha","rating":1500,"wins":0,"losses":0}])
        self.assertNotIn("token",json.dumps(data));self.assertNotIn("password",json.dumps(data))
        requests=[]
        publish(data,"https://example.supabase.co","sb_secret_TEST",send=requests.append)
        req=requests[0];self.assertEqual(req.get_method(),"POST");self.assertEqual(json.loads(req.data),data)
        self.assertEqual(req.get_header("Apikey"),"sb_secret_TEST")
        self.assertEqual(req.get_header("Prefer"),"resolution=merge-duplicates,return=minimal")
        with self.assertRaises(ValueError):publish(data,"https://example.supabase.co","sb_publishable_TEST",send=requests.append)
        with self.assertRaises(ValueError):publish(data,"https://example.org","sb_secret_TEST",send=requests.append)
        self.assertEqual(len(requests),1)
if __name__=="__main__":unittest.main()
