"""Versioned local consent for terms and privacy; no remote fetch or account identifiers."""
import hashlib
import json
from .settings import atomic_write
POLICY_VERSION = "2026-12-27-v2"
TERMS_VERSION = "2026-12-27-v1"
OFFICIAL_INFO_URL = "https://sokumatch-official.vercel.app"
POLICY = 'SokuMatch プライバシーポリシー（v1.0.3）\n運営：SokuMatch開発（個人運営・非公式）／連絡先：公式X（https://x.com/TenSokuMatch）のDM\n1. 取得情報：Discord認証時のユーザーIDと表示名（認証・登録確認用）、登録公開名、端末認証情報、対戦結果・レート・キャラクター・日時、通信品質、接続先IP・ポート、接続状態、障害情報。Discordのパスワード、メールアドレス、DMは認証時に取得しません。問い合わせにより提供された情報は、対応・本人確認・安全管理のため必要な範囲で利用し、不要となった情報は適切に削除します。認証コード・アクセストークンは認証処理中のみ使用します。\n2. 利用目的：本人確認、対戦相手検索・接続、戦績・ランキング、再認証、不正・障害対応、サービス安全管理。ランキング・対戦履歴では公開名と戦績が他の利用者に表示されます。P2Pでは通信相手にIPアドレス等が伝わります。リレー時は運営のVPSを経由します。\n3. 外部サービス：Discord認証、VPS運用、アプリ配布・更新に必要な外部事業者を利用します。Discordのプライバシーポリシー https://discord.com/privacy も確認してください。法令上必要な場合を除き、取得したアカウント情報を第三者に販売しません。\n4. 保護：TLS通信、保存DBとDBバックアップの暗号化、アクセス権限の制限、認証秘密のハッシュ化、端末認証情報のOSによる保護を行います。完全な安全を保証するものではありません。\n5. 削除：設定画面のアカウント削除からDiscordで再認証して確認すると、認証・登録情報・本人のランキング表示を削除します。相手の戦績を維持するため、対戦結果・内部識別子と退会済み表示を残します。自動バックアップは通常6時間ごと・最新7世代を保持します。運営者による別途のバックアップは削除前の情報が残る場合があります。復元時は退会情報の再反映を確認します。ローカル診断ログは利用者自身が削除・共有できます。認証連携をDiscord側で解除することもできます。\n6. 利用者の権利：開示、訂正、利用停止、削除等の請求および苦情は上記窓口へ。本人確認のため必要な範囲の情報を求める場合があります。法令に沿って対応します。運営者の氏名・住所、安全管理措置等は本人からの求めに応じて遅滞なく回答します。\n7. 変更：変更時はアプリ内・公式アカウントで告知します。適用：v1.0.3利用開始時。個人情報や認証秘密を公開投稿しないでください。\n'
TERMS = 'SokuMatch 利用規約\n版：2026-12-27-v1／適用：v1.0.3利用開始時\n\n第1条\u3000適用・サービスの内容\n\n本規約は、SokuMatch開発（以下「運営」）が提供する東方非想天則向け非公式の対戦支援ツールおよび関連サービス（以下「本サービス」）に適用します。本サービスはゲーム本体を提供せず、権利者による公式サービスではありません。利用者は規約とプライバシーポリシーを確認し、同意したうえで利用します。\n\n第2条\u3000利用条件とアカウント\n\n利用者は、正当に入手した対応ゲーム、利用可能なPC、本人が利用できるDiscordアカウントを用意し、Discordの規約を遵守します。未成年者は必要に応じて親権者等の法定代理人の同意を得てください。認証情報は本人が管理し、第三者への譲渡、貸与、共有を行わないでください。\n\n第3条\u3000料金・対戦と戦績\n\n本サービスは無償で提供し、課金・有料プランはありません。ゲーム本体や通信等の費用は利用者が負担します。\nランク戦は確定した対戦結果に基づきレートを算定し、フリー戦とフレンド戦はレートを変動させません。通信切断、同期不一致等の場合は戦績が確定しないことがあります。ランキングや対戦履歴には公開名と戦績が表示されます。P2P接続では対戦相手にIPアドレスが伝わり、リレー接続では運営のサーバーを経由します。\n\n第4条\u3000禁止事項\n\n不正な改造、勝敗の偽装、談合、故意の切断によるレート操作、複数アカウントによる不正な戦績操作。\n\n他人へのなりすまし、嫌がらせ、差別、脅迫、個人情報の無断公開、権利侵害。\n\n認証やアクセス制御の不正回避、他人のアカウント・通信情報の不正取得、サービスや他人の通信を妨害する行為。\n\n法令や第三者の利用規約に違反する行為。\n\n通常のゲームプレイや適法な互換MODの利用自体を禁止するものではありません。\n\n第5条\u3000利用制限・不正対応\n\n運営は、合理的な根拠に基づき、不正や障害の調査、必要な範囲での検索制限・アカウント停止・不正に得た戦績の訂正等を行うことがあります。緊急の場合を除き、可能な範囲で理由と問い合わせ方法を案内します。利用者は問い合わせ窓口を通じて確認・異議申立てができます。\n\n第6条\u3000更新・停止・終了\n\n運営は安全性、互換性、保守のため、仕様変更や更新、メンテナンス、提供の一時停止または終了を行う場合があります。重要な変更や予定された停止は可能な範囲で事前に告知します。緊急時は事後告知となることがあります。マッチングには指定の最新版が必要になる場合があります。\n\n第7条\u3000知的財産権\n\n東方Project・東方非想天則および第三者のMOD等の著作権その他の権利は、それぞれの権利者に帰属します。同梱する第三者ソフトウェアについては各ライセンスの条件が優先します。東方Projectの二次創作ガイドラインも確認してください。SokuMatch独自コードはMITライセンスで公開します。サービス利用条件は公開ソフトウェアの利用・改変・再配布のライセンスとは別です。本規約は、各ライセンスにより認められた権利を制限するものではありません。\n\n第8条\u3000個人情報\n\n個人情報その他のデータの取り扱いは、プライバシーポリシーに従います。アカウント削除の手続きと対戦履歴の残存についても同ポリシーに記載します。\n\n第9条\u3000動作と責任\n\n異なるPC・回線・MOD構成での完全な動作、常時の接続、戦績の永続保存を保証するものではありません。運営は障害の軽減と復旧に努めます。損害賠償その他の責任は適用法令に従い、本規約によって法令上の責任を免除・制限するものではありません。\n\n第10条\u3000規約の変更\n\n規約変更は法令に従い、変更の内容と効力発生日を公式サイトまたはアプリ内等にて案内します。法令上同意が必要な変更については、適切な方法で同意を取得します。\n\n第11条\u3000準拠法・連絡先\n\n本規約は日本法に準拠します。紛争については法令に定める管轄裁判所に従います。問い合わせ窓口は公式X @TenSokuMatch（https://x.com/TenSokuMatch）のDMです。個人情報や認証秘密を公開投稿しないでください。\n'

def consent_record():
    # A change to either document (even without a version bump) requires consent.
    return json.dumps({"terms_version":TERMS_VERSION,
                       "terms_sha256":hashlib.sha256(TERMS.encode("utf-8")).hexdigest(),
                       "privacy_version":POLICY_VERSION,
                       "privacy_sha256":hashlib.sha256(POLICY.encode("utf-8")).hexdigest()},
                      ensure_ascii=True,sort_keys=True,separators=(",",":"))

def show(root, consent=False, document="privacy"):
    import tkinter as tk
    from tkinter import ttk
    import webbrowser
    w=tk.Toplevel(root)
    w.title("SokuMatch 利用規約・プライバシーポリシー" if consent else ("SokuMatch 利用規約" if document=="terms" else "SokuMatch プライバシーポリシー"))
    w.attributes("-topmost",True)
    w.geometry(f"{min(760,max(320,w.winfo_screenwidth()-60))}x{min(680,max(340,w.winfo_screenheight()-100))}")
    w.minsize(320,300)
    if consent:ttk.Label(w,text="オンライン機能を利用するには、両方の文書を確認して同意してください。",wraplength=500,padding=8).pack(fill="x")
    tabs=ttk.Notebook(w);tabs.pack(fill="both",expand=True,padx=8,pady=4)
    def add_tab(title,body):
        f=ttk.Frame(tabs);tabs.add(f,text=title)
        t=tk.Text(f,wrap="word",padx=14,pady=10)
        scroll=ttk.Scrollbar(f,orient="vertical",command=t.yview);t.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y");t.pack(side="left",fill="both",expand=True)
        t.insert("1.0",body);t.configure(state="disabled")
    add_tab("利用規約",TERMS);add_tab("プライバシーポリシー",POLICY)
    if document=="privacy" and not consent:tabs.select(1)
    accepted=[];f=ttk.Frame(w,padding=8);f.pack(fill="x")
    def ok():
        if consent and not (terms_ok.get() and privacy_ok.get()):return
        accepted.append(True);w.destroy()
    ttk.Button(f,text="公式サイト（利用規約・プライバシーポリシー）",command=lambda:webbrowser.open(OFFICIAL_INFO_URL)).pack(anchor="w")
    if consent:
        terms_ok=tk.BooleanVar(value=False);privacy_ok=tk.BooleanVar(value=False)
        def changed():
            confirm.configure(state="normal" if terms_ok.get() and privacy_ok.get() else "disabled")
        ttk.Checkbutton(f,text="利用規約に同意します",variable=terms_ok,command=changed).pack(anchor="w")
        ttk.Checkbutton(f,text="プライバシーポリシーを確認し、同意します",variable=privacy_ok,command=changed).pack(anchor="w")
        confirm=ttk.Button(f,text="同意して続行",command=ok,state="disabled");confirm.pack(side="right")
        ttk.Button(f,text="同意しない",command=w.destroy).pack(side="right",padx=8)
    else:ttk.Button(f,text="閉じる",command=ok).pack(side="right")
    w.protocol("WM_DELETE_WINDOW",w.destroy)
    w.grab_set();w.lift();root.wait_window(w)
    return bool(accepted)

def accept(root,path):
    record=consent_record()
    try:
        if path.read_text(encoding="utf-8")==record:return True
    except (OSError,UnicodeError):pass
    if not show(root,True):return False
    try:atomic_write(path,record.encode("utf-8"))
    except OSError:
        from tkinter import messagebox
        messagebox.showerror("SokuMatch","同意情報を保存できません。書き込み可能なフォルダーで起動してください。",parent=root)
        return False
    return True
