# 実装の仕組みと検証箇所

| 項目 | クライアント側の関連ソース |
| --- | --- |
| Discord連携・登録、証明書の照合 | sokurank/signup.py, sokurank/discord_account.py, sokurank/discord_oauth.py |
| 対戦相手の検索・P2P/リレー | sokurank/internet_lobby.py, sokurank/integration_bridge.py, sokurank/host_probe.py, sokurank/relay.py |
| ゲームとMODの起動・復元 | sokurank/direct_launch.py, sokurank/compatibility.py, sokurank/ini_repair.py |
| ゲーム内追加メニュー | native/overlay.cpp, native/connect_adapter.cpp |
| 更新署名、ZIPの展開と上書き | sokurank/public_release.py, sokurank/release_trust.py, sokurank/inplace_update.py |
| 共有用診断 | sokurank/diagnostic_report.py |

Discordの認証画面は公式ページを使用します。クライアントはサービス側の認証情報を取り扱い、Windowsの暗号化機能で保護します。Discordのパスワードをゲーム内入力させる設計ではありません。実運用サーバー内部の認証トークンの取り扱い・DB暗号化はクライアントソースだけでは独立検証できません。
P2Pでは相手にIPが伝わる場合があります。直接接続が難しいときはリレーを利用します。
ゲーム本体は同梱せず、既存MODの設定については一時的変更と復旧処理があります。異常終了、外部変更や競合時は復旧できない状況もあるため、安全側に停止することがあります。
更新の署名検証はGitHubの来歴証明とは別です。署名が正常でもソフトウェア自体が無害であることを証明するものではありません。
