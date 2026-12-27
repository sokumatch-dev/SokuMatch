"""Windows local administration. Game and launcher are not required."""
from pathlib import Path
from datetime import datetime
import ipaddress,json,os,shutil,socket,sys,threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,simpledialog
from .internet_room import create_room,load_room,parse_invite,endpoint
from .server_admin import Manager,issue_invite,backup_room,startup_enabled
from .lan_room import bounded,dump

def main():
    root=tk.Tk();root.title("SokuRank Server 0.27.0 — 非公開試験");root.geometry("950x740");root.minsize(750,600)
    base=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else Path(__file__).resolve().parents[1]
    userdata=base/"server-userdata";prefs=userdata/"manager.json"
    manager=Manager();folder=None;busy=False;closing=False
    status=tk.StringVar(value="停止中");room_text=tk.StringVar(value="ルーム未選択");fp=tk.StringVar();network=tk.StringVar(value="TCP/UDP未起動")
    bind=tk.StringVar(value="127.0.0.1");auto=tk.BooleanVar(value=False)
    frame=ttk.Frame(root,padding=16);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="SokuRank Server",font=("Segoe UI",20,"bold")).pack(anchor="w")
    ttk.Label(frame,text="招待制・試験レート専用",foreground="#31664d").pack(anchor="w")
    top=ttk.Frame(frame);top.pack(fill="x",pady=10)
    ttk.Label(top,textvariable=status,font=("Segoe UI",13,"bold")).pack(side="left")
    ttk.Label(top,textvariable=network).pack(side="right")
    controls=ttk.LabelFrame(frame,text="ルームと通信",padding=10);controls.pack(fill="x")
    ttk.Label(controls,textvariable=room_text,wraplength=860).grid(row=0,column=0,columnspan=5,sticky="w")
    ttk.Label(controls,text="待受IPv4").grid(row=1,column=0,sticky="w",pady=5)
    try:addresses=sorted({x[4][0] for x in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET)})
    except OSError:addresses=[]
    bind_entry=ttk.Combobox(controls,textvariable=bind,values=["127.0.0.1"]+[a for a in addresses if a!="127.0.0.1"],width=21)
    bind_entry.grid(row=1,column=1,sticky="w",padx=5)
    ttk.Label(controls,text="証明書SHA-256（招待相手と別経路で照合）").grid(row=2,column=0,columnspan=5,sticky="w")
    ttk.Entry(controls,textvariable=fp,state="readonly").grid(row=3,column=0,columnspan=5,sticky="ew",pady=4)
    controls.columnconfigure(4,weight=1)
    buttons=[]
    def button(parent,text,command,row,col):
        b=ttk.Button(parent,text=text,command=command);b.grid(row=row,column=col,sticky="w",padx=3,pady=3);buttons.append(b);return b
    def select(p):
        nonlocal folder
        if busy or manager.running():return
        d=load_room(p);folder=Path(p).resolve();room_text.set(f"{folder}  |  接続先 {d['server_ip']}:{d['server_port']} / UDP {d['relay_port']}")
        fp.set(d["fingerprint"]);refresh_invites()
    def new():
        p=filedialog.askdirectory(title="新規ルームの保存先（親フォルダー）",initialdir=str(userdata) if userdata.exists() else str(base))
        if not p:return
        host=simpledialog.askstring("接続先IPv4","相手が接続するIPv4（VPN推奨。公開IPの場合は別途ルーター設定）",initialvalue="127.0.0.1")
        if not host:return
        a=simpledialog.askstring("プレイヤー1","天則の正確なプロフィール名")
        if not a:return
        b=simpledialog.askstring("プレイヤー2","相手の正確なプロフィール名")
        if not b:return
        try:select(create_room(Path(p)/("room-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")),host,[a,b]))
        except Exception as ex:messagebox.showerror("作成失敗",f"IP・プロフィール名・保存先を確認してください ({type(ex).__name__})")
    def existing():
        p=filedialog.askdirectory(title="既存ルーム（room.json のあるフォルダー）")
        if p:
            try:select(p)
            except Exception as ex:messagebox.showerror("読込失敗",f"ルーム・証明書の期限を確認してください ({type(ex).__name__})")
    def start(*,automatic=False):
        if not folder or busy or manager.running():return
        try:
            ip=endpoint(bind.get(),bind=True)
            if ip=="0.0.0.0":raise ValueError("具体的なLAN/VPN IPv4を指定")
            d=load_room(folder);remote=not ipaddress.IPv4Address(ip).is_loopback
            if ipaddress.IPv4Address(d["server_ip"]).is_loopback!=ipaddress.IPv4Address(ip).is_loopback:raise ValueError("接続先と待受のループバック設定が不一致")
            if remote and not automatic and not messagebox.askyesno("外部接続を許可","指定インターフェースでTCP・UDP待受を開始します。招待者に限定したVPN/ファイアウォール設定を推奨します。ポート開放は自動で行いません。続行しますか？"):return
            manager.start(folder,ip,allow_remote=remote)
            try:dump(prefs,{"room":str(folder),"bind":ip,"remote":remote})
            except OSError:messagebox.showwarning("設定","起動は成功しましたが自動起動用設定を保存できませんでした。")
            status.set(f"稼働中 • 起動時の未確定試合 {manager.server.recovered} 件を破棄")
            network.set(f"ローカル待受 TCP {d['server_port']} / UDP {d['relay_port']}（外部到達性は未確認）")
        except Exception as ex:messagebox.showerror("待受失敗",f"IPv4、ポート競合、二重起動、証明書を確認してください。\n{ex}")
    def stop(*,exit_after=False):
        nonlocal busy
        if busy:return
        if manager.running() and not messagebox.askyesno("サーバー停止","接続・未確定試合は中断されます。確定済み試験レートは保持されます。続行しますか？"):return
        busy=True;status.set("停止処理中…")
        errors=[]
        def work():
            try:manager.stop()
            except Exception as ex:errors.append(type(ex).__name__)
        t=threading.Thread(target=work,daemon=True);t.start()
        def check():
            nonlocal busy
            if t.is_alive():root.after(100,check);return
            busy=False
            if errors:messagebox.showerror("停止失敗","停止を確認できません。再試行してください。");return
            status.set("停止中");network.set("TCP/UDP未起動")
            if exit_after:root.destroy()
        root.after(100,check)
    create_btn=button(controls,"新規ルーム",new,1,2);open_btn=button(controls,"既存ルーム",existing,1,3)
    start_btn=button(controls,"起動",start,4,0);stop_btn=button(controls,"停止",stop,4,1)
    def autostart_toggle():
        try:
            if auto.get():
                if not manager.running() or not prefs.exists():raise ValueError("先にルームを起動してください")
                if not messagebox.askyesno("自動起動","Windowsログイン時にこの非公開サーバーを自動起動しますか？"):auto.set(False);return
            auto.set(startup_enabled(sys.executable,auto.get()))
        except Exception as ex:messagebox.showerror("自動起動",str(ex));auto.set(False)
    auto_btn=ttk.Checkbutton(controls,text="Windowsログイン時に自動起動",variable=auto,command=autostart_toggle);auto_btn.grid(row=4,column=2,columnspan=3,sticky="w")
    tabs=ttk.Notebook(frame);tabs.pack(fill="both",expand=True,pady=10)
    def table(tab,cols,labels,widths):
        t=ttk.Treeview(tab,columns=cols,show="headings",height=10)
        for c,l,w in zip(cols,labels,widths):t.heading(c,text=l);t.column(c,width=w,anchor="w")
        scroll=ttk.Scrollbar(tab,orient="vertical",command=t.yview);t.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y");t.pack(fill="both",expand=True);return t
    ptab=ttk.Frame(tabs,padding=8);mtab=ttk.Frame(tabs,padding=8);itab=ttk.Frame(tabs,padding=8)
    tabs.add(ptab,text="プレイヤー・レート");tabs.add(mtab,text="対戦状況・履歴");tabs.add(itab,text="招待管理")
    players=table(ptab,("name","rating","wins","losses","presence","state"),("プロフィール","試験レート","勝","敗","最近の通信","状態"),(160,90,60,60,125,150))
    matches=table(mtab,("date","mode","host","guest","state","route","winner","delta"),("日時","種別","ホスト","ゲスト","状態","経路","勝者","変動"),(130,65,105,105,100,65,100,80))
    invitebar=ttk.Frame(itab);invitebar.pack(fill="x")
    invite_tree=table(itab,("name","file"),("プロフィール","招待ファイル"),(190,480))
    invite_paths={}
    def refresh_invites():
        invite_tree.delete(*invite_tree.get_children());invite_paths.clear()
        if folder:
            for path in sorted(folder.glob("invite-*.json")):
                try:d=parse_invite(bounded(path))
                except Exception:continue
                id=invite_tree.insert("","end",values=(d["name"],path.name));invite_paths[id]=path
    def issue():
        if not folder:return
        name=simpledialog.askstring("招待発行","天則の正確なプロフィール名")
        if not name:return
        try:issue_invite(folder,name);refresh_invites()
        except Exception as ex:messagebox.showerror("発行失敗",f"既存名と重複していないか確認してください ({type(ex).__name__})")
    def export():
        selected=invite_tree.selection()
        if not selected:return
        path=invite_paths[selected[0]]
        dest=filedialog.asksaveasfilename(initialfile=path.name,defaultextension=".json",filetypes=[("招待JSON","*.json")])
        if dest:
            try:
                if Path(dest).resolve()==path.resolve():return
                from .settings import atomic_write
                atomic_write(dest,bounded(path));messagebox.showinfo("招待","本人のみに安全に渡してください。秘密情報を含みます。")
            except OSError:messagebox.showerror("保存失敗","保存先を確認してください。")
    issue_btn=ttk.Button(invitebar,text="追加招待発行",command=issue);issue_btn.pack(side="left")
    ttk.Button(invitebar,text="選択した招待を保存",command=export).pack(side="left",padx=5)
    ttk.Label(invitebar,text="秘密鍵・DBは配布しないでください").pack(side="left")
    bottom=ttk.Frame(frame);bottom.pack(fill="x")
    def backup():
        if not folder or manager.running():return
        p=filedialog.askdirectory(title="バックアップ先の親フォルダー")
        if not p:return
        try:
            out=backup_room(folder,Path(p)/("SokuRank-private-backup-"+datetime.now().strftime("%Y%m%d-%H%M%S")))
            messagebox.showinfo("バックアップ",f"保存先: {out}\n秘密鍵・招待・DBを含みます。非公開で保管してください。")
        except Exception as ex:messagebox.showerror("バックアップ失敗",str(ex))
    backup_btn=ttk.Button(bottom,text="停止中のバックアップ",command=backup);backup_btn.pack(side="left")
    ttk.Label(bottom,text="外部ポート到達性は別PCで確認。自動ポート開放なし。").pack(side="right")
    labels={"offered":"承認待ち","ready":"接続準備","playing":"対戦中","complete":"確定","cancelled":"中止","expired":"期限切れ","disputed":"無効・保留"}
    saved=None
    try:
        saved=json.loads(bounded(prefs));select(saved["room"]);bind.set(saved["bind"]);auto.set(startup_enabled(sys.executable))
    except Exception:pass
    def poll():
        running=manager.running()
        if not busy:
            if manager.error or (manager.thread and not running):status.set("停止・通信異常：再起動してください");network.set("通信状態を確認してください")
            for b in (create_btn,open_btn,bind_entry):b.state(["disabled"] if running else ["!disabled"])
            start_btn.state(["disabled"] if running or not folder else ["!disabled"])
            stop_btn.state(["!disabled"] if manager.thread else ["disabled"])
            backup_btn.state(["disabled"] if running or not folder else ["!disabled"])
            issue_btn.state(["!disabled"] if folder else ["disabled"])
        if folder:
            try:
                data=manager.snapshot(folder)
                players.delete(*players.get_children());matches.delete(*matches.get_children())
                for r in data["players"]:
                    players.insert("","end",values=(r["name"],r["rating"],r["wins"],r["losses"],"30秒以内" if r["recent"] else "未確認",labels.get(r["match_state"],"検索中" if r["queued"] else "待機" if r["session"] else "未認証")))
                for r in data["matches"]:
                    matches.insert("","end",values=(datetime.fromtimestamp(r["created"]).strftime("%m/%d %H:%M:%S"),"ランク" if r["mode"]=="ranked" else "フリー",r["host"],r["guest"],labels.get(r["state"],r["state"]),r["route"],r["winner"] or "-",f"{r['host_delta']}/{r['guest_delta']}" if r["host_delta"] is not None else "-"))
            except Exception:pass
        root.after(2000,poll)
    root.protocol("WM_DELETE_WINDOW",lambda:stop(exit_after=True));root.after(100,poll)
    if "--autostart" in sys.argv and saved and auto.get() and folder and type(saved.get("remote")) is bool and saved["remote"]== (not ipaddress.IPv4Address(bind.get()).is_loopback):
        root.after(300,lambda:start(automatic=True))
    root.mainloop()
