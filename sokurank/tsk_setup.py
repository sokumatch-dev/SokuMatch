"""Opt-in Tsk Giuroll workaround. No database access."""
import os,re,uuid,stat
from pathlib import Path
from .settings import atomic_write
from .swrstoys import checked

KEY='SWRS_ADDR_PBATTLEMGR'
VALUE='0x0047579c'

def plan(raw):
    if not raw or len(raw)>524288:raise ValueError("INIサイズが不正です")
    bom=next((b for b in (b'\xff\xfe',b'\xfe\xff',b'\xef\xbb\xbf') if raw.startswith(b)),b'')
    enc={b'\xff\xfe':'utf-16-le',b'\xfe\xff':'utf-16-be'}.get(bom,'latin1')
    text=raw[len(bom):].decode(enc)
    if '\0' in text:raise ValueError("未対応の文字コードです")
    lines=text.splitlines(True)
    section=False;count=0;hits=[]
    for i,line in enumerate(lines):
        if line.lstrip().startswith('['):
            section=line.split(';')[0].strip().casefold()=='[swrsaddress]'
            count+=int(section)
        elif section and re.match(r'^\s*'+KEY+r'\s*=',line,re.I):
            if not re.fullmatch(r'\s*'+KEY+r'\s*=\s*(?:0x[0-9a-f]+|\d+)\s*(?:[;#].*)?\s*',line,re.I):
                raise ValueError("設定値の形式を確認してください")
            hits.append(i)
    if count!=1 or not hits:raise ValueError("対象セクションまたは設定キーを一意に確認できません")
    i=hits[0]
    lines[i]=re.sub(r'(=\s*)(?:0x[0-9a-f]+|\d+)',lambda m:m[1]+VALUE,lines[i],count=1,flags=re.I)
    for i in hits[1:]:lines[i]='; '+lines[i]
    return bom+''.join(lines).encode(enc)

def read_ini(path):
    path=checked(Path(path))
    st=path.stat()
    if path.name.casefold()!='swrsaddr.ini' or not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>524288:
        raise ValueError("天則観の SWRSAddr.ini を選択してください")
    return path.read_bytes()

def apply(path,expected):
    path=Path(path)
    if read_ini(path)!=expected:raise ValueError("ファイルが変更されました。再確認してください")
    new=plan(expected)
    if new==expected:return None
    backup=path.with_name(path.name+'.'+uuid.uuid4().hex[:12]+'.bak')
    with backup.open('xb') as f:
        f.write(expected);f.flush();os.fsync(f.fileno())
    if backup.read_bytes()!=expected or read_ini(path)!=expected:raise ValueError("バックアップまたは元ファイルを再確認してください")
    atomic_write(path,new)
    if read_ini(path)!=new:raise ValueError("保存後の照合に失敗しました。バックアップ: "+str(backup))
    return backup

def dialog():
    from tkinter import filedialog,messagebox
    from .direct_launch import assert_game_stopped
    title="天則観の多重記録対策"
    name=filedialog.askopenfilename(title="天則観の SWRSAddr.ini を選択",filetypes=[("SWRSAddr.ini","SWRSAddr.ini")])
    if not name:return
    try:
        raw=read_ini(name)
        if plan(raw)==raw:
            messagebox.showinfo(title,"Giuroll推奨値が設定済みです。変更はありません。");return
        if not messagebox.askyesno(title,f"天則観とゲームを終了してから実行してください。\n{name}\n同じ場所にバックアップを作成して以下の設定を変更します。\n[SWRSAddress]\n{KEY} = {VALUE}\n重複キーはコメント化します。通常起動時にも設定は残ります。戦績DBは変更しません。\n適用しますか？",default="no"):return
        assert_game_stopped()
        backup=apply(name,raw)
        messagebox.showinfo(title,"設定を保存しました。天則観を再起動してください。\n元の設定のバックアップ\n"+str(backup))
    except (OSError,ValueError,RuntimeError) as e:messagebox.showerror(title,str(e))
