# ビルド・配布物の照合

## 必要なもの
Windows 10/11、Git、Python 3.12 x64、Visual Studio 2022 C++ x86/x64 build tools + Windows SDK、Rustup。インターネット接続は公開依存物の取得に利用します。ゲーム本体、Discordアカウント、運用サーバーの秘密情報は不要です。

## ローカル
リポジトリを展開し、PowerShellで次を実行します。
```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\BUILD_GIUROLL.ps1
.\SETUP_BUILD.bat
.\BUILD_WINDOWS.bat
```
ローカルのスクリプト実行ポリシーは組織の設定に従ってください。ブロックを回避するために保護全体を無効化しないでください。
Giurollの改造版はソースから生成します。元のGiuroll DLLは上流公開成果物をハッシュ固定して同梱しています。初回ビルドでCargo.lockが生成されます。上流の固定コミットにはCargo.lockがないため、全推移的依存の固定やビット単位の再現性は未達です。CIで解決結果を保存し、将来の固定化に使用します。

## GitHub Actions
Windows build and provenance が、改造版Giurollの生成、回帰テスト、DLL、ランチャーのビルド、ZIP展開後の自己テスト、SHA-256の照合、ZIP来歴証明を行います。実際のゲームは起動しません。成功したランのArtifactsから SokuMatch-Windows を取得し、その内側の ZIP を比較対象にします。

```powershell
Get-FileHash -Algorithm SHA256 .\SokuMatch-Windows-v1.0.10.zip
gh attestation verify .\SokuMatch-Windows-v1.0.10.zip --repo OWNER/SokuMatch
```
OWNERは公式サイトに掲載された専用GitHubアカウント名です。GH CLIが必要です。公開されたコミットとワークフロー、実行結果、ハッシュを照合してください。失敗した場合は実行せず問い合わせてください。

- GitHub公式: https://docs.github.com/en/actions/security-for-github-actions/using-artifact-attestations
- GitHub CLI公式: https://cli.github.com/manual/gh_attestation_verify

自動更新では別途Ed25519署名を確認します。署名秘密鍵は当リポジトリにもGitHub Actionsにも置きません。実運用更新は管理者による署名、確認後にのみ行います。
