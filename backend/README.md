# 自作LMS バックエンド

適切・不適切プールから問題を組み立て、採点し、結果を保存するAPIです。Django 5.2 LTSとPostgreSQLで動きます。
対象は`it-polarity-pool` v0.2.0の教材です。N2教材、理解度推定、言語DBはまだ接続していません。

## 手元で動かす

リポジトリのルートで実行します。Dockerが必要です。

```sh
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py import_bank ../prototype/it/GenAI_Passport/data/polarity_demo_questions.json
docker compose exec web python manage.py createsuperuser
```

- API仕様（画面担当に渡すもの）: http://127.0.0.1:8000/api/v1/docs （JSONは`/api/v1/openapi.json`）
- 管理画面: http://127.0.0.1:8000/admin/

## 演習の流れ

1. `GET /auth/csrf`でCookieを受け取り、以後のPOSTでは`csrftoken`の値を`X-CSRFToken`ヘッダーに入れる。ログイン後は値が変わるので読み直す。
2. `POST /auth/login`でログインする。
3. `POST /exercises`で出題する。問題文、4択、並び順はこの時点で固定され、保存される。
4. `POST /exercises/{id}/items/{position}/answer`に表示順の番号（1〜4）を送ると、正誤と解説が返る。最初の回答で確定する。
5. `POST /exercises/{id}/finish`で終える。未回答の問題の正解もここで返る。

抽出規則は既存の`prototype/assets/js/drill_IT/bank.mjs`と同じです。適切を問う回は適切1＋不適切3、不適切を問う回は不適切1＋適切3、通常型は正解1＋不正解3です。

既存のJS版と違い、正解、解説、所属プール、候補IDは回答前に返しません。候補IDは末尾の`A01`や`I01`から正解が分かるため、回答後も返しません。

## 教材の更新

同じファイル名で`import_bank`をもう一度実行すると更新になります。ファイルから消えた問題は出題されなくなりますが、過去の結果は残ります。検査は`scripts/validate-it-bank.py`と共通です。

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
| `DJANGO_DEBUG` | 手元だけでtrueにする |

死活監視は`/healthz`です。DBには接続しません。
