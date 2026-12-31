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

- API仕様（画面担当に渡すもの）: http://127.0.0.1:8000/api/v1/docs （JSONは`/api/v1/openapi.json`）
- 管理画面: http://127.0.0.1:8000/admin/

## 演習の流れ

1. `GET /auth/csrf`でCookieを受け取り、以後のPOSTでは`csrftoken`の値を`X-CSRFToken`ヘッダーに入れる。ログイン後は値が変わるので読み直す。
2. `POST /auth/login`でログインする。
3. `POST /exercises`で出題する。問題文、4択、並び順はこの時点で固定され、保存される。
4. `POST /exercises/{id}/items/{position}/answer`に表示順の番号（1〜4）を送ると、正誤、解説、更新後の理解度が返る。最初の回答で確定する。
5. `POST /exercises/{id}/finish`で終える。未回答の問題の正解もここで返る。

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

IT教材は同じファイル名、N2形式は同じ`examId`でもう一度実行すると更新になります。ファイルから消えた問題は出題されなくなりますが、過去の結果は残ります。検査は`scripts/validate-it-bank.py`と共通です。

## テスト

PostgreSQLへの接続先を環境変数で渡して実行します。

```sh
cd backend
python -m pip install -r requirements.txt
DJANGO_DEBUG=true DB_HOST=localhost DB_USER=lms DB_PASSWORD=... python manage.py test
```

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
