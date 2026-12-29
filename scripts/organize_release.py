"""Build a user-facing root with only launcher, user guides and compatibility manifest."""
from pathlib import Path
import sys
src=Path(__file__).resolve().parents[1]
dist=Path(sys.argv[1]).resolve(strict=True)
for source,dest in (
    ("USER_GUIDE.txt","README.txt"),
    ("USER_GUIDE.en.txt","README.en.txt"),
    ("USER_GUIDE.zh-CN.txt","README.zh-CN.txt"),
    ("TROUBLESHOOTING.txt","困ったときは.txt"),
    ("TROUBLESHOOTING.en.txt","Troubleshooting.en.txt"),
    ("TROUBLESHOOTING.zh-CN.txt","Troubleshooting.zh-CN.txt"),
):
    (dist/dest).write_text((src/"docs"/source).read_text(encoding="utf-8"),encoding="utf-8-sig")
tools=dist/"tools";tools.mkdir(exist_ok=True)
for filename,flags in (("OPEN_SETUP.bat","--setup"),("MOD_SAFE.bat","--setup --mod-safe"),("STOCK_GIUROLL.bat","--stock-giuroll"),("DISCORD_LOGIN.bat","--discord-login"),("Repair-SWRSToys.bat","--repair-swrstoys")):
    (tools/filename).write_bytes(('@echo off\r\ncd /d "%~dp0.."\r\nstart "" "%~dp0..\\SokuMatch.exe" '+flags+'\r\n').encode("ascii"))

for filename,url in (("SokuMatch-Official.url","https://sokumatch-official.vercel.app"),("SokuMatch-X.url","https://x.com/TenSokuMatch"),("SokuMatch-YouTube.url","https://www.youtube.com/@SokuMatch")):
    (tools/filename).write_bytes(("[InternetShortcut]\r\nURL="+url+"\r\n").encode("ascii"))

(tools/"プライバシーポリシー.txt").write_text((src/"docs"/"PRIVACY_POLICY.txt").read_text(encoding="utf-8-sig"),encoding="utf-8-sig")

(tools/"利用規約.txt").write_text((src/"docs"/"TERMS_OF_USE.txt").read_text(encoding="utf-8-sig"),encoding="utf-8-sig")
