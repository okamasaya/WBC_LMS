# 自作LMS バックエンド

問題を出し、採点し、理解度を推定するAPIです。Django 5.2 LTSとPostgreSQLで動きます。言語DBはまだ接続していません。

| 教材 | 問題数 | 試験ID |
| --- | ---: | --- |
| 生成AIパスポート（通常4択59問、適切・不適切の切り替え型5問） | 64 | `GENAI_PASSPORT` |
| JLPT N2 言語知識 | 1,821 | `JLPT_N2_LK` |
| JLPT N2 聴解デモ | 1 | `JLPT_N2_LISTENING_DEMO` |
| TOEIC形式 リスニングデモ | 1 | `TOEIC_STYLE_LISTENING_DEMO` |

## 手元で動かす

リポジトリのルートで実行します。Dockerが必要です。教材と管理者（admin / admin-local-only）も用意されます。

```sh
docker compose up --build
```

- 動作確認の画面: http://127.0.0.1:8000/static/check/index.html
- API仕様（画面担当に渡すもの）: http://127.0.0.1:8000/api/v1/docs （同じ内容のファイルは[openapi.json](openapi.json)）
- 管理画面: http://127.0.0.1:8000/admin/

2026年12月31日より前の開発版を動かしたことがある場合は、先に`docker compose down -v`で古いDBを消してください。手元の回答履歴も消えます。

## 演習の流れ

共通の準備として、`GET /auth/csrf`でCookieを受け取り、以後の書き込みでは`csrftoken`の値を`X-CSRFToken`ヘッダーに入れます。ログイン後は値が変わるので読み直します。`GET /exams`で、試験、分類、選べる問題数と難易度、模試の有無が分かります。

| | 練習 | 模試 |
| --- | --- | --- |
| 始める | `POST /exercises`（分類、難易度、問題数、出題方式） | `POST /actual-exercises`（設定の配分と制限時間で固定） |
| 回答 | `POST …/items/{番号}/answer`。その場で採点し、解説と理解度を返す。変更不可 | `PATCH …/items/{番号}/progress`。終了まで変更できる。正誤は返さない |
| 終了 | `POST …/finish` | `POST …/finish`。期限を過ぎると、画面を閉じていても自動で採点する |
| 正解と解説 | 回答後 | 終了後 |
| 理解度推定への反映 | 回答ごと | 終了後にまとめて |

- 出題した問題文、4択、並び順は開始時に保存します。`GET /exercises?finished=false`で途中の演習を探し、`GET /exercises/{id}`で続きから再開できます。
- 解説を読んだ後の理解度（0〜3）と復習の印は`PATCH …/items/{番号}/review`に送ります。
- 残り時間は`remaining_seconds`に合わせます。端末の時計は使いません。
- `GET /exercises/{id}/results`は、既存の`resultReport.js`、`resultOutput.js`、`drill_IT/results.mjs`の`exportFile`にそのまま渡せる結果データです。レポートとCSVは今の画面の部品で作れます。

### サーバーなしで画面を確認する

GitHub Pagesでは、DjangoとDBは動きません。代わりに、実際の応答を記録した見本データで動く[drills/static/check/](drills/static/check/)を用意しました。

- `api.mjs`: APIを呼ぶ最小の部品。画面でそのまま使える
- `mock.mjs`: 同じ呼び方で見本データを返す部品。本物との違いはファイルの先頭に書いてある
- `index.html`: 動作確認用の画面。`?api=mock`か`?api=server`で接続先を変えられる

手元では、リポジトリのルートで`python3 -m http.server 8000`を実行し、`/backend/drills/static/check/`を開きます。

APIを変えたら、`setup_demo`の後に`python manage.py export_samples`で`openapi.json`と見本データを更新します。古いままだとテストが失敗します。

抽出規則は既存の`prototype/assets/js/drill_IT/bank.mjs`と同じです。適切を問う回は適切1＋不適切3、不適切を問う回は不適切1＋適切3、通常型は正解1＋不正解3です。

既存のJS版と違い、正解、解説、所属プール、候補IDは回答前に返しません。候補IDは末尾の`A01`や`I01`から正解が分かるため、回答後も返しません。

## 理解度推定

`sandbox/dashboard/bkt/model.py`の標準BKTをそのまま使います。学習者とスキルごとに、回答日時順の正誤から計算します。`GET /mastery`で全スキルの値と推移を取得できます。

- パラメータは`bkt_parameters.json`の仮の値です。実データで校正していません。
- 自信度は保存しますが、推定には使いません。
- スキルは、N2では設定JSONの`skillId`です。生成AIパスポートの教材にはスキルがないため、章を単位にしています。

## 聴解デモ

問題と音声はこのデモのための自作です。設定と問題は`drills/content/`、音声は`drills/static/audio/`にあります。音声はKokoro-82M（Apache 2.0）で合成しました。スクリプトは回答後の解説に含まれます。

## 教材の更新

`import_bank`はIT教材（`it-polarity-pool` v0.2.0）、`import_fixed`はN2形式の教材を取り込みます。`setup_demo`は、DBの更新と全教材の取り込みをまとめて行います。

模試と練習の設定は、N2形式の設定JSON（`schemaVersion: 2`）から取り込みます。項目は[docs/standard/configuration.md](../docs/standard/configuration.md)と同じで、不正な値や問題不足は取り込み時にエラーになります。

IT教材は同じファイル名、N2形式は同じ`examId`でもう一度実行すると更新になります。ファイルから消えた問題は出題されなくなりますが、過去の結果は残ります。検査は`scripts/validate-it-bank.py`と共通です。

## テスト

PostgreSQLへの接続先を環境変数で渡して実行します。

```sh
cd backend
python -m pip install -r requirements.txt
DJANGO_DEBUG=true DB_HOST=localhost DB_USER=lms DB_PASSWORD=... python manage.py test
```

結果データを既存のJavaScriptと照合するテストにはNode.jsが必要です。ない環境では省略されます。

## 環境変数

| 名前 | 内容 |
| --- | --- |
| `DJANGO_SECRET_KEY` | 本番では必須 |
| `DJANGO_ALLOWED_HOSTS` | 公開するホスト名。カンマ区切り |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | 画面を別ドメインに置く場合のURL。カンマ区切り |
| `DB_HOST` `DB_PORT` `DB_NAME` `DB_USER` `DB_PASSWORD` | PostgreSQLの接続先 |
| `DB_SSLMODE` | 既定は`require` |
| `DJANGO_HTTPS_ONLY` | 既定はtrue。HTTPSを終端するロードバランサーの後ろで使う前提 |
| `DEMO_ADMIN_USERNAME` `DEMO_ADMIN_PASSWORD` | `setup_demo`が作る管理者。いない場合だけ作る |
| `LMS_IT_BANKS` `LMS_FIXED_CONFIGS` | `setup_demo`が取り込む教材。コンテナ内のパスをカンマ区切りで指定する。空なら同梱の全教材、`none`なら取り込まない |
| `DJANGO_DEBUG` | 手元だけでtrueにする |

死活監視は`/healthz`です。DBには接続しません。

同じユーザー名でログインに10回失敗すると、5分間受け付けません。

AWSで動かす手順は[infra/README.md](../infra/README.md)にあります。
