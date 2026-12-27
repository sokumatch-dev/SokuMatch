"""Discord desktop login. The OAuth verifier and provider tokens stay on the VPS."""
import http.client,http.server,json,os,re,secrets,socket,ssl,time,urllib.parse,webbrowser
from pathlib import Path
from . import signup as s
from . import display_version
from .internet_room import parse_invite,load_invite,SCHEMA
from .lan_room import bounded,dump
from .settings import atomic_write
from .recovery_vault import crypt

PORT=38471
REDIRECT=f"http://127.0.0.1:{PORT}/callback"
class AccountError(ValueError):pass
# These are verified compatible account API versions, not matchmaking versions.
ACCOUNT_SERVERS=frozenset(("S07","S08","S09","S10","S11","S12"))
ACCOUNT_START_PROTOCOL="S07"

def account_valid(reply):
    server=reply.get("server")
    if not isinstance(server,str) or server not in ACCOUNT_SERVERS:
        shown=server if isinstance(server,str) and re.fullmatch(r"S[0-9]{2,4}(?:\.[0-9]{1,3})?",server) else "不明"
        raise AccountError(f"実行中：SokuMatch v{display_version()} / 接続先：{shown}\n認証APIの互換性を確認できません。最新版のクライアントと管理者のお知らせを確認してください。サーバーを旧版に戻す必要はありません。")
    if type(reply.get("valid")) is not bool:
        raise AccountError("認証応答が不正です。管理者に確認してください。")
    return reply["valid"]
def device():
    return s.account_path().with_suffix(".live-discord")
def api(pem,action,body):
    ctx=ssl.create_default_context(cadata=pem)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    conn=http.client.HTTPSConnection(s.HOST,s.PORT,context=ctx,timeout=22)
    try:
        conn.request("POST","/v1/account/"+action,json.dumps(body).encode(),{"Content-Type":"application/json"})
        res=conn.getresponse()
        raw=res.read(8193)
        if res.status==429:raise AccountError("認証回数が上限に達しました。少し待って再試行してください。")
        if res.status!=200 or len(raw)>8192:raise AccountError("認証サーバーに接続できません。通信とサーバー稼働状況を確認してください。")
        obj=json.loads(raw)
        if obj.get("error"):
            raise AccountError({"rate_limit":"Discordから認証制限が通知されました。時間をおいて再認証してください。","maintenance":"メンテナンス中です。","missing":"このDiscordアカウントは登録されていません。","busy":"対戦・検索を終了してから再試行してください。","taken":"使用中の名前です。別の名前を選んでください。","legacy":"すでに登録されています。再認証してください。","closed":"現在は新規登録を停止しています。","age":"Discordアカウントが登録条件を満たしていません。","name":"表示名は日本語または英数字で31バイト以内にしてください。","blocked":"このアカウントは利用できません。"}.get(obj["error"],"Discord認証に失敗しました。承認期限と設定を確認してください。"))
        return obj
    finally:conn.close()

def authorization(start,pump,on_url=None):
    state=start["state"]
    if not re.fullmatch("[0-9]{17,20}",start["client_id"]) or not all(re.fullmatch("[A-Za-z0-9_-]{43}",start[k]) for k in ("state","challenge","flow")):raise AccountError("認証設定が不正です。")
    params=dict(client_id=start["client_id"],response_type="code",redirect_uri=REDIRECT,scope="identify",state=state,code_challenge=start["challenge"],code_challenge_method="S256",prompt="consent")
    url="https://discord.com/oauth2/authorize?"+urllib.parse.urlencode(params)
    class Callback(http.server.BaseHTTPRequestHandler):
        timeout=2
        def version_string(self):return "SokuMatch"
        def log_message(self,*args):pass
        def do_GET(self):
            u=urllib.parse.urlsplit(self.path)
            q=urllib.parse.parse_qs(u.query,max_num_fields=12)
            if (self.headers.get("Host")!=f"127.0.0.1:{PORT}" or u.path!="/callback" or u.netloc or q.get("state")!=[state]
                or len(q.get("code",[]))>1 or ("iss" in q and q["iss"] not in (["https://discord.com"],["https://discord.com/"]))):
                self.send_error(400);return
            self.server.code=q.get("code",[""])[0]
            self.send_response(200)
            self.send_header("Content-Type","text/plain; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.end_headers()
            self.wfile.write("SokuMatch に戻って認証結果を確認してください。このタブは閉じてください。".encode())
    class Local(http.server.HTTPServer):
        allow_reuse_address=os.name!="nt"
        def server_bind(self):
            if os.name=="nt":self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            super().server_bind()
        def handle_error(self,*args):pass
    try:listener=Local(("127.0.0.1",PORT),Callback)
    except OSError:raise AccountError("認証用ポート38471を使用できません。別のSokuMatchを閉じてください。")
    with listener:
        listener.timeout=.15;listener.code=None
        if on_url:on_url(url)
        if not webbrowser.open(url):raise AccountError("既定のブラウザを起動できません。")
        end=time.monotonic()+175
        while listener.code is None and time.monotonic()<end:
            if not pump():return None
            listener.handle_request()
        if not listener.code:raise AccountError("認証がキャンセルされたか、時間切れです。")
        return listener.code

def credentials(d):
    return {k:d[k] for k in ("username","secret")}
def current(path):
    d=parse_invite(s.decode(bounded(path)))
    if (d["fingerprint"],d["server_ip"],d["server_port"],d["relay_port"])!=(s.PIN,s.HOST,s.PORT,s.RELAY):raise AccountError("登録元が異なります。")
    return d
def remember(ref):
    path=device()
    direct=True
    if ref.exists():
        try:
            old=json.loads(bounded(ref))
            direct=old["path"]==str(path.resolve()) and old["allow_direct"] is True and old["sha256"]==s.hashlib.sha256(bounded(path)).hexdigest()
        except (KeyError,ValueError,OSError,TypeError):pass
    dump(ref,dict(schema=SCHEMA,path=str(path.resolve()),sha256=s.hashlib.sha256(bounded(path)).hexdigest(),allow_direct=direct))
    return load_invite(ref)

def prompt(root,title,text,*,entry=False,cancel=True,initial="",ok="OK"):
    """A visible, short-lived dialog even if the launcher root is withdrawn."""
    import tkinter as tk
    from tkinter import ttk
    w=tk.Toplevel(root)
    w.withdraw()
    w.title("SokuMatch  |  "+title)
    w.resizable(False,False)
    body=ttk.Frame(w,padding=22)
    body.pack(fill="both",expand=True)
    ttk.Label(body,text=text,wraplength=440,justify="left").pack(anchor="w")
    answer=[]
    field=None
    if entry:
        field=ttk.Entry(body,width=38)
        field.insert(0,initial)
        field.select_range(0,"end")
        field.pack(fill="x",pady=(14,0))
    actions=ttk.Frame(body)
    actions.pack(fill="x",pady=(20,0))
    def accept():
        if field is not None and not field.get().strip():return
        answer.append(field.get().strip() if field is not None else True)
        w.destroy()
    submit=ttk.Button(actions,text=ok,command=accept)
    submit.pack(side="right")
    if cancel:ttk.Button(actions,text="キャンセル",command=w.destroy).pack(side="right",padx=8)
    w.bind("<Escape>",lambda event:w.destroy())
    if field is not None:w.bind("<Return>",lambda event:accept())
    w.update_idletasks()
    w.geometry("+%d+%d"%(max(0,(w.winfo_screenwidth()-w.winfo_reqwidth())//2),max(0,(w.winfo_screenheight()-w.winfo_reqheight())//2)))
    w.attributes("-topmost",True)
    w.deiconify()
    w.update()
    if not w.winfo_exists():return None
    if not w.winfo_viewable():w.wait_visibility()
    w.lift()
    w.grab_set()
    target=field if field is not None else submit
    target.focus_force()
    def raise_once():
        if w.winfo_exists():
            w.lift()
            if not w.focus_get():target.focus_force()
    w.after(150,raise_once)
    root.wait_window(w)
    return answer[0] if answer else None

def connect(ref,root,force=False):
    import tkinter as tk
    path=device()
    if path.exists() and not force:
        try:d=current(path)
        except (OSError,ValueError):d=None
        if d:
            checked=api(d["certificate"],"check",credentials(d))
            if account_valid(checked):return remember(ref)
    pem=s.certificate()
    if not prompt(root,"Discord ログイン","既定のブラウザでDiscordを承認してください。\n承認後はこのPCに戻ります。同じアカウントの旧端末はログアウトします。",ok="Discordを開く"):return
    start=api(pem,"start",{"version":ACCOUNT_START_PROTOCOL})
    win=tk.Toplevel(root);win.title("SokuMatch")
    tk.Label(win,text="ブラウザでDiscordの認証を完了してください。",padx=24,pady=15).pack()
    tk.Button(win,text="キャンセル",command=win.destroy).pack(pady=10)
    win.update_idletasks()
    win.lift()
    win.focus_force()
    def pump():
        root.update()
        return win.winfo_exists()
    def retry_button(url):
        tk.Button(win,text="Discordの承認画面をもう一度開く",command=lambda:webbrowser.open(url)).pack(pady=8)
        win.update()
    try:code=authorization(start,pump,retry_button)
    finally:
        if win.winfo_exists():win.destroy()
    if not code:return
    reply=api(pem,"finish",dict(code=code,state=start["state"],flow=start["flow"],edit="yes" if force else "no"))
    if "proof" in reply:
        user=reply["discord"]
        name=prompt(root,"プレイヤー登録",f"Discord　{user}\n\nランキング用の公開名を選んでください。\nゲーム内ではどのプロファイルも使えます。",entry=True,initial=reply.get("suggestion",""),ok="次へ")
        if not name:return
        if not prompt(root,"登録確認",f"公開名　{name}\nDiscord　{user}\n\nこの組み合わせで登録しますか？",ok="登録"):return
        reply=api(pem,"claim",dict(proof=reply["proof"],name=name))
    d=dict(schema=SCHEMA,server_ip=s.HOST,server_port=s.PORT,relay_port=s.RELAY,certificate=pem,fingerprint=s.PIN,name=reply["name"],**credentials(reply))
    raw=json.dumps(d,ensure_ascii=False).encode()
    parse_invite(raw)
    atomic_write(path,s.PREFIX+crypt(raw,True))
    prompt(root,"Discord 認証完了",f"プレイヤー　{d['name']}\nゲーム内プロファイルは自由に変更できます。",cancel=False)
    return remember(ref)


def delete_account(ref,root):
    import tkinter as tk
    if not prompt(root,"アカウント削除","認証情報・登録名・ランキング情報を削除します。元に戻せません。相手の戦績は退会済み表示で残ります。Discordで対象アカウントを確認します。",ok="Discordで確認"):return False
    pem=s.certificate()
    start=api(pem,"start",{"version":"S12"})
    w=tk.Toplevel(root);w.title("Discord アカウント確認")
    tk.Label(w,text="ブラウザで認証してください。",padx=24,pady=20).pack()
    tk.Button(w,text="キャンセル",command=w.destroy).pack()
    def pump():
        root.update();return w.winfo_exists()
    try:code=authorization(start,pump)
    finally:
        if w.winfo_exists():w.destroy()
    if not code:return False
    reply=api(pem,"finish",dict(code=code,state=start["state"],flow=start["flow"],delete="yes"))
    if not prompt(root,"最終確認",f"Discord：{reply['discord']}\n登録名：{reply['name']}\nこのアカウントと戦績の本人表示を永久に削除しますか？",ok="削除する"):return False
    ans=api(pem,"delete",{"proof":reply["delete_proof"]})
    if ans.get("deleted") is not True:raise AccountError("削除を確認できませんでした。")
    # Do not remove another account's device file on a shared computer.
    try:
        if device().exists() and current(device())["name"]==reply["name"]:
            device().unlink()
            ref.unlink(missing_ok=True)
    except (OSError,ValueError):pass
    prompt(root,"削除完了","アカウントを削除しました。ローカル診断ログはuserdataから別途削除できます。",cancel=False)
    return True
