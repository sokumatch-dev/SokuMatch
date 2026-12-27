"""One-time private room setup and separately owned coordinator lifetime."""
from pathlib import Path
from datetime import datetime
import os,sys,threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from .lan_room import create_room,load_room,serve_room
from .standalone import ROOT

def main():
    root=tk.Tk();root.title("SokuRank — LAN試験ホスト");root.geometry("610x500")
    package=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else ROOT
    rooms=package/"userdata"/"lan-rooms"
    frame=ttk.Frame(root,padding=20);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="2台のPCで実対戦するための非公開LAN試験",font=("Segoe UI",14,"bold"),wraplength=560).pack(anchor="w")
    ttk.Label(frame,text="インターネットへの公開・ルーター設定は行いません。互いに到達できるプライベートIPv4を入力し、天則のプロフィール名を正確に指定してください。",wraplength=560).pack(anchor="w",pady=8)
    grid=ttk.Frame(frame);grid.pack(fill="x")
    entries=[]
    for i,(name,default) in enumerate((("ホストPC IPv4",""),("相手PC IPv4",""),("自分のプロフィール名",""),("相手のプロフィール名",""),("HTTPSポート","8443"))):
        ttk.Label(grid,text=name).grid(row=i,column=0,sticky="w",pady=4)
        var=tk.StringVar(value=default);entries.append(var)
        ttk.Entry(grid,textvariable=var).grid(row=i,column=1,sticky="ew",padx=8)
    grid.columnconfigure(1,weight=1)
    status=tk.StringVar(value="未起動");fp=tk.StringVar(value="");path=tk.StringVar(value="")
    server=None;worker=None;folder=None
    def start(p):
        nonlocal server,worker,folder
        d=load_room(p)
        server=serve_room(p);folder=p
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        status.set(f"待受中: {d['server_ip']}:{d['server_port']}（試験レートのみ）")
        path.set(str(p));fp.set(d["fingerprint"])
        create.state(["disabled"]);old.state(["disabled"]);open_dir.state(["!disabled"])
    def new():
        if server:return
        try:
            a,b,c,d,e=(v.get().strip() for v in entries)
            p=create_room(rooms/datetime.now().strftime("%Y%m%d-%H%M%S-%f"),a,b,c,d,int(e))
            path.set(str(p));start(p)
        except Exception as exc:
            messagebox.showerror("LANルーム",f"作成・待受に失敗しました ({type(exc).__name__})。IP・プロフィール・ポートと既存サーバーを確認してください。作成済みなら既存ルームから再開できます。")
    def existing():
        if server:return
        p=filedialog.askdirectory(title="作成済みLANルームのフォルダー")
        if not p:return
        try:start(Path(p))
        except Exception as exc:messagebox.showerror("LANルーム",f"待受に失敗しました ({type(exc).__name__})。証明書の期限・IP・ポートを確認してください。")
    row=ttk.Frame(frame);row.pack(fill="x",pady=8)
    create=ttk.Button(row,text="新規ルーム作成・待受",command=new);create.pack(side="left")
    old=ttk.Button(row,text="既存ルームを再開",command=existing);old.pack(side="left",padx=6)
    def open_folder():
        if folder:os.startfile(str(folder))
    open_dir=ttk.Button(row,text="招待ファイルの場所",command=open_folder,state="disabled");open_dir.pack(side="left")
    ttk.Label(frame,textvariable=status,wraplength=560).pack(anchor="w")
    ttk.Label(frame,textvariable=path,wraplength=560).pack(anchor="w",pady=4)
    ttk.Label(frame,text="証明書のSHA-256（相手と別経路で照合）").pack(anchor="w")
    ttk.Entry(frame,textvariable=fp,state="readonly",font=("Consolas",10)).pack(fill="x")
    ttk.Label(frame,text="自分は host-invite.json、相手には guest-invite.json だけを安全な方法で渡してください。server.key・DB・相手の招待は共有しないでください。待受中はこの画面を閉じないでください。",wraplength=560).pack(anchor="w",pady=8)
    def close():
        if server and not messagebox.askyesno("待受終了","LAN試験を終了します。対戦中の両PCの接続が切れる場合があります。終了しますか？"):return
        if server:
            status.set("待受終了中…")
            def stop():
                server.shutdown();server.server_close()
            t=threading.Thread(target=stop,daemon=True);t.start()
            def poll():
                if t.is_alive():root.after(100,poll)
                else:root.destroy()
            root.after(100,poll)
        else:root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);root.mainloop()
