"""Interactive launcher; no network, process writes or auto elevation."""
import hashlib
import os
from datetime import datetime
from pathlib import Path
import sys
from sokurank.__main__ import main

def launch():
    if os.name!="nt":
        raise OSError("Windows専用です。")
    path=Path(input("非想天則の th123.exe のフルパス（ドラッグ＆ドロップ可）: ").strip().strip('"')).resolve(strict=True)
    if path.name.lower()!="th123.exe" or not path.is_file():
        raise ValueError("th123.exe を選択してください")
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    print("ゲームファイル:",path)
    print("SHA-256:",digest)
    choice=input("互換モード: 1=通常版、2=giuroll-hagb（適合確認が必要）: ").strip()
    if choice not in ("1","2"):
        print("中止しました。");return
    print("1.10a専用・実機未検証。外部送信なし。ログにはプロフィール名を記録します。")
    if input("読み取り専用の観測を開始しますか？ [y/N]: ").strip().lower()!="y":
        print("中止しました。");return
    log="observation-"+datetime.now().strftime("%Y%m%d-%H%M%S")+".jsonl"
    sys.argv=["sokurank","live","--game-exe",str(path),"--sha256",digest,
              "--compatibility","vanilla" if choice=="1" else "giuroll-hagb","--log",log]
    main()

if __name__ == "__main__":
    try:
        launch()
    except (OSError,ValueError) as exc:
        print("開始できません:",exc,file=sys.stderr)
        sys.exit(1)
