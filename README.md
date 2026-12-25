# CCI請求書・ラベル発行システム

商工会議所向けの請求書・領収書・宛名ラベル発行アプリです。

## 主な機能

- 請求書・領収書の単発発行（発行前の見本PDFプレビュー、番号を使わない請求書メールの試し送信）
- 領収書の「簡易インボイス」発行（宛名なしで連番発行。敬称・発行日の指定、A4に4枚の印刷に対応）
- 名簿を使ったまとめて発行
- Excel・貼り付けによる名簿取り込み
- 事業所ごとの個別PDF、一括PDFの出力
- PDFファイル名のカスタマイズ
- 税率別内訳と税込合計を備えた請求書PDF
- 宛名ラベル発行
- 入金管理、修正・再発行
- Microsoft 365によるメール送信・代理送信・テスト送信、まとめて発行のメール一括送信
- 開発・検証用のテスト送信モード（すべてのメールをテスト送信先に送る）
- Microsoft 365の配信状況（配信済み・確認待ち・配信失敗）の確認
- 複数のメールテンプレートと差し込みタグ
- SQLite／PostgreSQL対応
- パスワードによるログイン
- 担当所属長の承認による発行（その場で入力、または所属長のPCで承認）
- 領収書の取消（管理者のみ）と発行一覧のExcel出力
- 職員のExcel出力・取込
- Windows 11 デザインガイドラインに準拠した左メニュー（ウィンドウ幅に応じて自動で折りたたみ）

## 最新バージョン

v2.6.3

変更内容は [RELEASE_NOTES.md](RELEASE_NOTES.md) を参照してください。

## インストール

[GitHub Releases](https://github.com/mozu93/cci-billing-label-releases/releases) から
`CCIBillingLabel_Setup_2.6.3.exe` をダウンロードして実行してください。
管理者権限は不要です。

導入・更新した後は、マニュアルの「導入・更新後の初期設定」に沿って、管理者・所属長・担当所属長を設定してください。

## データの保存先

アプリの実行時データはユーザーフォルダ配下に保存されます（リポジトリ内ではありません）。

| 内容 | 場所 |
|---|---|
| 設定・データベース・ログ | `~/.cci-billing-label/` |
| PDF出力・バックアップ | `~/cci-billing-label/` |

v2.5.0 で `.cci-billing` から移しました。初回起動時に自動で引き継がれます。

## 開発環境での起動

```powershell
pip install -r requirements.txt
python main.py
```

## テスト

```powershell
pip install -r requirements-dev.txt
pytest -q
```

## マニュアル

[docs/manual/manual.html](docs/manual/manual.html) をブラウザで開いてください。
