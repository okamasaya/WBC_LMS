# ブラウザ版からサーバーへの移行

`prototype`の部品を、どこへ移したかの一覧です（2026年12月31日）。サーバー側は[backend/README.md](../../backend/README.md)にあります。

## サーバーへ移したもの

| 部品 | 移した先 | 変わった点 |
| --- | --- | --- |
| `shared/questionLoader.js`、`drill_IT/bank.mjs`の読込と検証 | `import_bank`、`import_fixed` | 開始時ではなく取り込み時に検査 |
| `drill_IT/bank.mjs`の抽出、`drill_IT/session.mjs` | `drills/services.py` | 正解を画面に送らない |
| `shared/examConfig.js`、`drill/jsonConfig.js` | `drills/exam_settings.py`、`GET /exams` | 設定JSONは同じ。未知の項目はエラー |
| `actual/examCore.js`（配分、採点） | `drills/services.py` | 制限時間はサーバーが判定 |
| `drill/examController.js`（絞り込み、出題） | `POST /exercises` | 一度に最大200問 |
| `drill/answerController.js`、`actual/app.js`の回答保存 | `answer`、`progress` | 閉じても残り、再開できる |
| `drill/reviewController.js`（理解度、復習の印） | `review` | 自動で保存 |
| `shared/resultData.js`、`drill_IT/results.mjs`の`buildResults` | `drills/results.py` | 学習者IDとセッションIDはサーバーの値 |
| `sandbox/dashboard/bkt/model.py` | `drills/mastery.py`から読み込む | 計算式は同じファイルを共用 |

結果データが既存のJavaScriptと同じになることは、`ResultParityTests`で確認しています。

## 画面に残すもの

表示、分類の選択、時計の表示、ダイアログ、CSSです。`resultReport.js`、`resultOutput.js`（レポート文とCSV）と`resultReview.js`（解説カード）は、`GET /exercises/{id}/results`の`records`と`questions`を渡せば使えます。理解度と復習の印は、画面の変更に加えて`review`へ送ってください。

今のN2と生成AIパスポートの画面はサーバーにつながっていません。新しい画面を作るときに[openapi.json](../../backend/openapi.json)を使ってつなぎます。

## 移さないもの

- 旧版と比較用: `Edit_drill*.html`、`separete_drill_261026.html`、旧`config.js`、`drillConfig.js`、`questionLoader_old.js`、`test_version/`
- `assets/js`直下の`config.js`、`contentLauncher.js`、`randomSelector.js`、`utils.js`
- 教材がそろっていないJLPT N1、旧形式のIT_Passport
- IT教材の旧形式v0.1.0と、1問だけを指定する確認用の出題
- 研究用の`sandbox/`（BKTの計算式を除く）

どれも削除はしていません。

## Rustを使わない理由

開発環境（PostgreSQL 16）で測った時間です。

| 処理 | 中央値 |
| --- | ---: |
| 練習10問を始める | 23ms |
| 模試30問を始める | 39ms |
| 模試の回答を保存する | 12ms |
| 回答、採点、理解度の更新 | 16ms |
| 同上、その学習者に2万件の回答履歴がある場合 | 78ms |
| 2万件の履歴から全スキルの理解度を計算する | 407ms |

小さい問い合わせが中心で、Rustに変えて速くなる重い計算はありません。AWSの最小構成はこれより遅くなります。1人の履歴が数万件になったら、まず計算済みの理解度を保存する方法を検討します。重い計算を加えるときは、改めて測ります。
